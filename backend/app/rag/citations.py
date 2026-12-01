import re
from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.rag.retriever import RetrievedCodeMatch

# Matches plausible file paths with common code/doc extensions (e.g., app/auth/jwt.py, README.md)
_FILE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])"
    r"([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|pyi|js|jsx|ts|tsx|java|go|rs|rb|php|c|cpp|h|hpp|cs|kt|swift|md|json|ya?ml|toml|xml|sql|sh))"
    r"(?![A-Za-z0-9_./-])"
)

_INSUFFICIENT_PHRASES = (
    "insufficient",
    "not enough information",
    "does not contain enough",
    "do not contain enough",
    "could not find enough",
    "cannot determine from the provided",
    "not present in the provided",
    "no information in the retrieved",
)


class ValidatedCitation(BaseModel):
    """Structured, validated source citation linked to a retrieved code chunk."""

    chunk_id: str
    file_path: str
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    symbol_name: str | None = None
    symbol_type: str | None = None
    cited_in_answer: bool = False
    score: float | None = None
    hybrid_score: float | None = None


class CitationValidationResult(BaseModel):
    """Outcome of validating answer citations against retrieved source metadata."""

    citations: list[ValidatedCitation] = Field(default_factory=list)
    supporting_chunk_ids: list[str] = Field(default_factory=list)
    unverified_references: list[str] = Field(default_factory=list)
    citation_valid: bool = True
    insufficient_evidence: bool = False


def extract_mentioned_file_paths(answer_text: str) -> list[str]:
    """Extract unique file paths mentioned in an answer string."""
    seen: set[str] = set()
    paths: list[str] = []
    for match in _FILE_PATH_RE.findall(answer_text):
        cleaned = match.strip().lstrip("./")
        if cleaned not in seen:
            seen.add(cleaned)
            paths.append(cleaned)
    return paths


def is_insufficient_answer(answer_text: str) -> bool:
    """Return True if the LLM answer explicitly states context is insufficient."""
    lower = answer_text.lower()
    return any(phrase in lower for phrase in _INSUFFICIENT_PHRASES)


def validate_and_extract_citations(
    *,
    answer_text: str,
    retrieved_matches: Sequence[RetrievedCodeMatch],
) -> CitationValidationResult:
    """Validate file references in the answer against retrieved chunks and build citations."""
    if not retrieved_matches:
        return CitationValidationResult(
            citations=[],
            supporting_chunk_ids=[],
            unverified_references=extract_mentioned_file_paths(answer_text),
            citation_valid=not bool(extract_mentioned_file_paths(answer_text)),
            insufficient_evidence=True,
        )

    insufficient = is_insufficient_answer(answer_text)
    if insufficient:
        mentioned = extract_mentioned_file_paths(answer_text)
        retrieved_paths = {m.file_path.lstrip("./") for m in retrieved_matches if m.file_path}
        unverified = [p for p in mentioned if p not in retrieved_paths]
        return CitationValidationResult(
            citations=[],
            supporting_chunk_ids=[],
            unverified_references=unverified,
            citation_valid=len(unverified) == 0,
            insufficient_evidence=True,
        )

    mentioned_paths = extract_mentioned_file_paths(answer_text)
    retrieved_paths = {m.file_path.lstrip("./") for m in retrieved_matches if m.file_path}
    unverified = [p for p in mentioned_paths if p not in retrieved_paths]

    lower_answer = answer_text.lower()
    citations: list[ValidatedCitation] = []
    supporting_chunk_ids: list[str] = []

    for match in retrieved_matches:
        norm_path = match.file_path.lstrip("./")
        path_cited = norm_path in mentioned_paths or (
            norm_path and norm_path.lower() in lower_answer
        )
        symbol_cited = bool(
            match.symbol_name and re.search(rf"\b{re.escape(match.symbol_name)}\b", answer_text)
        )
        cited = path_cited or symbol_cited
        if cited:
            supporting_chunk_ids.append(match.chunk_id)

        citations.append(
            ValidatedCitation(
                chunk_id=match.chunk_id,
                file_path=match.file_path,
                language=match.language,
                start_line=match.start_line,
                end_line=match.end_line,
                symbol_name=match.symbol_name,
                symbol_type=match.symbol_type,
                cited_in_answer=cited,
                score=match.score,
                hybrid_score=match.hybrid_score,
            )
        )

    # Sort directly-cited chunks first while preserving relative retrieval order
    citations.sort(key=lambda c: not c.cited_in_answer)

    return CitationValidationResult(
        citations=citations,
        supporting_chunk_ids=supporting_chunk_ids,
        unverified_references=unverified,
        citation_valid=len(unverified) == 0,
        insufficient_evidence=False,
    )
