import logging

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app


def test_lifespan_initializes_and_closes_http_client() -> None:
    app = create_app()
    with TestClient(app) as client:
        assert hasattr(app.state, "http_client")
        assert isinstance(app.state.http_client, AsyncHTTPClient)
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "ok"


def test_secrets_never_leak_in_responses_or_logs(caplog) -> None:
    secret_github_token = "ghp_super_sensitive_token_xyz_987"
    secret_gemini_key = "AIza_super_sensitive_gemini_key_654"

    settings = Settings(
        _env_file=None,
        GITHUB_TOKEN=secret_github_token,
        GEMINI_API_KEY=secret_gemini_key,
        HTTP_MAX_RETRIES=0,
    )

    # Pydantic model_dump masks SecretStr by default when serialized or converted to str
    assert secret_github_token not in str(settings.model_dump())
    assert secret_gemini_key not in str(settings.model_dump())

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    app = create_app()
    mock_http_client = AsyncHTTPClient.from_settings(
        settings, transport=httpx.MockTransport(handler)
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client

    with caplog.at_level(logging.DEBUG):
        client = TestClient(app)
        res = client.post(
            "/api/repositories/analyze",
            json={"github_url": "https://github.com/acme/private-repo"},
        )

    assert res.status_code == 401
    assert secret_github_token not in res.text
    assert secret_gemini_key not in res.text
    for record in caplog.records:
        msg = record.getMessage()
        assert secret_github_token not in msg
        assert secret_gemini_key not in msg
        assert secret_github_token not in str(record.__dict__)


def test_analyze_repository_with_only_excluded_files() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/acme/lockonly":
            return httpx.Response(
                200,
                json={
                    "name": "lockonly",
                    "full_name": "acme/lockonly",
                    "html_url": "https://github.com/acme/lockonly",
                    "default_branch": "main",
                    "stargazers_count": 0,
                    "forks_count": 0,
                    "open_issues_count": 0,
                    "private": False,
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-02T00:00:00Z",
                    "owner": {"login": "acme"},
                },
            )
        if request.url.path == "/repos/acme/lockonly/languages":
            return httpx.Response(200, json={})
        if request.url.path == "/repos/acme/lockonly/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "sha": "sha-empty",
                    "truncated": False,
                    "tree": [
                        {"path": "package-lock.json", "type": "blob", "size": 2000},
                    ],
                },
            )
        return httpx.Response(404)

    app = create_app()
    settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0)
    mock_http_client = AsyncHTTPClient.from_settings(
        settings, transport=httpx.MockTransport(handler)
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client

    client = TestClient(app)
    res = client.post(
        "/api/repositories/analyze",
        json={"github_url": "https://github.com/acme/lockonly"},
    )

    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "completed"
    assert data["total_files"] == 1
    assert data["processed_files"] == 0
    assert data["skipped_files"] == 1
