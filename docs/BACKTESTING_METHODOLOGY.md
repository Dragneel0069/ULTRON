# BACKTESTING_METHODOLOGY.md — Vectorized Screening & Execution-Aware Simulation

`packages/backtest` (`ultron_backtest`) provides ULTRON's research simulation stack, pairing fast vectorized parameter screening with an execution-aware, zero-lookahead event-driven simulator tailored to Forex and Gold (`XAUUSD`).

---

## 1. Dual-Engine Simulation Architecture

| Engine | Module | Primary Role | Notes |
|---|---|---|---|
| **Vectorized Screener** | `vectorized.py` (`VectorizedScreener`) | High-speed NumPy/Pandas screening across multi-parameter grids and symbols | Optional `is_vectorbt_available()` hook for `vectorbt`; pure NumPy/Pandas screener runs cleanly offline with zero optional extras. |
| **Event-Driven Simulator** | `simulator.py` (`EventDrivenSimulator`) | High-fidelity bar-by-bar execution, portfolio, margin, and cost modeling | Optional `is_nautilus_available()` hook for `nautilus_trader`; validated pure-Python simulator enforces all ULTRON cost & zero-lookahead rules by default. |

---

## 2. Execution Realism & Anti-Bias Guarantees

Every `EventDrivenSimulator.run()` invocation accepts and persists an explicit `BacktestAssumptions` record alongside the resulting `BacktestResult`:

### 2.1 Zero-Lookahead Execution Delay
- Signals generated on closed bar `t` are queued as `_PendingOrder`s and **never** filled at bar `t`'s close.
- With `execution_delay_bars >= 1` (default `1`), orders execute at bar `t + 1` open (`open_{t+1}`), eliminating same-bar future close bias.

### 2.2 Conservative Intrabar Fill Ordering (`SL_FIRST`)
When evaluating an open position across bar `k` with `[O_k, H_k, L_k, C_k]`:
1. **Gap-Through-Open Check:** If `O_k` opens beyond `stop_loss` (or `take_profit`), the fill occurs at the adverse open price `O_k` (never assuming fill at the better limit/stop price during a weekend or news gap).
2. **Simultaneous SL & TP Hit (`SL_FIRST`):** If both `stop_loss` and `take_profit` fall inside `[L_k, H_k]` on the same bar, `SL_FIRST` **always** resolves the stop-loss first, preventing optimistic intrabar path assumptions.

### 2.3 Full Cost, Swap & Session Modeling
- **Bid/Ask & Variable Spread:** Applies half-spread on entry and exit (`default_spread_pips` or bar-level `spread_pips` multiplied by `spread_multiplier`).
- **Adverse Slippage:** Configurable `slippage_pips` applied adversely on entry and exit (and amplified under cost-stress testing).
- **Commission:** Exact `InstrumentSpec.commission_per_lot` converted from `quote_currency` to `account_currency` via `convert_amount()`.
- **Overnight Swap / Rollover:** Accrued whenever a position crosses `rollover_time_utc` (`22:00:00 UTC`), applying `3x` swap on `triple_swap_day` (`WEDNESDAY`) across `POINTS`, `PERCENTAGE`, or `QUOTE_CURRENCY` calculation modes.
- **Session & Break Restrictions:** Respects `is_fx_weekend_closed()` and `is_gold_daily_break()` (`22:00–23:00 UTC` for `XAUUSD`), rejecting fills during closed market windows.
- **Partial Fills & Order Rejections:** Models liquidity/volume caps (`partial_fill_ratio`), `min_lot` downward rounding (`spec.normalize_lot`), and insufficient free margin rejections.

---

## 3. Canonical Performance Metrics & Annualization (`metrics.py`)

Daily equity curves are constructed via `extract_daily_equity_and_returns()` (grouping equity points by UTC date) and annualized with **252 trading days** (`annualization_days = 252`).

### Explicit `INSUFFICIENT_DATA` & `NOT_APPLICABLE` Guards
`compute_performance_metrics()` wraps every ratio in `MetricValue(value, status, reason)` and **never** emits `NaN`, `Inf`, or misleading `0.0`:
- `status == "INSUFFICIENT_DATA"` when `total_trades < min_trades` (default `10` for general metrics, `20` for DSR/PBO) or daily return observations `< 2`.
- `status == "NOT_APPLICABLE"` when:
  - Daily return standard deviation `sigma == 0` (Sharpe / Sortino)
  - Gross loss `== 0` (Profit Factor)
  - Max drawdown `== 0` (Calmar / Recovery Factor)

### Computed Metric Suite
Total Return (%), CAGR (%), Annualized Volatility (%), Sharpe Ratio, Sortino Ratio, Calmar Ratio, Max Drawdown (% & $ & Duration), Ulcer Index, Profit Factor, Expectancy ($ and R-multiple), Win Rate (%), Avg Win / Loss Ratio, Payoff Ratio, Recovery Factor, Tail Ratio (95th / 5th percentile), Historical VaR (95%), CVaR / Expected Shortfall (95%), Portfolio Turnover, Exposure Time (%), Total Commission / Spread / Slippage / Swap Drag, **Deflated Sharpe Ratio (DSR)**, and **Probability of Backtest Overfitting (PBO)**.
