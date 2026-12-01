import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.logging import get_logger
from app.schemas.jobs import IngestionJobStatusData
from app.schemas.repository import RepositoryIndexData

logger = get_logger(__name__)

IngestRunner = Callable[[str, bool], Awaitable[RepositoryIndexData]]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BackgroundIngestionManager:
    """Lightweight asyncio background-job manager for non-blocking repository ingestion."""

    def __init__(self) -> None:
        self._jobs: dict[str, IngestionJobStatusData] = {}
        self._job_configs: dict[str, tuple[str, bool, IngestRunner]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    def _active_job_for_repo(self, repository_id: str) -> IngestionJobStatusData | None:
        for job in self._jobs.values():
            if (
                job.repository_id.lower() == repository_id.lower()
                and job.status in ("queued", "processing")
            ):
                return job
        return None

    async def submit_job(
        self,
        *,
        repository_id: str,
        normalized_url: str,
        branch: str = "main",
        reindex: bool = False,
        max_retries: int = 1,
        runner: IngestRunner,
    ) -> IngestionJobStatusData:
        """Queue a repository ingestion job and return its initial status immediately."""
        async with self._lock:
            existing = self._active_job_for_repo(repository_id)
            if existing is not None:
                raise ConflictError(
                    message=f"An active ingestion job is already running for '{repository_id}'.",
                    details={"job_id": existing.job_id, "status": existing.status},
                )

            job_id = str(uuid.uuid4())
            job = IngestionJobStatusData(
                job_id=job_id,
                repository_id=repository_id,
                normalized_url=normalized_url,
                branch=branch,
                status="queued",
                progress_percent=5,
                current_stage="queued",
                attempt=1,
                max_retries=max_retries,
                created_at=_utcnow(),
            )
            self._jobs[job_id] = job
            self._job_configs[job_id] = (normalized_url, reindex, runner)
            self._tasks[job_id] = asyncio.create_task(self._execute_job(job_id))
            return job.model_copy()

    async def _execute_job(self, job_id: str) -> None:
        job = self._jobs[job_id]
        normalized_url, reindex, runner = self._job_configs[job_id]
        total_attempts = job.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            job.attempt = attempt
            job.status = "processing"
            job.started_at = job.started_at or _utcnow()
            job.current_stage = (
                "ingesting_and_indexing"
                if attempt == 1
                else f"retrying_attempt_{attempt}"
            )
            job.progress_percent = 30
            job.error_message = None

            try:
                result = await runner(normalized_url, reindex)
                job.status = "completed"
                job.progress_percent = 100
                job.current_stage = "completed"
                job.total_files = result.total_files
                job.processed_files = result.processed_files
                job.total_chunks = result.indexing.total_chunks
                job.indexed_vectors = result.indexing.stored_vectors
                job.branch = result.metadata.default_branch
                job.completed_at = _utcnow()
                logger.info(
                    "Background ingestion job completed",
                    extra={
                        "job_id": job_id,
                        "repository_id": job.repository_id,
                        "attempt": attempt,
                    },
                )
                return
            except asyncio.CancelledError:
                job.status = "failed"
                job.current_stage = "cancelled"
                job.error_message = "Ingestion job was cancelled."
                job.completed_at = _utcnow()
                raise
            except Exception as exc:
                logger.warning(
                    "Background ingestion attempt failed",
                    extra={
                        "job_id": job_id,
                        "repository_id": job.repository_id,
                        "attempt": attempt,
                        "max_attempts": total_attempts,
                        "error_type": type(exc).__name__,
                    },
                )
                if attempt < total_attempts:
                    await asyncio.sleep(0.05)
                    continue

                job.status = "failed"
                job.current_stage = "failed"
                job.error_message = str(exc) or "Background ingestion failed."
                job.completed_at = _utcnow()

    def get_job(self, job_id: str) -> IngestionJobStatusData:
        job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(
                message=f"Ingestion job '{job_id}' not found.",
                details={"job_id": job_id},
            )
        return job.model_copy()

    async def retry_job(self, job_id: str) -> IngestionJobStatusData:
        """Re-queue a failed ingestion job."""
        async with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise NotFoundError(
                    message=f"Ingestion job '{job_id}' not found.",
                    details={"job_id": job_id},
                )
            if job.status != "failed":
                raise BadRequestError(
                    message=f"Only failed jobs can be retried (current status: '{job.status}').",
                    details={"job_id": job_id, "status": job.status},
                )
            existing = self._active_job_for_repo(job.repository_id)
            if existing is not None:
                raise ConflictError(
                    message=f"An active ingestion job is already running for '{job.repository_id}'.",
                    details={"job_id": existing.job_id},
                )

            job.status = "queued"
            job.progress_percent = 5
            job.current_stage = "queued"
            job.error_message = None
            job.completed_at = None
            self._tasks[job_id] = asyncio.create_task(self._execute_job(job_id))
            return job.model_copy()

    def clear(self) -> None:
        """Clear in-memory job state (intended for tests)."""
        for task in self._tasks.values():
            if not task.done():
                task.cancel()
        self._jobs.clear()
        self._job_configs.clear()
        self._tasks.clear()


@lru_cache
def get_background_ingestion_manager() -> BackgroundIngestionManager:
    """FastAPI dependency returning the shared BackgroundIngestionManager."""
    return BackgroundIngestionManager()
