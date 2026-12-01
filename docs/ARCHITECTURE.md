# RepoMind System Architecture

## 1. Backend Architecture (`backend/app/`)

- **API Layer (`app/api/routes/`)**:
  - `health.py`: Liveness (`/health`) and dependency readiness (`/health/ready`) endpoints.
  - `repositories.py`: Validation, metadata, tree, file content, synchronous/background ingestion, architecture, bugs, dependencies, and documentation endpoints.
  - `jobs.py`: Background ingestion job status polling (`GET /api/jobs/{job_id}`) and retry (`POST /api/jobs/{job_id}/retry`).
  - `chat.py`: Non-streaming (`POST /api/chat`) and SSE streaming (`POST /api/chat/stream`) LangGraph endpoints.
- **Core Infrastructure (`app/core/`)**:
  - `config.py`: Centralized `Settings` via `pydantic-settings`.
  - `security.py`: Outbound SSRF allowlist (`validate_outbound_url`), POSIX repository path validation (`validate_repo_file_path`), and secret redaction (`redact_secrets`).
  - `middleware.py`: `RequestLoggingMiddleware` (with `X-Request-ID` and security headers), `RequestSizeLimitMiddleware` (`413`), and `RateLimitMiddleware` (`429`).
  - `cache.py`: Repository-scoped `RedisCacheService` with configurable TTLs, re-index invalidation, and graceful fallback.
  - `http_client.py`: Shared `AsyncHTTPClient` with SSRF validation, timeouts, retries, and rate-limit backoff.
- **Database Layer (`app/db/` + `alembic/`)**:
  - PostgreSQL + SQLAlchemy 2.0 ORM (`Repository`, `IngestionJob`, `Conversation`, `ChatMessage`, `AnalysisHistory`) with UUID PKs, indexes, and `ON DELETE CASCADE` foreign keys.
  - Alembic migrations (`alembic/versions/0001_initial_schema.py`).
- **RAG & Agents (`app/rag/` + `app/agents/`)**:
  - `CodeChunker` + `structure_parser`: AST/regex-assisted code-aware chunking (`900/150`).
  - `VectorStoreService`: Isolated per-repository ChromaDB collections (`repomind_{owner}_{repo}_{hash}`).
  - `CodeRetriever` + `HybridSearchRanker`: Semantic + BM25/TF-IDF + exact identifier + file-path/symbol boosting with per-file diversity deduplication.
  - `build_repomind_graph`: LangGraph `StateGraph` routing `classify_query` -> 6 specialized nodes -> `check_references` -> `generate_response`.

## 2. Frontend Architecture (`frontend/src/`)

- **State Management (`src/store/useRepoStore.ts`)**: Zustand store managing analyzed repositories, active repository context, multi-conversation chat state, SSE streaming abort controls, and background ingestion job polling.
- **API Service Layer (`src/services/`)**: `repositoryApi.ts` and `chatApi.ts` (`fetch` + `ReadableStream` SSE parser).
- **Pages (`src/pages/`)**: `LandingPage`, `DashboardPage`, `ExplorerPage`, `ChatPage`, `ArchitecturePage`, `BugAnalysisPage`, `DependencyAnalysisPage`, `DocumentationPage`, and `HistoryPage`.
