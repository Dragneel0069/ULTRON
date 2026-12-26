# STATISTICAL_VALIDATION.md — Overfitting Prevention & Robustness Suite

`packages/backtest/src/ultron_backtest/validation.py` and `metrics.py` implement ULTRON's institutional statistical validation suite to guard against data snooping, train-test contamination, and fragile parameter peaks.

---

## 1. Chronological Splitting & Locked Final Holdout (`HoldoutGuard`)

1. **`chronological_split(bars, train_ratio=0.60, val_ratio=0.20, holdout_ratio=0.20)`:** Partitions data strictly chronologically (never random shuffling) into Train, Validation, and Holdout slices.
2. **`HoldoutGuard` (`holdout_locks` table in Lab DB):**
   - Registers the final holdout slice's `(dataset_id, symbol, timeframe, start_utc, end_utc, slice_sha256)` with `locked=True`.
   - `assert_not_contaminated()` / `authorize_holdout_evaluation()`: Any attempt to run parameter sweeps, repeated optimization trials, or more than a single final evaluation against a locked holdout raises **`HoldoutContaminationError`**, guaranteeing an unspoiled out-of-sample seal.

---

## 2. Walk-Forward & Purged/Embargoed Cross-Validation

- **Anchored & Rolling Walk-Forward (`run_walk_forward`):**
  - Supports both `anchored=True` (expanding IS window) and `anchored=False` (rolling IS window).
  - Optimizes or evaluates on each in-sample fold, tests strictly on the subsequent out-of-sample fold, and reports `positive_folds / total_folds`, OOS Sharpe, and OOS net PnL.
- **Purged & Embargoed K-Fold CV (`purged_embargoed_cv_splits`, `run_purged_cv`):**
  - Removes training observations overlapping or adjacent to test fold boundaries and enforces an `embargo_bars` buffer (default `24` bars) after each test fold to prevent serial-correlation leakage across overlapping trade horizons.

---

## 3. Overfitting Diagnostics: DSR & PBO

### 3.1 Deflated Sharpe Ratio (`compute_deflated_sharpe_ratio`)
Implements Bailey & López de Prado (2014) DSR $\in [0, 1]$, correcting the observed daily Sharpe ratio $\widehat{SR}$ for:
- Sample skewness $\hat{\gamma}_3$ and Pearson kurtosis $\hat{\gamma}_4$
- Number of independent search trials $N$ (`num_trials`) via the expected maximum Sharpe under the null hypothesis $SR^*$:
  $$SR^* = \sigma_{SR}\left[(1 - \gamma) \Phi^{-1}\left(1 - \frac{1}{N}\right) + \gamma \Phi^{-1}\left(1 - \frac{1}{N e}\right)\right]$$
- Requires $\ge 20$ trades and $\ge 10$ daily observations; returns `INSUFFICIENT_DATA` otherwise.

### 3.2 Probability of Backtest Overfitting (`compute_pbo_cscv`)
Implements **Combinatorially Symmetric Cross-Validation (CSCV)** over $S$ even sub-matrices ($S \ge 4$) of trial return series:
- Evaluates all $\binom{S}{S/2}$ IS/OOS partitions, picks the IS-optimal strategy $n^*$ in each combination, computes its OOS relative rank $\omega_c \in (0, 1)$, and computes $\text{logit}(\omega_c) = \ln(\omega_c / (1 - \omega_c))$.
- $\text{PBO} = \mathbb{P}[\text{logit}(\omega_c) < 0]$ estimates the probability that the in-sample winner underperforms median out-of-sample performance.

---

## 4. Monte Carlo, Block Bootstrap, Sensitivity & Cost Stress

| Method | Function | Purpose |
|---|---|---|
| **Monte Carlo Permutation** | `run_monte_carlo_permutation` | Shuffles trade PnL sequences ($N=500$ simulations) to estimate percentile distribution of max drawdown and risk of ruin. |
| **Circular Block Bootstrap** | `run_block_bootstrap` | Resamples contiguous blocks of daily returns (`block_size=5`) preserving autocorrelation to construct 95% confidence intervals (`BootstrapCI`) for Sharpe and Total Return. |
| **Parameter Sensitivity** | `analyze_parameter_stability` / `analyze_parameter_sensitivity` | Perturbs numeric parameters by `±10%` to `±25%` and computes neighbor plateau ratio to reject brittle "needle-in-a-haystack" optima. |
| **Cost Stress Testing** | `run_cost_stress_test` | Re-simulates trades under `1.0x`, `1.5x`, `2.0x`, and `3.0x` spread, slippage, and commission multipliers. |
| **Regime & Cross-Instrument Robustness** | `analyze_regime_breakdown`, `run_cross_instrument_robustness` | Evaluates PnL/win-rate per `MarketRegime` and tests strategy transferability across sibling FX/Gold symbols. |
