import time
from collections.abc import Sequence
from typing import Any, Literal

from fastapi import Depends
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError, ExternalServiceError, RateLimitError
from app.core.logging import get_logger
from app.rag.citations import ValidatedCitation, validate_and_extract_citations
from app.rag.llm import LLMService, get_llm_service
from app.rag.prompts import CODE_QA_PROMPT
from app.rag.retriever import CodeRetriever, RetrievedCodeMatch, get_code_retriever

logger = get_logger(__name__)

_INSUFFICIENT_CONTEXT_MESSAGE = (
    "I could not find enough relevant code in the indexed repository context to answer "
    "this question accurately. Please ensure the repository is indexed or try rephrasing "
    "your question with specific file paths, function names, or class names."
)


class CodeSourceReference(BaseModel):
    """Citation metadata for a retrieved code chunk used to answer a question."""

    file_path: str
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    symbol_name: str | None = None
    symbol_type: str | None = None
    score: float | None = None
    hybrid_score: float | None = None


class CodeQAResponse(BaseModel):
    """Structured response returned by the codebase QA RAG chain."""

    question: str
    owner: str
    repository: str
    answer: str
    insufficient_context: bool = False
    citations: list[ValidatedCitation] = Field(default_factory=list)
    supporting_chunk_ids: list[str] = Field(default_factory=list)
    unverified_references: list[str] = Field(default_factory=list)
    citation_valid: bool = True
    sources: list[CodeSourceReference] = Field(default_factory=list)
    referenced_files: list[str] = Field(default_factory=list)
    referenced_symbols: list[str] = Field(default_factory=list)
    model: str
    retrieval_mode: Literal["hybrid", "semantic"] = "hybrid"
    duration_ms: float = Field(..., ge=0)


def format_retrieved_context(matches: Sequence[RetrievedCodeMatch]) -> str:
    """Format retrieved code chunks grouped by file and line order with citations."""
    ordered = sorted(
        matches,
        key=lambda m: (m.file_path, m.start_line if m.start_line is not None else 0),
    )
    sections: list[str] = []
    for idx, match in enumerate(ordered, start=1):
        lines_str = (
            f"{match.start_line}-{match.end_line}"
            if match.start_line is not None and match.end_line is not None
            else "unknown"
        )
        symbol_str = (
            f"{match.symbol_type or 'symbol'} `{match.symbol_name}`"
            if match.symbol_name
            else match.symbol_type or "block"
        )
        lang_tag = match.language or ""
        header = (
            f"### Source {idx}: `{match.file_path}` "
            f"(lines {lines_str}, language: {match.language or 'unknown'}, {symbol_str})"
        )
        sections.append(f"{header}\n```{lang_tag}\n{match.content}\n```")

    return "\n\n".join(sections)


def _is_rate_limit_exception(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in ("429", "rate limit", "rate_limit", "resource_exhausted", "resourceexhausted", "quota")
    )


class CodebaseQAChain:
    """End-to-end LangChain RAG chain for codebase question answering."""

    def __init__(
        self,
        *,
        retriever: CodeRetriever,
        llm_service: LLMService,
        model_name: str = "gemini-2.5-flash",
        prompt: ChatPromptTemplate = CODE_QA_PROMPT,
        llm: Any | None = None,
    ) -> None:
        self._retriever = retriever
        self._llm_service = llm_service
        self._model_name = model_name
        self._prompt = prompt
        self._llm = llm

    async def ask(
        self,
        *,
        owner: str,
        repository: str,
        question: str,
        top_k: int | None = None,
        language: str | None = None,
        file_path: str | None = None,
        mode: Literal["hybrid", "semantic"] = "hybrid",
        default_branch: str = "main",
        languages: Sequence[str] | None = None,
    ) -> CodeQAResponse:
        """Retrieve relevant code chunks and generate a grounded answer via Gemini."""
        start_time = time.perf_counter()
        cleaned_question = question.strip()
        if not cleaned_question:
            raise BadRequestError(
                "Question cannot be empty",
                details={"reason": "empty_question"},
            )

        retrieval_result = await self._retriever.retrieve(
            owner=owner,
            repository=repository,
            question=cleaned_question,
            top_k=top_k,
            language=language,
            file_path=file_path,
            mode=mode,
        )

        if retrieval_result.total_results == 0:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.info(
                "QA chain short-circuited due to empty retrieval context",
                extra={"owner": owner, "repository": repository, "duration_ms": duration_ms},
            )
            return CodeQAResponse(
                question=cleaned_question,
                owner=owner,
                repository=repository,
                answer=_INSUFFICIENT_CONTEXT_MESSAGE,
                insufficient_context=True,
                sources=[],
                referenced_files=[],
                referenced_symbols=[],
                model=self._model_name,
                retrieval_mode=mode,
                duration_ms=duration_ms,
            )

        context_text = format_retrieved_context(retrieval_result.results)
        repo_languages = self._resolve_languages(languages, retrieval_result.results)

        llm_client = self._llm if self._llm is not None else self._llm_service.get_chat_model()
        chain = self._prompt | llm_client | StrOutputParser()

        try:
            answer_text: str = await chain.ainvoke(
                {
                    "repository_full_name": f"{owner}/{repository}",
                    "default_branch": default_branch,
                    "languages": repo_languages,
                    "context": context_text,
                    "question": cleaned_question,
                }
            )
        except (RateLimitError, ExternalServiceError):
            raise
        except Exception as exc:
            logger.error(
                "Gemini QA generation failed",
                extra={
                    "owner": owner,
                    "repository": repository,
                    "model": self._model_name,
                    "error_type": type(exc).__name__,
                },
            )
            if _is_rate_limit_exception(exc):
                raise RateLimitError(
                    "Gemini LLM rate limit exceeded",
                    details={"model": self._model_name},
                ) from exc
            raise ExternalServiceError(
                "Failed to generate answer from Gemini LLM",
                details={"model": self._model_name, "error_type": type(exc).__name__},
            ) from exc

        cleaned_answer = answer_text.strip()
        citation_result = validate_and_extract_citations(
            answer_text=cleaned_answer,
            retrieved_matches=retrieval_result.results,
        )

        if not citation_result.citation_valid:
            logger.warning(
                "Unverified file references detected in LLM answer",
                extra={
                    "owner": owner,
                    "repository": repository,
                    "unverified_references": citation_result.unverified_references,
                },
            )

        if citation_result.insufficient_evidence:
            sources: list[CodeSourceReference] = []
            referenced_files: list[str] = []
            referenced_symbols: list[str] = []
        else:
            if citation_result.citations and not citation_result.supporting_chunk_ids:
                # Ensure at least the top retrieved file references appear in the answer
                refs = ", ".join(
                    dict.fromkeys(f"`{c.file_path}`" for c in citation_result.citations[:3] if c.file_path)
                )
                if refs:
                    cleaned_answer = f"{cleaned_answer}\n\nSources: {refs}"
                    citation_result = validate_and_extract_citations(
                        answer_text=cleaned_answer,
                        retrieved_matches=retrieval_result.results,
                    )

            sources = [
                CodeSourceReference(
                    file_path=m.file_path,
                    language=m.language,
                    start_line=m.start_line,
                    end_line=m.end_line,
                    symbol_name=m.symbol_name,
                    symbol_type=m.symbol_type,
                    score=m.score,
                    hybrid_score=m.hybrid_score,
                )
                for m in retrieval_result.results
            ]
            referenced_files = list(
                dict.fromkeys(m.file_path for m in retrieval_result.results if m.file_path)
            )
            referenced_symbols = list(
                dict.fromkeys(m.symbol_name for m in retrieval_result.results if m.symbol_name)
            )

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        logger.info(
            "Codebase QA chain completed",
            extra={
                "owner": owner,
                "repository": repository,
                "model": self._model_name,
                "source_count": len(sources),
                "citation_valid": citation_result.citation_valid,
                "insufficient_context": citation_result.insufficient_evidence,
                "duration_ms": duration_ms,
            },
        )

        return CodeQAResponse(
            question=cleaned_question,
            owner=owner,
            repository=repository,
            answer=cleaned_answer,
            insufficient_context=citation_result.insufficient_evidence,
            citations=citation_result.citations,
            supporting_chunk_ids=citation_result.supporting_chunk_ids,
            unverified_references=citation_result.unverified_references,
            citation_valid=citation_result.citation_valid,
            sources=sources,
            referenced_files=referenced_files,
            referenced_symbols=referenced_symbols,
            model=self._model_name,
            retrieval_mode=mode,
            duration_ms=duration_ms,
        )

    @staticmethod
    def _resolve_languages(
        explicit_languages: Sequence[str] | None,
        matches: Sequence[RetrievedCodeMatch],
    ) -> str:
        if explicit_languages:
            return ", ".join(explicit_languages)
        detected = list(dict.fromkeys(m.language for m in matches if m.language))
        return ", ".join(detected) if detected else "unknown"


def get_codebase_qa_chain(
    retriever: CodeRetriever = Depends(get_code_retriever),
    llm_service: LLMService = Depends(get_llm_service),
    settings: Settings = Depends(get_settings),
) -> CodebaseQAChain:
    """FastAPI dependency returning a configured CodebaseQAChain."""
    return CodebaseQAChain(
        retriever=retriever,
        llm_service=llm_service,
        model_name=settings.GEMINI_MODEL,
    )
