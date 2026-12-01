from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models import (
    AnalysisHistory,
    ChatMessage,
    Conversation,
    IngestionJob,
    Repository,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RepositoryPersistenceService:
    """Data-access layer ensuring strict per-repository isolation across PostgreSQL tables."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def upsert_repository(
        self,
        *,
        owner: str,
        name: str,
        normalized_url: str,
        html_url: str,
        description: str | None = None,
        default_branch: str = "main",
        primary_language: str | None = None,
        languages: dict[str, int] | None = None,
        stars: int = 0,
        forks: int = 0,
        open_issues: int = 0,
        ingestion_status: str = "pending",
    ) -> Repository:
        """Create or update a Repository record while preserving its unique UUID."""
        full_name = f"{owner}/{name}"
        existing = self.get_repository_by_full_name(full_name)
        if existing is not None:
            existing.normalized_url = normalized_url
            existing.html_url = html_url
            existing.description = description
            existing.default_branch = default_branch
            existing.primary_language = primary_language
            existing.languages = languages or {}
            existing.stars = stars
            existing.forks = forks
            existing.open_issues = open_issues
            existing.ingestion_status = ingestion_status
            existing.updated_at = _utcnow()
            self._db.commit()
            self._db.refresh(existing)
            return existing

        repo = Repository(
            owner=owner,
            name=name,
            full_name=full_name,
            normalized_url=normalized_url,
            html_url=html_url,
            description=description,
            default_branch=default_branch,
            primary_language=primary_language,
            languages=languages or {},
            stars=stars,
            forks=forks,
            open_issues=open_issues,
            ingestion_status=ingestion_status,
        )
        self._db.add(repo)
        self._db.commit()
        self._db.refresh(repo)
        return repo

    def get_repository_by_id(self, repository_id: str) -> Repository | None:
        return self._db.get(Repository, repository_id)

    def get_repository_by_full_name(self, full_name: str) -> Repository | None:
        stmt = select(Repository).where(Repository.full_name == full_name)
        return self._db.execute(stmt).scalar_one_or_none()

    def list_repositories(self, *, limit: int = 50) -> list[Repository]:
        stmt = (
            select(Repository)
            .order_by(Repository.updated_at.desc())
            .limit(limit)
        )
        return list(self._db.execute(stmt).scalars().all())

    def delete_repository(self, repository_id: str) -> bool:
        repo = self.get_repository_by_id(repository_id)
        if repo is None:
            return False
        self._db.delete(repo)
        self._db.commit()
        return True

    def create_ingestion_job(
        self,
        *,
        repository_id: str,
        branch: str = "main",
        status: str = "running",
    ) -> IngestionJob:
        repo = self.get_repository_by_id(repository_id)
        if repo is None:
            raise NotFoundError(f"Repository '{repository_id}' not found.")

        now = _utcnow()
        job = IngestionJob(
            repository_id=repository_id,
            branch=branch,
            status=status,
            started_at=now,
        )
        repo.ingestion_status = status
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job

    def complete_ingestion_job(
        self,
        job_id: str,
        *,
        status: str = "completed",
        total_files: int = 0,
        processed_files: int = 0,
        skipped_files: int = 0,
        total_chunks: int = 0,
        indexed_vectors: int = 0,
        error_message: str | None = None,
    ) -> IngestionJob:
        job = self._db.get(IngestionJob, job_id)
        if job is None:
            raise NotFoundError(f"IngestionJob '{job_id}' not found.")

        now = _utcnow()
        job.status = status
        job.total_files = total_files
        job.processed_files = processed_files
        job.skipped_files = skipped_files
        job.total_chunks = total_chunks
        job.indexed_vectors = indexed_vectors
        job.error_message = error_message
        job.completed_at = now

        repo = self.get_repository_by_id(job.repository_id)
        if repo is not None:
            repo.ingestion_status = status
            if status in ("completed", "partial"):
                repo.last_indexed_at = now
            repo.updated_at = now

        self._db.commit()
        self._db.refresh(job)
        return job

    def create_conversation(
        self,
        *,
        repository_id: str,
        title: str = "New Conversation",
        branch: str = "main",
        conversation_id: str | None = None,
    ) -> Conversation:
        repo = self.get_repository_by_id(repository_id)
        if repo is None:
            raise NotFoundError(f"Repository '{repository_id}' not found.")

        conv = Conversation(
            id=conversation_id,
            repository_id=repository_id,
            title=title,
            branch=branch,
        ) if conversation_id else Conversation(
            repository_id=repository_id,
            title=title,
            branch=branch,
        )
        self._db.add(conv)
        self._db.commit()
        self._db.refresh(conv)
        return conv

    def list_conversations(self, repository_id: str) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(Conversation.repository_id == repository_id)
            .order_by(Conversation.updated_at.desc())
        )
        return list(self._db.execute(stmt).scalars().all())

    def add_chat_message(
        self,
        *,
        conversation_id: str,
        repository_id: str,
        role: str,
        content: str,
        query_category: str | None = None,
        verification_status: str | None = None,
        citations: list[dict[str, Any]] | None = None,
    ) -> ChatMessage:
        conv = self._db.get(Conversation, conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        if conv.repository_id != repository_id:
            raise BadRequestError(
                "Conversation does not belong to the specified repository.",
                details={
                    "conversation_id": conversation_id,
                    "expected_repository_id": conv.repository_id,
                    "provided_repository_id": repository_id,
                },
            )

        msg = ChatMessage(
            conversation_id=conversation_id,
            repository_id=repository_id,
            role=role,
            content=content,
            query_category=query_category,
            verification_status=verification_status,
            citations=citations or [],
        )
        conv.updated_at = _utcnow()
        self._db.add(msg)
        self._db.commit()
        self._db.refresh(msg)
        return msg

    def list_chat_messages(
        self, *, repository_id: str, conversation_id: str
    ) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .where(
                ChatMessage.repository_id == repository_id,
                ChatMessage.conversation_id == conversation_id,
            )
            .order_by(ChatMessage.created_at.asc())
        )
        return list(self._db.execute(stmt).scalars().all())

    def record_analysis(
        self,
        *,
        repository_id: str,
        analysis_type: str,
        branch: str = "main",
        target: str | None = None,
        summary: str = "",
        result_payload: dict[str, Any] | None = None,
        duration_ms: float = 0.0,
    ) -> AnalysisHistory:
        repo = self.get_repository_by_id(repository_id)
        if repo is None:
            raise NotFoundError(f"Repository '{repository_id}' not found.")

        entry = AnalysisHistory(
            repository_id=repository_id,
            analysis_type=analysis_type,
            branch=branch,
            target=target,
            summary=summary,
            result_payload=result_payload or {},
            duration_ms=duration_ms,
        )
        self._db.add(entry)
        self._db.commit()
        self._db.refresh(entry)
        return entry

    def list_analysis_history(
        self, repository_id: str, *, analysis_type: str | None = None
    ) -> list[AnalysisHistory]:
        stmt = select(AnalysisHistory).where(
            AnalysisHistory.repository_id == repository_id
        )
        if analysis_type:
            stmt = stmt.where(AnalysisHistory.analysis_type == analysis_type)
        stmt = stmt.order_by(AnalysisHistory.created_at.desc())
        return list(self._db.execute(stmt).scalars().all())
