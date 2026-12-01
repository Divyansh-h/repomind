import asyncio
import logging

import chromadb
import pytest
from langchain_core.documents import Document

from app.core.config import Settings
from app.core.exceptions import BadRequestError, ExternalServiceError, RateLimitError
from app.rag.embeddings import EmbeddingService


class _MockEmbeddingsProvider:
    def __init__(self, *, dim: int = 4, fail_sequence: list[Exception] | None = None) -> None:
        self.dim = dim
        self.fail_sequence = list(fail_sequence or [])
        self.batch_calls: list[list[str]] = []
        self.query_calls: list[str] = []

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.batch_calls.append(texts)
        if self.fail_sequence:
            raise self.fail_sequence.pop(0)
        return [[float(i + 1)] * self.dim for i, _ in enumerate(texts)]

    async def aembed_query(self, text: str) -> list[float]:
        self.query_calls.append(text)
        if self.fail_sequence:
            raise self.fail_sequence.pop(0)
        return [1.0] * self.dim


def _make_chunk(idx: int, content: str = "def fn(): pass") -> Document:
    return Document(
        page_content=content,
        metadata={
            "owner": "acme",
            "repository": "repomind",
            "full_name": "acme/repomind",
            "branch": "main",
            "file_path": "app/main.py",
            "language": "python",
            "chunk_index": idx,
        },
    )


def test_batch_embedding_preserves_chunk_relationships_and_skips_empty() -> None:
    provider = _MockEmbeddingsProvider(dim=4)
    settings = Settings(_env_file=None, EMBEDDING_BATCH_SIZE=2, EMBEDDING_MAX_RETRIES=0)
    service = EmbeddingService(settings, embeddings_model=provider)

    docs = [
        _make_chunk(0, "def a(): return 1"),
        _make_chunk(1, "   \n  "),  # empty -> skipped
        _make_chunk(2, "def b(): return 2"),
        _make_chunk(3, "def c(): return 3"),
    ]

    result = asyncio.run(service.embed_documents(docs))

    assert len(provider.batch_calls) == 2
    assert [len(b) for b in provider.batch_calls] == [2, 1]
    assert result.stats.total_input_chunks == 4
    assert result.stats.embedded_count == 3
    assert result.stats.skipped_empty_count == 1
    assert result.stats.batch_count == 2
    assert result.stats.dimension == 4

    assert [item.chunk_id for item in result.items] == [
        "acme/repomind:main:app/main.py:0",
        "acme/repomind:main:app/main.py:2",
        "acme/repomind:main:app/main.py:3",
    ]
    assert result.items[0].document.page_content == "def a(): return 1"
    assert result.items[2].document.page_content == "def c(): return 3"


def test_all_empty_chunks_returns_empty_result_without_api_call() -> None:
    provider = _MockEmbeddingsProvider(dim=4)
    settings = Settings(_env_file=None)
    service = EmbeddingService(settings, embeddings_model=provider)

    result = asyncio.run(service.embed_documents([_make_chunk(0, ""), _make_chunk(1, "  ")]))

    assert provider.batch_calls == []
    assert result.items == []
    assert result.stats.skipped_empty_count == 2
    assert result.stats.embedded_count == 0


def test_retries_transient_failure_and_succeeds() -> None:
    provider = _MockEmbeddingsProvider(
        dim=4,
        fail_sequence=[RuntimeError("503 Service Unavailable"), TimeoutError("timed out")],
    )
    settings = Settings(
        _env_file=None,
        EMBEDDING_MAX_RETRIES=2,
        EMBEDDING_RETRY_BACKOFF_FACTOR=0.0,
    )
    service = EmbeddingService(settings, embeddings_model=provider)

    result = asyncio.run(service.embed_documents([_make_chunk(0, "x = 1")]))
    assert result.stats.embedded_count == 1
    assert len(provider.batch_calls) == 3


def test_rate_limit_exhaustion_raises_rate_limit_error() -> None:
    provider = _MockEmbeddingsProvider(
        dim=4,
        fail_sequence=[
            RuntimeError("429 ResourceExhausted: quota exceeded"),
            RuntimeError("429 ResourceExhausted: quota exceeded"),
        ],
    )
    settings = Settings(
        _env_file=None,
        EMBEDDING_MAX_RETRIES=1,
        EMBEDDING_RETRY_BACKOFF_FACTOR=0.0,
    )
    service = EmbeddingService(settings, embeddings_model=provider)

    with pytest.raises(RateLimitError):
        asyncio.run(service.embed_documents([_make_chunk(0, "x = 1")]))


def test_validates_embedding_dimensions_and_counts() -> None:
    class _BadDimProvider:
        async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[0.1, 0.2]] * len(texts)

    settings = Settings(
        _env_file=None,
        EMBEDDING_EXPECTED_DIMENSION=768,
        EMBEDDING_MAX_RETRIES=0,
    )
    service = EmbeddingService(settings, embeddings_model=_BadDimProvider())

    with pytest.raises(ExternalServiceError) as exc_info:
        asyncio.run(service.embed_documents([_make_chunk(0, "x = 1")]))
    assert exc_info.value.details["expected_dimension"] == 768
    assert exc_info.value.details["received_dimension"] == 2


def test_embed_query_and_logging_do_not_expose_source_code_or_secrets(caplog) -> None:
    provider = _MockEmbeddingsProvider(dim=4)
    settings = Settings(
        _env_file=None,
        GEMINI_API_KEY="AIza_secret_key_never_log",
        EMBEDDING_MAX_RETRIES=0,
    )
    service = EmbeddingService(settings, embeddings_model=provider)
    secret_code = "SECRET_INTERNAL_TOKEN = 'do_not_log_me'"

    with caplog.at_level(logging.DEBUG):
        asyncio.run(service.embed_documents([_make_chunk(0, secret_code)]))
        q_vec = asyncio.run(service.embed_query("How does auth work?"))

    assert len(q_vec) == 4
    with pytest.raises(BadRequestError):
        asyncio.run(service.embed_query("   "))

    for record in caplog.records:
        msg = record.getMessage()
        assert "AIza_secret_key_never_log" not in msg
        assert secret_code not in msg
        assert "AIza_secret_key_never_log" not in str(record.__dict__)
        assert secret_code not in str(record.__dict__)


def test_embeddings_are_compatible_with_chromadb_collection() -> None:
    provider = _MockEmbeddingsProvider(dim=8)
    settings = Settings(_env_file=None, CHROMA_COLLECTION_NAME="repomind_test")
    service = EmbeddingService(settings, embeddings_model=provider)

    docs = [
        _make_chunk(0, "def authenticate(): return True"),
        _make_chunk(1, "def fetch_repo(): return {}"),
    ]
    result = asyncio.run(service.embed_documents(docs))
    query_vec = asyncio.run(service.embed_query("authentication"))

    chroma_client = chromadb.EphemeralClient()
    collection = chroma_client.get_or_create_collection(name=settings.CHROMA_COLLECTION_NAME)
    collection.add(
        ids=[item.chunk_id for item in result.items],
        embeddings=[item.embedding for item in result.items],
        documents=[item.document.page_content for item in result.items],
        metadatas=[item.document.metadata for item in result.items],
    )

    query_res = collection.query(query_embeddings=[query_vec], n_results=2)
    assert len(query_res["ids"][0]) == 2
    assert set(query_res["ids"][0]) == {
        "acme/repomind:main:app/main.py:0",
        "acme/repomind:main:app/main.py:1",
    }
