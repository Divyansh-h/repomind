from typing import Any, TypedDict


class RepoMindState(TypedDict):
    """Shared state schema passed across LangGraph workflow nodes."""

    # User input & repository identity
    question: str
    owner: str
    repository: str
    branch: str

    # Routing & classification
    query_category: str | None
    query_classification: dict[str, Any] | None

    # Retrieved context & analysis outputs
    retrieved_code: list[dict[str, Any]]
    analysis_results: dict[str, Any]
    citations: list[dict[str, Any]]

    # Final output & error tracking
    final_response: str | None
    revision_count: int
    revision_feedback: str | None
    reference_verification: dict[str, Any] | None
    error: dict[str, Any] | None


def create_initial_state(
    *,
    question: str,
    owner: str,
    repository: str,
    branch: str = "main",
) -> RepoMindState:
    """Create a cleanly initialized RepoMindState dictionary."""
    return RepoMindState(
        question=question,
        owner=owner,
        repository=repository,
        branch=branch,
        query_category=None,
        query_classification=None,
        retrieved_code=[],
        analysis_results={},
        citations=[],
        final_response=None,
        revision_count=0,
        revision_feedback=None,
        reference_verification=None,
        error=None,
    )
