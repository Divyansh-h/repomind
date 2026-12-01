import asyncio

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ExternalServiceError, RateLimitError
from app.core.http_client import AsyncHTTPClient
from app.services.external_clients import GeminiAPIClient, GitHubAPIClient


def test_http_client_retries_transient_503_and_succeeds() -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"message": "Service Unavailable"})
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with AsyncHTTPClient(max_retries=3, backoff_factor=0.0, transport=transport) as client:
            res = await client.get("https://api.github.com/data")
            assert res.status_code == 200
            assert res.json() == {"ok": True}
            assert attempts == 3

    asyncio.run(run())


def test_http_client_retries_timeout_then_raises_external_service_error() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("Timed out", request=request)

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with AsyncHTTPClient(max_retries=2, backoff_factor=0.0, transport=transport) as client:
            with pytest.raises(ExternalServiceError) as exc_info:
                await client.get("https://api.github.com/slow?api_key=secret123")
            assert attempts == 3
            assert "secret123" not in str(exc_info.value.details)

    asyncio.run(run())


def test_http_client_handles_rate_limit_and_raises_when_exhausted() -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, headers={"Retry-After": "0"})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with AsyncHTTPClient(
            max_retries=2, backoff_factor=0.0, max_retry_wait_seconds=1.0, transport=transport
        ) as client:
            with pytest.raises(RateLimitError) as exc_info:
                await client.get("https://api.github.com/repos/test/repo")
            assert attempts == 3
            assert exc_info.value.status_code == 429

    asyncio.run(run())


def test_http_client_raises_rate_limit_immediately_when_wait_exceeds_cap() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with AsyncHTTPClient(
            max_retries=3, backoff_factor=0.0, max_retry_wait_seconds=5.0, transport=transport
        ) as client:
            with pytest.raises(RateLimitError):
                await client.get("https://api.github.com/rate_limit")

    asyncio.run(run())


def test_external_clients_inject_secrets_safely() -> None:
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        settings = Settings(
            _env_file=None,
            GITHUB_TOKEN="ghp_test_token",
            GEMINI_API_KEY=None,
        )
        transport = httpx.MockTransport(handler)
        async with AsyncHTTPClient.from_settings(settings, transport=transport) as http_client:
            github = GitHubAPIClient(http_client=http_client, settings=settings)
            res = await github.get("/user")
            assert res.status_code == 200
            assert captured_headers.get("authorization") == "Bearer ghp_test_token"

            gemini = GeminiAPIClient(http_client=http_client, settings=settings)
            with pytest.raises(ConfigurationError):
                await gemini.post("/v1beta/models/gemini-2.5-flash:generateContent", json={})

    asyncio.run(run())
