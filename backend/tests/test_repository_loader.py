import asyncio
import base64

import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import RateLimitError
from app.core.http_client import AsyncHTTPClient
from app.schemas.repository import FilteredFileItem
from app.services.repository_loader import RepositoryLoader


def test_loader_downloads_files_and_preserves_structure() -> None:
    encoded_readme = base64.b64encode(b"# RepoMind\nHello world").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("ref") == "main"
        if request.url.path == "/repos/acme/repomind/contents/src/app/main.py":
            return httpx.Response(200, text="print('hello')\n")
        if request.url.path == "/repos/acme/repomind/contents/README.md":
            return httpx.Response(
                200,
                json={"type": "file", "encoding": "base64", "content": encoded_readme},
            )
        return httpx.Response(404)

    async def run() -> None:
        settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0)
        async with AsyncHTTPClient.from_settings(
            settings, transport=httpx.MockTransport(handler)
        ) as http_client:
            loader = RepositoryLoader(http_client=http_client, settings=settings)
            result = await loader.load_files(
                owner="acme",
                repo="repomind",
                branch="main",
                files=[
                    FilteredFileItem(
                        path="src/app/main.py",
                        name="main.py",
                        extension=".py",
                        size=15,
                        language="Python",
                        category="source",
                    ),
                    FilteredFileItem(
                        path="README.md",
                        name="README.md",
                        extension=".md",
                        size=22,
                        language="Markdown",
                        category="docs",
                        is_important=True,
                    ),
                ],
            )

        assert result.owner == "acme"
        assert result.repository == "repomind"
        assert result.branch == "main"
        assert result.stats.total_requested == 2
        assert result.stats.loaded_count == 2
        assert result.stats.skipped_count == 0
        assert result.stats.failed_count == 0
        assert result.stats.total_bytes_loaded == 37

        py_doc = result.documents[0]
        assert py_doc.path == "src/app/main.py"
        assert py_doc.directory == "src/app"
        assert py_doc.extension == ".py"
        assert py_doc.language == "Python"
        assert py_doc.content == "print('hello')\n"

        readme_doc = result.documents[1]
        assert readme_doc.directory == ""
        assert readme_doc.content == "# RepoMind\nHello world"

    asyncio.run(run())


def test_loader_skips_binary_and_unavailable_files_gracefully() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("good.py"):
            return httpx.Response(200, text="x = 1")
        if path.endswith("binary_null.dat"):
            return httpx.Response(200, content=b"\x89PNG\r\n\x00\x00")
        if path.endswith("bad_utf8.txt"):
            return httpx.Response(200, content=b"\xff\xfe\xfd")
        if path.endswith("image.png"):
            return httpx.Response(
                200, headers={"content-type": "image/png"}, content=b"pngbytes"
            )
        if path.endswith("vanished.py"):
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(404)

    async def run() -> None:
        settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0)
        async with AsyncHTTPClient.from_settings(
            settings, transport=httpx.MockTransport(handler)
        ) as http_client:
            loader = RepositoryLoader(http_client=http_client, settings=settings)
            result = await loader.load_files(
                owner="acme",
                repo="repomind",
                branch="main",
                files=[
                    {"path": "good.py"},
                    {"path": "binary_null.dat"},
                    {"path": "bad_utf8.txt"},
                    {"path": "image.png"},
                    {"path": "vanished.py"},
                ],
            )

        assert result.stats.total_requested == 5
        assert result.stats.loaded_count == 1
        assert result.stats.skipped_count == 4
        assert result.stats.failed_count == 1
        assert result.stats.skipped_by_reason == {
            "binary_content": 2,
            "decode_error": 1,
            "unavailable": 1,
        }
        assert set(result.stats.skipped_files) == {
            "binary_null.dat",
            "bad_utf8.txt",
            "image.png",
            "vanished.py",
        }

    asyncio.run(run())


def test_loader_enforces_concurrency_limit_and_retries_transient_errors() -> None:
    active_requests = 0
    max_observed_concurrency = 0
    flaky_attempts = 0

    class AsyncMockTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal active_requests, max_observed_concurrency, flaky_attempts
            active_requests += 1
            max_observed_concurrency = max(max_observed_concurrency, active_requests)
            try:
                await asyncio.sleep(0.01)
                if request.url.path.endswith("flaky.py"):
                    flaky_attempts += 1
                    if flaky_attempts < 2:
                        return httpx.Response(503)
                return httpx.Response(200, text="ok")
            finally:
                active_requests -= 1

    async def run() -> None:
        settings = Settings(
            _env_file=None,
            HTTP_MAX_RETRIES=2,
            HTTP_RETRY_BACKOFF_FACTOR=0.0,
            LOADER_MAX_CONCURRENCY=2,
        )
        async with AsyncHTTPClient.from_settings(
            settings, transport=AsyncMockTransport()
        ) as http_client:
            loader = RepositoryLoader(http_client=http_client, settings=settings)
            result = await loader.load_files(
                owner="acme",
                repo="repomind",
                branch="main",
                files=[
                    {"path": "f1.py"},
                    {"path": "f2.py"},
                    {"path": "f3.py"},
                    {"path": "f4.py"},
                    {"path": "flaky.py"},
                ],
            )

        assert result.stats.loaded_count == 5
        assert flaky_attempts == 2
        assert max_observed_concurrency <= 2

    asyncio.run(run())


def test_loader_propagates_rate_limit_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    async def run() -> None:
        settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0)
        async with AsyncHTTPClient.from_settings(
            settings, transport=httpx.MockTransport(handler)
        ) as http_client:
            loader = RepositoryLoader(http_client=http_client, settings=settings)
            with pytest.raises(RateLimitError):
                await loader.load_files(
                    owner="acme",
                    repo="repomind",
                    branch="main",
                    files=[{"path": "main.py"}],
                )

    asyncio.run(run())
