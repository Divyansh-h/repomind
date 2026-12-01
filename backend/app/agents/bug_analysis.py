import json
import time
from typing import Any, Literal

from fastapi import Depends
from pydantic import BaseModel, Field

from app.core.exceptions import ExternalServiceError, RateLimitError
from app.core.logging import get_logger
from app.rag.citations import ValidatedCitation
from app.rag.llm import LLMService, get_llm_service
from app.rag.prompts import BUG_ANALYSIS_PROMPT
from app.rag.qa_chain import format_retrieved_context
from app.rag.retriever import CodeRetriever, RetrievedCodeMatch, get_code_retriever

logger = get_logger(__name__)

_STATIC_ANALYSIS_DISCLAIMER = (
    "Note: This report is static AI-assisted code analysis based on retrieved snippets. "
    "It is not a replacement for running automated tests, linters, or dedicated security scanners."
)


class BugFinding(BaseModel):
    """Structured potential bug or risk finding grounded in retrieved source code."""

    title: str
    description: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    category: Literal[
        "null_reference",
        "error_handling",
        "unsafe_input",
        "resource_leak",
        "async_behavior",
        "security",
        "other",
    ] = "other"
    confidence: Literal["confirmed", "possible_risk"] = "possible_risk"
    affected_file: str
    start_line: int | None = None
    end_line: int | None = None
    evidence: str
    suggested_fix: str


class LLMBugAnalysisReport(BaseModel):
    """Structured bug-analysis output expected from Gemini."""

    summary: str
    findings: list[BugFinding] = Field(default_factory=list)


class BugAnalysisReport(BaseModel):
    """Validated bug-analysis report stored in LangGraph state."""

    owner: str
    repository: str
    summary: str
    disclaimer: str = _STATIC_ANALYSIS_DISCLAIMER
    findings: list[BugFinding] = Field(default_factory=list)
    confirmed_count: int = Field(default=0, ge=0)
    possible_risk_count: int = Field(default=0, ge=0)
    insufficient_context: bool = False
    citations: list[ValidatedCitation] = Field(default_factory=list)
    unverified_references: list[str] = Field(default_factory=list)
    citation_valid: bool = True
    duration_ms: float = Field(..., ge=0)

    def to_markdown(self) -> str:
        """Render a readable Markdown bug-analysis report for final_response."""
        if self.insufficient_context:
            return f"{self.summary}\n\n_{self.disclaimer}_"

        lines = [
            f"## Bug & Risk Analysis ({self.owner}/{self.repository})",
            "",
            self.summary,
            "",
            f"- Confirmed Issues: **{self.confirmed_count}**",
            f"- Possible Risks: **{self.possible_risk_count}**",
            "",
        ]

        if not self.findings:
            lines.append("No suspicious patterns were identified in the retrieved code snippets.")
        else:
            for idx, finding in enumerate(self.findings, start=1):
                line_range = (
                    f" (lines {finding.start_line}-{finding.end_line})"
                    if finding.start_line is not None and finding.end_line is not None
                    else ""
                )
                lines.extend(
                    [
                        f"### {idx}. [{finding.severity.upper()}] {finding.title} ({finding.confidence})",
                        f"- **File**: `{finding.affected_file}`{line_range}",
                        f"- **Category**: `{finding.category}`",
                        f"- **Description**: {finding.description}",
                        f"- **Evidence**: `{finding.evidence}`",
                        f"- **Suggested Fix**: {finding.suggested_fix}",
                        "",
                    ]
                )

        lines.append(f"_{self.disclaimer}_")
        return "\n".join(lines).strip()


class BugAnalyzer:
    """Analyzes retrieved repository code for potential bugs, async issues, and security risks."""

    def __init__(
        self,
        *,
        retriever: CodeRetriever,
        llm_service: LLMService,
        llm: Any | None = None,
    ) -> None:
        self._retriever = retriever
        self._llm_service = llm_service
        self._llm = llm

    async def analyze(
        self,
        *,
        owner: str,
        repository: str,
        question: str,
        top_k: int | None = None,
    ) -> tuple[BugAnalysisReport, list[RetrievedCodeMatch]]:
        """Retrieve relevant code and produce validated bug/risk findings."""
        start_time = time.perf_counter()

        retrieval = await self._retriever.retrieve(
            owner=owner,
            repository=repository,
            question=question,
            top_k=top_k,
            mode="hybrid",
        )

        if retrieval.total_results == 0:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return (
                BugAnalysisReport(
                    owner=owner,
                    repository=repository,
                    summary="Insufficient retrieved source code to perform bug analysis for this query.",
                    findings=[],
                    insufficient_context=True,
                    duration_ms=duration_ms,
                ),
                [],
            )

        context_text = format_retrieved_context(retrieval.results)
        llm_report = await self._invoke_llm(
            owner=owner,
            repository=repository,
            context_text=context_text,
            question=question,
        )

        retrieved_paths = {m.file_path.lstrip("./") for m in retrieval.results if m.file_path}
        validated_findings: list[BugFinding] = []
        unverified_refs: list[str] = []

        for finding in llm_report.findings:
            cleaned_file = finding.affected_file.strip().lstrip("./")
            if cleaned_file not in retrieved_paths:
                if cleaned_file and cleaned_file not in unverified_refs:
                    unverified_refs.append(cleaned_file)
                continue
            validated_findings.append(
                finding.model_copy(update={"affected_file": cleaned_file})
            )

        cited_files = {f.affected_file for f in validated_findings}
        citations = [
            ValidatedCitation(
                chunk_id=m.chunk_id,
                file_path=m.file_path,
                language=m.language,
                start_line=m.start_line,
                end_line=m.end_line,
                symbol_name=m.symbol_name,
                symbol_type=m.symbol_type,
                cited_in_answer=m.file_path.lstrip("./") in cited_files,
                score=m.score,
                hybrid_score=m.hybrid_score,
            )
            for m in retrieval.results
        ]

        confirmed_count = sum(1 for f in validated_findings if f.confidence == "confirmed")
        possible_risk_count = sum(
            1 for f in validated_findings if f.confidence == "possible_risk"
        )
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

        report = BugAnalysisReport(
            owner=owner,
            repository=repository,
            summary=llm_report.summary,
            findings=validated_findings,
            confirmed_count=confirmed_count,
            possible_risk_count=possible_risk_count,
            insufficient_context=False,
            citations=citations,
            unverified_references=unverified_refs,
            citation_valid=len(unverified_refs) == 0,
            duration_ms=duration_ms,
        )
        return report, retrieval.results

    async def _invoke_llm(
        self,
        *,
        owner: str,
        repository: str,
        context_text: str,
        question: str,
    ) -> LLMBugAnalysisReport:
        model = (
            self._llm
            if self._llm is not None
            else self._llm_service.get_chat_model(temperature=0.1)
        )
        payload = {
            "repository_full_name": f"{owner}/{repository}",
            "context": context_text,
            "question": question,
        }

        try:
            if hasattr(model, "with_structured_output"):
                structured_llm = model.with_structured_output(LLMBugAnalysisReport)
                chain = BUG_ANALYSIS_PROMPT | structured_llm
                raw = await chain.ainvoke(payload)
                if isinstance(raw, LLMBugAnalysisReport):
                    return raw
                return LLMBugAnalysisReport.model_validate(raw)

            chain = BUG_ANALYSIS_PROMPT | model
            raw_msg = await chain.ainvoke(payload)
            content = getattr(raw_msg, "content", raw_msg)
            if isinstance(content, dict):
                return LLMBugAnalysisReport.model_validate(content)
            return LLMBugAnalysisReport.model_validate(json.loads(str(content)))
        except (RateLimitError, ExternalServiceError):
            raise
        except Exception as exc:
            logger.error(
                "Bug analysis LLM call failed",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            raise ExternalServiceError(
                "Failed to execute bug analysis with Gemini LLM",
                details={"error_type": type(exc).__name__},
            ) from exc


def get_bug_analyzer(
    retriever: CodeRetriever = Depends(get_code_retriever),
    llm_service: LLMService = Depends(get_llm_service),
) -> BugAnalyzer:
    """FastAPI dependency returning a configured BugAnalyzer."""
    return BugAnalyzer(retriever=retriever, llm_service=llm_service)
