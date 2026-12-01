import pytest
from langchain_core.documents import Document

from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.rag.embeddings import EmbeddedChunk
from app.rag.vector_store import VectorStoreService, build_collection_name


def _make_embedded_chunk(
    *,
    owner: str = "acme",
    repository: str = "repomind",
    branch: str = "main",
    file_path: str = "app/main.py",
    chunk_index: int = 0,
    content: str = "def health(): return {'status': 'ok'}",
    embedding: list[float] | None = None,
    language: str = "python",
    start_line: int = 1,
    end_line: int = 2,
) -> EmbeddedChunk:
    doc = Document(
        page_content=content,
        metadata={
            "owner": owner,
            "repository": repository,
            "full_name": f"{owner}/{repository}",
            "branch": branch,
            "file_path": file_path,
            "chunk_index": chunk_index,
            "language": language,
            "start_line": start_line,
            "end_line": end_line,
        },
    )
    return EmbeddedChunk(
        chunk_id=f"{owner}/{repository}:{branch}:{file_path}:{chunk_index}",
        document=doc,
        embedding=embedding or [1.0, 0.0, 0.0, 0.0],
    )


def test_insert_and_retrieve_preserves_text_and_metadata(tmp_path) -> None:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"))
    store = VectorStoreService(settings)

    chunks = [
        _make_embedded_chunk(
            file_path="app/auth.py",
            chunk_index=0,
            content="def verify_token(tok): return True",
            embedding=[1.0, 0.0, 0.0, 0.0],
            start_line=10,
            end_line=15,
        ),
        _make_embedded_chunk(
            file_path="app/db.py",
            chunk_index=0,
            content="def connect_db(): pass",
            embedding=[0.0, 1.0, 0.0, 0.0],
            start_line=1,
            end_line=3,
        ),
    ]

    upsert_res = store.upsert_chunks(owner="acme", repository="repomind", chunks=chunks)
    assert upsert_res.upserted_count == 2
    assert upsert_res.total_collection_count == 2

    results = store.query_repository(
        owner="acme",
        repository="repomind",
        query_embedding=[0.99, 0.01, 0.0, 0.0],
        top_k=1,
    )
    assert len(results) == 1
    top = results[0]
    assert top.content == "def verify_token(tok): return True"
    assert top.metadata["file_path"] == "app/auth.py"
    assert top.metadata["start_line"] == 10
    assert top.metadata["end_line"] == 15
    assert top.metadata["language"] == "python"
    assert top.metadata["full_name"] == "acme/repomind"


def test_prevents_duplicate_document_insertion(tmp_path) -> None:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"))
    store = VectorStoreService(settings)

    chunk = _make_embedded_chunk(file_path="app/main.py", chunk_index=0)

    # In-batch duplicate
    res1 = store.upsert_chunks(owner="acme", repository="repomind", chunks=[chunk, chunk])
    assert res1.upserted_count == 1
    assert res1.deduplicated_count == 1
    assert res1.total_collection_count == 1

    # Re-upserting the same chunk updates in place rather than duplicating
    updated_chunk = _make_embedded_chunk(
        file_path="app/main.py",
        chunk_index=0,
        content="def health(): return {'status': 'healthy'}",
    )
    res2 = store.upsert_chunks(owner="acme", repository="repomind", chunks=[updated_chunk])
    assert res2.upserted_count == 1
    assert res2.total_collection_count == 1

    retrieved = store.query_repository(
        owner="acme",
        repository="repomind",
        query_embedding=[1.0, 0.0, 0.0, 0.0],
        top_k=5,
    )
    assert len(retrieved) == 1
    assert retrieved[0].content == "def health(): return {'status': 'healthy'}"


def test_repositories_are_strictly_isolated(tmp_path) -> None:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"))
    store = VectorStoreService(settings)

    assert build_collection_name("a-b", "c") != build_collection_name("a_b", "c")

    store.upsert_chunks(
        owner="acme",
        repository="alpha",
        chunks=[
            _make_embedded_chunk(
                repository="alpha",
                content="ALPHA_SECRET_LOGIC",
                embedding=[1.0, 0.0, 0.0, 0.0],
            )
        ],
    )
    store.upsert_chunks(
        owner="acme",
        repository="beta",
        chunks=[
            _make_embedded_chunk(
                repository="beta",
                content="BETA_SECRET_LOGIC",
                embedding=[1.0, 0.0, 0.0, 0.0],
            )
        ],
    )

    alpha_results = store.query_repository(
        owner="acme",
        repository="alpha",
        query_embedding=[1.0, 0.0, 0.0, 0.0],
        top_k=5,
    )
    beta_results = store.query_repository(
        owner="acme",
        repository="beta",
        query_embedding=[1.0, 0.0, 0.0, 0.0],
        top_k=5,
    )

    assert [r.content for r in alpha_results] == ["ALPHA_SECRET_LOGIC"]
    assert [r.content for r in beta_results] == ["BETA_SECRET_LOGIC"]


def test_collection_deletion_and_missing_collection_handling(tmp_path) -> None:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"))
    store = VectorStoreService(settings)

    assert store.delete_collection("acme", "missing") is False

    store.upsert_chunks(
        owner="acme",
        repository="repomind",
        chunks=[_make_embedded_chunk()],
    )
    assert store.get_collection_stats("acme", "repomind").exists is True
    assert store.delete_collection("acme", "repomind") is True
    assert store.get_collection_stats("acme", "repomind").exists is False

    with pytest.raises(NotFoundError):
        store.query_repository(
            owner="acme",
            repository="repomind",
            query_embedding=[1.0, 0.0, 0.0, 0.0],
        )


def test_persistent_storage_survives_service_recreation(tmp_path) -> None:
    chroma_dir = str(tmp_path / "persistent_chroma")
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=chroma_dir)

    store_1 = VectorStoreService(settings)
    store_1.upsert_chunks(
        owner="fastapi",
        repository="fastapi",
        chunks=[
            _make_embedded_chunk(
                owner="fastapi",
                repository="fastapi",
                file_path="fastapi/main.py",
                content="class FastAPI: pass",
                embedding=[0.5, 0.5, 0.0, 0.0],
            )
        ],
    )

    # Simulate app restart with a brand-new VectorStoreService instance
    store_2 = VectorStoreService(settings)
    stats = store_2.get_collection_stats("fastapi", "fastapi")
    assert stats.exists is True
    assert stats.document_count == 1

    results = store_2.query_repository(
        owner="fastapi",
        repository="fastapi",
        query_embedding=[0.5, 0.5, 0.0, 0.0],
        top_k=1,
    )
    assert len(results) == 1
    assert results[0].content == "class FastAPI: pass"
