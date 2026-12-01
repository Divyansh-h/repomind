# RepoMind Redis Caching Strategy

## 1. What Is Cached (and What Is Not)

RepoMind caches **deterministic, repository-scoped** responses in Redis (`app/core/cache.py`):

| Resource | Endpoint | Key Pattern | Default TTL |
| --- | --- | --- | --- |
| Repository Metadata | `GET /api/repositories/{owner}/{repo}` | `repomind:v1:repo:{owner}/{repo}:metadata` | `300s` (`CACHE_TTL_METADATA_SECONDS`) |
| Repository File Tree | `GET /api/repositories/{owner}/{repo}/tree` | `repomind:v1:repo:{owner}/{repo}:tree` | `300s` (`CACHE_TTL_TREE_SECONDS`) |
| Source File Content | `GET /api/repositories/{owner}/{repo}/file` | `repomind:v1:repo:{owner}/{repo}:file:{sha256(branch:path)}` | `300s` (`CACHE_TTL_FILE_SECONDS`) |
| Dependency Analysis | `GET /api/repositories/{owner}/{repo}/dependencies` | `repomind:v1:repo:{owner}/{repo}:dependencies` | `600s` (`CACHE_TTL_DEPENDENCIES_SECONDS`) |

**Intentionally Not Cached**:
- Interactive AI chat (`POST /api/chat`, `POST /api/chat/stream`), LLM bug analysis, and LLM documentation generation are **not** cached blindly so responses stay fresh and context-sensitive.
- Secrets, GitHub tokens, API keys, and request headers are never written to Redis.

## 2. Isolation, Invalidation & Resilience

- **Repository Isolation**: Every key is prefixed with the normalized lowercase `owner/repo` identifier so repositories never share cached entries.
- **Invalidation on Re-Index**: `RepositoryIngestionService.ingest_and_index(...)` calls `cache_service.invalidate_repository(owner, repo)` to purge stale metadata, trees, file previews, and dependency reports whenever a repository is re-indexed.
- **Graceful Fallback**: If `REDIS_ENABLED=False` or Redis raises `RedisError`/`OSError`, `RedisCacheService` logs a warning and falls back directly to the origin handler without failing API requests.
- **Observability**: Cache hits, misses, and invalidations are logged as structured JSON events via `app/core/logging.py`.

## 3. Expected Performance Benefits

- Eliminates repeated GitHub REST API round-trips (`~150–600 ms` per request) when navigating between Dashboard, File Explorer, and History, while preserving GitHub API rate-limit quota.
- Eliminates repeated manifest parsing and vector-store scans on `GET /api/repositories/{owner}/{repo}/dependencies`.
