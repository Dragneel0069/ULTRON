# ARCHITECTURE.md — ULTRON System Architecture

ULTRON is designed as a **dual-application modular monolith** in Python 3.12 with two React/TypeScript web applications sharing a strictly boundary-checked package ecosystem. This document describes the process isolation, package dependency graph, runtime data flow, and operating-mode state machine.

---

## 1. High-Level System Architecture

```mermaid
flowchart TB
    subgraph UI["Presentation Layer (React 18 + TypeScript + Vite + Lightweight Charts)"]
        CC["ULTRON Command Center (12 Pages, :5173)"]
        RD["ULTRON Lab Dashboard (21 Pages + Exports, :5174)"]
    end

    subgraph API["API & Realtime Gateway (:8000)"]
        FastAPI["apps/api (FastAPI /api/v1/* + /ws/* + RBAC + RateLimiter)"]
    end

    subgraph CORE_PROC["ULTRON Core Process (apps/core) — Core DB (21 Tables)"]
        ModeSM["OperatingModeStateMachine (6 Core Modes)"]
        CoreRT["CoreRuntime"]
        DataFeed["packages/market_data (CSV/Parquet/Replay + External Feeds)"]
        Intel["packages/intelligence (Indicators, Structure, 10 Regimes)"]
        AI["packages/ai (17 Agents, EvidenceStore, LLMGateway)"]
        Strat["packages/strategies (ApprovedManifestLoader, 10 Plugins, SignalArbitrator)"]
        Risk["packages/risk (Fail-Closed RiskEngine, Sizing, KillSwitch)"]
        Exec["packages/execution (Paper/Simulated, OrderStateMachine, ReconcileService)"]
    end

    subgraph LAB_PROC["ULTRON Lab Process (apps/lab) — Lab DB (10 Tables) — ZERO Broker Creds"]
        LabRun["LabRunner (Subprocess Isolation: Timeout & Memory Caps)"]
        Backtest["packages/backtest (Vectorized + EventDrivenSimulator, DSR/PBO, HoldoutGuard)"]
        LabEng["packages/lab_engine (Optuna, 6-Layer Self-Improvement, Shadow, 12-State Registry)"]
    end

    subgraph INFRA["Storage, Cache & External Boundaries"]
        CoreDB[("Core DB (SQLite WAL / PostgreSQL core_role)")]
        LabDB[("Lab DB (SQLite WAL / PostgreSQL lab_role)")]
        Lake[("DuckDB + Parquet Lakehouse")]
        RegFiles[("data/registry/manifest_index.json")]
        Bridge["Windows MT5 Bridge (:8791) / OANDA v20 (OFFLINE unless configured)"]
    end

    CC <--> FastAPI
    RD <--> FastAPI
    FastAPI --> CoreRT
    FastAPI --> LabRun

    DataFeed --> Intel --> Strat
    Intel --> AI
    Strat --> Risk --> Exec
    ModeSM --> CoreRT
    CoreRT --> CoreDB
    Exec -.->|"adapters/ (only if configured)"| Bridge

    LabRun --> Backtest --> LabEng
    LabEng --> LabDB
    Backtest --> Lake
    LabEng -->|"Human-approved manifests"| RegFiles
    Strat -->|"Read-only approved manifests"| RegFiles
```

---

## 2. Dual-App Isolation & Dependency Boundaries

ULTRON separates live/paper trading execution (`apps/core`) from quantitative research (`apps/lab`) across four enforcement planes:

1. **Code & Import Plane (`tests/boundary/test_boundaries.py`)**:
   - `packages/common` → stdlib + `pydantic`/`pyyaml`/`tzdata` only; defines shared DTOs (`MarketSnapshot`, `VolatilityState`, `CalendarBlackoutWindow`, `FxRateLookup`, `BrokerHealthState`) so `risk` and `intelligence` stay decoupled.
   - `packages/universe` → `packages/common` only.
   - `packages/risk` → imports ONLY `common`, `universe`, `storage`, `observability` (never `ai`, LLM SDKs, or `execution`).
   - `packages/ai` & `packages/strategies` → NEVER import `packages/execution` or live broker adapters.
   - `packages/execution/__init__.py` → exports ONLY `SimulatedBroker`, `PaperBroker`, `ExecutionEngine`, `ReconcileService`, and `OrderStateMachine`. Live adapters (`adapters/oanda.py`, `adapters/mt5.py`) and `mt5_bridge/` are isolated subpackages never imported by `apps/lab`, `apps/api`, `packages/backtest`, or `packages/lab_engine`.
2. **Process Plane**:
   - `apps/lab` executes backtests, Optuna sweeps, validation suites, and self-improvement cycles via `LabRunner.run_isolated()` in isolated worker subprocesses (`SubprocessRunnerConfig` enforcing `timeout_seconds=300` and `max_memory_mb=2048`). Research crashes or OOMs cannot interrupt `CoreRuntime`.
3. **Database & Role Plane**:
   - Separate SQLAlchemy metadata (`CoreBase` with 21 tables; `LabBase` with 10 tables), separate SQLite WAL files (`data/ultron_core.db` and `data/ultron_lab.db` with `PRAGMA busy_timeout=15000`), and separate PostgreSQL roles (`core_role` and `lab_role` initialized by `infrastructure/postgres/init-roles.sql`).
4. **Deployment & Credential Plane**:
   - `infrastructure/docker-compose.yml` isolates `core`, `lab`, `api`, `command-center`, `research-dashboard`, `postgres`, `redis`, `prometheus`, and `grafana`. The `lab` container never mounts broker API tokens or MT5 bridge secrets.

---

## 3. Core Execution Pipeline (Tick/Bar → Order Fill)

Every `CoreRuntime.process_bars(...)` or `CoreRuntime.step_replay(...)` cycle follows a deterministic, fail-closed pipeline:

1. **Market Data & Quality Gate (`packages/market_data`)**:
   - Loads closed bars with explicit `DataFeedState` (`PAPER`, `REPLAY`, `FIXTURE`, `LIVE`, `DELAYED`, `OFFLINE`).
   - Runs `MarketDataQualityAuditor` (missing bars, duplicates, non-monotonic timestamps, invalid OHLC, extreme outliers, staleness).
2. **Quantitative Intelligence & Regime Classification (`packages/intelligence`)**:
   - Computes causal `IndicatorSnapshot`, `MarketStructureSnapshot` (confirmed at `i + swing_radius`), `ForexIntelligenceSnapshot` / `GoldIntelligenceSnapshot`, and `RegimeState` across 10 quantitative regimes + `NO_TRADE`.
3. **Optional Advisory AI Analysis (`packages/ai`)**:
   - When `run_ai=True`, `build_research_workflow()` executes the 17 logical agents through `WorkflowGraph` backed by `EvidenceStore` and `LLMGateway` (default `mock` deterministic mode). AI reports are persisted to `ai_runs` / `ai_evidence` and remain strictly advisory.
4. **Strategy Evaluation & Signal Arbitration (`packages/strategies`)**:
   - `ApprovedManifestLoader` checks `data/registry/manifest_index.json` (which defaults to `approved_manifests: []`, zero live strategies). In `PAPER`/`HISTORICAL_REPLAY`, explicitly enabled research plugins evaluate `StrategyMarketContext` and pass through `SignalArbitrator` (validating `SignalAction` ↔ `SignalStatus` invariants and collapsing correlated clusters at $\rho \ge 0.75$).
5. **Fail-Closed Independent Risk Gate (`packages/risk`)**:
   - `RiskEngine.evaluate_order()` verifies kill switch state, broker connectivity, stale data, abnormal volatility, calendar blackout windows, prohibited practices (`prohibited.py`), tick-value-aware sizing (`sizing.py`), currency & joint `USD + XAU` cluster exposure (`exposure.py`), and drawdown limits. Any failure returns `RiskDecision(approved=False, veto_reasons=[...])`.
6. **Durable Execution & Accounting (`packages/execution`)**:
   - `ExecutionEngine.submit_signal_or_order()` transitions `CREATED` → `VALIDATED` → `RISK_APPROVED` → `PERSISTED_INTENT` (committed to Core DB **before** broker call) → `SUBMITTED` → `FILLED` / `PARTIALLY_FILLED` / `UNKNOWN_OUTCOME`, updating `positions`, `fills`, `broker_accounts`, and `portfolio_snapshots`.

---

## 4. Central 8-Mode Operating State Machine

`apps/core/src/ultron_core/mode_machine.py` (`OperatingModeStateMachine`) partitions modes between Lab and Core and enforces strict safety transitions:

```mermaid
stateDiagram-v2
    [*] --> PAPER: Default boot (ULTRON_MODE=PAPER)
    [*] --> HISTORICAL_REPLAY: Replay boot (ULTRON_MODE=HISTORICAL_REPLAY)

    state "Lab-Owned Modes (apps/lab only)" as LAB {
        RESEARCH
        BACKTEST
    }

    state "Core Safe Modes (apps/core)" as SAFE {
        HISTORICAL_REPLAY
        PAPER
        SHADOW
        SIGNAL_ONLY
    }

    state "Core Elevated Modes (Preconditions Required)" as ELEVATED {
        SEMI_AUTOMATIC
        LIVE_AUTOMATIC
    }

    PAPER --> HISTORICAL_REPLAY: OPERATOR / ADMIN
    HISTORICAL_REPLAY --> PAPER: OPERATOR / ADMIN
    PAPER --> SHADOW: OPERATOR / ADMIN
    PAPER --> SIGNAL_ONLY: OPERATOR / ADMIN
    SHADOW --> SIGNAL_ONLY: OPERATOR / ADMIN

    SIGNAL_ONLY --> SEMI_AUTOMATIC: OPERATOR/ADMIN + Broker Connected + 30s Single-Use Token
    PAPER --> SEMI_AUTOMATIC: OPERATOR/ADMIN + Broker Connected + 30s Single-Use Token

    SEMI_AUTOMATIC --> LIVE_AUTOMATIC: ADMIN + ULTRON_ENABLE_LIVE_AUTOMATIC=true + LIVE_CHAMPION + Clean Reconcile + Feed LIVE
    PAPER --> LIVE_AUTOMATIC: ADMIN + All 5 Live Preconditions Met

    LIVE_AUTOMATIC --> SIGNAL_ONLY: Auto-downgrade on Kill Switch / Disconnect / Stale Feed / RECONCILIATION_REQUIRED
    SEMI_AUTOMATIC --> SIGNAL_ONLY: Auto-downgrade on Kill Switch / Disconnect / Stale Feed / RECONCILIATION_REQUIRED
```

---

## 5. Package Inventory Summary

| Package / App | Primary Responsibility | Key Public Exports |
|---|---|---|
| `packages/common` | Shared enums, DTOs, config, UTC/IST time, errors, PDF 1.4, redaction | `OperatingMode`, `DataFeedState`, `Signal`, `OrderRequest`, `UltronSettings`, `build_pdf_report` |
| `packages/universe` | Exclusive `XAUUSD` + FX specs & cross-rate conversion | `InstrumentSpec`, `UniverseRegistry`, `parse_and_validate_pair`, `solve_conversion_rate` |
| `packages/market_data` | Local CSV/Parquet/Replay + fail-closed external feeds + quality | `CSVMarketDataAdapter`, `ParquetMarketDataAdapter`, `DeterministicReplayEngine`, `MarketDataQualityAuditor` |
| `packages/intelligence` | Zero-lookahead TA, structure, FX/Gold intel, 10-regime classifier | `compute_indicator_snapshot`, `analyze_market_structure`, `RegimeClassifier` |
| `packages/ai` | 17 logical agents, `WorkflowGraph`, `EvidenceStore`, `LLMGateway` | `ALL_AGENT_CLASSES`, `LLMGateway`, `MockDeterministicAdapter`, `run_multi_agent_analysis` |
| `packages/strategies` | Plugin ABC, manifest loader, 10 candidate strategies, arbitration | `StrategyPlugin`, `ApprovedManifestLoader`, `SignalArbitrator`, `ALL_CANDIDATE_STRATEGY_CLASSES` |
| `packages/risk` | Independent deterministic fail-closed risk engine & kill switch | `RiskEngine`, `compute_position_size`, `compute_portfolio_exposure`, `KillSwitchManager` |
| `packages/execution` | Broker ABC, `PaperBroker`, `SimulatedBroker`, `OrderStateMachine`, adapters | `ExecutionEngine`, `ReconcileService`, `PaperBroker`, `SimulatedBroker`, `OandaBrokerAdapter`, `MT5BrokerAdapter` |
| `packages/backtest` | Vectorized screener, event-driven simulator, statistical validation | `VectorizedScreener`, `EventDrivenSimulator`, `HoldoutGuard`, `compute_deflated_sharpe_ratio`, `compute_pbo_cscv` |
| `packages/lab_engine` | Optuna experiments, 6-layer self-improvement, shadow, 12-state registry | `ExperimentRunner`, `SelfImprovementEngine`, `ShadowEvaluator`, `StrategyRegistry` |
| `packages/storage` | Dual SQLAlchemy 2.x engines, DuckDB/Parquet, Redis/memory cache, backup | `StorageEngines`, `create_ultron_snapshot`, `verify_and_restore_snapshot`, `query_parquet_sql` |
| `packages/observability` | Redacting JSON logging, Prometheus metrics, OTel spans, audit trail | `configure_logging`, `MetricsRegistry`, `TracerWrapper`, `AuditLogger` |
| `packages/security` | RBAC (4 roles), PBKDF2 hashing, JWT sessions, CORS, rate limiter | `Permission`, `require_role`, `create_session_token`, `SlidingWindowRateLimiter`, `strip_prompt_injection` |
| `apps/core` | Core loop & 8-mode state machine | `CoreRuntime`, `OperatingModeStateMachine` |
| `apps/lab` | Isolated subprocess Lab runner | `LabRunner`, `PluginEvaluatorAdapter` |
| `apps/api` | FastAPI `/api/v1/*` + `/ws/*` + OpenAPI | `create_app`, `AppState`, `ws_router` |
| `apps/command-center` | 12-page operational web app | React 18 + TS + Vite + Tailwind + Lightweight Charts |
| `apps/research-dashboard` | 21-page quantitative lab web app + exports | React 18 + TS + Vite + Tailwind + Lightweight Charts |
