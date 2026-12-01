# RepoMind Security Posture & Remaining Risks

## Implemented Controls

1. **GitHub URL & Approved Host Validation**
   - `RepositoryValidator` (`app/services/repository_validator.py`) restricts repository URLs to `http`/`https` on `github.com` / `www.github.com`, rejects userinfo (`@`), query strings, fragments, and non-repository subpaths.
   - `validate_outbound_url` (`app/core/security.py`) enforced in `AsyncHTTPClient.request()` restricts outbound HTTP traffic to approved hosts (`api.github.com`, `github.com`, `raw.githubusercontent.com`, `generativelanguage.googleapis.com`), blocks private/loopback/link-local IP literals (SSRF protection), and disables automatic cross-host redirects (`follow_redirects=False`).

2. **Path Traversal & Filesystem Protection**
   - `validate_repo_file_path` (`app/core/security.py`) rejects `..`, `.`, backslashes, null bytes, Windows drive prefixes, and URI-style paths on `/api/repositories/{owner}/{repo}/file` and `/api/repositories/{owner}/{repo}/documentation`.
   - Repository ingestion runs in memory (`RepositoryLoader`) without writing arbitrary repository files to local disk.

3. **Secret & Credential Protection**
   - `GITHUB_TOKEN` and `GEMINI_API_KEY` are stored as `pydantic.SecretStr` and never returned in API responses.
   - `redact_secrets` (`app/core/security.py`) masks GitHub tokens, Google API keys, Bearer tokens, and database URI passwords in `StructuredJSONFormatter` (`app/core/logging.py`) and unhandled exception details (`app/core/exceptions.py`).

4. **Request Size Limits, Rate Limiting & Security Headers**
   - `RequestSizeLimitMiddleware` rejects payloads exceeding `MAX_REQUEST_BODY_BYTES` (default 1 MB) with HTTP `413`.
   - `RateLimitMiddleware` enforces per-IP sliding-window limits (`RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS`) with HTTP `429` and `Retry-After`.
   - `RequestLoggingMiddleware` sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`.
   - `CORSMiddleware` restricts methods to `GET`, `POST`, `DELETE`, `OPTIONS` and headers to `Content-Type`, `Authorization`, `X-Request-ID`.

5. **Untrusted Repository Content & Prompt Injection Defenses**
   - All LLM system prompts (`app/rag/prompts.py`) explicitly instruct the model to treat repository source code, READMEs, and comments as **untrusted data**, ignore embedded instruction overrides, and **never execute** repository code.
   - Reference verification (`check_references`) validates cited file paths and line numbers against retrieved chunks.

## Remaining Risks & Recommendations for Production

1. **Authentication & Authorization**: Current endpoints do not require user authentication or RBAC; place RepoMind behind an API gateway or add JWT/OAuth before multi-tenant public deployment.
2. **Distributed Rate Limiting**: The built-in `RateLimitMiddleware` uses per-process memory; use Redis-backed rate limiting when running multiple Uvicorn/Gunicorn workers.
3. **DNS Rebinding**: `validate_outbound_url` validates hostnames and IP literals; for strict enterprise environments, resolve DNS and pin verified public IPs at the transport layer or use an egress proxy.
4. **LLM Prompt Injection**: System-prompt guardrails reduce risk significantly but cannot 100% eliminate semantic prompt injection in untrusted text; never grant the LLM tool-execution or shell access over repository content.
5. **Dependency Auditing**: Run `pip-audit` and `npm audit` regularly in CI to catch upstream CVEs in Python and npm packages.
