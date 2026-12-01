import asyncio
import base64
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError, RateLimitError
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.core.logging import get_logger
from app.schemas.repository import (
    FilteredFileItem,
    IngestionStats,
    LoadedDocument,
    LoadedRepository,
    TreeFileItem,
)

logger = get_logger(__name__)

_BINARY_CONTENT_TYPE_PREFIXES = ("image/", "audio/", "video/")
_BINARY_CONTENT_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/pdf",
        "application/zip",
        "application/gzip",
        "application/x-tar",
    }
)


class RepositoryLoader:
    """Downloads eligible repository files concurrently from GitHub into memory."""

    def __init__(
        self,
        http_client: AsyncHTTPClient,
        settings: Settings,
        *,
        max_concurrency: int | None = None,
        request_timeout: float | None = None,
    ) -> None:
        self._http = http_client
        self._base_url = settings.GITHUB_API_BASE_URL.rstrip("/")
        self._token = settings.GITHUB_TOKEN
        self._max_concurrency = max_concurrency or settings.LOADER_MAX_CONCURRENCY
        self._request_timeout = request_timeout or settings.LOADER_REQUEST_TIMEOUT

    async def load_files(
        self,
        *,
        owner: str,
        repo: str,
        branch: str,
        files: Sequence[FilteredFileItem | TreeFileItem | dict[str, Any]],
    ) -> LoadedRepository:
        """Concurrently download selected files and return in-memory documents with stats."""
        start_time = time.perf_counter()
        semaphore = asyncio.Semaphore(self._max_concurrency)

        coerced_files = [self._coerce_file_meta(f) for f in files]

        async def _bounded_download(
            file_meta: dict[str, Any],
        ) -> tuple[LoadedDocument | None, str | None, bool]:
            async with semaphore:
                return await self._download_single_file(
                    owner=owner,
                    repo=repo,
                    branch=branch,
                    file_meta=file_meta,
                )

        results = await asyncio.gather(*(_bounded_download(f) for f in coerced_files))

        documents: list[LoadedDocument] = []
        skipped_reasons: Counter[str] = Counter()
        skipped_files: list[str] = []
        failed_count = 0
        total_bytes_loaded = 0

        for file_meta, (doc, skip_reason, is_failure) in zip(coerced_files, results, strict=True):
            if doc is not None:
                documents.append(doc)
                total_bytes_loaded += doc.size
            else:
                reason = skip_reason or "unknown"
                skipped_reasons[reason] += 1
                skipped_files.append(file_meta["path"])
                if is_failure:
                    failed_count += 1

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        stats = IngestionStats(
            total_requested=len(coerced_files),
            loaded_count=len(documents),
            skipped_count=len(skipped_files),
            failed_count=failed_count,
            total_bytes_loaded=total_bytes_loaded,
            duration_ms=duration_ms,
            skipped_by_reason=dict(sorted(skipped_reasons.items())),
            skipped_files=skipped_files,
        )

        logger.info(
            "Repository source-code extraction completed",
            extra={
                "owner": owner,
                "repository": repo,
                "branch": branch,
                "loaded_count": stats.loaded_count,
                "skipped_count": stats.skipped_count,
                "duration_ms": duration_ms,
            },
        )

        return LoadedRepository(
            owner=owner,
            repository=repo,
            branch=branch,
            documents=documents,
            stats=stats,
        )

    async def _download_single_file(
        self,
        *,
        owner: str,
        repo: str,
        branch: str,
        file_meta: dict[str, Any],
    ) -> tuple[LoadedDocument | None, str | None, bool]:
        path: str = file_meta["path"].lstrip("/")
        encoded_path = quote(path, safe="/")
        url = f"{self._base_url}/repos/{owner}/{repo}/contents/{encoded_path}"

        try:
            response = await self._http.get(
                url,
                headers=self._build_headers(),
                params={"ref": branch},
                timeout=self._request_timeout,
            )
        except RateLimitError:
            raise
        except ExternalServiceError as exc:
            status_code = (exc.details or {}).get("status_code")
            reason = "unavailable" if status_code in {403, 404, 410} else "download_error"
            logger.warning(
                "Skipping file due to download failure",
                extra={"owner": owner, "repository": repo, "path": path, "reason": reason},
            )
            return None, reason, True

        raw_bytes, skip_reason = self._extract_bytes(response)
        if skip_reason is not None or raw_bytes is None:
            return None, skip_reason, False

        if b"\x00" in raw_bytes:
            return None, "binary_content", False

        try:
            text_content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return None, "decode_error", False

        pure_path = PurePosixPath(path)
        parent_str = str(pure_path.parent)
        directory = "" if parent_str == "." else parent_str

        doc = LoadedDocument(
            owner=owner,
            repository=repo,
            branch=branch,
            path=path,
            directory=directory,
            name=file_meta["name"],
            extension=file_meta["extension"],
            language=file_meta.get("language"),
            size=len(raw_bytes),
            content=text_content,
        )
        return doc, None, False

    def _extract_bytes(self, response: httpx.Response) -> tuple[bytes | None, str | None]:
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()

        if content_type.startswith(_BINARY_CONTENT_TYPE_PREFIXES) or content_type in _BINARY_CONTENT_TYPES:
            return None, "binary_content"

        # Support standard GitHub Contents JSON (base64) if returned instead of raw bytes
        if content_type == "application/json":
            try:
                payload = response.json()
            except ValueError:
                return response.content, None

            if isinstance(payload, dict) and payload.get("encoding") == "base64":
                encoded = payload.get("content", "")
                try:
                    return base64.b64decode(encoded), None
                except ValueError:
                    return None, "decode_error"

            if isinstance(payload, dict) and payload.get("type") not in {None, "file"}:
                return None, "unsupported_entry_type"

        return response.content, None

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github.raw+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token.get_secret_value()}"
        return headers

    def _coerce_file_meta(
        self,
        entry: FilteredFileItem | TreeFileItem | dict[str, Any],
    ) -> dict[str, Any]:
        if isinstance(entry, (FilteredFileItem, TreeFileItem)):
            return {
                "path": entry.path,
                "name": entry.name,
                "extension": entry.extension,
                "language": entry.language,
            }
        path = str(entry.get("path", "")).lstrip("/")
        pure_path = PurePosixPath(path)
        return {
            "path": path,
            "name": entry.get("name") or pure_path.name,
            "extension": entry.get("extension") or (pure_path.suffix.lower() or None),
            "language": entry.get("language"),
        }


def get_repository_loader(
    http_client: AsyncHTTPClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
) -> RepositoryLoader:
    """FastAPI dependency returning a configured RepositoryLoader."""
    return RepositoryLoader(http_client=http_client, settings=settings)
