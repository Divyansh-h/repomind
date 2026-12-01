import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app

_SAMPLE_REPO_PAYLOAD = {
    "name": "fastapi",
    "full_name": "fastapi/fastapi",
    "description": "FastAPI framework, high performance, easy to learn, fast to code, ready for production",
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

_SAMPLE_LANGUAGES_PAYLOAD = {
    "Python": 1200000,
    "Shell": 4500,
    "Dockerfile": 1200,
}


def _build_test_client(
    handler,
    *,
    github_token: str | None = None,
) -> TestClient:
    app = create_app()
    settings = Settings(
        _env_file=None,
        GITHUB_TOKEN=github_token,
        HTTP_MAX_RETRIES=0,
    )
    mock_http_client = AsyncHTTPClient.from_settings(
        settings,
        transport=httpx.MockTransport(handler),
    )

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client
    return TestClient(app)


def test_get_public_repository_without_auth() -> None:
    seen_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        if request.url.path == "/repos/fastapi/fastapi":
            return httpx.Response(200, json=_SAMPLE_REPO_PAYLOAD)
        if request.url.path == "/repos/fastapi/fastapi/languages":
            return httpx.Response(200, json=_SAMPLE_LANGUAGES_PAYLOAD)
        return httpx.Response(404, json={"message": "Not Found"})

    client = _build_test_client(handler, github_token=None)
    response = client.get("/api/repositories/fastapi/fastapi")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    data = body["data"]
    assert data["name"] == "fastapi"
    assert data["full_name"] == "fastapi/fastapi"
    assert data["description"] == _SAMPLE_REPO_PAYLOAD["description"]
    assert data["default_branch"] == "master"
    assert data["language"] == "Python"
    assert data["languages"] == _SAMPLE_LANGUAGES_PAYLOAD
    assert data["stars"] == 78000
    assert data["forks"] == 6700
    assert data["owner"]["login"] == "fastapi"
    assert data["owner"]["type"] == "Organization"
    assert data["created_at"].startswith("2018-12-08T08:21:47")
    assert data["updated_at"].startswith("2026-11-30T10:00:00")
    assert all("authorization" not in h for h in seen_headers)


def test_get_repository_uses_github_token_when_configured() -> None:
    seen_auth_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("authorization"))
        if request.url.path.endswith("/languages"):
            return httpx.Response(200, json=_SAMPLE_LANGUAGES_PAYLOAD)
        return httpx.Response(200, json=_SAMPLE_REPO_PAYLOAD)

    client = _build_test_client(handler, github_token="ghp_test_secret_token")
    response = client.get("/api/repositories/fastapi/fastapi")

    assert response.status_code == 200
    assert seen_auth_headers == ["Bearer ghp_test_secret_token", "Bearer ghp_test_secret_token"]


def test_get_repository_404_not_found() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    client = _build_test_client(handler)
    response = client.get("/api/repositories/unknown-owner/missing-repo")

    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


def test_get_repository_401_unauthorized() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    client = _build_test_client(handler, github_token="ghp_expired")
    response = client.get("/api/repositories/fastapi/fastapi")

    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


def test_get_repository_403_forbidden() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "Resource not accessible by integration"})

    client = _build_test_client(handler)
    response = client.get("/api/repositories/private-org/secret-repo")

    assert response.status_code == 403
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "FORBIDDEN"


def test_get_repository_github_rate_limit_403_zero_remaining() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0", "Retry-After": "60"},
            json={"message": "API rate limit exceeded"},
        )

    client = _build_test_client(handler)
    response = client.get("/api/repositories/fastapi/fastapi")

    assert response.status_code == 429
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "RATE_LIMIT_EXCEEDED"


def test_get_repository_rejects_invalid_owner_before_github_call() -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=_SAMPLE_REPO_PAYLOAD)

    client = _build_test_client(handler)
    response = client.get("/api/repositories/-bad-owner/fastapi")

    assert response.status_code == 400
    assert called is False
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_get_repository_endpoint_in_openapi_schema() -> None:
    app = create_app()
    client = TestClient(app)
    schema = client.get("/openapi.json").json()
    assert "/api/repositories/{owner}/{repo}" in schema["paths"]
