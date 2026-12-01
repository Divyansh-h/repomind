import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import Depends
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    BadRequestError,
    ConfigurationError,
    ExternalServiceError,
    RateLimitError,
)
from app.core.logging import get_logger

logger = get_logger(__name__)


class EmbeddedChunk(BaseModel):
    """Pairs an original Document chunk with its deterministic ID and embedding vector."""

    chunk_id: str
    document: Document
    embedding: list[float]


class EmbeddingStats(BaseModel):
    """Statistics summarizing an embedding generation run."""

    total_input_chunks: int = Field(..., ge=0)
    embedded_count: int = Field(..., ge=0)
    skipped_empty_count: int = Field(..., ge=0)
    batch_count: int = Field(..., ge=0)
    dimension: int = Field(..., ge=0)
    duration_ms: float = Field(..., ge=0)


class EmbeddingResult(BaseModel):
    """Output of EmbeddingService containing paired embeddings and statistics."""

    items: list[EmbeddedChunk] = Field(default_factory=list)
    stats: EmbeddingStats


def _is_rate_limit_error(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in ("429", "rate limit", "rate_limit", "resource_exhausted", "resourceexhausted", "quota")
    )


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, asyncio.TimeoutError)):
        return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in ("timeout", "timed out", "500", "502", "503", "504", "unavailable", "connection")
    )


class EmbeddingService:
    """Reusable Google Gemini embedding service with batching, retries, and dimension validation."""

    def __init__(
        self,
        settings: Settings,
        *,
        embeddings_model: Any | None = None,
    ) -> None:
        self._api_key = settings.GEMINI_API_KEY
        self._model = settings.GEMINI_EMBEDDING_MODEL
        self._batch_size = settings.EMBEDDING_BATCH_SIZE
        self._max_retries = settings.EMBEDDING_MAX_RETRIES
        self._backoff_factor = settings.EMBEDDING_RETRY_BACKOFF_FACTOR
        self._expected_dimension = settings.EMBEDDING_EXPECTED_DIMENSION
        self._embeddings_model = embeddings_model

    def get_embeddings_model(self, *, model: str | None = None) -> GoogleGenerativeAIEmbeddings:
        """Create and return a configured GoogleGenerativeAIEmbeddings instance."""
        if self._api_key is None:
            raise ConfigurationError(
                "GEMINI_API_KEY is not configured",
                details={"missing_setting": "GEMINI_API_KEY"},
            )

        selected_model = model or self._model

        try:
            client = GoogleGenerativeAIEmbeddings(
                model=selected_model,
                google_api_key=self._api_key.get_secret_value(),
            )
        except Exception as exc:
            logger.error(
                "Failed to initialize Gemini embeddings",
                extra={"model": selected_model, "error_type": type(exc).__name__},
            )
            raise ExternalServiceError(
                "Failed to initialize Gemini embeddings client",
                details={"model": selected_model, "error_type": type(exc).__name__},
            ) from exc

        logger.info(
            "Initialized Gemini embeddings client",
            extra={"model": selected_model},
        )
        return client

    def _resolve_model(self) -> Any:
        if self._embeddings_model is None:
            self._embeddings_model = self.get_embeddings_model()
        return self._embeddings_model

    async def embed_documents(self, documents: Sequence[Document]) -> EmbeddingResult:
        """Generate embeddings for non-empty code chunks in batches, preserving chunk links."""
        start_time = time.perf_counter()

        non_empty_docs = [
            doc for doc in documents if doc.page_content and doc.page_content.strip()
        ]
        skipped_empty_count = len(documents) - len(non_empty_docs)

        if not non_empty_docs:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return EmbeddingResult(
                items=[],
                stats=EmbeddingStats(
                    total_input_chunks=len(documents),
                    embedded_count=0,
                    skipped_empty_count=skipped_empty_count,
                    batch_count=0,
                    dimension=0,
                    duration_ms=duration_ms,
                ),
            )

        model = self._resolve_model()
        items: list[EmbeddedChunk] = []
        observed_dim = self._expected_dimension
        batch_count = 0

        for start_idx in range(0, len(non_empty_docs), self._batch_size):
            batch_docs = non_empty_docs[start_idx : start_idx + self._batch_size]
            batch_texts = [doc.page_content for doc in batch_docs]
            batch_count += 1

            vectors = await self._execute_with_retry(
                lambda texts=batch_texts: self._call_embed_documents(model, texts),
                context={"batch": batch_count, "batch_size": len(batch_docs)},
            )

            observed_dim = self._validate_batch_vectors(
                vectors=vectors,
                expected_count=len(batch_docs),
                expected_dim=observed_dim,
            )

            for offset, (doc, vector) in enumerate(zip(batch_docs, vectors, strict=True)):
                chunk_id = self._build_chunk_id(doc, fallback_index=start_idx + offset)
                items.append(
                    EmbeddedChunk(
                        chunk_id=chunk_id,
                        document=doc,
                        embedding=[float(v) for v in vector],
                    )
                )

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        stats = EmbeddingStats(
            total_input_chunks=len(documents),
            embedded_count=len(items),
            skipped_empty_count=skipped_empty_count,
            batch_count=batch_count,
            dimension=observed_dim or 0,
            duration_ms=duration_ms,
        )

        logger.info(
            "Generated embeddings for code chunks",
            extra={
                "model": self._model,
                "embedded_count": stats.embedded_count,
                "skipped_empty_count": stats.skipped_empty_count,
                "batch_count": stats.batch_count,
                "dimension": stats.dimension,
                "duration_ms": duration_ms,
            },
        )
        return EmbeddingResult(items=items, stats=stats)

    async def embed_query(self, query: str) -> list[float]:
        """Generate and validate an embedding vector for a single search query."""
        if not query or not query.strip():
            raise BadRequestError(
                "Query text cannot be empty",
                details={"reason": "empty_query"},
            )

        model = self._resolve_model()
        vector = await self._execute_with_retry(
            lambda: self._call_embed_query(model, query),
            context={"operation": "embed_query"},
        )

        self._validate_batch_vectors(
            vectors=[vector],
            expected_count=1,
            expected_dim=self._expected_dimension,
        )
        return [float(v) for v in vector]

    async def _call_embed_documents(self, model: Any, texts: list[str]) -> list[list[float]]:
        if hasattr(model, "aembed_documents"):
            return await model.aembed_documents(texts)
        return await asyncio.to_thread(model.embed_documents, texts)

    async def _call_embed_query(self, model: Any, text: str) -> list[float]:
        if hasattr(model, "aembed_query"):
            return await model.aembed_query(text)
        return await asyncio.to_thread(model.embed_query, text)

    async def _execute_with_retry(
        self,
        operation: Callable[[], Awaitable[Any]],
        *,
        context: dict[str, Any],
    ) -> Any:
        for attempt in range(self._max_retries + 1):
            try:
                return await operation()
            except (ConfigurationError, BadRequestError):
                raise
            except Exception as exc:
                is_rate_limit = _is_rate_limit_error(exc)
                is_transient = _is_transient_error(exc)

                if (is_rate_limit or is_transient) and attempt < self._max_retries:
                    delay = self._backoff_factor * (2**attempt)
                    if is_rate_limit and self._backoff_factor >= 0.5:
                        delay = min(30.0, max(delay, 4.0 * (2**attempt)))
                    logger.warning(
                        "Embedding API call failed; retrying",
                        extra={
                            **context,
                            "attempt": attempt + 1,
                            "delay_seconds": delay,
                            "rate_limited": is_rate_limit,
                            "error_type": type(exc).__name__,
                        },
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue

                logger.error(
                    "Embedding API call failed",
                    extra={
                        **context,
                        "attempt": attempt + 1,
                        "rate_limited": is_rate_limit,
                        "error_type": type(exc).__name__,
                    },
                )
                if is_rate_limit:
                    raise RateLimitError(
                        "Gemini embedding API rate limit exceeded",
                        details={"model": self._model, **context},
                    ) from exc

                raise ExternalServiceError(
                    "Gemini embedding API request failed",
                    details={"model": self._model, "error_type": type(exc).__name__, **context},
                ) from exc

        raise ExternalServiceError("Gemini embedding API request failed", details={"model": self._model})

    def _validate_batch_vectors(
        self,
        *,
        vectors: Sequence[Sequence[float]],
        expected_count: int,
        expected_dim: int | None,
    ) -> int:
        if len(vectors) != expected_count:
            raise ExternalServiceError(
                "Embedding provider returned an unexpected number of vectors",
                details={"expected": expected_count, "received": len(vectors)},
            )

        dimension = expected_dim
        for vector in vectors:
            if not vector:
                raise ExternalServiceError(
                    "Embedding provider returned an empty embedding vector",
                    details={"model": self._model},
                )
            vec_len = len(vector)
            if dimension is None:
                dimension = vec_len
            elif vec_len != dimension:
                raise ExternalServiceError(
                    "Inconsistent embedding vector dimensions",
                    details={"expected_dimension": dimension, "received_dimension": vec_len},
                )

        if dimension is None or dimension <= 0:
            raise ExternalServiceError("Invalid embedding dimension", details={"dimension": dimension})

        return dimension

    @staticmethod
    def _build_chunk_id(doc: Document, *, fallback_index: int) -> str:
        meta = doc.metadata or {}
        full_name = meta.get("full_name") or meta.get("repository") or "repo"
        branch = meta.get("branch") or "default"
        file_path = meta.get("file_path") or "unknown"
        chunk_index = meta.get("chunk_index", fallback_index)
        return f"{full_name}:{branch}:{file_path}:{chunk_index}"


def get_embedding_service(settings: Settings = Depends(get_settings)) -> EmbeddingService:
    """FastAPI dependency returning a configured EmbeddingService."""
    return EmbeddingService(settings=settings)


def get_gemini_embeddings(
    service: EmbeddingService = Depends(get_embedding_service),
) -> GoogleGenerativeAIEmbeddings:
    """FastAPI dependency returning an initialized GoogleGenerativeAIEmbeddings model."""
    return service.get_embeddings_model()
