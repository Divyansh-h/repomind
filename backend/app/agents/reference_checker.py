import re
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.state import RepoMindState
from app.core.logging import get_logger
from app.rag.citations import extract_mentioned_file_paths

logger = get_logger(__name__)

_PATH_WITH_LINES_RE = re.compile(
    r"`?([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|pyi|js|jsx|ts|tsx|java|go|rs|rb|php|c|cpp|h|hpp|cs|kt|swift|md|json|ya?ml|toml|xml|sql|sh))`?"
    r"(?:\s*\(lines?\s+(\d+)(?:\s*[-–]\s*(\d+))?\)|:(\d+)(?:-(\d+))?)"
)


class ReferenceVerificationResult(BaseModel):
    """Outcome of verifying file paths, line numbers, and chunk citations in state."""

    passed: bool
    status: Literal["verified", "needs_revision", "fallback_applied"]
    invalid_file_paths: list[str] = Field(default_factory=list)
    invalid_line_references: list[str] = Field(default_factory=list)
    invalid_chunk_ids: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    revision_count: int = Field(default=0, ge=0)
    max_revisions: int = Field(default=2, ge=0)
    revision_feedback: str | None = None


def _collect_retrieved_ground_truth(
    retrieved_code: list[dict[str, Any]],
) -> tuple[set[str], set[str], dict[str, list[tuple[int, int]]]]:
    """Extract valid file paths, chunk IDs, and line ranges from retrieved_code."""
    retrieved_paths: set[str] = set()
    retrieved_chunk_ids: set[str] = set()
    line_ranges_by_path: dict[str, list[tuple[int, int]]] = defaultdict(list)

    for item in retrieved_code:
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        raw_path = item.get("file_path") or meta.get("file_path") or ""
        path = str(raw_path).strip().lstrip("./")
        if path:
            retrieved_paths.add(path)

        chunk_id = item.get("chunk_id")
        if chunk_id:
            retrieved_chunk_ids.add(str(chunk_id))

        start_line = item.get("start_line") if item.get("start_line") is not None else meta.get("start_line")
        end_line = item.get("end_line") if item.get("end_line") is not None else meta.get("end_line")
        if path and start_line is not None:
            s_line = int(start_line)
            e_line = int(end_line) if end_line is not None else s_line
            line_ranges_by_path[path].append((s_line, max(s_line, e_line)))

    return retrieved_paths, retrieved_chunk_ids, line_ranges_by_path


def _is_line_range_supported(
    start: int,
    end: int,
    ranges: list[tuple[int, int]],
) -> bool:
    if not ranges:
        return True
    return any(r_start <= start and end <= r_end for r_start, r_end in ranges)


def _sanitize_response_fallback(
    *,
    final_response: str,
    invalid_paths: list[str],
    valid_paths: set[str],
) -> str:
    """Remove fabricated file references from final_response to guarantee a safe output."""
    sanitized = final_response
    for bad_path in invalid_paths:
        sanitized = sanitized.replace(f"`{bad_path}`", "[unverified reference removed]")
        sanitized = sanitized.replace(bad_path, "[unverified reference removed]")

    verified_list = ", ".join(f"`{p}`" for p in sorted(valid_paths))
    note = (
        f"\n\n_Reference check notice: Unverified source references were removed. "
        f"Verified retrieved files: {verified_list}_"
        if valid_paths
        else "\n\n_Reference check notice: Unverified source references were removed due to insufficient retrieved evidence._"
    )
    return f"{sanitized.strip()}{note}"


def verify_state_references(
    state: RepoMindState,
    *,
    max_revisions: int = 2,
) -> dict[str, Any]:
    """Verify citations and file/line references in state against retrieved_code."""
    if state.get("error") is not None or not state.get("final_response"):
        verification = ReferenceVerificationResult(
            passed=True,
            status="verified",
            revision_count=state.get("revision_count", 0),
            max_revisions=max_revisions,
        )
        return {"reference_verification": verification.model_dump()}

    final_response = state.get("final_response") or ""
    retrieved_code = state.get("retrieved_code") or []
    raw_citations = state.get("citations") or []
    current_revisions = int(state.get("revision_count", 0))

    retrieved_paths, retrieved_chunk_ids, line_ranges_by_path = _collect_retrieved_ground_truth(
        retrieved_code
    )

    invalid_file_paths: list[str] = []
    invalid_line_references: list[str] = []
    invalid_chunk_ids: list[str] = []
    unsupported_claims: list[str] = []

    # 1. Validate file paths mentioned in final_response
    for path in extract_mentioned_file_paths(final_response):
        if path not in retrieved_paths and path not in invalid_file_paths:
            invalid_file_paths.append(path)
            unsupported_claims.append(f"Unretrieved file reference: `{path}`")

    # 2. Validate line-number references in final_response against retrieved chunk line bounds
    for match in _PATH_WITH_LINES_RE.finditer(final_response):
        path = match.group(1).strip().lstrip("./")
        s_str = match.group(2) or match.group(4)
        e_str = match.group(3) or match.group(5) or s_str
        if path in retrieved_paths and s_str is not None:
            start_num = int(s_str)
            end_num = int(e_str)
            if not _is_line_range_supported(
                start_num, end_num, line_ranges_by_path.get(path, [])
            ):
                ref_label = f"{path}:{start_num}-{end_num}"
                if ref_label not in invalid_line_references:
                    invalid_line_references.append(ref_label)
                    unsupported_claims.append(
                        f"Line range `{ref_label}` is outside retrieved chunk bounds"
                    )

    # 3. Filter state["citations"] to only valid retrieved chunks/paths
    valid_citations: list[dict[str, Any]] = []
    for citation in raw_citations:
        c_path = str(citation.get("file_path") or "").strip().lstrip("./")
        c_id = citation.get("chunk_id")
        path_ok = bool(c_path and c_path in retrieved_paths)
        chunk_ok = not retrieved_chunk_ids or (c_id is not None and str(c_id) in retrieved_chunk_ids)

        if not path_ok:
            if c_path and c_path not in invalid_file_paths:
                invalid_file_paths.append(c_path)
                unsupported_claims.append(f"Citation references unretrieved file: `{c_path}`")
            continue

        if not chunk_ok:
            if c_id is not None and str(c_id) not in invalid_chunk_ids:
                invalid_chunk_ids.append(str(c_id))
                unsupported_claims.append(f"Citation references unretrieved chunk: `{c_id}`")
            continue

        c_start = citation.get("start_line")
        c_end = citation.get("end_line") or c_start
        if c_start is not None and not _is_line_range_supported(
            int(c_start), int(c_end), line_ranges_by_path.get(c_path, [])
        ):
            ref_label = f"{c_path}:{c_start}-{c_end}"
            if ref_label not in invalid_line_references:
                invalid_line_references.append(ref_label)
                unsupported_claims.append(f"Citation line range `{ref_label}` out of bounds")
            continue

        valid_citations.append(citation)

    has_issues = bool(invalid_file_paths or invalid_line_references or invalid_chunk_ids)
    if not has_issues:
        verification = ReferenceVerificationResult(
            passed=True,
            status="verified",
            revision_count=current_revisions,
            max_revisions=max_revisions,
        )
        return {
            "citations": valid_citations,
            "reference_verification": verification.model_dump(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "verification_status": "verified",
            },
        }

    if current_revisions < max_revisions:
        feedback = (
            "Please revise the answer using ONLY verified retrieved files and line ranges. "
            f"Issues detected: {'; '.join(unsupported_claims)}"
        )
        verification = ReferenceVerificationResult(
            passed=False,
            status="needs_revision",
            invalid_file_paths=invalid_file_paths,
            invalid_line_references=invalid_line_references,
            invalid_chunk_ids=invalid_chunk_ids,
            unsupported_claims=unsupported_claims,
            revision_count=current_revisions + 1,
            max_revisions=max_revisions,
            revision_feedback=feedback,
        )
        logger.warning(
            "Reference verification failed; requesting revision",
            extra={
                "revision_count": current_revisions + 1,
                "max_revisions": max_revisions,
                "invalid_file_paths": invalid_file_paths,
                "invalid_line_references": invalid_line_references,
            },
        )
        return {
            "citations": valid_citations,
            "revision_count": current_revisions + 1,
            "revision_feedback": feedback,
            "reference_verification": verification.model_dump(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "verification_status": "needs_revision",
            },
        }

    # Max revisions reached -> apply safe fallback so fabricated references never reach user
    safe_response = _sanitize_response_fallback(
        final_response=final_response,
        invalid_paths=invalid_file_paths,
        valid_paths=retrieved_paths,
    )
    verification = ReferenceVerificationResult(
        passed=False,
        status="fallback_applied",
        invalid_file_paths=invalid_file_paths,
        invalid_line_references=invalid_line_references,
        invalid_chunk_ids=invalid_chunk_ids,
        unsupported_claims=unsupported_claims,
        revision_count=current_revisions,
        max_revisions=max_revisions,
    )
    logger.warning(
        "Max reference revisions reached; applied safe fallback",
        extra={
            "revision_count": current_revisions,
            "max_revisions": max_revisions,
            "invalid_file_paths": invalid_file_paths,
        },
    )
    return {
        "citations": valid_citations,
        "final_response": safe_response,
        "revision_feedback": None,
        "reference_verification": verification.model_dump(),
        "analysis_results": {
            **state.get("analysis_results", {}),
            "verification_status": "fallback_applied",
            "unsupported_claims": unsupported_claims,
        },
    }


def make_check_references_node(
    max_revisions: int = 2,
) -> Callable[[RepoMindState], Awaitable[dict[str, Any]]]:
    """Create the LangGraph check_references node with configurable max_revisions."""

    async def check_references(state: RepoMindState) -> dict[str, Any]:
        return verify_state_references(state, max_revisions=max_revisions)

    return check_references
