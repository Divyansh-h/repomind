import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError, ConfigurationError, NotFoundError
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app
from app.rag.chunker import CodeChunker, CodeChunkerConfig
from app.rag.embeddings import EmbeddingService
from app.rag.llm import LLMService
from app.rag.retriever import CodeRetriever
from app.rag.vector_store import VectorStoreService
from app.schemas.repository import LoadedDocument, TreeFileItem
from app.services.background_jobs import (
    BackgroundIngestionManager,
    get_background_ingestion_manager,
)
from app.services.file_filter import FileFilter, FileFilterConfig
from app.services.tree_parser import RepositoryTreeParser


def test_missing_gemini_api_credentials_raise_configuration_error() -> None:
    settings = Settings(_env_file=None, GEMINI_API_KEY=None)

    emb = EmbeddingService(settings)
    with pytest.raises(ConfigurationError):
        asyncio.run(emb.embed_query("how does auth work?"))

    llm_service = LLMService(settings)
    with pytest.raises(ConfigurationError):
        llm_service.get_chat_model()


def test_empty_repository_handling_across_filter_chunker_and_vector_store(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "empty_chroma"),
    )
    parser = RepositoryTreeParser()
    tree = parser.parse(
        owner="acme",
        repo="empty-repo",
        default_branch="main",
        sha="000000",
        raw_tree=[],
        github_truncated=False,
    )
    assert tree.total_files == 0
    assert tree.files == []

    filtered = FileFilter().filter_files(tree.files)
    assert filtered.files == []
    assert filtered.stats.included_count == 0

    chunk_res = CodeChunker.from_settings(settings).chunk_documents([])
    assert chunk_res.chunks == []
    assert chunk_res.stats.total_chunks == 0

    vs = VectorStoreService(settings)
    stats = vs.get_collection_stats("acme", "empty-repo")
    assert stats.document_count == 0
    with pytest.raises(NotFoundError):
        vs.query_repository(
            owner="acme",
            repository="empty-repo",
            query_embedding=[0.1] * 8,
            top_k=4,
        )


def test_large_repository_limits_truncate_gracefully() -> None:
    # 1. Tree parser caps at max_items
    raw_tree = [
        {"path": f"src/module_{i}.py", "type": "blob", "size": 500}
        for i in range(150)
    ]
    tree = RepositoryTreeParser().parse(
        owner="acme",
        repo="large-repo",
        default_branch="main",
        sha="abc",
        raw_tree=raw_tree,
        github_truncated=False,
        max_items=50,
    )
    assert tree.truncated is True
    assert tree.total_files == 50

    # 2. FileFilter caps at max_files
    items = [
        TreeFileItem(
            path=f"src/file_{i}.py",
            name=f"file_{i}.py",
            extension=".py",
            size=1024,
            language="Python",
        )
        for i in range(80)
    ]
    filter_res = FileFilter(FileFilterConfig(max_files=25)).filter_files(items)
    assert filter_res.stats.limit_reached is True
    assert filter_res.stats.included_count == 25

    # 3. CodeChunker caps at max_chunks_per_file
    huge_content = "\n".join(f"def fn_{i}():\n    return {i}\n" for i in range(200))
    doc = LoadedDocument(
        owner="acme",
        repository="large-repo",
        branch="main",
        path="src/huge.py",
        directory="src",
        name="huge.py",
        extension=".py",
        language="Python",
        size=len(huge_content),
        content=huge_content,
    )
    chunks, was_truncated = CodeChunker(
        CodeChunkerConfig(chunk_size=150, chunk_overlap=20, max_chunks_per_file=5)
    ).chunk_document(doc)
    assert was_truncated is True
    assert len(chunks) == 5


def test_invalid_inputs_and_job_error_conditions(tmp_path: Path) -> None:
    app = create_app()
    settings = Settings(
        _env_file=None,
        HTTP_MAX_RETRIES=0,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "err_chroma"),
    )
    mock_http = AsyncHTTPClient.from_settings(
        settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
    )
    manager = BackgroundIngestionManager()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_background_ingestion_manager] = lambda: manager

    client = TestClient(app)

    # Unknown job ID -> 404
    res_404 = client.get("/api/jobs/nonexistent-job-id")
    assert res_404.status_code == 404
    assert res_404.json()["error"]["code"] == "NOT_FOUND"

    # Retry unknown job -> 404
    retry_404 = client.post("/api/jobs/nonexistent-job-id/retry")
    assert retry_404.status_code == 404

    # Invalid GitHub URL on ingest -> 400
    bad_ingest = client.post(
        "/api/repositories/ingest",
        json={"github_url": "https://not-github.com/a/b"},
    )
    assert bad_ingest.status_code == 400

    # Empty retrieval question -> BadRequestError
    class _StubEmb:
        async def embed_query(self, q: str):
            return [0.1]

    retriever = CodeRetriever(
        embedding_service=_StubEmb(),  # type: ignore[arg-type]
        vector_store=VectorStoreService(settings),
    )
    with pytest.raises(BadRequestError):
        asyncio.run(retriever.retrieve(owner="acme", repository="repo", question="   "))
    with pytest.raises(BadRequestError):
        asyncio.run(retriever.retrieve(owner="acme", repository="repo", question="test", top_k=0))
