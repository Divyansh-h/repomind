import asyncio

from langchain_core.documents import Document

from app.core.config import Settings
from app.rag.embeddings import EmbeddedChunk, EmbeddingService
from app.rag.hybrid_search import extract_code_identifiers, tokenize_code_text
from app.rag.retriever import CodeRetriever
from app.rag.vector_store import VectorStoreService


class _MockQueryEmbeddings:
    async def aembed_query(self, text: str) -> list[float]:
        # Intentionally points closest to the generic doc chunk [1, 0, 0, 0]
        # to simulate semantic search missing an exact identifier.
        return [1.0, 0.0, 0.0, 0.0]


def _make_embedded(
    *,
    file_path: str,
    chunk_index: int,
    content: str,
    embedding: list[float],
    language: str,
    symbol_name: str | None = None,
    symbol_type: str = "function",
    start_line: int = 1,
    end_line: int = 5,
) -> EmbeddedChunk:
    meta: dict[str, str | int] = {
        "owner": "acme",
        "repository": "polyglot",
        "full_name": "acme/polyglot",
        "branch": "main",
        "file_path": file_path,
        "chunk_index": chunk_index,
        "language": language,
        "start_line": start_line,
        "end_line": end_line,
        "symbol_type": symbol_type,
    }
    if symbol_name:
        meta["symbol_name"] = symbol_name

    return EmbeddedChunk(
        chunk_id=f"acme/polyglot:main:{file_path}:{chunk_index}",
        document=Document(page_content=content, metadata=meta),
        embedding=embedding,
    )


def test_identifier_and_code_token_extraction() -> None:
    query = "How does `verify_jwt_hs256` in OAuth2PasswordBearer work?"
    identifiers = extract_code_identifiers(query)
    assert "verify_jwt_hs256" in identifiers
    assert "OAuth2PasswordBearer" in identifiers

    tokens = tokenize_code_text("def verifyJwtToken(user_id): pass")
    assert "verify" in tokens
    assert "jwt" in tokens
    assert "token" in tokens
    assert "user" in tokens


def test_hybrid_outperforms_semantic_on_exact_identifier_query(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=3,
    )
    store = VectorStoreService(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_MockQueryEmbeddings())
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    chunks = [
        # High semantic similarity ([0.99, 0.01, ...]) but generic content
        _make_embedded(
            file_path="docs/overview.md",
            chunk_index=0,
            content="General overview of the API architecture and request lifecycle.",
            embedding=[0.99, 0.01, 0.0, 0.0],
            language="markdown",
            symbol_name=None,
            symbol_type="block",
        ),
        # Lower semantic similarity ([0.2, 0.9, ...]) but exact function name match
        _make_embedded(
            file_path="app/auth/jwt_handler.py",
            chunk_index=0,
            content="def verify_jwt_hs256(token: str) -> dict:\n    return decode(token)",
            embedding=[0.2, 0.9, 0.0, 0.0],
            language="python",
            symbol_name="verify_jwt_hs256",
            symbol_type="function",
            start_line=14,
            end_line=16,
        ),
        # Multi-language TypeScript class
        _make_embedded(
            file_path="web/auth/TokenClient.ts",
            chunk_index=0,
            content="export class TokenClient {\n  refresh() { return true; }\n}",
            embedding=[0.1, 0.1, 0.9, 0.0],
            language="typescript",
            symbol_name="TokenClient",
            symbol_type="class",
        ),
    ]
    store.upsert_chunks(owner="acme", repository="polyglot", chunks=chunks)

    question = "Where is verify_jwt_hs256 implemented?"

    semantic_res = asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="polyglot",
            question=question,
            top_k=2,
            mode="semantic",
        )
    )
    hybrid_res = asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="polyglot",
            question=question,
            top_k=2,
            mode="hybrid",
        )
    )

    # Pure semantic ranks docs/overview.md #1 because of vector proximity
    assert semantic_res.mode == "semantic"
    assert semantic_res.results[0].file_path == "docs/overview.md"

    # Hybrid ranks the exact identifier match #1 and preserves metadata
    assert hybrid_res.mode == "hybrid"
    assert hybrid_res.total_results == 2
    assert hybrid_res.results[0].file_path == "app/auth/jwt_handler.py"
    assert hybrid_res.results[0].symbol_name == "verify_jwt_hs256"
    assert hybrid_res.results[0].start_line == 14
    assert "verify_jwt_hs256" in hybrid_res.results[0].matched_identifiers
    assert "identifier" in hybrid_res.results[0].match_sources


def test_hybrid_applies_metadata_filters_and_avoids_duplicate_snippets(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=5,
    )
    store = VectorStoreService(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_MockQueryEmbeddings())
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    chunks = [
        _make_embedded(
            file_path="app/auth.py",
            chunk_index=0,
            content="class AuthService:\n    pass",
            embedding=[0.9, 0.1, 0.0, 0.0],
            language="python",
            symbol_name="AuthService",
            symbol_type="class",
        ),
        # Different chunk_index but identical snippet content & line range -> should be deduped
        _make_embedded(
            file_path="app/auth.py",
            chunk_index=1,
            content="class AuthService:\n    pass",
            embedding=[0.85, 0.15, 0.0, 0.0],
            language="python",
            symbol_name="AuthService",
            symbol_type="class",
        ),
        _make_embedded(
            file_path="web/auth.ts",
            chunk_index=0,
            content="export class AuthService {}",
            embedding=[0.95, 0.05, 0.0, 0.0],
            language="typescript",
            symbol_name="AuthService",
            symbol_type="class",
        ),
    ]
    store.upsert_chunks(owner="acme", repository="polyglot", chunks=chunks)

    res = asyncio.run(
        retriever.retrieve(
            owner="acme",
            repository="polyglot",
            question="AuthService",
            language="python",
            mode="hybrid",
        )
    )

    assert res.total_results == 1
    assert res.results[0].language == "python"
    assert res.results[0].file_path == "app/auth.py"
