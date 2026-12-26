# TESTING_AND_VERIFICATION.md — Test Architecture, Failure Drills & Verification Gates

ULTRON uses a multi-layered verification suite spanning static AST boundary analysis, unit tests, Hypothesis property-based tests, integration tests, failure-scenario drills, frontend Vitest suites, and end-to-end tests.

---

## 1. Test Suite Layout (`tests/` & `apps/*/src/test/`)

| Layer | Location | Scope & Key Invariants Verified |
|---|---|---|
| **Static AST Boundary & Exclusion** | `tests/boundary/test_boundaries.py` | Enforces all 10 import/isolation rules (`common`, `universe`, `risk` vs `ai`, `ai`/`strategies` vs `execution`, `lab` vs `core`, live adapters isolated in `adapters/`/`mt5_bridge/`, zero excluded tokens in runtime/config/script/UI paths). |
| **Unit Tests** | `tests/unit/test_m1_*.py` .. `test_m6_*.py` | Indicators, market structure, `XAUUSD`/FX specs & conversion, 10-regime hysteresis, 17 AI agents & `EvidenceStore`, 10 strategies & arbitration, tick-value sizing, prohibited practices, 14-state `OrderStateMachine`, simulator (`SL_FIRST`, swaps, DSR, PBO), 6-layer self-improvement, 12-state registry, `OperatingModeStateMachine`, CLI. |
| **Property Tests (Hypothesis)** | `tests/property/test_m1_invariants.py`, `test_m2_m5_invariants.py` | Risk budget bounds, `SignalAction` ↔ `SignalStatus` pairing invariants, invalid/stale-data rejection, prohibited-practice vetoes, duplicate `client_order_id` idempotency, zero future-data leakage (indicators, pivots, point-in-time macro revisions), universe closed-scope rejection. |
| **Integration Tests** | `tests/integration/test_m2_m5_integration.py`, `test_m6_api_and_ws.py` | End-to-end ingestion → intelligence → strategy → risk → DB persistence → simulated/paper execution → backtest → registry approval/rollback → FastAPI `/api/v1/*` & `/ws/*`. |
| **Failure-Scenario Tests** | `tests/failure/test_failures.py` | Feed disconnects, missing/duplicate/stale candles, network timeouts, malformed broker payloads, DB interruptions, AI provider failures (verifying `RiskEngine` stays active), excessive spread/volatility, partial fills, `UNKNOWN_OUTCOME` → `RECONCILIATION_REQUIRED` restart recovery, clock/DST discrepancies. |
| **End-to-End Platform** | `tests/e2e/test_e2e_platform.py` | Deterministic replay + paper trading with local fixtures and `MockDeterministicAdapter`, verifying `LIVE_AUTOMATIC` remains disabled by default. |
| **Frontend Tests** | `apps/command-center/src/test/CommandCenter.test.tsx`, `apps/research-dashboard/src/test/ResearchDashboard.test.tsx` | Vitest + Testing Library coverage for routing across all 12 + 21 pages, charts, filters, forms, backtest creation, exports, error/empty/loading states, risk controls (`BLOCKED` from live execution in the offline/sandboxed environment where `npm install` / `package-lock.json` / `node_modules` return `403 Forbidden` on `registry.npmjs.org`). |
| **Browser E2E Specs** | `apps/command-center/e2e/`, `apps/research-dashboard/e2e/` | Playwright UI specs (`BLOCKED` offline when `node_modules` and Chromium binary downloads are unavailable due to `403 Forbidden` on `registry.npmjs.org`; `scripts/verify.py` reports `SKIPPED` when absent). |

---

## 2. Canonical Verification Commands

```powershell
# Backend lint & static typecheck
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy packages apps

# Full backend pytest with branch coverage
.\.venv\Scripts\python.exe -m pytest --cov=packages --cov=apps --cov-report=term-missing

# Unified offline verification script (lint, mypy, boundary, CLI replay/paper/lab smoke, frontends, Playwright check)
.\.venv\Scripts\python.exe scripts/verify.py

# Frontend checks (per dashboard; requires node_modules from npm install / registry access — BLOCKED offline with 403 Forbidden)
cd apps\command-center; npm ci; npm run typecheck; npm run test; npm run build
cd apps\research-dashboard; npm ci; npm run typecheck; npm run test; npm run build
```

---

## 3. Continuous Integration (`.github/workflows/ci.yml`)

GitHub Actions executes two parallel jobs on push/PR to `main`/`master`:
1. **`backend`:** Installs editable package with `[dev]` on Python 3.12, runs `ruff check .`, `mypy packages apps`, `alembic upgrade head`, `python scripts/seed_fixtures.py`, `pytest --cov=packages --cov=apps --cov-report=term-missing`, and `ultron replay` / `ultron paper` / `ultron lab` smoke runs.
2. **`frontend`:** Matrix across `apps/command-center` and `apps/research-dashboard` on Node 24 running `npm ci`, `npm run typecheck`, `npm run test`, and `npm run build`.
