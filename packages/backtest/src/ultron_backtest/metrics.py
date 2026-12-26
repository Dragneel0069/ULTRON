"""Performance metrics, canonical 252-day annualization, DSR, PBO (CSCV), and strict guards."""

from __future__ import annotations

import itertools
import math
from collections import OrderedDict
from collections.abc import Sequence

import numpy as np
from scipy.stats import kurtosis as scipy_kurtosis
from scipy.stats import norm
from scipy.stats import skew as scipy_skew

from ultron_backtest.models import (
    BacktestTrade,
    EquityPoint,
    MetricValue,
    PerformanceMetrics,
)
from ultron_common.schemas import BacktestAssumptions

EULER_MASCHERONI = 0.5772156649015329


def _ok(value: float) -> MetricValue:
    val = float(value)
    if not math.isfinite(val):
        return MetricValue(value=None, status="NOT_APPLICABLE", reason="Non-finite result")
    return MetricValue(value=round(val, 6), status="OK", reason="")


def _insuff(reason: str) -> MetricValue:
    return MetricValue(value=None, status="INSUFFICIENT_DATA", reason=reason)


def _na(reason: str) -> MetricValue:
    return MetricValue(value=None, status="NOT_APPLICABLE", reason=reason)


def extract_daily_equity_and_returns(
    equity_curve: Sequence[EquityPoint],
    initial_capital: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Group equity points by UTC date (taking end-of-day equity) and compute daily simple returns."""
    if not equity_curve:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    by_day: OrderedDict[object, float] = OrderedDict()
    for pt in equity_curve:
        by_day[pt.ts_utc.date()] = float(pt.equity_acct)

    day_values = list(by_day.values())
    if len(day_values) >= 2 and abs(day_values[0] - initial_capital) <= 1e-9:
        series = np.asarray(day_values, dtype=np.float64)
    else:
        series = np.asarray([float(initial_capital), *day_values], dtype=np.float64)

    if len(series) < 2:
        return series, np.array([], dtype=np.float64)

    prev = series[:-1]
    curr = series[1:]
    valid = prev > 0.0
    if not np.all(valid):
        returns = np.where(valid, (curr - prev) / np.where(valid, prev, 1.0), 0.0)
    else:
        returns = (curr - prev) / prev
    return series, returns


def compute_deflated_sharpe_ratio(
    daily_returns: np.ndarray,
    *,
    num_trials: int = 1,
    trades_count: int = 0,
    min_trades: int = 20,
    sr_benchmark_std: float | None = None,
) -> MetricValue:
    """Compute Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio (DSR) in [0, 1].

    Uses non-annualized daily Sharpe ratio, sample skewness, raw kurtosis, and expected
    maximum Sharpe ratio across `num_trials` independent strategy configurations.
    """
    if trades_count < min_trades:
        return _insuff(f"Requires >= {min_trades} trades for DSR (got {trades_count})")
    n_obs = len(daily_returns)
    if n_obs < 10:
        return _insuff(f"Requires >= 10 daily return observations for DSR (got {n_obs})")

    sigma = float(np.std(daily_returns, ddof=1))
    if not math.isfinite(sigma) or sigma <= 1e-12:
        return _na("Daily return standard deviation is zero (sigma == 0)")

    sr_hat = float(np.mean(daily_returns)) / sigma
    skew_val = float(scipy_skew(daily_returns, bias=False)) if n_obs >= 3 else 0.0
    if not math.isfinite(skew_val):
        skew_val = 0.0
    # Bailey & Lopez de Prado uses non-excess (Pearson) kurtosis where Normal = 3.0
    kurt_pearson = float(scipy_kurtosis(daily_returns, fisher=False, bias=False)) if n_obs >= 4 else 3.0
    if not math.isfinite(kurt_pearson):
        kurt_pearson = 3.0

    trials = max(1, int(num_trials))
    if trials == 1:
        sr_star = 0.0
    else:
        # Under H0: SR_n ~ N(0, sr_std^2). If empirical cross-trial SR std is absent,
        # approximate per-period SR dispersion as sqrt(1 / (T - 1)).
        sr_std = (
            float(sr_benchmark_std)
            if sr_benchmark_std is not None and sr_benchmark_std > 0
            else math.sqrt(1.0 / max(1, n_obs - 1))
        )
        z1 = float(norm.ppf(1.0 - 1.0 / trials))
        z2 = float(norm.ppf(1.0 - 1.0 / (trials * math.e)))
        sr_star = sr_std * ((1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2)

    variance_term = 1.0 - skew_val * sr_hat + ((kurt_pearson - 1.0) / 4.0) * (sr_hat**2)
    if variance_term <= 1e-12 or n_obs <= 1:
        return _na("Degenerate Sharpe variance estimator")

    sr_estimator_std = math.sqrt(variance_term / (n_obs - 1))
    if sr_estimator_std <= 1e-12:
        return _na("Sharpe estimator standard error is zero")

    z_score = (sr_hat - sr_star) / sr_estimator_std
    dsr = float(norm.cdf(z_score))
    return _ok(dsr)


def compute_pbo_cscv(
    trial_returns_matrix: np.ndarray | Sequence[Sequence[float]] | None,
    *,
    trades_count: int = 0,
    min_trades: int = 20,
    n_partitions: int = 8,
) -> MetricValue:
    """Compute Probability of Backtest Overfitting (PBO) via CSCV (Bailey et al. 2017).

    `trial_returns_matrix` has shape (T, N) where rows are chronological periods
    and columns are N >= 2 candidate configurations.
    """
    if trades_count < min_trades:
        return _insuff(f"Requires >= {min_trades} trades for PBO (got {trades_count})")
    if trial_returns_matrix is None:
        return _not_applicable_or_insuff_trials()

    mat = np.asarray(trial_returns_matrix, dtype=np.float64)
    if mat.ndim != 2 or mat.shape[1] < 2:
        return _na("PBO requires >= 2 trial return series columns")
    if not np.all(np.isfinite(mat)):
        return _na("PBO trial_returns_matrix contains NaN or Inf values")
    n_periods, n_trials = mat.shape
    if n_periods < 8:
        return _insuff(f"PBO requires >= 8 chronological periods (got {n_periods})")

    s_parts = min(n_partitions, n_periods // 2)
    if s_parts % 2 == 1:
        s_parts -= 1
    if s_parts < 4:
        return _insuff(f"Not enough periods ({n_periods}) for at least 4 CSCV partitions")

    # Trim remainder rows from the start so all S partitions have equal length
    usable = (n_periods // s_parts) * s_parts
    mat = mat[n_periods - usable :]
    blocks = np.array_split(mat, s_parts, axis=0)

    def _perf(arr: np.ndarray) -> np.ndarray:
        means = np.mean(arr, axis=0)
        stds = np.std(arr, axis=0, ddof=1) if arr.shape[0] > 1 else np.ones(n_trials)
        safe_stds = np.where(stds > 1e-12, stds, 1.0)
        out_arr: np.ndarray = np.where(stds > 1e-12, means / safe_stds, means * 1e6)
        return out_arr

    half = s_parts // 2
    overfit_count = 0
    total_combos = 0

    for is_indices in itertools.combinations(range(s_parts), half):
        is_set = set(is_indices)
        oos_indices = [idx for idx in range(s_parts) if idx not in is_set]
        is_mat = np.vstack([blocks[i] for i in is_indices])
        oos_mat = np.vstack([blocks[i] for i in oos_indices])

        is_perf = _perf(is_mat)
        oos_perf = _perf(oos_mat)

        best_idx = int(np.argmax(is_perf))
        best_oos = float(oos_perf[best_idx])

        # Relative rank omega_bar in (0, 1)
        rank = float(np.sum(oos_perf <= best_oos))
        omega = min(max(rank / (n_trials + 1.0), 1e-6), 1.0 - 1e-6)
        logit = math.log(omega / (1.0 - omega))
        if logit <= 0.0:
            overfit_count += 1
        total_combos += 1

    if total_combos == 0:
        return _na("No valid CSCV combinations")
    return _ok(overfit_count / total_combos)


def _not_applicable_or_insuff_trials() -> MetricValue:
    return _na("Multiple trial return series not provided for CSCV PBO")


def compute_performance_metrics(
    trades: Sequence[BacktestTrade],
    equity_curve: Sequence[EquityPoint],
    *,
    assumptions: BacktestAssumptions | None = None,
    num_trials: int = 1,
    trial_returns_matrix: np.ndarray | Sequence[Sequence[float]] | None = None,
) -> PerformanceMetrics:
    """Compute all required ULTRON backtest metrics with strict guards and 252-day annualization."""
    cfg = assumptions or BacktestAssumptions()
    initial_capital = float(cfg.initial_capital_acct)
    ann_days = int(cfg.annualization_days)
    min_trades = int(cfg.min_trades_for_metrics)
    min_overfit_trades = int(cfg.min_trades_for_overfitting)

    total_trades = len(trades)
    wins = [t.net_pnl_acct for t in trades if t.net_pnl_acct > 0.0]
    losses = [t.net_pnl_acct for t in trades if t.net_pnl_acct < 0.0]
    breakevens = [t.net_pnl_acct for t in trades if t.net_pnl_acct == 0.0]

    total_commissions = float(sum(t.commission_acct for t in trades))
    total_spread_drag = float(sum(t.spread_drag_acct for t in trades))
    total_slippage_drag = float(sum(t.slippage_drag_acct for t in trades))
    total_swap_drag = float(sum(-t.swap_acct for t in trades))
    total_cost_drag = total_commissions + total_spread_drag + total_slippage_drag + total_swap_drag
    net_pnl = float(sum(t.net_pnl_acct for t in trades))

    # Equity curve & drawdown analysis (bar-level)
    if equity_curve:
        eq_arr = np.asarray([float(pt.equity_acct) for pt in equity_curve], dtype=np.float64)
        final_equity = float(eq_arr[-1])
        running_peak = np.maximum.accumulate(np.maximum(eq_arr, initial_capital))
        dd_acct_arr = np.maximum(0.0, running_peak - eq_arr)
        dd_pct_arr = np.where(running_peak > 0.0, (dd_acct_arr / running_peak) * 100.0, 0.0)
        max_dd_acct_val = float(np.max(dd_acct_arr))
        max_dd_pct_val = float(np.max(dd_pct_arr))
        ulcer_val = float(np.sqrt(np.mean(dd_pct_arr**2)))

        # Drawdown duration (bars and calendar days)
        max_dd_bars = 0
        max_dd_days = 0.0
        peak_val = initial_capital
        peak_ts = equity_curve[0].ts_utc
        cur_dd_bars = 0
        for pt in equity_curve:
            if pt.equity_acct >= peak_val:
                peak_val = pt.equity_acct
                peak_ts = pt.ts_utc
                cur_dd_bars = 0
            else:
                cur_dd_bars += 1
                max_dd_bars = max(max_dd_bars, cur_dd_bars)
                dur_days = (pt.ts_utc - peak_ts).total_seconds() / 86400.0
                max_dd_days = max(max_dd_days, dur_days)

        exposed_bars = sum(1 for pt in equity_curve if pt.open_positions > 0)
        exposure_pct_val = (exposed_bars / len(equity_curve)) * 100.0
    else:
        final_equity = initial_capital + net_pnl
        max_dd_acct_val = 0.0
        max_dd_pct_val = 0.0
        ulcer_val = 0.0
        max_dd_bars = 0
        max_dd_days = 0.0
        exposure_pct_val = 0.0

    _, daily_returns = extract_daily_equity_and_returns(equity_curve, initial_capital)
    n_obs = len(daily_returns)

    # Guarded series-level metrics
    if n_obs < 2:
        obs_reason = f"Requires >= 2 daily observations (got {n_obs})"
        total_return_mv = _insuff(obs_reason) if not equity_curve else _ok(((final_equity / initial_capital) - 1.0) * 100.0)
        max_dd_pct_mv = _insuff(obs_reason) if not equity_curve else _ok(max_dd_pct_val)
        max_dd_acct_mv = _insuff(obs_reason) if not equity_curve else _ok(max_dd_acct_val)
        ulcer_mv = _insuff(obs_reason)
        exposure_mv = _insuff(obs_reason) if not equity_curve else _ok(exposure_pct_val)
    else:
        total_return_mv = _ok(((final_equity / initial_capital) - 1.0) * 100.0)
        max_dd_pct_mv = _ok(max_dd_pct_val)
        max_dd_acct_mv = _ok(max_dd_acct_val)
        ulcer_mv = _ok(ulcer_val)
        exposure_mv = _ok(exposure_pct_val)

    # Guarded trade-count & statistical metrics
    if total_trades < min_trades:
        t_reason = f"Requires >= {min_trades} trades (got {total_trades})"
        cagr_mv = _insuff(t_reason)
        ann_vol_mv = _insuff(t_reason)
        sharpe_mv = _insuff(t_reason)
        sortino_mv = _insuff(t_reason)
        calmar_mv = _insuff(t_reason)
        pf_mv = _insuff(t_reason)
        exp_acct_mv = _insuff(t_reason)
        exp_r_mv = _insuff(t_reason)
        win_rate_mv = _insuff(t_reason)
        avg_wl_mv = _insuff(t_reason)
        payoff_mv = _insuff(t_reason)
        recovery_mv = _insuff(t_reason)
        tail_mv = _insuff(t_reason)
        var_mv = _insuff(t_reason)
        cvar_mv = _insuff(t_reason)
        turnover_mv = _insuff(t_reason)
    elif n_obs < 2:
        obs_reason = f"Requires >= 2 daily return observations (got {n_obs})"
        cagr_mv = _insuff(obs_reason)
        ann_vol_mv = _insuff(obs_reason)
        sharpe_mv = _insuff(obs_reason)
        sortino_mv = _insuff(obs_reason)
        calmar_mv = _insuff(obs_reason)
        tail_mv = _insuff(obs_reason)
        var_mv = _insuff(obs_reason)
        cvar_mv = _insuff(obs_reason)
        # Trade-only metrics can still compute when trades >= min_trades
        pf_mv = _compute_profit_factor(wins, losses)
        exp_acct_mv = _ok(net_pnl / total_trades)
        exp_r_mv = _compute_expectancy_r(trades)
        win_rate_mv = _ok((len(wins) / total_trades) * 100.0)
        avg_wl_mv = _compute_avg_win_loss(wins, losses)
        payoff_mv = avg_wl_mv
        recovery_mv = (
            _na("Max drawdown is zero (max_dd == 0)")
            if max_dd_acct_val <= 1e-12
            else _ok(net_pnl / max_dd_acct_val)
        )
        total_notional = float(sum(t.notional_acct for t in trades))
        turnover_mv = _ok(total_notional / initial_capital)
    else:
        # Both total_trades >= min_trades and n_obs >= 2
        mean_r = float(np.mean(daily_returns))
        std_r = float(np.std(daily_returns, ddof=1))

        cagr_val: float | None
        if final_equity <= 0.0:
            cagr_val = -100.0
            cagr_mv = _ok(cagr_val)
        else:
            try:
                cagr_raw = (((final_equity / initial_capital) ** (ann_days / n_obs)) - 1.0) * 100.0
                if not math.isfinite(cagr_raw):
                    cagr_val = None
                    cagr_mv = _na("CAGR calculation overflowed finite float range")
                else:
                    cagr_val = cagr_raw
                    cagr_mv = _ok(cagr_val)
            except OverflowError:
                cagr_val = None
                cagr_mv = _na("CAGR calculation overflowed finite float range")
        ann_vol_mv = _ok(std_r * math.sqrt(ann_days) * 100.0)

        if std_r <= 1e-12:
            sharpe_mv = _na("Daily return volatility is zero (sigma == 0)")
        else:
            sharpe_mv = _ok((mean_r / std_r) * math.sqrt(ann_days))

        downside_sq = np.minimum(daily_returns, 0.0) ** 2
        downside_dev = float(np.sqrt(np.mean(downside_sq)))
        if downside_dev <= 1e-12:
            sortino_mv = _na("Downside deviation is zero (downside sigma == 0)")
        else:
            sortino_mv = _ok((mean_r / downside_dev) * math.sqrt(ann_days))

        if max_dd_pct_val <= 1e-12:
            calmar_mv = _na("Max drawdown is zero (max_dd == 0)")
            recovery_mv = _na("Max drawdown is zero (max_dd == 0)")
        else:
            calmar_mv = (
                _na("CAGR not finite (Calmar undefined)")
                if cagr_val is None
                else _ok(cagr_val / max_dd_pct_val)
            )
            recovery_mv = _ok(net_pnl / max_dd_acct_val)

        pf_mv = _compute_profit_factor(wins, losses)
        exp_acct_mv = _ok(net_pnl / total_trades)
        exp_r_mv = _compute_expectancy_r(trades)
        win_rate_mv = _ok((len(wins) / total_trades) * 100.0)
        avg_wl_mv = _compute_avg_win_loss(wins, losses)
        payoff_mv = avg_wl_mv

        p95 = float(np.percentile(daily_returns, 95))
        p05 = float(np.percentile(daily_returns, 5))
        if abs(p05) <= 1e-12:
            tail_mv = _na("5th percentile return is zero")
        else:
            tail_mv = _ok(abs(p95) / abs(p05))

        var_mv = _ok(max(0.0, -p05 * 100.0))
        tail_losses = daily_returns[daily_returns <= p05]
        cvar_val = -float(np.mean(tail_losses)) * 100.0 if len(tail_losses) > 0 else -p05 * 100.0
        cvar_mv = _ok(max(0.0, cvar_val))

        total_notional = float(sum(t.notional_acct for t in trades))
        turnover_mv = _ok(total_notional / initial_capital)

    dsr_mv = compute_deflated_sharpe_ratio(
        daily_returns,
        num_trials=num_trials,
        trades_count=total_trades,
        min_trades=min_overfit_trades,
    )
    pbo_mv = compute_pbo_cscv(
        trial_returns_matrix,
        trades_count=total_trades,
        min_trades=min_overfit_trades,
    )

    return PerformanceMetrics(
        annualization_days=ann_days,
        annualization_convention=(
            f"Daily equity curve returns annualized by sqrt({ann_days}) / {ann_days} trading days"
        ),
        total_trades=total_trades,
        winning_trades=len(wins),
        losing_trades=len(losses),
        breakeven_trades=len(breakevens),
        observation_count=n_obs,
        total_return_pct=total_return_mv,
        net_pnl_acct=round(net_pnl, 6),
        cagr_pct=cagr_mv,
        annualized_volatility_pct=ann_vol_mv,
        sharpe_ratio=sharpe_mv,
        sortino_ratio=sortino_mv,
        calmar_ratio=calmar_mv,
        max_drawdown_pct=max_dd_pct_mv,
        max_drawdown_acct=max_dd_acct_mv,
        max_drawdown_duration_bars=max_dd_bars,
        max_drawdown_duration_days=round(max_dd_days, 4),
        ulcer_index=ulcer_mv,
        profit_factor=pf_mv,
        expectancy_acct=exp_acct_mv,
        expectancy_r=exp_r_mv,
        win_rate_pct=win_rate_mv,
        avg_win_loss_ratio=avg_wl_mv,
        payoff_ratio=payoff_mv,
        recovery_factor=recovery_mv,
        tail_ratio=tail_mv,
        var_95_pct=var_mv,
        cvar_95_pct=cvar_mv,
        turnover=turnover_mv,
        exposure_time_pct=exposure_mv,
        total_commissions_acct=round(total_commissions, 6),
        total_spread_drag_acct=round(total_spread_drag, 6),
        total_slippage_drag_acct=round(total_slippage_drag, 6),
        total_swap_drag_acct=round(total_swap_drag, 6),
        total_cost_drag_acct=round(total_cost_drag, 6),
        deflated_sharpe_ratio=dsr_mv,
        probability_of_backtest_overfitting=pbo_mv,
    )


def _compute_profit_factor(wins: list[float], losses: list[float]) -> MetricValue:
    gross_win = float(sum(wins))
    gross_loss = float(abs(sum(losses)))
    if gross_loss <= 1e-12:
        return _na("Gross loss is zero (gross_loss == 0)")
    return _ok(gross_win / gross_loss)


def _compute_avg_win_loss(wins: list[float], losses: list[float]) -> MetricValue:
    if not losses:
        return _na("No losing trades (gross_loss == 0)")
    if not wins:
        return _ok(0.0)
    avg_win = float(sum(wins)) / len(wins)
    avg_loss = float(abs(sum(losses))) / len(losses)
    if avg_loss <= 1e-12:
        return _na("Average loss is zero")
    return _ok(avg_win / avg_loss)


def _compute_expectancy_r(trades: Sequence[BacktestTrade]) -> MetricValue:
    r_vals = [float(t.r_multiple) for t in trades if t.r_multiple is not None]
    if not r_vals:
        return _na("Trades have no stop-loss defined for R-multiple calculation")
    return _ok(sum(r_vals) / len(r_vals))
