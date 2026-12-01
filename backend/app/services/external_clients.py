from typing import Any

import httpx
from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError
from app.core.http_client import AsyncHTTPClient, get_http_client


class GitHubAPIClient:
    """Thin, secret-safe GitHub REST API client using the shared AsyncHTTPClient."""

    def __init__(self, http_client: AsyncHTTPClient, settings: Settings) -> None:
        self._http = http_client
        self._base_url = settings.GITHUB_API_BASE_URL.rstrip("/")
        self._token = settings.GITHUB_TOKEN

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token.get_secret_value()}"
        return headers

    async def get(self, path: str, *, params: dict[str, Any] | None = None) -> httpx.Response:
        url = f"{self._base_url}/{path.lstrip('/')}"
        return await self._http.get(url, headers=self._build_headers(), params=params)


class GeminiAPIClient:
    """Thin, secret-safe Google Gemini API client using the shared AsyncHTTPClient."""

    def __init__(self, http_client: AsyncHTTPClient, settings: Settings) -> None:
        self._http = http_client
        self._base_url = settings.GEMINI_API_BASE_URL.rstrip("/")
        self._api_key = settings.GEMINI_API_KEY
        self._default_model = settings.GEMINI_MODEL

    def _require_api_key(self) -> str:
        if self._api_key is None:
            raise ConfigurationError("GEMINI_API_KEY is not configured")
        return self._api_key.get_secret_value()

    async def post(
        self,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._require_api_key(),
        }
        url = f"{self._base_url}/{path.lstrip('/')}"
        return await self._http.post(url, headers=headers, json=json, params=params)

    @property
    def default_model(self) -> str:
        return self._default_model


def get_github_client(
    http_client: AsyncHTTPClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
) -> GitHubAPIClient:
    """FastAPI dependency providing a configured GitHubAPIClient."""
    return GitHubAPIClient(http_client=http_client, settings=settings)


def get_gemini_client(
    http_client: AsyncHTTPClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
) -> GeminiAPIClient:
    """FastAPI dependency providing a configured GeminiAPIClient."""
    return GeminiAPIClient(http_client=http_client, settings=settings)
