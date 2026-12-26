# DEPLOYMENT_AND_OPERATIONS.md — Local, Docker, Backup & Recovery Runbook

This guide covers local Windows/Linux offline operation, containerized deployment (`infrastructure/docker-compose.yml`), graceful shutdown, and SHA-256 verified backup/restore procedures.

---

## 1. Local Zero-Docker Deployment (Default Offline Workflow)

ULTRON runs completely offline on Python 3.12+ and Node 24+ using SQLite WAL (`data/ultron_core.db`, `data/ultron_lab.db`), DuckDB/Parquet, and in-memory cache/pubsub:

```powershell
# 1. Configure environment
Copy-Item .env.example .env

# 2. Setup venv, install editable package, run Alembic migrations, seed fixtures
python -m venv .venv --system-site-packages
.\.venv\Scripts\python.exe scripts/ultron_cli.py setup

# 3. Start backend API (FastAPI + WebSockets on :8000)
.\.venv\Scripts\python.exe scripts/ultron_cli.py dev --host 127.0.0.1 --port 8000

# 4. Start Command Center (:5173) and Research Dashboard (:5174) in separate shells (requires registry access or pre-cached npm packages)
cd apps\command-center; npm install; npm run dev
cd apps\research-dashboard; npm install; npm run dev
```

> **Offline / Sandboxed Environment Disclosure:** `npm install` / `package-lock.json` generation / `node_modules` installation / Playwright browser downloads are `BLOCKED` in the offline/sandboxed environment (`403 Forbidden` on `registry.npmjs.org`). Run `npm install` in a networked environment (or against an internal npm registry mirror) to generate `package-lock.json` and `node_modules` before running `npm ci` or `npm run dev`.

Or use the convenience wrappers in `scripts/setup.ps1` / `scripts/setup.sh` and `scripts/dev.ps1` / `scripts/dev.sh`.

---

## 2. Docker Compose Stack (`infrastructure/`)

> **Local Host Disclosure:** `docker` is not installed on the current development host, so Docker Compose execution is `BLOCKED` locally. All Dockerfiles and Compose manifests are present and valid for Linux/Docker hosts.

`infrastructure/docker-compose.yml` defines 9 isolated services:
- **`postgres`** (`timescale/timescaledb:latest-pg16`) — Executes `infrastructure/postgres/init-roles.sql` to create separate `ultron_core` (`core_role`) and `ultron_lab` (`lab_role`) databases/roles.
- **`redis`** (`redis:7-alpine`) — Cache & WebSocket pub/sub backend (`ULTRON_CACHE_BACKEND=redis`).
- **`api`** (`Dockerfile.api`, port `8000`) — FastAPI + WebSocket gateway.
- **`core`** (`Dockerfile.core`) — `ULTRON_MODE=PAPER`, `ULTRON_ENABLE_LIVE_AUTOMATIC=false`.
- **`lab`** (`Dockerfile.lab`) — `ULTRON_MODE=RESEARCH`, zero broker credentials mounted.
- **`command-center`** (`Dockerfile.web`, `APP_DIR=apps/command-center`, port `5173`).
- **`research-dashboard`** (`Dockerfile.web`, `APP_DIR=apps/research-dashboard`, port `5174`).
- **`prometheus`** (`prom/prometheus:v2.55.0`, port `9090`) & **`grafana`** (`grafana/grafana:11.3.0`, port `3000`).

```bash
docker compose -f infrastructure/docker-compose.yml up -d --build
```

---

## 3. Graceful Shutdown & Crash Recovery

- **Graceful Shutdown (`CoreRuntime.shutdown()` & FastAPI lifespan):**
  - On `SIGINT` / `SIGTERM`, `CoreRuntime` stops accepting new bar cycles, drains in-flight ticks/signals, cancels unsent `CREATED`/`VALIDATED` intents, persists WAL/DuckDB buffers, and logs a `ShutdownSummary`—never leaving silent `SUBMITTED` orders untracked.
- **Startup Recovery (`ExecutionEngine.recover_on_startup()`):**
  - Queries every in-flight order (`PERSISTED_INTENT`, `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `UNKNOWN_OUTCOME`) against the broker adapter by `client_order_id` before any new trading resumes.

---

## 4. Backup & Disaster Recovery (`packages/storage/backup.py`)

ULTRON provides atomic SQLite `.backup()` + registry manifest archiving with SHA-256 verification:

```powershell
# Create verified snapshot archive in data/backups/
.\.venv\Scripts\python.exe scripts/ultron_cli.py backup --output-dir data/backups

# Verify SHA-256 checksum and restore Core DB, Lab DB, and data/registry/
.\.venv\Scripts\python.exe scripts/ultron_cli.py restore data/backups/<snapshot>.tar.gz --sha256 <expected_sha256>
```

For PostgreSQL production deployments, pair `pg_dump` (per `ultron_core` and `ultron_lab` databases) with snapshot backups of `data/registry/` and `data/fixtures/`.
