import asyncio
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.background_jobs import (
    BackgroundIngestionManager,
    get_background_ingestion_manager,
)
from app.services.repository_ingestion import get_repository_ingestion_service


def _fake_index_data(url: str):
    return SimpleNamespace(
        total_files=18,
        processed_files=14,
        metadata=SimpleNamespace(default_branch="main"),
        indexing=SimpleNamespace(total_chunks=45, stored_vectors=45),
    )


def _build_client(fake_service) -> tuple[TestClient, BackgroundIngestionManager]:
    app = create_app()
    manager = BackgroundIngestionManager()
    app.dependency_overrides[get_background_ingestion_manager] = lambda: manager
    app.dependency_overrides[get_repository_ingestion_service] = lambda: fake_service
    return TestClient(app), manager


def test_submit_ingest_job_completes_and_prevents_duplicates() -> None:
    gate = asyncio.Event()

    class _SlowIngestionService:
        async def ingest_and_index(self, github_url: str, *, reindex: bool = False):
            await asyncio.sleep(0.25)
            return _fake_index_data(github_url)

    del gate
    client, manager = _build_client(_SlowIngestionService())
    try:
        with client:
            res = client.post(
                "/api/repositories/ingest",
                json={"github_url": "https://github.com/acme/demo"},
            )
            assert res.status_code == 202
            job_data = res.json()["data"]
            job_id = job_data["job_id"]
            assert job_data["repository_id"] == "acme/demo"
            assert job_data["status"] in ("queued", "processing")

            # Duplicate active job for same repository is rejected with 409
            dup_res = client.post(
                "/api/repositories/ingest",
                json={"github_url": "https://github.com/acme/demo"},
            )
            assert dup_res.status_code == 409
            assert dup_res.json()["error"]["code"] == "CONFLICT"

            # Poll until completed
            final_status = None
            for _ in range(40):
                poll = client.get(f"/api/jobs/{job_id}")
                assert poll.status_code == 200
                final_status = poll.json()["data"]
                if final_status["status"] == "completed":
                    break
                time.sleep(0.02)

            assert final_status is not None
            assert final_status["status"] == "completed"
            assert final_status["progress_percent"] == 100
            assert final_status["indexed_vectors"] == 45
    finally:
        manager.clear()


def test_failed_job_can_be_retried_and_succeeds() -> None:
    class _FlakyIngestionService:
        def __init__(self) -> None:
            self.calls = 0

        async def ingest_and_index(self, github_url: str, *, reindex: bool = False):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Transient GitHub timeout")
            return _fake_index_data(github_url)

    client, manager = _build_client(_FlakyIngestionService())
    try:
        res = client.post(
            "/api/repositories/ingest",
            json={"github_url": "https://github.com/acme/flaky", "max_retries": 0},
        )
        assert res.status_code == 202
        job_id = res.json()["data"]["job_id"]

        # Wait for failure
        failed_data = None
        for _ in range(30):
            poll = client.get(f"/api/jobs/{job_id}")
            failed_data = poll.json()["data"]
            if failed_data["status"] == "failed":
                break
            time.sleep(0.02)

        assert failed_data is not None
        assert failed_data["status"] == "failed"
        assert "Transient GitHub timeout" in (failed_data["error_message"] or "")

        # Retry failed job
        retry_res = client.post(f"/api/jobs/{job_id}/retry")
        assert retry_res.status_code == 200

        # Wait for completion
        completed_data = None
        for _ in range(30):
            poll = client.get(f"/api/jobs/{job_id}")
            completed_data = poll.json()["data"]
            if completed_data["status"] == "completed":
                break
            time.sleep(0.02)

        assert completed_data is not None
        assert completed_data["status"] == "completed"
        assert completed_data["indexed_vectors"] == 45
    finally:
        manager.clear()
