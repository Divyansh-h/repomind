import fnmatch
import logging
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.agents.dependency_analysis import (
    DependencyAnalysisReport,
    DependencyItem,
    get_dependency_analyzer,
)
from app.core.cache import RedisCacheService, build_repo_cache_key, get_cache_service
from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app
from app.rag.vector_store import get_vector_store_service


class _FakeRedisClient:
    def __init__(self) -> None:
        self.store: dict[str, tuple[int, str]] = {}

    def get(self, key: str) -> str | None:
        entry = self.store.get(key)
        return entry[1] if entry else None

    def setex(self, key: str, ttl: int, value: str) -> bool:
        self.store[key] = (ttl, value)
        return True

    def scan_iter(self, match: str):
        for k in list(self.store.keys()):
            if fnmatch.fnmatch(k, match):
                yield k

    def delete(self, *keys: str) -> int:
        deleted = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                deleted += 1
        return deleted


class _BrokenRedisClient:
    def get(self, key: str):
        raise RedisConnectionError("Redis offline")

    def setex(self, key: str, ttl: int, value: str):
        raise RedisConnectionError("Redis offline")

    def scan_iter(self, match: str):
        raise RedisConnectionError("Redis offline")


def test_cache_service_hit_miss_isolation_and_invalidation(caplog) -> None:
    fake_redis = _FakeRedisClient()
    cache = RedisCacheService(enabled=True, client=fake_redis)

    key_a = build_repo_cache_key("acme", "alpha", "metadata")
    key_b = build_repo_cache_key("acme", "beta", "metadata")
    assert key_a != key_b

    with caplog.at_level(logging.INFO):
        assert cache.get_json(key_a, repository_id="acme/alpha") is None
        assert cache.set_json(key_a, {"name": "alpha"}, ttl_seconds=300, repository_id="acme/alpha")
        assert cache.set_json(key_b, {"name": "beta"}, ttl_seconds=300, repository_id="acme/beta")

        assert cache.get_json(key_a, repository_id="acme/alpha") == {"name": "alpha"}
        assert cache.get_json(key_b, repository_id="acme/beta") == {"name": "beta"}

        deleted = cache.invalidate_repository("acme", "alpha")
        assert deleted == 1
        assert cache.get_json(key_a, repository_id="acme/alpha") is None
        # Repo B remains untouched
        assert cache.get_json(key_b, repository_id="acme/beta") == {"name": "beta"}

    messages = [r.getMessage() for r in caplog.records]
    assert "Cache miss" in messages
    assert "Cache hit" in messages
    assert "Cache invalidated for repository" in messages


def test_cache_service_degrades_gracefully_when_redis_unavailable() -> None:
    cache = RedisCacheService(enabled=True, client=_BrokenRedisClient())
    key = build_repo_cache_key("acme", "alpha", "tree")

    assert cache.get_json(key, repository_id="acme/alpha") is None
    assert cache.set_json(key, {"total_files": 5}, ttl_seconds=300) is False
    assert cache.invalidate_repository("acme", "alpha") == 0


def test_dependencies_endpoint_uses_redis_cache_and_falls_back_cleanly() -> None:
    fake_redis = _FakeRedisClient()
    cache = RedisCacheService(enabled=True, client=fake_redis)
    analyze_calls = 0

    class _FakeVS:
        def get_collection_stats(self, owner: str, repo: str):
            return SimpleNamespace(collection_name=f"repomind_{owner}_{repo}", document_count=5)

    class _FakeDepAnalyzer:
        async def analyze(self, *, owner: str, repository: str, question: str):
            nonlocal analyze_calls
            analyze_calls += 1
            return (
                DependencyAnalysisReport(
                    owner=owner,
                    repository=repository,
                    manifest_files=["requirements.txt"],
                    total_dependencies=1,
                    direct_count=1,
                    dev_count=0,
                    dependencies=[
                        DependencyItem(
                            name="fastapi",
                            version=">=0.115.0",
                            ecosystem="python",
                            source_file="requirements.txt",
                            is_dev=False,
                            is_framework=True,
                            category="web_framework",
                        )
                    ],
                    grouped_by_category={"web_framework": ["fastapi"]},
                    duration_ms=3.2,
                ),
                [],
            )

    app = create_app()
    settings = Settings(_env_file=None, HTTP_MAX_RETRIES=0, CACHE_TTL_DEPENDENCIES_SECONDS=600)
    mock_http = AsyncHTTPClient.from_settings(
        settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_cache_service] = lambda: cache
    app.dependency_overrides[get_vector_store_service] = lambda: _FakeVS()
    app.dependency_overrides[get_dependency_analyzer] = lambda: _FakeDepAnalyzer()

    client = TestClient(app)

    r1 = client.get("/api/repositories/acme/alpha/dependencies")
    assert r1.status_code == 200
    assert analyze_calls == 1

    # Second call served from Redis cache without re-running analyzer
    r2 = client.get("/api/repositories/acme/alpha/dependencies")
    assert r2.status_code == 200
    assert analyze_calls == 1
    assert "(cached)" in r2.json()["message"]

    # After invalidation, analyzer runs again
    cache.invalidate_repository("acme", "alpha")
    r3 = client.get("/api/repositories/acme/alpha/dependencies")
    assert r3.status_code == 200
    assert analyze_calls == 2
