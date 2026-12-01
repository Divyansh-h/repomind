from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import BadRequestError
from app.db import (
    AnalysisHistory,
    ChatMessage,
    Conversation,
    IngestionJob,
    Repository,
    create_db_engine,
)
from app.services.persistence_service import RepositoryPersistenceService


def _run_alembic_upgrade(db_path: Path) -> str:
    backend_dir = Path(__file__).resolve().parent.parent
    alembic_ini = backend_dir / "alembic.ini"
    db_url = f"sqlite:///{db_path}"

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url


def test_alembic_migration_creates_all_tables_indexes_and_fks(tmp_path: Path) -> None:
    db_url = _run_alembic_upgrade(tmp_path / "migration_test.db")
    engine = create_db_engine(db_url)

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "repositories",
        "ingestion_jobs",
        "conversations",
        "chat_messages",
        "analysis_history",
    }.issubset(tables)

    repo_indexes = {ix["name"] for ix in inspector.get_indexes("repositories")}
    assert "ix_repositories_full_name" in repo_indexes
    assert "ix_repositories_ingestion_status" in repo_indexes

    msg_fks = inspector.get_foreign_keys("chat_messages")
    referred_tables = {fk["referred_table"] for fk in msg_fks}
    assert referred_tables == {"conversations", "repositories"}


def test_multi_repository_persistence_isolation_and_cascades(tmp_path: Path) -> None:
    db_url = _run_alembic_upgrade(tmp_path / "persistence_test.db")
    engine = create_db_engine(db_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        svc = RepositoryPersistenceService(db)

        repo_a = svc.upsert_repository(
            owner="acme",
            name="alpha",
            normalized_url="https://github.com/acme/alpha",
            html_url="https://github.com/acme/alpha",
            description="Alpha service",
            default_branch="main",
            primary_language="Python",
            languages={"Python": 12000},
            stars=42,
            forks=5,
        )
        repo_b = svc.upsert_repository(
            owner="acme",
            name="beta",
            normalized_url="https://github.com/acme/beta",
            html_url="https://github.com/acme/beta",
            description="Beta UI",
            default_branch="develop",
            primary_language="TypeScript",
            languages={"TypeScript": 9500},
            stars=18,
            forks=2,
        )

        assert repo_a.id != repo_b.id

        # Upserting existing repo preserves its unique UUID
        repo_a_updated = svc.upsert_repository(
            owner="acme",
            name="alpha",
            normalized_url="https://github.com/acme/alpha",
            html_url="https://github.com/acme/alpha",
            description="Alpha service v2",
            default_branch="main",
            primary_language="Python",
            languages={"Python": 14000},
            stars=50,
            forks=6,
        )
        assert repo_a_updated.id == repo_a.id
        assert repo_a_updated.stars == 50

        # Track ingestion job & indexing timestamps
        job_a = svc.create_ingestion_job(repository_id=repo_a.id, branch="main")
        assert job_a.status == "running"
        completed_job = svc.complete_ingestion_job(
            job_a.id,
            status="completed",
            total_files=25,
            processed_files=20,
            skipped_files=5,
            total_chunks=80,
            indexed_vectors=80,
        )
        assert completed_job.status == "completed"
        assert completed_job.completed_at is not None

        refreshed_a = svc.get_repository_by_id(repo_a.id)
        assert refreshed_a is not None
        assert refreshed_a.ingestion_status == "completed"
        assert refreshed_a.last_indexed_at is not None

        # Conversations & chat history are strictly isolated per repository
        conv_a = svc.create_conversation(
            repository_id=repo_a.id,
            title="Alpha Auth",
            branch="main",
        )
        conv_b = svc.create_conversation(
            repository_id=repo_b.id,
            title="Beta Routing",
            branch="develop",
        )

        svc.add_chat_message(
            conversation_id=conv_a.id,
            repository_id=repo_a.id,
            role="user",
            content="How does auth work in alpha?",
        )
        svc.add_chat_message(
            conversation_id=conv_a.id,
            repository_id=repo_a.id,
            role="assistant",
            content="Alpha uses JWT bearer tokens.",
            query_category="CODE_QA",
            verification_status="verified",
            citations=[{"file_path": "app/auth.py", "start_line": 1, "end_line": 20}],
        )

        # Cross-repository message injection is rejected
        with pytest.raises(BadRequestError):
            svc.add_chat_message(
                conversation_id=conv_a.id,
                repository_id=repo_b.id,
                role="user",
                content="Cross-repo leak attempt",
            )

        assert len(svc.list_conversations(repo_a.id)) == 1
        assert len(svc.list_conversations(repo_b.id)) == 1
        assert len(svc.list_chat_messages(repository_id=repo_a.id, conversation_id=conv_a.id)) == 2
        assert len(svc.list_chat_messages(repository_id=repo_b.id, conversation_id=conv_b.id)) == 0

        # Analysis history per repository
        svc.record_analysis(
            repository_id=repo_a.id,
            analysis_type="architecture",
            branch="main",
            summary="Modular FastAPI layout",
            result_payload={"components": ["API", "DB"]},
            duration_ms=42.0,
        )
        svc.record_analysis(
            repository_id=repo_b.id,
            analysis_type="dependencies",
            branch="develop",
            summary="React + Vite",
            result_payload={"total": 12},
            duration_ms=15.0,
        )

        assert len(svc.list_analysis_history(repo_a.id)) == 1
        assert svc.list_analysis_history(repo_a.id)[0].analysis_type == "architecture"
        assert len(svc.list_analysis_history(repo_b.id)) == 1
        assert svc.list_analysis_history(repo_b.id)[0].analysis_type == "dependencies"

        # Cascade delete removes repo_a's child records without touching repo_b
        assert svc.delete_repository(repo_a.id) is True
        assert db.query(IngestionJob).filter_by(repository_id=repo_a.id).count() == 0
        assert db.query(Conversation).filter_by(repository_id=repo_a.id).count() == 0
        assert db.query(ChatMessage).filter_by(repository_id=repo_a.id).count() == 0
        assert db.query(AnalysisHistory).filter_by(repository_id=repo_a.id).count() == 0
        assert db.query(Repository).filter_by(id=repo_b.id).count() == 1
        assert db.query(Conversation).filter_by(repository_id=repo_b.id).count() == 1
