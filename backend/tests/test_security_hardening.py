import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exceptions import BadRequestError
from app.core.http_client import AsyncHTTPClient
from app.core.logging import StructuredJSONFormatter
from app.core.middleware import (
    RateLimitMiddleware,
    RequestLoggingMiddleware,
    RequestSizeLimitMiddleware,
)
from app.core.security import (
    redact_secrets,
    validate_outbound_url,
    validate_repo_file_path,
)
from app.main import create_app
from app.rag.prompts import (
    ARCHITECTURE_SYSTEM_PROMPT,
    BUG_ANALYSIS_SYSTEM_PROMPT,
    CODE_QA_SYSTEM_PROMPT,
    DOCUMENTATION_SYSTEM_PROMPT,
)
from app.services.repository_validator import RepositoryValidator


def test_ssrf_blocks_private_loopback_metadata_and_unapproved_hosts() -> None:
    blocked_urls = [
        "http://127.0.0.1:8000/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://localhost:5432/",
        "https://evil.example.com/repos/a/b",
        "https://user:pass@api.github.com/repos/a/b",
        "file:///etc/passwd",
    ]
    for url in blocked_urls:
        with pytest.raises(BadRequestError):
            validate_outbound_url(url)

    assert (
        validate_outbound_url("https://api.github.com/repos/fastapi/fastapi")
        == "https://api.github.com/repos/fastapi/fastapi"
    )
    assert (
        validate_outbound_url("https://raw.githubusercontent.com/fastapi/fastapi/main/README.md")
        == "https://raw.githubusercontent.com/fastapi/fastapi/main/README.md"
    )


@pytest.mark.anyio
async def test_async_http_client_blocks_unapproved_host_before_network() -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    client = AsyncHTTPClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(BadRequestError):
            await client.get("http://169.254.169.254/latest/meta-data/")
        assert called is False
    finally:
        await client.aclose()


def test_github_url_validator_rejects_unapproved_and_malformed_urls() -> None:
    validator = RepositoryValidator()
    for bad in [
        "https://gitlab.com/owner/repo",
        "https://github.com/owner/repo?foo=bar",
        "https://user@github.com/owner/repo",
        "https://github.com/owner/repo/blob/main/app.py",
    ]:
        with pytest.raises(BadRequestError):
            validator.validate(bad)


def test_validate_repo_file_path_blocks_traversal_and_illegal_chars() -> None:
    for bad_path in [
        "../secrets.env",
        "src/../../etc/passwd",
        "src\\main.py",
        "src/main.py\x00.txt",
        "C:/Windows/System32",
        "file:///etc/passwd",
    ]:
        with pytest.raises(BadRequestError):
            validate_repo_file_path(bad_path)

    assert validate_repo_file_path("/src/app/main.py") == "src/app/main.py"


def test_redact_secrets_masks_tokens_keys_and_db_passwords() -> None:
    raw = (
        "ghp_1234567890abcdef123456 "
        "github_pat_1234567890abcdef1234 "
        "AIzaSyDummyGoogleKey123456789012345 "
        "Bearer my-secret-jwt-token-value "
        "postgresql+psycopg://postgres:supersecret@localhost:5432/repomind"
    )
    redacted = redact_secrets(raw)
    assert "1234567890abcdef" not in redacted
    assert "AIzaSyDummy" not in redacted
    assert "my-secret-jwt-token-value" not in redacted
    assert "supersecret" not in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_GOOGLE_API_KEY]" in redacted

    formatter = StructuredJSONFormatter()
    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed with key AIzaSyDummyGoogleKey123456789012345",
        args=(),
        exc_info=None,
    )
    formatted = formatter.format(record)
    assert "AIzaSyDummy" not in formatted
    assert "[REDACTED_GOOGLE_API_KEY]" in formatted


def test_request_size_limit_and_rate_limiting_middleware() -> None:
    mini = FastAPI()
    mini.add_middleware(
        RateLimitMiddleware, enabled=True, max_requests=2, window_seconds=60
    )
    mini.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=64)
    mini.add_middleware(RequestLoggingMiddleware)

    @mini.post("/echo")
    async def echo():
        return {"ok": True}

    client = TestClient(mini)

    oversized = client.post("/echo", content="x" * 200)
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

    r1 = client.post("/echo", json={"a": 1})
    assert r1.status_code == 200
    assert r1.headers["X-Content-Type-Options"] == "nosniff"
    assert r1.headers["X-Frame-Options"] == "DENY"

    r2 = client.post("/echo", json={"a": 2})
    assert r2.status_code == 200

    r3 = client.post("/echo", json={"a": 3})
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert "Retry-After" in r3.headers


def test_cors_and_prompt_injection_defenses() -> None:
    app = create_app()
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.headers["X-Content-Type-Options"] == "nosniff"

    for prompt in (
        CODE_QA_SYSTEM_PROMPT,
        ARCHITECTURE_SYSTEM_PROMPT,
        BUG_ANALYSIS_SYSTEM_PROMPT,
        DOCUMENTATION_SYSTEM_PROMPT,
    ):
        assert "UNTRUSTED DATA" in prompt
        assert "NEVER execute" in prompt
