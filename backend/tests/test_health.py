from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["message"] == "Service is healthy"
    assert body["data"]["status"] == "ok"
    assert body["data"]["app"] == "RepoMind"
    assert body["data"]["version"] == "0.1.0"
    assert "timestamp" in body
    assert "X-Request-ID" in response.headers


def test_readiness_check() -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert "dependencies" in body["data"]
    assert "postgres" in body["data"]["dependencies"]
    assert "redis" in body["data"]["dependencies"]
