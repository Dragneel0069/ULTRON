# ROADMAP.md — ULTRON Development & Operational Roadmap

This roadmap documents the sequential delivery phases of ULTRON (`M1`–`M9`) and post-delivery operational hardening milestones before any controlled live deployment can ever be considered.

---

## 1. Completed & Active Build Phases (M1–M9)

| Phase | Milestone | Key Deliverables | Current Status |
|---|---|---|---|
| **M1** | Foundation, Universe, Storage, Security & Observability | `packages/common`, `packages/universe`, `packages/storage`, `packages/observability`, `packages/security`, Alembic `0001_initial_schema.py`, `configs/*.yaml`, deterministic fixture & replay seeding (`scripts/seed_fixtures.py`) | `IMPLEMENTED` |
| **M2** | Market Data, Quantitative Intelligence & 10-Regime Engine | `packages/market_data` (CSV/Parquet/Replay + fail-closed external adapters + quality + reconnect), `packages/intelligence` (indicators, market structure, FX/Gold intel, 10-regime classifier with hysteresis) | `IMPLEMENTED` |
| **M3** | 17-Agent AI System & 10 Candidate Strategies | `packages/ai` (17 agents, `WorkflowGraph`, `EvidenceStore`, `LLMGateway`), `packages/strategies` (plugin framework, manifest loader, 10 `RESEARCH_ONLY` strategies, `SignalArbitrator` with $\rho \ge 0.75$ deduplication) | `IMPLEMENTED` |
| **M4** | Independent Risk & Broker-Independent Execution | `packages/risk` (tick-value sizing, currency conversion, joint USD/XAU cluster caps, prohibited-practice vetoes, kill switch), `packages/execution` (`SimulatedBroker`, `PaperBroker`, 14-state `OrderStateMachine`, `ReconcileService`, isolated `OandaBrokerAdapter`, `MT5BrokerAdapter`, Windows `mt5_bridge`) | `IMPLEMENTED` |
| **M5** | ULTRON Lab — Backtesting, Validation, Self-Improvement & Registry | `packages/backtest` (vectorized + event-driven simulator, Walk-Forward, Purged CV, `HoldoutGuard`, MC, Block Bootstrap, Sensitivity, Cost Stress, DSR/PBO), `packages/lab_engine` (Optuna experiments, 6-layer `SelfImprovementEngine`, `ShadowEvaluator`, 12-state `StrategyRegistry`) | `IMPLEMENTED` |
| **M6** | Core, Lab, FastAPI/WS Apps, CLI & CI | `apps/core` (`CoreRuntime`, 8-mode `OperatingModeStateMachine`), `apps/lab` (`LabRunner` subprocess isolation), `apps/api` (FastAPI `/api/v1/*` + `/ws/*` + PDF export), `infrastructure/*`, `.github/workflows/ci.yml`, `scripts/ultron_cli.py`, `scripts/verify.py` | `IMPLEMENTED` |
| **M7** | Dual Web Dashboards | `apps/command-center` (12 pages) and `apps/research-dashboard` (21 pages + CSV/JSON/HTML/PDF export), aligned `apps/api` REST/WS/RBAC contracts, Vitest & Playwright harnesses (`npm install` / `package-lock.json` / `node_modules` / Playwright browser downloads are `BLOCKED` in the offline/sandboxed environment due to `403 Forbidden` on `registry.npmjs.org`) | `IMPLEMENTED` (npm `BLOCKED` offline) |
| **M8** | Complete Documentation & Governance | All 27 root + `docs/*.md` documents with Mermaid architecture/state diagrams, repository audit, and truthfulness disclosures | `IMPLEMENTED` |
| **M9** | Comprehensive Test Suite & Final Verification Gate | Expand & execute unit, Hypothesis property, integration, failure-scenario, boundary, frontend Vitest/Playwright, and E2E suites with coverage reporting | Next Gate |

---

## 2. Post-Build Operational & Validation Roadmap (Before Any Live Capital)

Because ULTRON starts with **zero approved live strategies** and **`LIVE_AUTOMATIC` disabled by default**, moving from offline research/paper trading to live execution requires completing these sequential validation milestones:

1. **Historical Data Ingestion & Point-in-Time Alignment**:
   - Ingest multi-year clean FX (`EURUSD`, `GBPUSD`, `USDJPY`, crosses) and `XAUUSD` historical data (via Dukascopy / OANDA / MT5 export) into versioned Parquet/DuckDB datasets.
   - Attach licensed economic calendar and ALFRED/FRED point-in-time macro series (`available_at_utc`, `revision_seq`).
2. **Independent Research & Holdout Locking (`apps/lab`)**:
   - Partition datasets chronologically (`train` 60% / `validation` 20% / `holdout` 20%) and register locked final holdouts via `HoldoutGuard`.
   - Screen and validate candidate strategies across Walk-Forward, Purged/Embargoed CV, 3× Cost Stress, Monte Carlo permutation, DSR, and PBO (CSCV) thresholds.
3. **Extended Paper & Shadow Evaluation (`PAPER` / `SHADOW`)**:
   - Run surviving challengers in `SHADOW_ACTIVE` alongside `PAPER` execution for sufficient forward sample size ($N \ge 30$ trades minimum before any diagnostic adjustment).
   - Verify zero reconciliation errors, accurate spread/swap modeling, and clean slippage attribution.
4. **Live Broker Integration & Staging Verification**:
   - Configure OANDA Practice (`OANDA_API_TOKEN`, `OANDA_ACCOUNT_ID`, `OANDA_ENV=practice`) or Windows MT5 Bridge (`MT5_BRIDGE_URL`, `MT5_BRIDGE_TOKEN`, `MT5_BRIDGE_HMAC_SECRET`, `ULTRON_MT5_ENABLE=true`) against a **demo** broker account first.
   - Validate 15-second bridge heartbeat expiry, restart recovery, and kill-switch auto-downgrade under simulated network drops.
5. **Human Governance Approval & Guarded Rollout**:
   - `OPERATOR` reviews `PENDING_APPROVAL` validation dossier → `APPROVED`.
   - `ADMIN` explicitly sets `ULTRON_ENABLE_LIVE_AUTOMATIC=true`, verifies conservative live risk limits, promotes a single `LIVE_CHAMPION`, and monitors `SEMI_AUTOMATIC` before any `LIVE_AUTOMATIC` activation.
