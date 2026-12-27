# ULTRON — Adaptive Quantitative Trading & Research Ecosystem (Forex & Gold)

**ULTRON** is a modular, production-oriented, Python-first quantitative trading and research ecosystem built exclusively for **Spot Gold (`XAUUSD`)** and **Forex currency pairs** (`EURUSD`, `GBPUSD`, `USDJPY`, `USDCHF`, `USDCAD`, `AUDUSD`, `NZDUSD`, `EURJPY`, `GBPJPY`, `EURGBP`, `AUDJPY`, plus explicitly validated currency/gold crosses). Cryptocurrencies, equities, equity indices, other metals (`XAG`, `XPT`, `XPD`), oil, bonds, and options are strictly excluded at both schema and universe validation layers.

> **Safety Default:** `LIVE_AUTOMATIC` execution is **disabled by default** (`ULTRON_ENABLE_LIVE_AUTOMATIC=false`). ULTRON boots in `PAPER` or `HISTORICAL_REPLAY` mode with conservative risk limits (`configs/risk.paper.yaml`), deterministic offline fixtures (`data/fixtures/`, `data/replay/`), and zero live-approved strategies (`data/registry/manifest_index.json` has `live_champion_version_id: null`).

---

## Windows desktop quick start

Download or clone the repository, extract it to a writable folder, and open
`START_ULTRON.vbs`. The first launch prepares the Python environment, installs
the official MT5 Python integration and application dependencies, installs or
reuses Node.js 24, builds both workspaces into one browser app, and initializes
the local SQLite databases. Subsequent launches reuse installed dependencies
and the built application. The launcher opens the browser on a free loopback port, preferring 8010. An internet connection is needed for first-time
downloads; supported systems are 64-bit Windows with an MT5 demo terminal.
If Python 3.12 x64 is missing, Windows App Installer (`winget`) installs it
automatically when available.

Open the broker's MT5 terminal and connect its demo account. Under Live Charts,
select MT5 demo. ULTRON discovers running terminals, identifies the connected
demo, and maps visible supported instruments using broker currency and contract
metadata. When more than one demo terminal or instrument variant is available,
select the intended option in the chart. No broker credentials are entered into
ULTRON. Ambiguous or unsupported instruments remain blocked until resolved.

Chart history and displayed contract specifications are read-only, with
timestamped last quotes and automatic reconnect polling. The deterministic
risk engine, paper execution, independent research validation, and live
deployment locks remain separate. Setup and startup logs are written to
`logs/bootstrap.log` and `logs/desktop.log`. Full broker and operational
validation is still required before any real execution.

## Key Architectural Pillars

1. **Dual-App Isolation (`apps/core` vs `apps/lab`)**:
   - **ULTRON Core (`apps/core`)**: Live/paper data ingestion, deterministic intelligence & regime detection, strategy evaluation, fail-closed independent risk engine (`packages/risk`), durable broker-independent execution (`packages/execution`), portfolio accounting, and journaling.
   - **ULTRON Lab (`apps/lab`)**: Historical research, vectorized & event-driven backtesting (`packages/backtest`), statistical validation (Walk-Forward, Purged/Embargoed CV, Monte Carlo, Block Bootstrap, DSR, PBO, locked final holdout), Optuna parameter sweeps, 6-layer controlled self-improvement, shadow evaluation, and 12-state Champion–Challenger governance (`packages/lab_engine`). Lab holds **zero** live broker credentials and **zero** order-submission authority.
2. **Deterministic Intelligence & 10-Regime Engine (`packages/intelligence`)**:
   - Strictly zero-lookahead technical indicators, mathematical market structure (swings, BOS/CHoCH, S/R zones, liquidity pools/sweeps, FVGs, session levels), Forex & Gold intelligence, and a 10-regime probabilistic classifier with hysteresis (`min_dwell_bars=3`, `confirm_bars=2`, `switch_margin=0.10`) and immediate `NO_TRADE` operational vetoes.
3. **17-Agent AI System (`packages/ai`)**:
   - Provider-independent `LLMGateway` (`mock`, `local_openai`, `openai`, `anthropic`, `gemini`) with `EvidenceStore` ID citations (`[e1]`), prompt versioning, token/cost budgets, circuit breakers, TTL cache, prompt-injection sanitization, and full deterministic offline operation without any LLM subscription. AI never holds execution or risk-override authority.
4. **Fail-Closed Independent Risk Engine (`packages/risk`)**:
   - Outside LLM control with veto power over every order: tick-value-aware sizing with account currency conversion, mandatory protective stop, joint `USD + XAU` correlated cluster cap, prohibited-practice runtime vetoes (martingale, unlimited averaging down, unbounded grids, post-loss escalation, SL removal, autonomous limit edits), and persistent emergency kill switch.
5. **Dual Web Dashboards (`apps/command-center` & `apps/research-dashboard`)**:
   - **ULTRON Command Center** (`http://localhost:5173`, 12 pages) and **ULTRON Lab Research Dashboard** (`http://localhost:5174`, 21 pages + CSV/JSON/HTML/PDF export), built with React 18, TypeScript, Vite, Tailwind CSS, and TradingView Lightweight Charts (Apache-2.0).

---

## Repository Structure

```text
F:\jk_Ultron\
├── apps/
│   ├── api/                  # FastAPI REST (/api/v1/*) & WebSockets (/ws/*)
│   ├── core/                 # ULTRON Core runtime & 8-mode OperatingModeStateMachine
│   ├── lab/                  # ULTRON Lab isolated subprocess runner
│   ├── command-center/       # 12-page operational UI (React + TS + Vite)
│   └── research-dashboard/   # 21-page quantitative lab UI + exports
├── packages/
│   ├── common/               # Config, UTC/Asia/Kolkata/DST time, DTOs, errors, PDF export, redaction
│   ├── universe/             # Closed-scope XAUUSD + FX specs & FX rate conversion
│   ├── market_data/          # CSV/Parquet/Replay + external (MT5/OANDA/Dukascopy/FRED/Calendar) adapters
│   ├── intelligence/         # Indicators, market structure, FX/Gold intel, 10-regime classifier
│   ├── ai/                   # 17 logical agents, WorkflowGraph, EvidenceStore, LLMGateway
│   ├── strategies/           # Plugin base, manifest loader, 10 candidate families, SignalArbitrator
│   ├── risk/                 # Independent RiskEngine, tick sizing, currency/cluster exposure, kill switch
│   ├── execution/            # Simulated/Paper brokers, durable OrderStateMachine, adapters/, mt5_bridge/
│   ├── backtest/             # VectorizedScreener, EventDrivenSimulator, validation, metrics (DSR/PBO)
│   ├── lab_engine/           # ExperimentRunner, 6-layer SelfImprovementEngine, ShadowEvaluator, Registry
│   ├── storage/              # SQLAlchemy 2.x (21 Core + 10 Lab tables), DuckDB/Parquet, Redis/in-memory cache
│   ├── observability/        # Structlog secret-redacting JSON logs, Prometheus metrics, OTel, AuditLogger
│   └── security/             # RBAC (4 roles), PBKDF2 passwords, JWT sessions, CORS, rate limiting, SHA-256
├── configs/                  # core.paper.yaml, core.replay.yaml, lab.default.yaml, risk.paper.yaml, universe.yaml, logging.yaml
├── data/                     # Deterministic fixtures, replay datasets, registry index, SQLite WAL DBs
├── migrations/               # Alembic environment & 0001_initial_schema.py
├── infrastructure/           # Dockerfiles (api, core, lab, web), docker-compose.yml, Postgres roles, Prometheus
├── scripts/                  # ultron_cli.py, seed_fixtures.py, verify.py, setup/dev wrappers
├── tests/                    # unit/, property/, integration/, failure/, boundary/, e2e/
└── docs/                     # 22 architecture, methodology, schema, API, and operational guides
```

---

## Quick Start (Local Windows / Linux Offline-Capable)

ULTRON runs completely offline on Python 3.12+ and Node 24+ using SQLite WAL (`data/ultron_core.db`, `data/ultron_lab.db`), local Parquet/CSV fixtures, in-memory cache/pubsub, and deterministic mock LLM mode.

### 1. Environment & Dependencies

```powershell
# Clone / enter F:\jk_Ultron
Copy-Item .env.example .env

# Create virtual environment and install editable workspace
python -m venv .venv --system-site-packages
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .

# Migrate Core & Lab schemas and seed deterministic FX/Gold fixtures
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts/seed_fixtures.py
```

Or run the unified setup command:

```powershell
.\.venv\Scripts\python.exe scripts/ultron_cli.py setup
```

### 2. Frontend Setup (Command Center & Research Dashboard)

```powershell
cd apps\command-center
npm ci
cd ..\research-dashboard
npm ci
```

### 3. Unified `ultron` CLI Commands

`pyproject.toml` exposes `ultron` (`scripts/ultron_cli.py`) supporting all platform workflows:

| Command | Purpose | Example |
|---|---|---|
| `setup` | Editable install, `alembic upgrade head`, seed deterministic fixtures | `ultron setup` |
| `dev` | Start FastAPI + WebSocket server (`uvicorn ultron_api.main:app`) | `ultron dev --host 127.0.0.1 --port 8000` |
| `test` | Execute Pytest suite (add `--cov` for branch coverage) | `ultron test --cov` |
| `lint` | Run Ruff linter (`packages`, `apps`, `scripts`, `migrations`, `tests`) | `ultron lint` |
| `typecheck` | Run Mypy static type-checking across `packages` and `apps` | `ultron typecheck` |
| `migrate` | Run Alembic migrations (`--revision head`) | `ultron migrate` |
| `seed` | Regenerate deterministic CSV/Parquet fixtures & seed Core/Lab DBs | `ultron seed` |
| `replay` | Run deterministic `HISTORICAL_REPLAY` simulation in `CoreRuntime` | `ultron replay --steps 5 --symbols XAUUSD,EURUSD` |
| `paper` | Run conservative `PAPER` cycles in `CoreRuntime` | `ultron paper --cycles 2 --symbols XAUUSD,EURUSD` |
| `lab` | Run isolated `apps/lab` task (`backtest`, `sweep`, `validate`, `self-improvement`) | `ultron lab --task backtest --strategy ts_momentum --symbol XAUUSD` |
| `build` | Build frontend bundles (`command-center`, `research-dashboard`) | `ultron build` |
| `verify` | Run full verification suite (`scripts/verify.py`) | `ultron verify` |
| `backup` | Create SHA-256 verified Core/Lab/Registry snapshot archive | `ultron backup --output-dir data/backups` |
| `restore` | Verify SHA-256 and restore Core/Lab/Registry snapshot | `ultron restore data/backups/<archive>.tar.gz` |

---

## Documentation Index (27 Files)

- **Root Governance:** [`AGENTS.md`](AGENTS.md), [`ARCHITECTURE.md`](ARCHITECTURE.md), [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md), [`ROADMAP.md`](ROADMAP.md)
- **Audit & Domain:** [`docs/REPOSITORY_AUDIT.md`](docs/REPOSITORY_AUDIT.md), [`docs/DOMAIN_AND_UNIVERSE.md`](docs/DOMAIN_AND_UNIVERSE.md), [`docs/DATA_ARCHITECTURE.md`](docs/DATA_ARCHITECTURE.md)
- **Intelligence & AI:** [`docs/MARKET_INTELLIGENCE.md`](docs/MARKET_INTELLIGENCE.md), [`docs/REGIME_DETECTION.md`](docs/REGIME_DETECTION.md), [`docs/AI_AGENT_ARCHITECTURE.md`](docs/AI_AGENT_ARCHITECTURE.md)
- **Strategies, Risk & Execution:** [`docs/STRATEGY_CATALOG.md`](docs/STRATEGY_CATALOG.md), [`docs/SIGNAL_ARBITRATION.md`](docs/SIGNAL_ARBITRATION.md), [`docs/RISK_MANAGEMENT.md`](docs/RISK_MANAGEMENT.md), [`docs/EXECUTION_AND_BROKERS.md`](docs/EXECUTION_AND_BROKERS.md), [`docs/WINDOWS_MT5_BRIDGE.md`](docs/WINDOWS_MT5_BRIDGE.md)
- **ULTRON Lab & Validation:** [`docs/BACKTESTING_METHODOLOGY.md`](docs/BACKTESTING_METHODOLOGY.md), [`docs/STATISTICAL_VALIDATION.md`](docs/STATISTICAL_VALIDATION.md), [`docs/SELF_IMPROVEMENT_ENGINE.md`](docs/SELF_IMPROVEMENT_ENGINE.md), [`docs/STRATEGY_REGISTRY_GOVERNANCE.md`](docs/STRATEGY_REGISTRY_GOVERNANCE.md)
- **Platform, Security & Operations:** [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md), [`docs/API_SPECIFICATION.md`](docs/API_SPECIFICATION.md), [`docs/SECURITY_AND_COMPLIANCE.md`](docs/SECURITY_AND_COMPLIANCE.md), [`docs/OBSERVABILITY_AND_ALERTS.md`](docs/OBSERVABILITY_AND_ALERTS.md), [`docs/DEPLOYMENT_AND_OPERATIONS.md`](docs/DEPLOYMENT_AND_OPERATIONS.md), [`docs/TESTING_AND_VERIFICATION.md`](docs/TESTING_AND_VERIFICATION.md), [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md)

---

## Legal & Third-Party Attributions

- **TradingView Lightweight Charts** (`lightweight-charts`): Licensed under **Apache License 2.0** (Copyright © TradingView, Inc.). Retained in `apps/command-center/THIRD_PARTY_LICENSES.txt` and `apps/research-dashboard/THIRD_PARTY_LICENSES.txt`.
- **Lucide Icons** (`lucide-react`): Licensed under **ISC License** (Copyright © Lucide Contributors).
- **Inter Font**: Licensed under **SIL Open Font License 1.1**.
- **Multi-Agent Architecture Patterns**: Inspired by `TradingAgents` (Apache-2.0) — re-implemented natively in Python in `packages/ai` with deterministic fallbacks and zero execution authority.
