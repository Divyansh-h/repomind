# RepoMind – AI GitHub Repository Analyst

**RepoMind** is a full-stack AI-powered developer intelligence platform that ingests public GitHub repositories, builds code-aware vector indexes in ChromaDB, and routes engineering questions through a multi-agent **LangGraph** workflow backed by **Google Gemini**, **FastAPI**, **PostgreSQL**, **Redis**, and **React + TypeScript**.

---

## Features

- **GitHub Repository Ingestion & Background Indexing**: URL validation, tree extraction, intelligent file filtering, concurrent in-memory file loading, and non-blocking background ingestion jobs (`POST /api/repositories/ingest`, `GET /api/jobs/{job_id}`).
- **Code-Aware RAG Pipeline**: Structural AST/syntax-aware chunking (`900/150` chars), Gemini embeddings, per-repository ChromaDB isolation, and hybrid retrieval (semantic + BM25/TF-IDF + exact identifier + file-path/symbol boosting).
- **LangGraph Multi-Agent Orchestration**: Query classification and conditional routing across 6 specialized workflows (`CODE_QA`, `ARCHITECTURE`, `BUG_ANALYSIS`, `DEPENDENCY_ANALYSIS`, `DOCUMENTATION`, `GENERAL`) with automated citation verification (`check_references`) and bounded revision loops.
- **Streaming AI Chat**: Server-Sent Events (`POST /api/chat/stream`) with `ReadableStream` incremental rendering, Markdown + Shiki syntax highlighting, copy-code buttons, clickable file citations, and multi-conversation support.
- **Interactive Architecture Visualization**: React Flow component dependency diagrams with clickable nodes linking directly to source files.
- **Static Bug & Dependency Analysis**: Severity-filtered findings distinguishing `confirmed` issues from `possible_risk` items, plus categorized dependency extraction across `package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `pom.xml`, and `Cargo.toml`.
- **Developer Documentation Generator**: Generates structured Markdown documentation for selected files, functions, or classes with copy-to-clipboard and source references.
- **Security & Performance**: SSRF host allowlist, path-traversal protection, secret redaction in JSON logs, request-size limits, per-IP rate limiting, prompt-injection guardrails, and Redis caching with automatic invalidation on re-index.

---

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Vite 6, Tailwind CSS v4, Zustand, React Router, `@xyflow/react` (React Flow), Shiki, `react-markdown`, Lucide Icons |
| **Backend** | Python 3.11, FastAPI, Pydantic v2, HTTPX, SQLAlchemy 2.0, Alembic |
| **AI & RAG** | LangChain, LangGraph, Google Gemini (`gemini-2.5-flash` & `text-embedding-004`), ChromaDB |
| **Data & Caching** | PostgreSQL 16 (structured metadata, jobs, conversations, analysis history), Redis 7 (deterministic response caching) |
| **Testing & CI** | Pytest + `pytest-cov`, Vitest + React Testing Library + `@vitest/coverage-v8`, Ruff, GitHub Actions |
| **Deployment** | Docker, Docker Compose, Nginx, Vercel (frontend), Render (backend + managed Postgres/Redis) |

---

## Architecture Diagram

```mermaid
flowchart LR
    U["Developer Browser (React + Vite)"] -->|REST & SSE| FE["Nginx / Vercel SPA"]
    FE -->|/api/*| API["FastAPI Backend"]
    API -->|"Structured Data"| PG["PostgreSQL (SQLAlchemy + Alembic)"]
    API -->|"Deterministic Cache"| RD["Redis"]
    API -->|"Vector Search"| CH["ChromaDB (Per-Repo Collections)"]
    API -->|"Ingestion & Analysis"| LG["LangGraph Multi-Agent Workflow"]
    LG -->|"Embeddings & Reasoning"| GM["Google Gemini API"]
    API -->|"Metadata & Source Fetch"| GH["GitHub REST API"]
```

---

## LangGraph Workflow

```mermaid
flowchart TD
    START([START]) --> C["classify_query"]
    C -->|CODE_QA| QA["code_qa_node"]
    C -->|ARCHITECTURE| AR["architecture_node"]
    C -->|BUG_ANALYSIS| BG["bug_analysis_node"]
    C -->|DEPENDENCY_ANALYSIS| DP["dependency_analysis_node"]
    C -->|DOCUMENTATION| DC["documentation_node"]
    C -->|GENERAL| GN["general_node"]
    QA --> VR["check_references"]
    AR --> VR
    BG --> VR
    DP --> VR
    DC --> VR
    GN --> VR
    VR -->|"needs_revision (<= max)"| C
    VR -->|verified / fallback| GR["generate_response"]
    GR --> END([END])
```

- Every specialized node grounds its response in retrieved repository chunks or extracted manifest data.
- `check_references` validates cited file paths, line ranges, and retrieved chunk IDs, preventing fabricated source citations.

---

## RAG Pipeline

```mermaid
flowchart LR
    F["Filtered Source Files"] --> CH["CodeChunker (900 chars, 150 overlap)"]
    CH --> EM["EmbeddingService (Gemini)"]
    EM --> VS["ChromaDB Collection (repomind_owner_repo)"]
    Q["User Query"] --> RET["CodeRetriever (Hybrid Search)"]
    VS --> RET
    RET -->|"Semantic + BM25 + Identifier + Path/Symbol Boost + Dedup"| CTX["Grouped Context Builder"]
    CTX --> LLM["Gemini Analysis + Citation Verification"]
```

- See [docs/RAG_EVALUATION.md](docs/RAG_EVALUATION.md) for the 32-question golden evaluation benchmark (`Recall@4 = 1.0000`, `MRR = 1.0000`, `Citation Accuracy = 1.0000`).

---

## Installation Instructions

### Prerequisites
- Python **3.11+**
- Node.js **20+** and npm
- PostgreSQL 16 & Redis 7 (optional for local unit tests; required for full persistence/caching)

### Backend Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### Frontend Setup

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173` in your browser.

---

## Environment Variables

See [.env.example](.env.example) and [frontend/.env.production.example](frontend/.env.production.example):

| Variable | Description | Default |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL SQLAlchemy connection URL | `postgresql+psycopg://postgres:postgres@localhost:5432/repomind` |
| `REDIS_URL` | Redis connection URL | `redis://localhost:6379/0` |
| `REDIS_ENABLED` | Enable/disable Redis caching | `true` |
| `CHROMA_PERSIST_DIRECTORY` | Local ChromaDB storage directory | `./data/chromadb` |
| `GEMINI_API_KEY` | Google Gemini API key | `None` |
| `GITHUB_TOKEN` | GitHub PAT (recommended for higher rate limits) | `None` |
| `CORS_ORIGINS` | Allowed frontend origins JSON array | `["http://localhost:5173","http://127.0.0.1:5173"]` |
| `MAX_REQUEST_BODY_BYTES` | Maximum HTTP request payload size | `1048576` |
| `RATE_LIMIT_ENABLED` | Enable per-IP API rate limiting | `true` |
| `VITE_API_BASE_URL` | Frontend API base URL (`""` for Nginx proxy) | `http://localhost:8000` |

---

## API Documentation

Interactive OpenAPI docs are served at `/docs` (Swagger UI) and `/redoc`.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` & `/health/ready` | Liveness and PostgreSQL/Redis readiness checks |
| `POST` | `/api/repositories/validate` | Validate and normalize a GitHub repository URL |
| `POST` | `/api/repositories/analyze` | Extract metadata, tree, and filtered files |
| `POST` | `/api/repositories/index` | Synchronous extraction, chunking, and ChromaDB indexing |
| `POST` | `/api/repositories/ingest` | Queue non-blocking background ingestion job (`202 Accepted`) |
| `GET` | `/api/jobs/{job_id}` & `POST /api/jobs/{job_id}/retry` | Poll background job progress or retry failed jobs |
| `GET` | `/api/repositories/{owner}/{repo}` | Cached GitHub repository metadata |
| `GET` | `/api/repositories/{owner}/{repo}/tree` | Cached recursive repository file tree |
| `GET` | `/api/repositories/{owner}/{repo}/file` | Path-validated source file content retrieval |
| `GET` | `/api/repositories/{owner}/{repo}/architecture` | LangGraph architecture analysis report |
| `GET` | `/api/repositories/{owner}/{repo}/bugs` | Static AI-assisted bug & risk analysis |
| `GET` | `/api/repositories/{owner}/{repo}/dependencies` | Cached manifest dependency analysis |
| `POST` | `/api/repositories/{owner}/{repo}/documentation` | Generate Markdown documentation for a file/symbol |
| `POST` | `/api/chat` & `POST /api/chat/stream` | Non-streaming and SSE streaming LangGraph chat |

---

## Screenshots

> Add captured UI screenshots under `docs/screenshots/` for your portfolio showcase:
> - **Landing Page**: Hero repository URL submission & feature overview (`/`)
> - **Repository Dashboard**: Metadata, language distribution, structure & vector index progress (`/dashboard`)
> - **VS Code-Style File Explorer**: Hierarchical tree & Shiki syntax highlighting (`/explorer`)
> - **Streaming AI Chat**: Multi-conversation Markdown chat with clickable citations (`/chat`)
> - **Architecture Diagram**: Interactive React Flow component dependency graph (`/architecture`)

---

## Testing Instructions

### Backend (Pytest + Coverage)

```bash
cd backend
.venv/bin/pytest tests/ --cov=app --cov-report=term-missing
```

### Frontend (Typecheck + Vitest + Coverage + Build)

```bash
cd frontend
npm run typecheck
npm run test:coverage
npm run build
```

---

## Deployment Instructions

- **Containerized (Docker Compose)**: See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for `docker-compose.yml` (production) and `docker-compose.dev.yml` (development).
- **Public Cloud (Vercel + Render + Managed Postgres/Redis)**: See [docs/PUBLIC_DEPLOYMENT.md](docs/PUBLIC_DEPLOYMENT.md), [render.yaml](render.yaml), and [frontend/vercel.json](frontend/vercel.json).
- **Security & Caching**: See [docs/SECURITY.md](docs/SECURITY.md) and [docs/CACHING.md](docs/CACHING.md).
