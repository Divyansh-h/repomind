from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

QueryCategory = Literal[
    "CODE_QA",
    "ARCHITECTURE",
    "BUG_ANALYSIS",
    "DEPENDENCY_ANALYSIS",
    "DOCUMENTATION",
    "GENERAL",
]


class ChatRequest(BaseModel):
    """Request payload for POST /api/chat."""

    repository_id: str = Field(
        ...,
        min_length=3,
        description="Repository identifier in 'owner/repo' format.",
        examples=["fastapi/fastapi"],
    )
    conversation_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Client-managed conversation identifier.",
    )
    question: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="User question about the repository.",
    )
    branch: str = Field(default="main", min_length=1, max_length=128)

    @field_validator("repository_id", "conversation_id", "question", "branch", mode="before")
    @classmethod
    def _strip_strings(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class ChatCitation(BaseModel):
    """Source citation attached to an assistant response."""

    chunk_id: str
    file_path: str
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    symbol_name: str | None = None
    cited_in_answer: bool = True


class ChatResponseData(BaseModel):
    """Structured response returned by POST /api/chat."""

    repository_id: str
    conversation_id: str
    question: str
    answer: str
    category: QueryCategory
    verification_status: Literal["verified", "needs_revision", "fallback_applied"] = "verified"
    citations: list[ChatCitation] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
