from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    # Application
    APP_NAME: str = "RepoMind"
    APP_VERSION: str = "0.1.0"
    APP_DESCRIPTION: str = "AI GitHub Repository Analyst API"
    APP_ENV: Literal["development", "staging", "production", "test"] = "development"
    DEBUG: bool = True
    HOST: str = "0.0.0.0"
    PORT: int = Field(default=8000, ge=1, le=65535)
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # API & Documentation
    API_V1_PREFIX: str = "/api/v1"
    DOCS_URL: str = "/docs"
    REDOC_URL: str = "/redoc"
    OPENAPI_URL: str = "/openapi.json"

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # GitHub REST API
    GITHUB_API_BASE_URL: str = "https://api.github.com"
    GITHUB_TOKEN: SecretStr | None = None
    MAX_TREE_ITEMS: int = Field(default=5000, ge=100, le=50000)

    # File Filtering
    FILTER_MAX_FILE_SIZE_BYTES: int = Field(default=200_000, ge=1024)
    FILTER_MAX_FILES: int = Field(default=500, ge=1)
    FILTER_MAX_TOTAL_SIZE_BYTES: int = Field(default=5_000_000, ge=1024)
    FILTER_INCLUDE_DOCS: bool = True
    FILTER_INCLUDE_CONFIG: bool = True

    # Repository Loader
    LOADER_MAX_CONCURRENCY: int = Field(default=10, ge=1, le=50)
    LOADER_REQUEST_TIMEOUT: float = Field(default=15.0, gt=0)

    # Code Chunking
    CHUNK_SIZE: int = Field(default=900, ge=100, le=20000)
    CHUNK_OVERLAP: int = Field(default=150, ge=0, le=5000)
    CHUNK_MAX_CHUNKS_PER_FILE: int = Field(default=200, ge=1, le=5000)

    # File Filtering
    FILTER_MAX_FILE_SIZE_BYTES: int = Field(default=200_000, ge=1024)
    FILTER_MAX_FILES: int = Field(default=500, ge=1)
    FILTER_MAX_TOTAL_SIZE_BYTES: int = Field(default=5_000_000, ge=1024)
    FILTER_INCLUDE_DOCS: bool = True
    FILTER_INCLUDE_CONFIG: bool = True

    # Repository Loader
    LOADER_MAX_CONCURRENCY: int = Field(default=10, ge=1, le=50)
    LOADER_REQUEST_TIMEOUT: float = Field(default=15.0, gt=0)

    # Code Chunking
    CHUNK_SIZE: int = Field(default=900, ge=100, le=20000)
    CHUNK_OVERLAP: int = Field(default=150, ge=0, le=5000)
    CHUNK_MAX_CHUNKS_PER_FILE: int = Field(default=200, ge=1, le=5000)

    # Google Gemini API
    GEMINI_API_BASE_URL: str = "https://generativelanguage.googleapis.com"
    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_MODEL: str = "gemini-flash-lite-latest"
    GEMINI_EMBEDDING_MODEL: str = "models/gemini-embedding-001"
    GEMINI_TEMPERATURE: float = Field(default=0.2, ge=0.0, le=2.0)
    GEMINI_MAX_OUTPUT_TOKENS: int = Field(default=2048, ge=1)

    # Embeddings
    EMBEDDING_BATCH_SIZE: int = Field(default=50, ge=1, le=500)
    EMBEDDING_MAX_RETRIES: int = Field(default=5, ge=0, le=10)
    EMBEDDING_RETRY_BACKOFF_FACTOR: float = Field(default=1.0, ge=0)
    EMBEDDING_EXPECTED_DIMENSION: int | None = Field(default=None, ge=1)

    # Retrieval
    RETRIEVAL_TOP_K: int = Field(default=5, ge=1, le=50)

    # Agent Workflow
    MAX_REFERENCE_REVISIONS: int = Field(default=2, ge=0, le=5)

    # ChromaDB
    CHROMA_PERSIST_DIRECTORY: str = "./data/chromadb"
    CHROMA_HOST: str | None = None
    CHROMA_PORT: int = Field(default=8001, ge=1, le=65535)
    CHROMA_COLLECTION_NAME: str = "repomind"

    # PostgreSQL / SQLAlchemy
    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/repomind"
    DB_ECHO: bool = False
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)

    # HTTP Client Timeouts & Retries
    HTTP_CONNECT_TIMEOUT: float = Field(default=5.0, gt=0)
    HTTP_READ_TIMEOUT: float = Field(default=30.0, gt=0)
    HTTP_WRITE_TIMEOUT: float = Field(default=10.0, gt=0)
    HTTP_POOL_TIMEOUT: float = Field(default=5.0, gt=0)
    HTTP_MAX_RETRIES: int = Field(default=3, ge=0, le=10)
    HTTP_RETRY_BACKOFF_FACTOR: float = Field(default=0.5, ge=0)
    HTTP_MAX_RETRY_WAIT_SECONDS: float = Field(default=10.0, ge=0)

    # Security & Rate Limiting
    MAX_REQUEST_BODY_BYTES: int = Field(default=1_048_576, ge=1024)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = Field(default=120, ge=1)
    RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1)

    # Redis Caching
    REDIS_ENABLED: bool = True
    REDIS_URL: str = "redis://localhost:6379/0"
    CACHE_TTL_METADATA_SECONDS: int = Field(default=300, ge=1)
    CACHE_TTL_TREE_SECONDS: int = Field(default=300, ge=1)
    CACHE_TTL_DEPENDENCIES_SECONDS: int = Field(default=600, ge=1)
    CACHE_TTL_FILE_SECONDS: int = Field(default=300, ge=1)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return value.upper() if isinstance(value, str) else value

    @field_validator("GITHUB_TOKEN", "GEMINI_API_KEY", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: str | SecretStr | None) -> str | SecretStr | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("CHROMA_HOST", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
