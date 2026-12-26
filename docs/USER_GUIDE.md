# USER_GUIDE.md — ULTRON Command Center & Lab Dashboard Guide

ULTRON provides two institutional dark-themed web applications built with React, TypeScript, Tailwind CSS, and TradingView Lightweight Charts (Apache-2.0):
- **ULTRON Command Center** (`http://localhost:5173`) — Operational monitoring, paper/replay execution, risk controls, AI analysis, and journaling (**12 pages**).
- **ULTRON Lab Research Dashboard** (`http://localhost:5174`) — Quantitative research, backtesting, statistical validation, self-improvement, shadow monitoring, and strategy governance (**21 pages + CSV/JSON/HTML/PDF exports**).

Both interfaces display an explicit **Feed State Badge** (`LIVE`, `DELAYED`, `REPLAY`, `PAPER`, `FIXTURE`, `OFFLINE`) and a live **Timezone Toggle** (`UTC` / `Asia/Kolkata` IST / local).

---

## 1. ULTRON Command Center (12 Pages)

| # | Route | Page | What You Can Do |
|---|---|---|---|
| 1 | `/` | **Overview** | View active operating mode (`PAPER`/`HISTORICAL_REPLAY`), account balance/equity/margin, open positions summary, kill-switch status, and recent signals. |
| 2 | `/charts` | **Live Charts** | Inspect `XAUUSD` and FX candlestick charts (`Lightweight Charts`) across `1m`–`1d` with real backend OHLCV bars and replay step controls. |
| 3 | `/intelligence` | **Market Intelligence** | Inspect causal indicators (`EMA`, `RSI`, `ATR`, `ADX`, `MACD`, `BB`/`KC`), confirmed market structure (`BOS`/`CHoCH`, `S/R`, `Liquidity`, `FVGs`), FX/Gold intel, and 10-regime probabilities. |
| 4 | `/ai` | **AI Analysis** | Trigger the 17-agent `WorkflowGraph` (`mock` or configured LLM), inspect Bull/Bear debate, `EvidenceStore` citations (`[e1]`), prompt versions, and token budgets. |
| 5 | `/signals` | **Signal Center** | Monitor active signals, arbitration correlation clusters ($\rho \ge 0.75$), and `BLOCKED`/`INSUFFICIENT_DATA`/`REJECTED` explanations. |
| 6 | `/positions-orders` | **Positions & Orders** | Submit paper/manual orders (always checked by `RiskEngine`), inspect 14-state order event logs, close open positions, and reconcile `RECONCILIATION_REQUIRED` orders. |
| 7 | `/risk` | **Risk Center** | View trade/portfolio limits, currency & `USD_XAU_CLUSTER` exposure, drawdown telemetry, veto audit history, and engage/reset the **Emergency Kill Switch**. |
| 8 | `/calendar` | **Economic Calendar** | Track point-in-time economic events (`actual`/`forecast`/`previous`/`revised_previous`), impact tiers, and active blackout windows. |
| 9 | `/journal` | **Trade Journal** | Create, edit, tag, and export (`CSV`/`JSON`) discretionary and post-trade journal entries. |
| 10 | `/analytics` | **Performance Analytics** | Review equity curve, realized PnL, win rate, drawdown, and strategy attribution. |
| 11 | `/health` | **System Health** | Check API liveness/readiness, Core/Lab DB health, and explicit `OFFLINE`/`BLOCKED` states for unconfigured external adapters (MT5, OANDA, Dukascopy, FRED). |
| 12 | `/settings` | **Settings** | Switch display timezone (`Asia/Kolkata` / `UTC`), transition safe Core operating modes (`PAPER` ↔ `HISTORICAL_REPLAY` ↔ `SHADOW` ↔ `SIGNAL_ONLY`), and inspect non-secret config (`LIVE_AUTOMATIC` locked disabled by default). |

---

## 2. ULTRON Lab Research Dashboard (21 Pages)

| # | Route | Page | Primary Research Workflow |
|---|---|---|---|
| 1 | `/` | **Research Overview** | Summary of datasets, backtest runs, experiments, self-improvement cycles, and Champion/Challenger registry status (`live_champion_version_id: null`). |
| 2 | `/data` | **Data Explorer & Quality Audit** | Browse seeded CSV/Parquet datasets, SHA-256 checksums, and `DataQualityReport` diagnostics (`missing_bars`, `duplicates`, `outliers`). |
| 3 | `/features` | **Feature & Indicator Lab** | Explore causal indicator series (`EMA`, `RSI`, `ATR`, `KER`, `ZScore`, `RealizedVol`) across FX & Gold timeframes. |
| 4 | `/structure` | **Market Structure & Liquidity Lab** | Inspect confirmed `HH`/`HL`/`LH`/`LL` swings, `BOS`/`CHoCH`, `LiquidityPool`/`Sweep`, `FairValueGap`, and session highs/lows. |
| 5 | `/regimes` | **Regime Research** | Analyze 10-regime probability timelines, hysteresis dwell stability, and `NO_TRADE` veto triggers. |
| 6 | `/strategies` | **Strategy Library** | Inspect all 10 `RESEARCH_ONLY` candidate strategy plugins, required data contracts, and hypothesis tags. |
| 7 | `/signals-decay` | **Signal Diagnostics & Decay** | Diagnose signal hit-rates, horizon decay, and pairwise strategy correlation overlap. |
| 8 | `/backtest` | **Backtest Studio** | Configure & run single-strategy `EventDrivenSimulator` or `VectorizedScreener` runs with explicit spread, commission, slippage, swap, and `SL_FIRST` assumptions. |
| 9 | `/portfolio-backtest` | **Multi-Strategy Portfolio Backtester** | Simulate multi-strategy, multi-instrument FX + `XAUUSD` portfolios with joint margin and currency conversion. |
| 10 | `/optimization` | **Optimization & Parameter Sweeps** | Launch isolated Optuna/grid sweeps and inspect parameter stability plateaus. |
| 11 | `/walk-forward` | **Walk-Forward & Cross-Validation** | Run anchored/rolling Walk-Forward and Purged/Embargoed CV with locked holdout enforcement (`HoldoutGuard`). |
| 12 | `/monte-carlo` | **Monte Carlo & Stress Testing** | Run trade-permutation Monte Carlo, circular block bootstrap 95% CIs, and `1.5x`/`2x`/`3x` cost stress tests. |
| 13 | `/overfitting` | **Overfitting & Statistical Validation** | Evaluate Deflated Sharpe Ratio (DSR), Probability of Backtest Overfitting (PBO via CSCV), and parameter sensitivity. |
| 14 | `/experiments` | **Experiment Tracker** | Inspect every optimization trial—including failed/rejected trials—and artifact provenance. |
| 15 | `/self-improvement` | **Self-Improvement Engine** | Trigger and audit 6-layer cycles (`N >= 30` guard; `NO_IMPROVEMENT_JUSTIFIED` vs `PENDING_APPROVAL` challenger). |
| 16 | `/shadow` | **Shadow Trading Monitor** | Track live/replay `SHADOW_ACTIVE` paper-equivalent positions and evaluations against incumbents. |
| 17 | `/registry` | **Strategy Registry & Approvals** | Manage the 12-state lifecycle (`DRAFT` → `APPROVED` → `LIVE_CHAMPION` / `DEPRECATED`), RBAC sign-offs, and one-click `ADMIN` rollback. |
| 18 | `/champion-challenger` | **Champion–Challenger Comparison** | Side-by-side statistical comparison of Challenger vs Champion (or baseline when no Champion exists). |
| 19 | `/ai-lab` | **AI Research & Prompt Lab** | Inspect prompt versions (`PROMPT_REGISTRY`), 17-agent research runs, and `ResearchHypothesisSynthesizer` outputs. |
| 20 | `/attribution` | **Execution & Slippage Attribution** | Analyze modeled vs realized spread, commission, slippage, and overnight swap drag. |
| 21 | `/reports` | **Research Reports** | Generate and download structured validation & research dossiers in **CSV, JSON, HTML, and PDF** formats. |

---

## 3. Recommended First-Run Walkthrough (Offline Paper & Lab)

1. Start the API (`ultron dev`) and both dashboards (`npm run dev`).
2. Open **Command Center → System Health** (`/health`) to verify Core/Lab DBs are `ONLINE` and confirm external live adapters explicitly show `OFFLINE`/`BLOCKED`.
3. Open **Command Center → Live Charts** (`/charts`) and step through `HISTORICAL_REPLAY` or inspect `PAPER` bars in `Asia/Kolkata` or `UTC`.
4. Open **Risk Center** (`/risk`) to inspect the conservative `0.50%` per-trade risk and `USD_XAU_CLUSTER` exposure caps, and test toggling/resetting the Kill Switch.
5. Open **Lab Dashboard → Backtest Studio** (`/backtest`) to run `ts_momentum` on `XAUUSD` (`1h`), then export the report from **Research Reports** (`/reports`) as PDF/HTML/JSON/CSV.
