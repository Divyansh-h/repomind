import json
import time
from typing import Any

from fastapi import Depends
from pydantic import BaseModel, Field

from app.core.exceptions import ExternalServiceError, RateLimitError
from app.core.logging import get_logger
from app.rag.citations import ValidatedCitation
from app.rag.llm import LLMService, get_llm_service
from app.rag.prompts import DOCUMENTATION_PROMPT
from app.rag.qa_chain import format_retrieved_context
from app.rag.retriever import CodeRetriever, RetrievedCodeMatch, get_code_retriever

logger = get_logger(__name__)


class DocParameter(BaseModel):
    """Parameter entry in generated documentation."""

    name: str
    type_hint: str | None = None
    description: str


class LLMDocumentationOutput(BaseModel):
    """Structured documentation output expected from Gemini."""

    target_name: str
    overview: str
    parameters: list[DocParameter] = Field(default_factory=list)
    return_value: str
    internal_logic: str
    exceptions_and_side_effects: list[str] = Field(default_factory=list)
    usage_example: str


class DocumentationReport(BaseModel):
    """Structured documentation report stored in LangGraph state."""

    owner: str
    repository: str
    target_name: str
    overview: str
    parameters: list[DocParameter] = Field(default_factory=list)
    return_value: str
    internal_logic: str
    exceptions_and_side_effects: list[str] = Field(default_factory=list)
    usage_example: str
    source_references: list[str] = Field(default_factory=list)
    citations: list[ValidatedCitation] = Field(default_factory=list)
    insufficient_context: bool = False
    duration_ms: float = Field(..., ge=0)

    def to_markdown(self) -> str:
        """Render consistent developer-friendly Markdown documentation."""
        if self.insufficient_context:
            return self.overview

        lines = [
            f"## `{self.target_name}` Documentation",
            "",
            "### Overview",
            self.overview,
            "",
            "### Parameters",
        ]

        if not self.parameters:
            lines.append("- None")
        else:
            for param in self.parameters:
                type_str = f" (`{param.type_hint}`)" if param.type_hint else ""
                lines.append(f"- `{param.name}`{type_str}: {param.description}")

        lines.extend(
            [
                "",
                "### Return value",
                self.return_value,
                "",
                "### Internal logic",
                self.internal_logic,
                "",
                "### Exceptions",
            ]
        )

        if not self.exceptions_and_side_effects:
            lines.append("- None explicitly observed in the retrieved source code.")
        else:
            for item in self.exceptions_and_side_effects:
                lines.append(f"- {item}")

        lines.extend(
            [
                "",
                "### Usage example",
                self.usage_example,
                "",
                "### Source reference",
            ]
        )
        for ref in self.source_references:
            lines.append(f"- {ref}")

        return "\n".join(lines).strip()


class DocumentationGenerator:
    """Generates grounded Markdown documentation for functions, classes, or files."""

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

    async def generate(
        self,
        *,
        owner: str,
        repository: str,
        question: str,
        file_path: str | None = None,
        top_k: int | None = None,
    ) -> tuple[DocumentationReport, list[RetrievedCodeMatch]]:
        """Retrieve target source code and generate structured Markdown documentation."""
        start_time = time.perf_counter()

        retrieval = await self._retriever.retrieve(
            owner=owner,
            repository=repository,
            question=question,
            file_path=file_path,
            top_k=top_k,
            mode="hybrid",
        )

        if retrieval.total_results == 0:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return (
                DocumentationReport(
                    owner=owner,
                    repository=repository,
                    target_name="unknown",
                    overview=(
                        "Insufficient retrieved source code to generate documentation for this target."
                    ),
                    return_value="N/A",
                    internal_logic="N/A",
                    usage_example="N/A",
                    insufficient_context=True,
                    duration_ms=duration_ms,
                ),
                [],
            )

        context_text = format_retrieved_context(retrieval.results)
        llm_doc = await self._invoke_llm(
            owner=owner,
            repository=repository,
            context_text=context_text,
            question=question,
        )

        source_refs: list[str] = []
        seen_refs: set[str] = set()
        citations: list[ValidatedCitation] = []

        for match in retrieval.results:
            line_info = (
                f" (lines {match.start_line}-{match.end_line})"
                if match.start_line is not None and match.end_line is not None
                else ""
            )
            ref_str = f"`{match.file_path}`{line_info}"
            if ref_str not in seen_refs:
                seen_refs.add(ref_str)
                source_refs.append(ref_str)

            citations.append(
                ValidatedCitation(
                    chunk_id=match.chunk_id,
                    file_path=match.file_path,
                    language=match.language,
                    start_line=match.start_line,
                    end_line=match.end_line,
                    symbol_name=match.symbol_name,
                    symbol_type=match.symbol_type,
                    cited_in_answer=True,
                    score=match.score,
                    hybrid_score=match.hybrid_score,
                )
            )

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        report = DocumentationReport(
            owner=owner,
            repository=repository,
            target_name=llm_doc.target_name,
            overview=llm_doc.overview,
            parameters=llm_doc.parameters,
            return_value=llm_doc.return_value,
            internal_logic=llm_doc.internal_logic,
            exceptions_and_side_effects=llm_doc.exceptions_and_side_effects,
            usage_example=llm_doc.usage_example,
            source_references=source_refs,
            citations=citations,
            insufficient_context=False,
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
    ) -> LLMDocumentationOutput:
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
                structured_llm = model.with_structured_output(LLMDocumentationOutput)
                chain = DOCUMENTATION_PROMPT | structured_llm
                raw = await chain.ainvoke(payload)
                if isinstance(raw, LLMDocumentationOutput):
                    return raw
                return LLMDocumentationOutput.model_validate(raw)

            chain = DOCUMENTATION_PROMPT | model
            raw_msg = await chain.ainvoke(payload)
            content = getattr(raw_msg, "content", raw_msg)
            if isinstance(content, dict):
                return LLMDocumentationOutput.model_validate(content)
            return LLMDocumentationOutput.model_validate(json.loads(str(content)))
        except (RateLimitError, ExternalServiceError):
            raise
        except Exception as exc:
            logger.error(
                "Documentation generation LLM call failed",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            raise ExternalServiceError(
                "Failed to generate documentation from Gemini LLM",
                details={"error_type": type(exc).__name__},
            ) from exc


def get_documentation_generator(
    retriever: CodeRetriever = Depends(get_code_retriever),
    llm_service: LLMService = Depends(get_llm_service),
) -> DocumentationGenerator:
    """FastAPI dependency returning a configured DocumentationGenerator."""
    return DocumentationGenerator(retriever=retriever, llm_service=llm_service)
