from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class RepositoryValidateRequest(BaseModel):
    """Request payload for validating a GitHub repository URL."""

    url: str = Field(
        ...,
        min_length=1,
        description="GitHub repository URL to validate (e.g., https://github.com/fastapi/fastapi)",
        examples=["https://github.com/fastapi/fastapi"],
    )

    @field_validator("url", mode="before")
    @classmethod
    def _strip_url(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class ValidatedRepositoryData(BaseModel):
    """Normalized metadata extracted from a valid GitHub repository URL."""

    owner: str = Field(..., description="GitHub repository owner or organization")
    repository: str = Field(..., description="GitHub repository name")
    full_name: str = Field(..., description="Canonical owner/repository identifier")
    normalized_url: str = Field(..., description="Canonical HTTPS GitHub repository URL")


class RepositoryOwner(BaseModel):
    """GitHub repository owner metadata."""

    login: str
    avatar_url: str | None = None
    html_url: str | None = None
    type: str | None = None


class RepositoryMetadata(BaseModel):
    """Structured GitHub repository metadata returned by the API."""

    owner: RepositoryOwner
    name: str
    full_name: str
    description: str | None = None
    html_url: str
    default_branch: str
    language: str | None = None
    languages: dict[str, int] = Field(default_factory=dict)
    stars: int = Field(..., ge=0)
    forks: int = Field(..., ge=0)
    open_issues: int = Field(default=0, ge=0)
    is_private: bool = False
    created_at: datetime
    updated_at: datetime
    pushed_at: datetime | None = None


class TreeFileItem(BaseModel):
    """Structured metadata for a single file in a repository tree."""

    path: str
    name: str
    extension: str | None = None
    size: int = Field(default=0, ge=0)
    language: str | None = None
    is_important: bool = False


class TreeDirectoryItem(BaseModel):
    """Structured metadata for a directory in a repository tree."""

    path: str
    name: str


class RepositoryTreeData(BaseModel):
    """Structured repository file tree extracted from GitHub's Git Trees API."""

    owner: str
    repository: str
    default_branch: str
    sha: str
    truncated: bool = False
    github_truncated: bool = False
    total_files: int = Field(..., ge=0)
    total_directories: int = Field(..., ge=0)
    excluded_count: int = Field(default=0, ge=0)
    languages: dict[str, int] = Field(default_factory=dict)
    important_files: list[str] = Field(default_factory=list)
    files: list[TreeFileItem] = Field(default_factory=list)
    directories: list[TreeDirectoryItem] = Field(default_factory=list)


class FileFilterConfig(BaseModel):
    """Configuration options for the FileFilter service."""

    max_file_size_bytes: int = Field(default=200_000, ge=1)
    max_files: int = Field(default=500, ge=1)
    max_total_size_bytes: int = Field(default=5_000_000, ge=1)
    include_docs: bool = True
    include_config: bool = True
    extra_excluded_dirs: set[str] = Field(default_factory=set)
    extra_excluded_extensions: set[str] = Field(default_factory=set)
    extra_included_extensions: set[str] = Field(default_factory=set)


class FilteredFileItem(BaseModel):
    """File metadata retained after intelligent filtering."""

    path: str
    name: str
    extension: str | None = None
    size: int = Field(default=0, ge=0)
    language: str | None = None
    category: Literal["source", "config", "docs"]
    is_important: bool = False


class FilterStats(BaseModel):
    """Statistics summarizing a file-filtering pass."""

    total_input: int = Field(..., ge=0)
    included_count: int = Field(..., ge=0)
    excluded_count: int = Field(..., ge=0)
    total_included_bytes: int = Field(..., ge=0)
    duplicate_count: int = Field(..., ge=0)
    limit_reached: bool = False
    excluded_by_reason: dict[str, int] = Field(default_factory=dict)
    included_by_category: dict[str, int] = Field(default_factory=dict)


class FileFilterResult(BaseModel):
    """Output of FileFilter containing kept files and filtering statistics."""

    files: list[FilteredFileItem] = Field(default_factory=list)
    stats: FilterStats


class LoadedDocument(BaseModel):
    """In-memory representation of a downloaded repository source file."""

    owner: str
    repository: str
    branch: str
    path: str
    directory: str
    name: str
    extension: str | None = None
    language: str | None = None
    size: int = Field(..., ge=0)
    content: str


class IngestionStats(BaseModel):
    """Statistics summarizing repository source-code extraction."""

    total_requested: int = Field(..., ge=0)
    loaded_count: int = Field(..., ge=0)
    skipped_count: int = Field(..., ge=0)
    failed_count: int = Field(..., ge=0)
    total_bytes_loaded: int = Field(..., ge=0)
    duration_ms: float = Field(..., ge=0)
    skipped_by_reason: dict[str, int] = Field(default_factory=dict)
    skipped_files: list[str] = Field(default_factory=list)


class LoadedRepository(BaseModel):
    """In-memory collection of extracted repository documents and ingestion stats."""

    owner: str
    repository: str
    branch: str
    documents: list[LoadedDocument] = Field(default_factory=list)
    stats: IngestionStats


class RepositoryAnalyzeRequest(BaseModel):
    """Request payload for full repository extraction and ingestion."""

    github_url: str = Field(
        ...,
        min_length=1,
        description="GitHub repository URL to ingest (e.g., https://github.com/fastapi/fastapi)",
        examples=["https://github.com/fastapi/fastapi"],
    )

    @field_validator("github_url", mode="before")
    @classmethod
    def _strip_github_url(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class RepositoryStructureSummary(BaseModel):
    """Structural summary of the ingested repository."""

    default_branch: str
    total_directories: int = Field(..., ge=0)
    directories: list[str] = Field(default_factory=list)
    important_files: list[str] = Field(default_factory=list)
    processed_file_paths: list[str] = Field(default_factory=list)
    tree_truncated: bool = False


class RepositoryIngestionSummary(BaseModel):
    """Combined statistics across tree extraction, filtering, and downloading."""

    total_files: int = Field(..., ge=0)
    eligible_files: int = Field(..., ge=0)
    processed_files: int = Field(..., ge=0)
    skipped_files: int = Field(..., ge=0)
    failed_files: int = Field(..., ge=0)
    total_bytes_loaded: int = Field(..., ge=0)
    duration_ms: float = Field(..., ge=0)
    filter_stats: FilterStats
    loader_stats: IngestionStats


class RepositoryAnalyzeData(BaseModel):
    """Structured response returned by POST /api/repositories/analyze."""

    status: Literal["completed", "partial"]
    normalized_url: str
    metadata: RepositoryMetadata
    total_files: int = Field(..., ge=0)
    processed_files: int = Field(..., ge=0)
    skipped_files: int = Field(..., ge=0)
    languages: dict[str, int] = Field(default_factory=dict)
    structure: RepositoryStructureSummary
    statistics: RepositoryIngestionSummary


class IngestionStageProgress(BaseModel):
    """Progress record for an individual stage of the ingestion pipeline."""

    stage: str
    status: Literal["completed", "partial", "skipped"]
    duration_ms: float = Field(..., ge=0)


class RAGIndexingStats(BaseModel):
    """Statistics for chunking, embedding generation, and vector storage."""

    chunked_files: int = Field(..., ge=0)
    skipped_empty_files: int = Field(..., ge=0)
    truncated_files: int = Field(..., ge=0)
    total_chunks: int = Field(..., ge=0)
    embedded_chunks: int = Field(..., ge=0)
    skipped_empty_chunks: int = Field(..., ge=0)
    embedding_dimension: int = Field(..., ge=0)
    collection_name: str
    upserted_vectors: int = Field(..., ge=0)
    deduplicated_vectors: int = Field(..., ge=0)
    total_collection_vectors: int = Field(..., ge=0)


class RepositoryIndexRequest(BaseModel):
    """Request payload for full repository ingestion and vector indexing."""

    github_url: str = Field(
        ...,
        min_length=1,
        description="GitHub repository URL to ingest and index",
        examples=["https://github.com/fastapi/fastapi"],
    )
    reindex: bool = Field(
        default=False,
        description="If true, delete any existing ChromaDB collection for this repository before indexing",
    )

    @field_validator("github_url", mode="before")
    @classmethod
    def _strip_github_url(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class RepositoryIndexData(BaseModel):
    """Structured response returned after full repository extraction and RAG indexing."""

    status: Literal["completed", "partial", "empty"]
    reindexed: bool = False
    normalized_url: str
    metadata: RepositoryMetadata
    collection_name: str
    total_files: int = Field(..., ge=0)
    processed_files: int = Field(..., ge=0)
    skipped_files: int = Field(..., ge=0)
    total_chunks: int = Field(..., ge=0)
    indexed_vectors: int = Field(..., ge=0)
    languages: dict[str, int] = Field(default_factory=dict)
    progress: list[IngestionStageProgress] = Field(default_factory=list)
    rag_stats: RAGIndexingStats
    duration_ms: float = Field(..., ge=0)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
