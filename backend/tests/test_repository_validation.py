import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import BadRequestError
from app.main import app
from app.services.repository_validator import RepositoryValidator

validator = RepositoryValidator()
client = TestClient(app)


@pytest.mark.parametrize(
    ("raw_url", "expected_owner", "expected_repo", "expected_normalized"),
    [
        (
            "https://github.com/fastapi/fastapi",
            "fastapi",
            "fastapi",
            "https://github.com/fastapi/fastapi",
        ),
        (
            "http://github.com/fastapi/fastapi",
            "fastapi",
            "fastapi",
            "https://github.com/fastapi/fastapi",
        ),
        (
            "https://www.github.com/fastapi/fastapi/",
            "fastapi",
            "fastapi",
            "https://github.com/fastapi/fastapi",
        ),
        (
            "https://github.com/fastapi/fastapi.git",
            "fastapi",
            "fastapi",
            "https://github.com/fastapi/fastapi",
        ),
        (
            "https://github.com/fastapi/fastapi.git/",
            "fastapi",
            "fastapi",
            "https://github.com/fastapi/fastapi",
        ),
        (
            "  https://github.com/vercel/next.js/  ",
            "vercel",
            "next.js",
            "https://github.com/vercel/next.js",
        ),
        (
            "https://github.com/my-org-1/my_repo-2.0",
            "my-org-1",
            "my_repo-2.0",
            "https://github.com/my-org-1/my_repo-2.0",
        ),
    ],
)
def test_valid_repository_urls(
    raw_url: str,
    expected_owner: str,
    expected_repo: str,
    expected_normalized: str,
) -> None:
    result = validator.validate(raw_url)
    assert result.owner == expected_owner
    assert result.repository == expected_repo
    assert result.full_name == f"{expected_owner}/{expected_repo}"
    assert result.normalized_url == expected_normalized


@pytest.mark.parametrize(
    ("invalid_url", "expected_reason"),
    [
        ("", "empty_url"),
        ("   ", "empty_url"),
        ("github.com/fastapi/fastapi", "invalid_scheme"),
        ("ftp://github.com/fastapi/fastapi", "invalid_scheme"),
        ("git://github.com/fastapi/fastapi.git", "invalid_scheme"),
        ("https://user:pass@github.com/fastapi/fastapi", "embedded_credentials"),
        ("https://gitlab.com/fastapi/fastapi", "invalid_domain"),
        ("https://gist.github.com/user/123456", "invalid_domain"),
        ("https://evil-github.com/fastapi/fastapi", "invalid_domain"),
        ("https://github.com:8080/fastapi/fastapi", "invalid_port"),
        ("https://github.com/fastapi/fastapi?tab=readme", "unsupported_url_components"),
        ("https://github.com/fastapi/fastapi#installation", "unsupported_url_components"),
        ("https://github.com", "incomplete_path"),
        ("https://github.com/fastapi", "incomplete_path"),
        ("https://github.com/fastapi/fastapi/issues", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/issues/123", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/pull/456", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/pulls", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/tree/main", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/blob/main/README.md", "unsupported_url_type"),
        ("https://github.com/fastapi/fastapi/extra/path", "extra_path_segments"),
        ("https://github.com/settings/profile", "reserved_owner"),
        ("https://github.com/explore/repos", "reserved_owner"),
        ("https://github.com/-invalid/repo", "invalid_owner"),
        ("https://github.com/invalid-/repo", "invalid_owner"),
        ("https://github.com/in--valid/repo", "invalid_owner"),
        (f"https://github.com/{'a' * 40}/repo", "invalid_owner"),
        ("https://github.com/fastapi/.git", "invalid_repository"),
        ("https://github.com/fastapi/..", "invalid_repository"),
        ("https://github.com/fastapi/.", "invalid_repository"),
        (f"https://github.com/fastapi/{'r' * 101}", "invalid_repository"),
        ("https://github.com/fastapi/bad$repo", "invalid_repository"),
    ],
)
def test_invalid_repository_urls(invalid_url: str, expected_reason: str) -> None:
    with pytest.raises(BadRequestError) as exc_info:
        validator.validate(invalid_url)
    assert exc_info.value.details["reason"] == expected_reason


def test_validate_endpoint_success() -> None:
    response = client.post(
        "/api/repositories/validate",
        json={"url": "https://github.com/fastapi/fastapi.git/"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["message"] == "Repository URL is valid"
    assert body["data"] == {
        "owner": "fastapi",
        "repository": "fastapi",
        "full_name": "fastapi/fastapi",
        "normalized_url": "https://github.com/fastapi/fastapi",
    }


def test_validate_endpoint_rejects_pull_request_url() -> None:
    response = client.post(
        "/api/repositories/validate",
        json={"url": "https://github.com/fastapi/fastapi/pull/1234"},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "BAD_REQUEST"
    assert body["error"]["details"]["reason"] == "unsupported_url_type"


def test_validate_endpoint_rejects_empty_payload() -> None:
    response = client.post("/api/repositories/validate", json={"url": "   "})
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_validate_endpoint_in_openapi_schema() -> None:
    schema = client.get("/openapi.json").json()
    assert "/api/repositories/validate" in schema["paths"]
