import asyncio
from typing import Any

import pytest
from langchain_core.documents import Document

from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.rag.embeddings import EmbeddingService
from app.rag.retriever import CodeRetriever
from app.rag.vector_store import RetrievedChunk


class _MockEmbeddingsProvider:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def aembed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return [0.9, 0.1, 0.0, 0.0]


class _MockVectorStore:
    def __init__(self, chunks: list[RetrievedChunk] | None = None) -> None:
        self.chunks = chunks or []
        self.calls: list[dict[str, Any]] = []

    def query_repository(
        self,
        *,
        owner: str,
        repository: str,
        query_embedding,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        self.calls.append(
            {
                "owner": owner,
                "repository": repository,
                "query_embedding": list(query_embedding),
                "top_k": top_k,
                "where": where,
            }
        )
        return self.chunks[:top_k]


def test_retriever_answers_jwt_question_with_metadata_and_scores() -> None:
    mock_chunks = [
        RetrievedChunk(
            chunk_id="id-1",
            content="def verify_jwt_token(token: str) -> dict:\n    return jwt.decode(token, SECRET)",
            metadata={
                "owner": "acme",
                "repository": "api",
                "file_path": "app/auth/jwt.py",
                "language": "python",
                "start_line": 12,
                "end_line": 15,
                "symbol_name": "verify_jwt_token",
                "symbol_type": "function",
            },
            distance=0.12,
            score=0.88,
        ),
        RetrievedChunk(
            chunk_id="id-2",
            content="class JWTAuthMiddleware:\n    pass",
            metadata={
                "owner": "acme",
                "repository": "api",
                "file_path": "app/auth/middleware.py",
                "language": "python",
                "start_line": 1,
                "end_line": 5,
                "symbol_name": "JWTAuthMiddleware",
                "symbol_type": "class",
            },
            distance=0.25,
            score=0.75,
        ),
    ]

    settings = Settings(_env_file=None, RETRIEVAL_TOP_K=4)
    emb_provider = _MockEmbeddingsProvider()
    emb_service = EmbeddingService(settings, embeddings_model=emb_provider)
    vector_store = _MockVectorStore(chunks=mock_chunks)

    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,  # type: ignore[arg-type]
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    result = asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="api",
            question="How is JWT authentication implemented?",
            mode="semantic",
        )
    )

    assert emb_provider.queries == ["How is JWT authentication implemented?"]
    assert vector_store.calls[0]["top_k"] == 4
    assert vector_store.calls[0]["where"] is None
    assert result.total_results == 2
    assert result.results[0].file_path == "app/auth/jwt.py"
    assert result.results[0].symbol_name == "verify_jwt_token"
    assert result.results[0].symbol_type == "function"
    assert result.results[0].start_line == 12
    assert result.results[0].score == 0.88
    assert result.results[0].distance == 0.12

    lc_docs = result.to_documents()
    assert len(lc_docs) == 2
    assert isinstance(lc_docs[0], Document)
    assert lc_docs[0].metadata["score"] == 0.88


def test_retriever_applies_language_and_file_path_filters() -> None:
    settings = Settings(_env_file=None, RETRIEVAL_TOP_K=5)
    emb_service = EmbeddingService(settings, embeddings_model=_MockEmbeddingsProvider())
    vector_store = _MockVectorStore(chunks=[])
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,  # type: ignore[arg-type]
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    # Language only
    asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="api",
            question="auth",
            language="Python",
        )
    )
    assert vector_store.calls[-1]["where"] == {"language": "python"}

    # File path only (leading slash normalized)
    asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="api",
            question="auth",
            file_path="/app/auth/jwt.py",
        )
    )
    assert vector_store.calls[-1]["where"] == {"file_path": "app/auth/jwt.py"}

    # Combined language + file_path uses $and
    asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="api",
            question="auth",
            top_k=2,
            language="TypeScript",
            file_path="src/auth.ts",
            mode="semantic",
        )
    )
    assert vector_store.calls[-1]["top_k"] == 2
    assert vector_store.calls[-1]["where"] == {
        "$and": [{"language": "typescript"}, {"file_path": "src/auth.ts"}]
    }


def test_retriever_handles_empty_results_and_validates_inputs() -> None:
    settings = Settings(_env_file=None, RETRIEVAL_TOP_K=3)
    emb_service = EmbeddingService(settings, embeddings_model=_MockEmbeddingsProvider())
    vector_store = _MockVectorStore(chunks=[])
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,  # type: ignore[arg-type]
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    empty_result = asyncio.run(
        retriever.retrieve(owner="acme", repository="api", question="nonexistent feature")
    )
    assert empty_result.total_results == 0
    assert empty_result.results == []

    with pytest.raises(BadRequestError):
        asyncio.run(retriever.retrieve(owner="acme", repository="api", question="   "))

    with pytest.raises(BadRequestError):
        asyncio.run(
            retriever.retrieve(owner="acme", repository="api", question="valid", top_k=0)
        )
