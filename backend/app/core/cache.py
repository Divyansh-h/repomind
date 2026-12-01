import hashlib
import json
from functools import lru_cache
from typing import Any

from fastapi import Depends
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_CACHE_PREFIX = "repomind:v1:repo"


def build_repo_cache_key(owner: str, repo: str, resource: str, suffix: str | None = None) -> str:
    """Build a deterministic, repository-scoped Redis cache key."""
    repo_slug = f"{owner.strip().lower()}/{repo.strip().lower()}"
    if suffix:
        digest = hashlib.sha256(suffix.encode("utf-8")).hexdigest()[:16]
        return f"{_CACHE_PREFIX}:{repo_slug}:{resource}:{digest}"
    return f"{_CACHE_PREFIX}:{repo_slug}:{resource}"


class RedisCacheService:
    """Repository-scoped Redis cache with configurable TTLs and graceful fallback."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        redis_url: str = "redis://localhost:6379/0",
        client: Any | None = None,
    ) -> None:
        self._enabled = enabled
        self._redis_url = redis_url
        self._client = client

    def _get_client(self) -> Any | None:
        if not self._enabled:
            return None
        if self._client is None:
            self._client = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=0.25,
                socket_timeout=0.5,
            )
        return self._client

    def get_json(self, key: str, *, repository_id: str | None = None) -> Any | None:
        """Retrieve a JSON-encoded value from Redis, returning None on miss or error."""
        client = self._get_client()
        if client is None:
            return None

        try:
            raw = client.get(key)
        except (RedisError, OSError) as exc:
            logger.warning(
                "Redis unavailable during cache read; falling back to origin",
                extra={"cache_key": key, "repository_id": repository_id, "error_type": type(exc).__name__},
            )
            return None

        if raw is None:
            logger.info(
                "Cache miss",
                extra={"cache_key": key, "repository_id": repository_id},
            )
            return None

        logger.info(
            "Cache hit",
            extra={"cache_key": key, "repository_id": repository_id},
        )
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    def set_json(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: int,
        repository_id: str | None = None,
    ) -> bool:
        """Store a JSON-encoded value in Redis with an explicit TTL."""
        client = self._get_client()
        if client is None:
            return False

        try:
            payload = json.dumps(value, default=str)
            client.setex(key, ttl_seconds, payload)
            return True
        except (RedisError, OSError, TypeError) as exc:
            logger.warning(
                "Redis unavailable during cache write; continuing without caching",
                extra={"cache_key": key, "repository_id": repository_id, "error_type": type(exc).__name__},
            )
            return False

    def invalidate_repository(self, owner: str, repo: str) -> int:
        """Delete all cached entries scoped to a specific repository."""
        client = self._get_client()
        if client is None:
            return 0

        repo_slug = f"{owner.strip().lower()}/{repo.strip().lower()}"
        pattern = f"{_CACHE_PREFIX}:{repo_slug}:*"
        deleted = 0
        try:
            keys = list(client.scan_iter(match=pattern))
            if keys:
                deleted = int(client.delete(*keys))
            logger.info(
                "Cache invalidated for repository",
                extra={"repository_id": repo_slug, "deleted_keys": deleted},
            )
        except (RedisError, OSError) as exc:
            logger.warning(
                "Redis unavailable during cache invalidation",
                extra={"repository_id": repo_slug, "error_type": type(exc).__name__},
            )
        return deleted


@lru_cache
def _cached_redis_service(enabled: bool, redis_url: str) -> RedisCacheService:
    return RedisCacheService(enabled=enabled, redis_url=redis_url)


def get_cache_service(
    settings: Settings = Depends(get_settings),
) -> RedisCacheService:
    """FastAPI dependency returning the configured RedisCacheService."""
    return _cached_redis_service(settings.REDIS_ENABLED, settings.REDIS_URL)
