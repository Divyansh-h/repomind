import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app

_REPO_PAYLOAD = {
    "name": "fastapi",
    "full_name": "fastapi/fastapi",
    "description": "FastAPI framework",
    "html_url": "https://github.com/fastapi/fastapi",
    "default_branch": "master",
    "language": "Python",
    "stargazers_count": 78000,
    "forks_count": 6700,
    "open_issues_count": 120,
    "private": False,
    "created_at": "2018-12-08T08:21:47Z",
    "updated_at": "2026-11-30T10:00:00Z",
    "pushed_at": "2026-11-30T09:30:00Z",
    "owner": {
        "login": "fastapi",
        "avatar_url": "https://avatars.githubusercontent.com/u/156354296?v=4",
        "html_url": "https://github.com/fastapi",
        "type": "Organization",
    },
}

_LANGUAGES_PAYLOAD = {"Python": 100000, "Shell": 1200}

_TREE_PAYLOAD = {
    "sha": "tree-sha-1",
    "truncated": False,
    "tree": [
        {"path": "fastapi", "type": "tree"},
        {"path": "fastapi/applications.py", "type": "blob", "size": 500},
        {"path": "README.md", "type": "blob", "size": 300},
        {"path": "pyproject.toml", "type": "blob", "size": 200},
        {"path": "docs/logo.png", "type": "blob", "size": 2048},
        {"path": "poetry.lock", "type": "blob", "size": 4096},
        {"path": "node_modules/pkg/index.js", "type": "blob", "size": 512},
    ],
}


def _build_client(handler) -> TestClient:
    app = create_app()
    settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0)
    mock_http_client = AsyncHTTPClient.from_settings(
        settings, transport=httpx.MockTransport(handler)
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client
    return TestClient(app)


def test_analyze_repository_full_pipeline_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/fastapi/fastapi":
            return httpx.Response(200, json=_REPO_PAYLOAD)
        if path == "/repos/fastapi/fastapi/languages":
            return httpx.Response(200, json=_LANGUAGES_PAYLOAD)
        if path == "/repos/fastapi/fastapi/git/trees/master":
            return httpx.Response(200, json=_TREE_PAYLOAD)
        if path == "/repos/fastapi/fastapi/contents/fastapi/applications.py":
            return httpx.Response(200, text="class FastAPI:\n    pass\n")
        if path == "/repos/fastapi/fastapi/contents/README.md":
            return httpx.Response(200, text="# FastAPI")
        if path == "/repos/fastapi/fastapi/contents/pyproject.toml":
            return httpx.Response(200, text='[project]\nname = "fastapi"\n')
        return httpx.Response(404)

    client = _build_client(handler)
    response = client.post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/fastapi/fastapi.git/"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["message"] == "Repository ingestion completed"

    data = body["data"]
    assert data["status"] == "completed"
    assert data["normalized_url"] == "https://github.com/fastapi/fastapi"
    assert data["metadata"]["full_name"] == "fastapi/fastapi"
    assert data["metadata"]["stars"] == 78000
    assert data["languages"] == _LANGUAGES_PAYLOAD

    # 6 total files in raw tree (1 excluded by tree parser + 5 in tree.files -> 2 excluded by filter -> 3 downloaded)
    assert data["total_files"] == 6
    assert data["processed_files"] == 3
    assert data["skipped_files"] == 3

    assert data["structure"]["default_branch"] == "master"
    assert data["structure"]["total_directories"] == 1
    assert data["structure"]["directories"] == ["fastapi"]
    assert set(data["structure"]["important_files"]) == {"README.md", "pyproject.toml"}
    assert set(data["structure"]["processed_file_paths"]) == {
        "fastapi/applications.py",
        "README.md",
        "pyproject.toml",
    }
    assert data["structure"]["tree_truncated"] is False
    assert data["statistics"]["eligible_files"] == 3
    assert data["statistics"]["failed_files"] == 0
    assert data["statistics"]["total_bytes_loaded"] > 0


def test_analyze_repository_returns_partial_when_file_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/fastapi/fastapi":
            return httpx.Response(200, json=_REPO_PAYLOAD)
        if path == "/repos/fastapi/fastapi/languages":
            return httpx.Response(200, json=_LANGUAGES_PAYLOAD)
        if path == "/repos/fastapi/fastapi/git/trees/master":
            return httpx.Response(200, json=_TREE_PAYLOAD)
        if path == "/repos/fastapi/fastapi/contents/fastapi/applications.py":
            return httpx.Response(200, text="class FastAPI:\n    pass\n")
        # README.md and pyproject.toml return 404 during download
        return httpx.Response(404)

    client = _build_client(handler)
    response = client.post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/fastapi/fastapi"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "partial"
    assert data["processed_files"] == 1
    assert data["statistics"]["failed_files"] == 2
    assert data["skipped_files"] == 5


def test_analyze_repository_rejects_invalid_url_without_github_calls() -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    client = _build_client(handler)
    response = client.post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/fastapi/fastapi/issues/1"},
    )

    assert response.status_code == 400
    assert called is False
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_analyze_repository_handles_404_and_rate_limit() -> None:
    res_404 = _build_client(lambda _: httpx.Response(404)).post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/acme/missing"},
    )
    assert res_404.status_code == 404

    res_429 = _build_client(
        lambda _: httpx.Response(429, headers={"Retry-After": "60"})
    ).post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/acme/repo"},
    )
    assert res_429.status_code == 429


def test_analyze_repository_rejects_empty_payload_and_is_in_openapi() -> None:
    client = _build_client(lambda _: httpx.Response(200, json={}))
    assert (
        client.post("/api/repositories/analyze", json={"github_url": "   "}).status_code
        == 422
    )

    schema = client.get("/openapi.json").json()
    assert "/api/repositories/analyze" in schema["paths"]
