from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class APIResponse(BaseModel, Generic[T]):
    """Standardized success response wrapper."""

    success: bool = True
    message: str = "Success"
    data: T | None = None
    timestamp: datetime = Field(default_factory=_utc_now)


class ErrorDetail(BaseModel):
    """Structured error payload."""

    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    """Standardized error response wrapper."""

    success: bool = False
    error: ErrorDetail
    path: str | None = None
    timestamp: datetime = Field(default_factory=_utc_now)


class PaginationMeta(BaseModel):
    """Metadata for paginated list responses."""

    total: int
    page: int
    page_size: int
    total_pages: int


class PaginatedResponse(BaseModel, Generic[T]):
    """Standardized paginated response wrapper."""

    success: bool = True
    message: str = "Success"
    data: list[T]
    meta: PaginationMeta
    timestamp: datetime = Field(default_factory=_utc_now)


class HealthData(BaseModel):
    """Health check payload."""

    status: str
    app: str
    version: str
    environment: str
