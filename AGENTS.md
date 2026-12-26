# AGENTS.md — Engineering & Governance Rules for ULTRON

This document defines the mandatory architectural boundaries, safety invariants, and contributor/agent rules for **ULTRON** (`F:\jk_Ultron`). All rules below are statically enforced by `tests/boundary/test_boundaries.py`, `ruff`, `mypy`, and runtime guards.

---

## 1. Closed-Scope Asset Universe

- **Allowed Instruments ONLY:** Spot Gold (`XAUUSD`) and Forex currency pairs whose base and quote belong to `ALLOWED_FIAT_CURRENCIES` (`USD`, `EUR`, `GBP`, `JPY`, `CHF`, `CAD`, `AUD`, `NZD`, `SEK`, `NOK`, `DKK`, `SGD`, `HKD`, `CNH`, `ZAR`, `MXN`, `PLN`, `CZK`, `HUF`, `INR`) or `XAU`.
- **Prohibited Instruments:** Cryptocurrencies, equities, equity indices, non-Gold metals (`XAG`, `XPT`, `XPD`), energy/oil (`WTI`, `BRENT`), bonds, and options. Any non-FX/Gold symbol must raise `UniverseValidationError`.
- **No Universal Pip/Lot Assumptions:** Every calculation must read exact `InstrumentSpec` fields (`pip_size`, `tick_size`, `tick_value_quote`, `contract_size`, `min_lot`, `max_lot`, `lot_step`, `margin_rate`, swap conventions, trading hours).

---

## 2. Hard Import & Process Isolation Boundaries

Contributors and automated agents must respect the 10 architectural rules tested in `tests/boundary/test_boundaries.py`:

1. **`packages/common`**: Imports ONLY Python stdlib + `pydantic`, `pydantic_settings`, `yaml`, `tzdata`. Defines pure DTOs (`ultron_common.schemas`), enums (`ultron_common.enums`), errors (`ultron_common.errors`), time utilities, PDF 1.4 export, and secret redaction.
2. **`packages/universe`**: Imports ONLY stdlib + `pydantic` + `ultron_common`.
3. **Foundation Isolation**: `packages/market_data`, `packages/intelligence`, `packages/storage`, `packages/observability`, and `packages/security` MUST NEVER import `packages/execution`, `apps/core`, or `apps/lab`.
4. **AI Execution Isolation (`packages/ai`)**: MUST NEVER import `ultron_execution`, `packages.execution`, `MT5BrokerAdapter`, `OandaBrokerAdapter`, or `mt5_bridge`. AI agents provide advisory structured `AgentReport`s only and have zero order-submission or risk-override capability.
5. **Risk Isolation (`packages/risk`)**: Imports ONLY `ultron_common`, `ultron_universe`, `ultron_storage`, `ultron_observability` among workspace packages, and MUST NEVER import `packages/ai` or any LLM SDK (`openai`, `anthropic`, `google`, `langgraph`, `langchain`, `litellm`). Risk decisions are 100% deterministic and fail-closed.
6. **Strategy Isolation (`packages/strategies`)**: MUST NEVER import `ultron_execution` or broker adapters.
7. **Live Adapter Isolation**: Live broker adapters (`oanda.py`, `mt5.py`) and Windows bridge (`mt5_bridge/`) reside exclusively under `packages/execution/src/ultron_execution/adapters/` and `mt5_bridge/` and MUST NEVER be re-exported from `ultron_execution/__init__.py`. `packages/backtest` and `packages/lab_engine` MUST NEVER import live adapters, `mt5_bridge`, or `apps/core`.
8. **Core ↔ Lab Mutual Isolation**: `apps/lab` (`ultron_lab`) MUST NEVER import `ultron_core` or live adapters. `apps/core` (`ultron_core`) MUST NEVER import `ultron_lab_engine` or `ultron_lab`. Core only reads immutable, human-approved strategy manifests from `data/registry/manifest_index.json` via `ApprovedManifestLoader`.
9. **API Isolation (`apps/api`)**: MUST NEVER import live broker adapters directly; heavy Lab workloads (`backtests`, `experiments`, `self_improvement`) dispatch via `LabRunner` (`apps/lab`) with subprocess isolation (`timeout_seconds`, `max_memory_mb`).
10. **Clean-Room Strategy & Brand Hygiene**: Runtime code, configs, migrations, scripts, and dashboards (`packages/**`, `apps/**`, `configs/**`, `migrations/**`, `scripts/**`) MUST NEVER contain excluded legacy brands, out-of-scope exchange/index tokens, or reference strategy identifiers (as enumerated in `docs/REPOSITORY_AUDIT.md` and enforced by `tests/boundary/test_boundaries.py`). Only `docs/REPOSITORY_AUDIT.md` and `tests/boundary/**` may reference audit/exclusion tokens.

---

## 3. Data Integrity, Zero-Lookahead & Failure Honesty

- **Explicit Feed States:** Always preserve `DataFeedState` (`LIVE`, `DELAYED`, `REPLAY`, `PAPER`, `FIXTURE`, `OFFLINE`). Never silently substitute `FIXTURE`, `REPLAY`, or stale cached data when `LIVE` is requested; raise `FeedDegradedError` or return explicit `OFFLINE`/`BLOCKED` adapter status.
- **UTC Internal Timestamps:** All internal timestamps (`ts_utc`, `open_time_utc`, `close_time_utc`, `available_at_utc`) are timezone-aware UTC. Display formatting (including `Asia/Kolkata`) occurs solely at presentation/reporting boundaries via `ultron_common.time_utils`.
- **Zero-Lookahead & Point-in-Time:**
  - Indicators, market structure, and strategies at bar `t` may inspect closed bars `<= t` only.
  - Confirmed swing/fractal pivots with radius `R` become known strictly at `i + R`.
  - Macro and economic calendar queries enforce `available_at_utc <= as_of_utc` and select the latest `revision_seq` known at `as_of_utc`.
  - Locked final holdout slices (`holdout_locks`) raise `HoldoutContaminationError` if accessed repeatedly for tuning.

---

## 4. Risk, Execution & Governance Guardrails

- **Live Execution Disabled by Default:** Never enable `ULTRON_ENABLE_LIVE_AUTOMATIC=true` in repository defaults, tests, CI, or verification scripts.
- **No Uncalibrated AI Sizing:** Never map `AgentReport` or `Signal.confidence` directly to position lot sizes or win probability.
- **Prohibited Trading Practices:** Never implement martingale sizing, unlimited averaging down, unbounded grid strategies, post-loss risk escalation, stop-loss removal, or autonomous risk-limit modification.
- **No Blind Order Retries:** Every broker submission uses `client_order_id` (`idempotency_key`) and persists `PERSISTED_INTENT` before network I/O. Uncertain outcomes transition to `UNKNOWN_OUTCOME` → `RECONCILIATION_REQUIRED` and freeze trading until resolved by `ReconcileService` or explicit `OPERATOR`/`ADMIN` action.
- **No Auto-Promotion or Code Self-Modification:** `SelfImprovementEngine` (Layer 6) may propose a challenger into `PENDING_APPROVAL` (or return `NO_IMPROVEMENT_JUSTIFIED`), but cannot rewrite production code, relax risk limits, or promote strategies to `LIVE_CHAMPION` without `ADMIN` RBAC approval.

---

## 5. Verification Before Merging

Every change must pass:
```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy packages apps
.\.venv\Scripts\python.exe -m pytest --cov=packages --cov=apps --cov-report=term-missing
.\.venv\Scripts\python.exe scripts/verify.py
```
And for both frontends (`apps/command-center`, `apps/research-dashboard`):
```powershell
npm ci; npm run typecheck; npm run test; npm run build
```
