# Operational review

Run from the root of an activated development checkout. Apply `alembic upgrade head` before using the updated registry. Revision `0002_forward_evidence` adds a nullable Lab field. Existing evaluations remain unverified.

## Capital protection

Core uses the current account's last snapshot before midnight UTC and before Monday 00:00 UTC for daily and weekly references. Missing earlier snapshots fall back to initial balance. Peak equity includes the initial balance, recorded snapshots through the cutoff and current equity. The paper accounting model charges commission at entry and credits realised P&L including swap at close. Broker-specific reconciliation, deposits and withdrawals require further work before real-money use.

An exception while retrieving blackout windows blocks execution for the affected symbol. Core exposes these symbols through `calendar_unavailable`. An empty calendar response alone cannot prove feed freshness. ATR must be available before order dispatch. Free-form orders are restricted to the paper broker in PAPER mode. Confirmed semi-automatic signals use the strategy pipeline.

## Research and feedback

Import [MT5 demo history](WINDOWS_MT5_BRIDGE.md) or run the fixture screen.

```bash
python scripts/desk_review.py --csv data/fixtures/EURUSD_1h.csv --strategy ts_momentum
python scripts/desk_review.py --paper-db data/ultron_core.db --account paper-usd-001
```

The first command audits a single H1 series, records a digest including spreads, and independently simulates the first 70% and last 30% with default parameters. The split and 100-bar minimum are screening defaults. Each segment starts cold. The tool supplies no external macro or cross-instrument data. A zero-trade segment or an insufficient sample cannot establish an edge. Use separate walk-forward, stress and locked holdout tests before approval.

The second command opens SQLite read-only and sends aggregate closed paper outcomes to the existing Lab diagnosis routine. It reports outstanding order states, reconciliation, kill switch and registry blockers. It neither schedules research nor changes limits. The report always leaves production readiness false.

## Deployment boundary

Explicitly scoped versions require historical dataset identity, walk-forward and holdout results, cost stress, DSR, PBO and the latest positive shadow recommendation bound to the configuration. Lab uses its existing validation defaults. Legacy unscoped versions can retain registry states for compatibility but Core excludes them. Verified manifests require matching plugin version, symbol, timeframe and parameters. Automatic selection additionally requires the designated champion. Checksums detect accidental changes. The manifest store and evidence producer still require access controls.

The simulator leaves `forward_config_sha256` empty. No trusted forward collection service is provisioned yet. Keep this field empty until an independently reconciled forward trial is implemented. The paper review cannot create such evidence. Live account selection, continuous forward monitoring, independent threshold approval and rollback exercises remain outstanding.

## Windows desktop and Elefin demo verification – 2026-12-26

Launch with START_ULTRON.vbs or the Desktop shortcut for a completely hidden Windows console. The desktop serves one
production-built React workspace at http://127.0.0.1:8010, with Command Center
at / and Research Lab at /lab. One loopback API process serves both, and the
launcher waits on readiness instead of sleeping for a fixed interval. Logs
are in logs/desktop.log. The loopback-only desktop provides credential-free local access with the normal capital-protection checks.
The launcher explicitly selects PAPER, disables live automatic execution and
disables MT5 broker execution. Read-only history collection is separate.

The Windows preflight confirmed Elefin-Demo, connected terminal, demo account,
and terminal Algo Trading disabled. All twelve approved symbols were visible.
500 closed H1 bars were exported per instrument. Data is historical REPLAY
and the report identifies any incomplete or blocked instruments.

Commands from the repository root:

    .venv\Scripts\python.exe -m scripts.batch_mt5_review data/new_demo_review --count 500
    .venv\Scripts\python.exe -m scripts.desk_review --paper-db data/ultron_core.db --outcome-dir data/paper_outcomes

The batch screen includes synchronized opening quotes for cross-currency
conversion when available. Missing conversion timestamps block the instrument.
Paper outcome exports are content-addressed and repeatable, and include entry
market-session attribution. They are explicitly paper-only observations.
The current paper sample is zero closed strategy trades, zero unresolved orders
and no approved champion. Forward trials, verified broker costs, broker-specific
sessions and holiday calendars, longer independent holdouts, and operational
rollback and reconciliation exercises remain prerequisites. No real or demo
order was submitted as part of verification.

Desktop real-browser testing also exposed a missing WebSocket runtime
dependency. The application now declares and uses the WebSocket transport.
Browser stream authentication uses a WebSocket subprotocol rather than a
token in the URL; desktop HTTP access logging is disabled.
The signed-in browser was tested end to end across workspace navigation,
deep-link reload, and the connected system stream.

The desktop chart can read the connected demo terminal Market Watch, closed OHLCV history and last tick through a read-only connection. The chart refreshes the allowed FX/Gold intersection every 15 seconds; outside-universe symbols are displayed as excluded. Workspace analysis and execution continue to use their independently configured feeds and safety rules.
