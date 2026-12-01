# RepoMind Public Deployment Strategy

## 1. Recommended Production Architecture

| Layer | Recommended Provider | Configuration |
| --- | --- | --- |
| **Frontend** | Vercel | Root: `frontend`, `vercel.json` SPA rewrites + security headers, `VITE_API_BASE_URL` |
| **Backend API** | Render or Railway | Root: `backend`, `render.yaml` (`uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`) |
| **PostgreSQL** | Managed PostgreSQL (Render / Neon / Supabase) | `DATABASE_URL=postgresql+psycopg://...` |
| **Redis** | Managed Redis (Render / Upstash) | `REDIS_URL=redis://...` or `rediss://...`, `REDIS_ENABLED=true` |
| **Vector Store** | Persistent Disk or Hosted Vector DB | Render Persistent Disk (`/var/data/chromadb`) or Chroma Cloud / Qdrant / `pgvector` |

---

## 2. Backend Deployment — Google Cloud Run (Recommended for Auto-Scaling & Scale-to-Zero)

[Dockerfile](file:///Users/divyansh/code/Projects/repomind/backend/Dockerfile) binds dynamically to `${PORT:-8000}` so the same container image runs on Docker Compose (`8000`) and Google Cloud Run (`8080`).

1. **Prerequisites**: Install and authenticate the Google Cloud CLI (`gcloud auth login && gcloud config set project <PROJECT_ID>`), and store secrets in Secret Manager (`GEMINI_API_KEY`, `GITHUB_TOKEN`, `DATABASE_URL`, `REDIS_URL`).
2. **Deploy from source with auto-scaling and scale-to-zero**:
   ```bash
   gcloud run deploy repomind-api \
     --source ./backend \
     --region us-central1 \
     --allow-unauthenticated \
     --port 8080 \
     --min-instances 0 \
     --max-instances 10 \
     --concurrency 40 \
     --cpu 1 \
     --memory 1Gi \
     --timeout 300 \
     --cpu-boost \
     --set-env-vars "APP_ENV=production,DEBUG=false,REDIS_ENABLED=true,CORS_ORIGINS=[\"https://your-app.vercel.app\"]" \
     --set-secrets "GEMINI_API_KEY=GEMINI_API_KEY:latest,GITHUB_TOKEN=GITHUB_TOKEN:latest,DATABASE_URL=DATABASE_URL:latest,REDIS_URL=REDIS_URL:latest"
   ```
3. **Cloud Run Notes**:
   - **Scale-to-zero (`--min-instances 0`)**: Instances scale down to 0 when idle and cold-start on the next request (`--cpu-boost` speeds up startup).
   - **Ephemeral filesystem**: Cloud Run wipes local container disk on scale-to-zero. Mount a Cloud Storage FUSE volume at `/app/data/chromadb` or point `VectorStoreService` to a hosted vector DB (`CHROMA_HOST`/`CHROMA_PORT` or `pgvector`).
   - **Background ingestion**: If running `BackgroundIngestionManager` in-process, add `--no-cpu-throttling` or move ingestion to Cloud Tasks / Celery + Redis so work is not throttled after the HTTP `202` response returns.

---

## 3. Backend Deployment (Alternative: Render / Railway)

1. Connect the repository and use [render.yaml](file:///Users/divyansh/code/Projects/repomind/render.yaml) (or configure an equivalent service on Railway).
2. Set required environment variables in the provider's secret manager:
   - `APP_ENV=production`
   - `DEBUG=false`
   - `DATABASE_URL` (from Managed PostgreSQL; ensure `postgresql+psycopg://` scheme if using psycopg3)
   - `REDIS_URL` (from Managed Redis) and `REDIS_ENABLED=true`
   - `CORS_ORIGINS=["https://your-app.vercel.app"]`
   - `GEMINI_API_KEY=<secret>`
   - `GITHUB_TOKEN=<secret>` (recommended to avoid GitHub's 60 req/hr unauthenticated limit)
   - `CHROMA_PERSIST_DIRECTORY=/var/data/chromadb`
3. **Database Migrations**: `preDeployCommand: alembic upgrade head` runs schema migrations automatically before the new release serves traffic.
4. **Health Checks**:
   - Liveness: `GET /health` (fast `200 OK` check used by Render/Railway `healthCheckPath`)
   - Readiness: `GET /health/ready` (verifies PostgreSQL `SELECT 1` and Redis `PING` without leaking credentials).

---

## 3. Frontend Deployment (Vercel)

1. Import the repository into Vercel with **Root Directory** set to `frontend`.
2. Set environment variable in Vercel:
   - `VITE_API_BASE_URL=https://<your-backend-domain>`
3. [vercel.json](file:///Users/divyansh/code/Projects/repomind/frontend/vercel.json) handles React Router SPA fallback rewrites (`/(.*) -> /index.html`) and sets `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy`.
4. Ensure the backend `CORS_ORIGINS` includes your exact Vercel production domain (and preview domains if needed).

---

## 4. GitHub Actions CI

[ci.yml](file:///Users/divyansh/code/Projects/repomind/.github/workflows/ci.yml) runs automatically on every pull request and push to `main`/`master`:
- **Backend**: `ruff check app tests` + `pytest tests/ --cov=app --cov-report=term-missing`
- **Frontend**: `npm run typecheck` + `npm test` + `npm run build`
- **Secret Hygiene**: CI runs offline with mocked external APIs and never prints or echoes `GEMINI_API_KEY`, `GITHUB_TOKEN`, or `DATABASE_URL`.

---

## 5. Deployment-Specific Limitations & Caveats

1. **Ephemeral Container Filesystems**: Standard container hosts (Render free tier, Railway without a volume, Fly ephemeral rootfs) wipe local disk on every deploy/restart. **Do not rely on local Docker volumes or container disks for ChromaDB unless a managed Persistent Disk is attached**—otherwise indexed repositories must be re-indexed after each deploy, or you should switch `VectorStoreService` to hosted Chroma (`CHROMA_HOST`/`CHROMA_PORT`) or `pgvector`.
2. **Single-Worker Background Jobs & Rate Limiting**: `BackgroundIngestionManager` and `RateLimitMiddleware` store state in process memory. Keep `--workers 1` on a single instance, or move job state to Redis/Celery and rate limiting to Redis before scaling horizontally.
3. **Cold Starts & Streaming Timeouts**: Free-tier PaaS instances sleep after inactivity (15–30s cold start) and some proxies buffer or time out long SSE streams; ensure SSE endpoints (`/api/chat/stream`) are served without response buffering.
