# SECURITY_AND_COMPLIANCE.md — Secrets, RBAC, Sanitization & Integrity

ULTRON enforces defense-in-depth across credentials, API authentication, role-based access control, untrusted input sanitization, and artifact integrity (`packages/security`, `packages/common/redaction.py`).

---

## 1. Secret Management & Log/Response Redaction

- **Environment Variables Only:** Credentials (`ULTRON_JWT_SECRET`, `OANDA_API_TOKEN`, `OANDA_ACCOUNT_ID`, `MT5_BRIDGE_TOKEN`, `MT5_BRIDGE_HMAC_SECRET`, `FRED_API_KEY`, `ULTRON_LLM_API_KEY`) are loaded strictly from `.env` / process environment (`UltronSettings`), never hardcoded in source or YAML configs.
- **Lab Credential Exclusion:** `apps/lab` (`LabRunner`), `apps/research-dashboard`, and the `lab` service in `infrastructure/docker-compose.yml` never receive broker credentials.
- **Automatic Redaction (`packages/common/redaction.py` & `packages/observability/logging.py`):**
  - `SecretRedactingFilter` and `_redact_structlog_event` scrub sensitive keys (`api_key`, `api_token`, `password`, `secret`, `token`, `authorization`, `jwt`, `private_key`, `hmac_secret`) from structured JSON logs.
  - `redact_text()` scrubs bearer tokens, `sk-*` API keys, and query credentials from every FastAPI `HTTPException`, `UltronError`, unhandled `500` response, and external broker exception message before returning or logging.

---

## 2. Authentication & 4-Role RBAC Matrix (`packages/security`)

### 2.1 Password Hashing & Session Tokens
- **Password Storage (`passwords.py`):** PBKDF2-HMAC-SHA256 with random salt (`hash_password()`, `verify_password()`).
- **JWT Sessions (`tokens.py`):** HS256 JWT (`SessionClaims`) carrying `sub`, `user_id`, `role`, and unique `jti`. Active and revoked `jti` entries are tracked in `user_sessions` (`POST /api/v1/auth/logout` revokes `jti` immediately).

### 2.2 Role-Based Access Control (`rbac.py`)

| Role | `ROLE_RANK` | Permitted Operations (`Permission`) |
|---|---|---|
| `VIEWER` | 1 | `READ_MARKET`, `READ_REPORTS` (read-only telemetry, charts, intelligence, exports). |
| `RESEARCHER` | 2 | `VIEWER` + `RUN_BACKTEST`, `RUN_EXPERIMENT`, `PROPOSE_STRATEGY` (`DRAFT` → `PENDING_APPROVAL` registry moves). |
| `OPERATOR` | 3 | `RESEARCHER` + `OPERATE_PAPER_REPLAY`, `SUBMIT_ORDER` (manual/paper/semi-auto), `TOGGLE_KILL_SWITCH`, `APPROVE_STRATEGY` (`PENDING_APPROVAL` → `APPROVED` / `REJECTED`). |
| `ADMIN` | 4 | Full permissions: `PROMOTE_LIVE_CHAMPION`, `ENABLE_LIVE_AUTOMATIC`, `MANAGE_USERS`, `MANAGE_BACKUPS`, strategy rollback/deprecation. |

---

## 3. API Hardening, Input Sanitization & Prompt-Injection Defense

- **Restricted CORS (`cors.py`):** `ULTRON_CORS_ORIGINS` restricts cross-origin access explicitly to configured frontend origins (`http://localhost:5173,http://localhost:5174` by default; no wildcard `*` with credentials).
- **Rate Limiting (`rate_limit.py`):** `SlidingWindowRateLimiter` enforces `180` requests per `60s` per client IP on API endpoints (exempting `/api/v1/health/live`, `/api/v1/health/ready`, and `/metrics`), returning HTTP `429`.
- **Identifier & Input Validation (`sanitization.py`):** `validate_safe_identifier()` rejects path traversal and control characters in dataset/strategy/order IDs; Pydantic v2 strict validation guards all request payloads.
- **Untrusted News/LLM Sanitization (`strip_prompt_injection`):** Strips instruction-override markers (`ignore previous instructions`, `<|im_start|>`, role-hijack tags) and enforces `max_length` bounds before any external text enters `packages/ai`.

---

## 4. Artifact Integrity & Isolated Experimental Execution

- **SHA-256 Verification (`integrity.py`, `registry.py`, `backup.py`):** Dataset manifests, immutable `StrategyVersion` configs (`compute_config_sha256`), and backup archives are verified with `SHA-256` + constant-time `hmac.compare_digest`.
- **Subprocess Research Sandbox (`apps/lab` / `experiments.py`):** Backtests, Optuna sweeps, and self-improvement cycles execute in isolated subprocesses with `timeout_seconds` (`300s`) and `max_memory_mb` (`2048 MB`) bounds.
