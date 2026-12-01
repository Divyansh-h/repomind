# RepoMind Containerized Deployment Guide

## 1. Architecture Overview

The Docker Compose stack orchestrates four services:

| Service | Image / Build | Port | Persistent Volume | Health Check |
| --- | --- | --- | --- | --- |
| `postgres` | `postgres:16-alpine` | internal `5432` | `postgres_data` | `pg_isready` |
| `redis` | `redis:7-alpine` | internal `6379` | `redis_data` | `redis-cli ping` |
| `backend` | `./backend/Dockerfile` (`python:3.11-slim`, non-root `repomind`) | `8000` | `chroma_data` (`/app/data/chromadb`) | `GET /health` |
| `frontend` | `./frontend/Dockerfile` (`node:22-alpine` -> `nginxinc/nginx-unprivileged:1.27-alpine`) | `8080` | — | `GET /healthz` |

> Background repository ingestion runs via FastAPI's built-in `asyncio` `BackgroundIngestionManager`, so no separate Celery worker container is required.

## 2. Environment Setup

Copy `.env.example` to `.env` at the repository root and set required secrets (`POSTGRES_PASSWORD`, `GEMINI_API_KEY`, and optionally `GITHUB_TOKEN`):

```bash
cp .env.example .env
```

Secrets are injected at runtime via `.env` and are never baked into Docker images.

## 3. Production Startup

Build and start all services in detached mode:

```bash
docker compose up -d --build
```

- `backend` waits for `postgres` and `redis` to pass health checks, runs `alembic upgrade head`, and launches `uvicorn`.
- `frontend` waits for `backend` to pass `GET /health`, serves the built Vite SPA on port `8080`, and proxies `/api/*` requests directly to `http://backend:8000/api/*` (with buffering disabled for SSE streaming).

Verify service health:

```bash
docker compose ps
curl http://localhost:8000/health
curl http://localhost:8080/healthz
```

## 4. Development Override

For local development with live code reload (`uvicorn --reload` + Vite HMR on port `5173`) and exposed database ports (`5432`, `6379`):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```
