from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

JobStatus = Literal["queued", "processing", "completed", "failed"]


class IngestJobRequest(BaseModel):
    """Request payload for submitting asynchronous repository ingestion."""

    github_url: str = Field(
        ...,
        min_length=1,
        description="GitHub repository URL to ingest and index in the background.",
        examples=["https://github.com/fastapi/fastapi"],
    )
    reindex: bool = Field(
        default=False,
        description="Whether to clear and rebuild existing ChromaDB vectors.",
    )
    max_retries: int = Field(
        default=1,
        ge=0,
        le=5,
        description="Maximum automatic retry attempts on transient worker failure.",
    )

    @field_validator("github_url", mode="before")
    @classmethod
    def _strip_url(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class IngestionJobStatusData(BaseModel):
    """Structured status and progress payload for an ingestion job."""

    job_id: str
    repository_id: str
    normalized_url: str
    branch: str = "main"
    status: JobStatus
    progress_percent: int = Field(default=0, ge=0, le=100)
    current_stage: str = "queued"
    attempt: int = Field(default=1, ge=1)
    max_retries: int = Field(default=1, ge=0)
    total_files: int = Field(default=0, ge=0)
    processed_files: int = Field(default=0, ge=0)
    total_chunks: int = Field(default=0, ge=0)
    indexed_vectors: int = Field(default=0, ge=0)
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
