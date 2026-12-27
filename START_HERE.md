# ULTRON AI handoff

Speak Hinglish with the user. Preserve the architecture, research framework and safety rules in AGENTS.md. User wants implementation through six phases with capital protection first. Ask for consequential decisions or authorization in chat. No actual order, live trading, promotion, risk increase, push or credentials sharing authorized. Keep live automation disabled.

## Restore

GitHub Dragneel0069/ULTRON, main base bded3f4969fd71f9226635d8947d4125f0f6fc64. Changes uncommitted on cloud branch work. This archive includes all 14 changed or added files plus the base architecture, README and AGENTS. It is not a full clone. If already present do not reapply. At clean base run git apply --check /path/to/ULTRON.patch then git apply /path/to/ULTRON.patch. Alternatively files/ contains the identical paths and contents. Preserve user edits. Patch tested on clean base with byte comparison. No credentials, databases or dependencies bundled.

## Condensed conversation in order (no verbatim transcript available)

1. User requested Codex cloud onboarding. Python 3.12, Node 24. Installed editable dev ecosystem and both React apps, migrated Core and Lab SQLite and seeded generated data outside tracked fixtures. API and dashboard proxies healthy. Initial 158 Python and 15 frontend tests passed. Setup and startup draft saved for review, publication unconfirmed.
2. User shared https://chatgpt.com/share/6b2fca74-a1a4-83ec-b439-a9c68a584ee7?ogimg=plain . Proxy returned 403. User then pasted duplicated blueprint and clarified JARVIS renamed ULTRON. Asked for alignment audit.
3. Personal quantitative desk for XAUUSD and EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURJPY GBPJPY EURGBP AUDJPY only. Jarvis-trade reference, TradingAgents inspiration, Instagram reference only, Strata strategies excluded. Core handles systematic analysis, signals, risk, orders, portfolio, journal and monitoring. Separate Lab with no broker authority. Two dashboards, controlled interfaces and approved version registry. AI advisory only, independent deterministic risk veto. Modes research, backtest, replay, paper, shadow, signal-only, confirmed semi-auto, fully automatic. Require NO TRADE, capital controls, emergency halt, rollback. Controlled learning observes outcomes, diagnoses drift, proposes hypotheses, experiments, validates and recommends. Human approval for deployment. No self-modification or disabling safety.
4. Audit found 17 logical agents vs 13 proposed responsibilities, mock LLM default and optional AI. 10 research candidates covering momentum, trend, Donchian, mean reversion, volatility, London breakout, carry, relative strength, liquidity sweep and gold macro. Statistical arbitrage and ICT/SMC partial. Zero approved manifests or champion. Historical fixture results do not establish profit. Core risk history/volatility were missing, approvals weak, selection by ID only, external feeds incomplete. Subjective 80% blueprint alignment was not readiness certification. Research includes OOS, walk-forward, purged CV, Monte Carlo, cost stress, PBO and DSR. 12 Core and 21 Lab dashboard pages. Exact thresholds and strategy roster require evidence and approval.
5. User asked to start six phases, preserve architecture, prioritize operational integrity and capital safety, request critical authorization, always speak Hinglish. Implementation below. User selected MT5 demo via Windows bridge instead of OANDA. Initial OANDA trial code superseded.
6. Latest user reports MT5 active on Windows with Elefin demo. Requests PC control and next steps, compact file while quota resets. Current session only Linux cloud. No Windows control or bridge configuration. Read-only preflight stopped before networking due to missing MT5_BRIDGE_URL, MT5_BRIDGE_TOKEN, MT5_BRIDGE_HMAC_SECRET. No actual terminal observations or trades.

## Immediate next action

On the user's authorized Windows machine with restored project, Python 3.12 dev environment, httpx and official MetaTrader5 installed, verify intended Elefin demo terminal, disable algo trading and show EURUSD in Market Watch. If multiple terminals check expected instance. Never share secrets. From repo root run

    python scripts/export_mt5_demo.py EURUSD EURUSD_demo_H1.csv

Temporary authenticated loopback bridge, demo mode checked before and after history read. Requests 500 H1 bars starting at position 1. No order route. Handle broker suffix, symbol specs, UTC, spreads and market-hour gaps without weakening checks. If cloud-only request the permitted exported market CSV. See files/docs/WINDOWS_MT5_BRIDGE.md and files/docs/OPERATIONAL_REVIEW.md. Run

    python scripts/desk_review.py --csv EURUSD_demo_H1.csv
    python scripts/desk_review.py --paper-db data/ultron_core.db --account paper-usd-001

## Implementation and pending work

1. UTC midnight and Monday week risk history, peak, losses, prior size, ATR and calendar exception blocking. Free-form orders restricted to paper broker. Scoped plugin version/params, champion selection and dispatch recheck. Lab migration 0002_forward_evidence applied locally. Legacy unscoped records may retain registry states but Core excludes them. Verify automatic signal vetoes, prior risk percentage, stale calendar, restart, fees, withdrawals, rollback, code provenance and parameter ranges. Registry version versus plugin.version may reject challenger labels. Digest checks detect changes, not proof of signer.
2. Read-only MT5 demo H1 bridge implemented. Actual Windows test pending. Add suffix mapping, tick history, reconnects, freshness and macro/calendar integration.
3. H1 audit, digest, 70/30 independent screen, minimum 100 bars. Need real multi-asset historical costs, conversions, candidate inputs, separate walk-forward, holdout, Monte Carlo and portfolio validation. No profit claims.
4. Read-only paper aggregate diagnosis connected. Build immutable deduplicated outcome export, scheduled attribution by regime/session/pair, drift research and controlled challenger experiments.
5. Forward evidence field and matching checks added. No trusted forward collector yet. Never populate forward_config_sha256 manually. Simulations do not qualify. Implement actual reconciled forward trials, restart, disconnection, slippage and emergency drills.
6. Review always reports production_ready=false. Missing champion and insufficient sample. Keep locked pending calibrated risk limits, independent review, forward results, human approval and rollback exercises.

## Verification

Cloud checkout /workspace/ULTRON. Use existing checkout, no worktree unless requested. Python 3.12, Node 24, Bash

    export UV_CACHE_DIR=/tmp/ultron-uv UV_SYSTEM_CERTS=true npm_config_cache=/tmp/ultron-npm
    uv venv --allow-existing --python 3.12 .venv
    source .venv/bin/activate
    uv pip install --no-build-isolation -e . $(python -c 'import tomllib; print(*tomllib.load(open("pyproject.toml","rb"))["project"]["optional-dependencies"]["dev"])')
    uv pip check
    for app in apps/command-center apps/research-dashboard; do (cd "$app" && npm ci --no-audit --no-fund); done
    alembic upgrade head

Only on fresh local databases seed via python -c 'from pathlib import Path; from scripts.seed_fixtures import seed_all; print(seed_all(Path(".venv/seed")))' . Default SQLite. Start ultron dev --host 127.0.0.1 --port 8000 and npm run dev -- --host 127.0.0.1 --strictPort in each frontend. Check /api/v1/health/ready on 8000/5173/5174. Run ruff check ., mypy packages apps, pytest --cov=packages --cov=apps --cov-report=term-missing and python scripts/verify.py. Tests generate data/experiments outputs.
Regression addressed by asserting cold ATR rejection then warming replay before original fill/cancel tests. Full run 166 passed, 78% coverage during development. MT5 change occurred during this run. Later 19 focused tests passed including MT5 and boundaries. Simulated loopback 200-bar CSV digest matched after reimport. Both builds/typechecks and 15 frontend tests passed. Playwright skipped due to missing browser binary. Rerun complete suite on final restored tree.

## Current Windows continuation (2026-12-26)

The handoff implementation was already present in this checkout. Do not
reapply the archive. The existing local edits were preserved.

- Phase 1: risk history, calendar outage veto, scoped registry and execution
  guardrails tested. Current Core health is PAPER with zero live champion
  and live automatic disabled. The local desktop provides credential-free access to workspace features.
- Phase 2: actual Elefin-Demo terminal verified, connected, Algo Trading off.
  Twelve symbols visible and 500 closed H1 bars retrieved each through the
  authenticated read-only bridge. Same-account checks cover an entire read.
  Data completeness and broker-specific hours remain unresolved.
- Phase 3: see data/elefin_demo_h1_converted_20261226/report.json. Synchronized
  USDJPY/GBPUSD conversion history enabled cross-pair screening without
  future quote closes. All eleven FX pairs screened, XAUUSD blocked on gaps;
  data quality remains incomplete. No strategy has qualifying evidence.
- Phase 4: content-addressed paper outcomes at data/paper_outcomes/. Current
  sample zero, zero unresolved orders; market-session attribution added.
- Phase 5: an observation-only baseline is stored in
  data/forward_observations.db. Run
  python -m scripts.collect_demo_forward data/forward_observations.db
  to capture new closed demo market bars prospectively and deduplicate them.
  This is not reconciled execution evidence and never sets forward_config_sha256.
- Phase 6: production readiness remains false. Real forward performance,
  broker cost and risk calibration, full research validation, reconciliation
  and approval remain pending.

Launch START_ULTRON.vbs for no console or use the Desktop shortcut. Both use the unified desktop at
http://127.0.0.1:8010. Logs: logs/desktop.log. See docs/OPERATIONAL_REVIEW.md.


## Windows plug-and-play continuation

START_ULTRON.vbs now bootstraps the local Windows environment and opens the
unified desktop. First use downloads missing Python 3.12 x64 (through Windows
App Installer when available), Node 24, and locked frontend dependencies.
The launcher initializes local databases only when needed and reuses an
existing healthy instance. Live automatic execution remains disabled.

Running MT5 terminals are discovered before connecting. A unique connected
demo can be selected automatically; multiple candidates can be selected in
Live Charts. Symbol variants are validated from broker contract metadata,
preserving the closed universe and keeping the connection read-only. The
latest quote time, broker symbol and observed contract specifications are
visible. Chart polling reconnects after temporary terminal outages.
