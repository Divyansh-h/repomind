import asyncio

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app
from app.rag.chunker import CodeChunker
from app.rag.embeddings import EmbeddingService, get_embedding_service
from app.rag.vector_store import VectorStoreService, get_vector_store_service
from app.schemas.repository import IngestionStats, LoadedDocument, LoadedRepository
from app.services.file_filter import FileFilter
from app.services.github_service import GitHubService
from app.services.repository_ingestion import RepositoryIngestionService
from app.services.repository_loader import RepositoryLoader
from app.services.repository_validator import RepositoryValidator


class _MockEmbeddingsProvider:
    def __init__(self, dim: int = 8) -> None:
        self.dim = dim

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [
            [float((idx + 1) % 5 + 1) / 10.0] * self.dim
            for idx, _ in enumerate(texts)
        ]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.2] * self.dim


_REPO_PAYLOAD = {
    "name": "repomind-sample",
    "full_name": "acme/repomind-sample",
    "description": "Sample repository",
    "html_url": "https://github.com/acme/repomind-sample",
    "default_branch": "main",
    "language": "Python",
    "stargazers_count": 42,
    "forks_count": 5,
    "open_issues_count": 1,
    "private": False,
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-11-30T10:00:00Z",
    "owner": {"login": "acme", "type": "Organization"},
}


def _build_integration_client(
    handler,
    *,
    chroma_dir: str,
) -> tuple[TestClient, VectorStoreService]:
    app = create_app()
    settings = Settings(
        _env_file=None,
        HTTP_MAX_RETRIES=0,
        CHROMA_PERSIST_DIRECTORY=chroma_dir,
    )
    mock_http_client = AsyncHTTPClient.from_settings(
        settings, transport=httpx.MockTransport(handler)
    )
    embedding_service = EmbeddingService(
        settings, embeddings_model=_MockEmbeddingsProvider(dim=8)
    )
    vector_store = VectorStoreService(settings)

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client
    app.dependency_overrides[get_embedding_service] = lambda: embedding_service
    app.dependency_overrides[get_vector_store_service] = lambda: vector_store

    return TestClient(app), vector_store


def test_full_rag_ingestion_pipeline_and_duplicate_prevention(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/repomind-sample":
            return httpx.Response(200, json=_REPO_PAYLOAD)
        if path == "/repos/acme/repomind-sample/languages":
            return httpx.Response(200, json={"Python": 2000, "Markdown": 500})
        if path == "/repos/acme/repomind-sample/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "sha": "tree-1",
                    "truncated": False,
                    "tree": [
                        {"path": "app", "type": "tree"},
                        {"path": "app/service.py", "type": "blob", "size": 200},
                        {"path": "README.md", "type": "blob", "size": 100},
                        {"path": "poetry.lock", "type": "blob", "size": 5000},
                    ],
                },
            )
        if path == "/repos/acme/repomind-sample/contents/app/service.py":
            return httpx.Response(
                200,
                text=(
                    "def process_repo(name: str) -> str:\n"
                    '    """Process repository name."""\n'
                    "    return name.strip()\n"
                ),
            )
        if path == "/repos/acme/repomind-sample/contents/README.md":
            return httpx.Response(200, text="# Sample Repo\nDocumentation text.")
        return httpx.Response(404)

    client, vector_store = _build_integration_client(
        handler, chroma_dir=str(tmp_path / "chroma")
    )

    res1 = client.post(
        "/api/repositories/index",
        json={"github_url": "https://github.com/acme/repomind-sample", "reindex": False},
    )
    assert res1.status_code == 200
    data1 = res1.json()["data"]
    assert data1["status"] == "completed"
    assert data1["reindexed"] is False
    assert data1["processed_files"] == 2
    assert data1["skipped_files"] == 1
    assert data1["total_chunks"] == 2
    assert data1["indexed_vectors"] == 2
    assert data1["rag_stats"]["total_collection_vectors"] == 2
    assert [p["stage"] for p in data1["progress"]] == [
        "validation",
        "extraction",
        "filtering",
        "downloading",
        "chunking",
        "embedding",
        "indexing",
    ]

    # Query ChromaDB directly to verify stored metadata and text
    stored = vector_store.query_repository(
        owner="acme",
        repository="repomind-sample",
        query_embedding=[0.2] * 8,
        top_k=5,
    )
    assert len(stored) == 2
    assert any(item.metadata.get("symbol_name") == "process_repo" for item in stored)

    # Second run without reindex prevents duplicates
    res2 = client.post(
        "/api/repositories/index",
        json={"github_url": "https://github.com/acme/repomind-sample", "reindex": False},
    )
    assert res2.status_code == 200
    assert res2.json()["data"]["rag_stats"]["total_collection_vectors"] == 2


def test_reindex_replaces_stale_chunks_and_handles_partial_failures(tmp_path) -> None:
    include_second_file = True

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/repomind-sample":
            return httpx.Response(200, json=_REPO_PAYLOAD)
        if path == "/repos/acme/repomind-sample/languages":
            return httpx.Response(200, json={"Python": 1000})
        if path == "/repos/acme/repomind-sample/git/trees/main":
            tree_items = [{"path": "a.py", "type": "blob", "size": 50}]
            if include_second_file:
                tree_items.append({"path": "b.py", "type": "blob", "size": 50})
            return httpx.Response(
                200, json={"sha": "tree-2", "truncated": False, "tree": tree_items}
            )
        if path == "/repos/acme/repomind-sample/contents/a.py":
            return httpx.Response(200, text="def a():\n    return 1\n")
        if path == "/repos/acme/repomind-sample/contents/b.py":
            return httpx.Response(404)  # Simulates file becoming unavailable during download
        return httpx.Response(404)

    client, _ = _build_integration_client(handler, chroma_dir=str(tmp_path / "chroma"))

    # Partial failure: a.py succeeds, b.py fails with 404
    res_partial = client.post(
        "/api/repositories/index",
        json={"github_url": "https://github.com/acme/repomind-sample"},
    )
    assert res_partial.status_code == 200
    partial_data = res_partial.json()["data"]
    assert partial_data["status"] == "partial"
    assert partial_data["processed_files"] == 1
    assert partial_data["indexed_vectors"] == 1

    # Reindex after b.py is removed from tree -> completed cleanly
    include_second_file = False
    res_reindex = client.post(
        "/api/repositories/index",
        json={"github_url": "https://github.com/acme/repomind-sample", "reindex": True},
    )
    assert res_reindex.status_code == 200
    reindex_data = res_reindex.json()["data"]
    assert reindex_data["status"] == "completed"
    assert reindex_data["reindexed"] is True
    assert reindex_data["rag_stats"]["total_collection_vectors"] == 1


def test_index_loaded_repository_directly(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
    )
    http_client = AsyncHTTPClient.from_settings(
        settings, transport=httpx.MockTransport(lambda _: httpx.Response(200))
    )
    from app.services.external_clients import GitHubAPIClient

    service = RepositoryIngestionService(
        validator=RepositoryValidator(),
        github_service=GitHubService(GitHubAPIClient(http_client, settings)),
        file_filter=FileFilter.from_settings(settings),
        loader=RepositoryLoader(http_client, settings),
        code_chunker=CodeChunker.from_settings(settings),
        embedding_service=EmbeddingService(
            settings, embeddings_model=_MockEmbeddingsProvider(dim=8)
        ),
        vector_store=VectorStoreService(settings),
    )

    loaded_repo = LoadedRepository(
        owner="acme",
        repository="direct",
        branch="main",
        documents=[
            LoadedDocument(
                owner="acme",
                repository="direct",
                branch="main",
                path="main.py",
                directory="",
                name="main.py",
                extension=".py",
                language="Python",
                size=22,
                content="def run():\n    pass\n",
            )
        ],
        stats=IngestionStats(
            total_requested=1,
            loaded_count=1,
            skipped_count=0,
            failed_count=0,
            total_bytes_loaded=22,
            duration_ms=1.0,
        ),
    )

    rag_stats, progress, had_partial = asyncio.run(
        service.index_loaded_repository(loaded_repo, reindex=True)
    )
    assert had_partial is False
    assert rag_stats.upserted_vectors == 1
    assert [p.stage for p in progress] == ["chunking", "embedding", "indexing"]
