import asyncio
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import Request

from app.core.config import Settings
from app.core.exceptions import ExternalServiceError, RateLimitError
from app.core.logging import get_logger
from app.core.security import validate_outbound_url

logger = get_logger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({408, 500, 502, 503, 504})


def _sanitize_url(url: str) -> str:
    """Strip query parameters and credentials from a URL before logging."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{host}{port}" if host else parts.netloc
    return f"{parts.scheme}://{netloc}{parts.path}" if parts.scheme else parts.path


def _is_rate_limited(response: httpx.Response) -> bool:
    """Return True if the response indicates an upstream rate limit."""
    if response.status_code == 429:
        return True
    if response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
        return True
    return False


def _parse_retry_after(response: httpx.Response, fallback_seconds: float) -> float:
    """Extract wait duration in seconds from Retry-After or X-RateLimit-Reset headers."""
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            pass

    reset_epoch = response.headers.get("X-RateLimit-Reset")
    if reset_epoch:
        try:
            return max(0.0, float(reset_epoch) - time.time())
        except ValueError:
            pass

    return fallback_seconds


class AsyncHTTPClient:
    """Reusable asynchronous HTTPX client with timeouts, retries, and rate-limit handling."""

    def __init__(
        self,
        *,
        connect_timeout: float = 5.0,
        read_timeout: float = 30.0,
        write_timeout: float = 10.0,
        pool_timeout: float = 5.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        max_retry_wait_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._max_retries = max_retries
        self._backoff_factor = backoff_factor
        self._max_retry_wait_seconds = max_retry_wait_seconds

        timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=write_timeout,
            pool=pool_timeout,
        )
        limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)

        self._client = httpx.AsyncClient(
            timeout=timeout,
            limits=limits,
            transport=transport,
            follow_redirects=False,
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> "AsyncHTTPClient":
        """Construct an AsyncHTTPClient from application Settings."""
        return cls(
            connect_timeout=settings.HTTP_CONNECT_TIMEOUT,
            read_timeout=settings.HTTP_READ_TIMEOUT,
            write_timeout=settings.HTTP_WRITE_TIMEOUT,
            pool_timeout=settings.HTTP_POOL_TIMEOUT,
            max_retries=settings.HTTP_MAX_RETRIES,
            backoff_factor=settings.HTTP_RETRY_BACKOFF_FACTOR,
            max_retry_wait_seconds=settings.HTTP_MAX_RETRY_WAIT_SECONDS,
            transport=transport,
        )

    async def __aenter__(self) -> "AsyncHTTPClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTPX client connection pool."""
        await self._client.aclose()

    def _backoff_delay(self, attempt: int) -> float:
        return min(self._backoff_factor * (2**attempt), self._max_retry_wait_seconds)

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: Any = None,
        timeout: float | httpx.Timeout | None = None,
    ) -> httpx.Response:
        """Execute an HTTP request with SSRF validation, retry, rate-limit, and error handling."""
        validate_outbound_url(url)
        safe_url = _sanitize_url(url)

        for attempt in range(self._max_retries + 1):
            start = time.perf_counter()
            try:
                response = await self._client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=json,
                    data=data,
                    timeout=timeout,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.warning(
                    "External HTTP transport failure",
                    extra={
                        "method": method,
                        "url": safe_url,
                        "attempt": attempt + 1,
                        "duration_ms": duration_ms,
                        "error_type": type(exc).__name__,
                    },
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._backoff_delay(attempt))
                    continue
                raise ExternalServiceError(
                    message=f"External request failed after {self._max_retries + 1} attempts",
                    details={"url": safe_url, "error_type": type(exc).__name__},
                ) from exc

            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "External HTTP request completed",
                extra={
                    "method": method,
                    "url": safe_url,
                    "status_code": response.status_code,
                    "attempt": attempt + 1,
                    "duration_ms": duration_ms,
                },
            )

            if _is_rate_limited(response):
                wait_seconds = _parse_retry_after(response, self._backoff_delay(attempt))
                if attempt < self._max_retries and wait_seconds <= self._max_retry_wait_seconds:
                    logger.warning(
                        "Rate limit hit; retrying after delay",
                        extra={"url": safe_url, "wait_seconds": wait_seconds, "attempt": attempt + 1},
                    )
                    await asyncio.sleep(wait_seconds)
                    continue
                raise RateLimitError(
                    message="Upstream API rate limit exceeded",
                    details={
                        "url": safe_url,
                        "status_code": response.status_code,
                        "retry_after_seconds": round(wait_seconds, 2),
                    },
                )

            if response.status_code in _RETRYABLE_STATUS_CODES:
                if attempt < self._max_retries:
                    await asyncio.sleep(self._backoff_delay(attempt))
                    continue
                raise ExternalServiceError(
                    message=f"Upstream service returned {response.status_code}",
                    details={"url": safe_url, "status_code": response.status_code},
                )

            if response.is_error:
                raise ExternalServiceError(
                    message=f"Upstream service returned {response.status_code}",
                    details={"url": safe_url, "status_code": response.status_code},
                )

            return response

        raise ExternalServiceError(message="External request failed", details={"url": safe_url})

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("PUT", url, **kwargs)

    async def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("DELETE", url, **kwargs)


def get_http_client(request: Request) -> AsyncHTTPClient:
    """FastAPI dependency returning the shared AsyncHTTPClient from app state."""
    return request.app.state.http_client
