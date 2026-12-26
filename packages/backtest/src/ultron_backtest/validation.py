"""Statistical validation, HoldoutGuard, Walk-Forward, Purged CV, MC/Bootstrap, Stability & Stress."""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

import numpy as np

from ultron_backtest.metrics import compute_performance_metrics
from ultron_backtest.models import (
    BacktestResult,
    BacktestTrade,
    BootstrapCI,
    CostStressLevel,
    CostStressResult,
    CrossInstrumentItem,
    CrossInstrumentResult,
    EquityPoint,
    HoldoutSlice,
    MetricValue,
    MonteCarloResult,
    ParamSensitivityItem,
    ParamSensitivityResult,
    ParamStabilityResult,
    PurgedCVFold,
    PurgedCVResult,
    RegimeBreakdown,
    StrategyEvaluator,
    WalkForwardFold,
    WalkForwardResult,
)
from ultron_backtest.simulator import EventDrivenSimulator, StrategyCallable
from ultron_common.enums import MarketRegime, Timeframe
from ultron_common.errors import HoldoutContaminationError
from ultron_common.schemas import BacktestAssumptions, Bar
from ultron_storage.db import StorageEngines
from ultron_storage.models import HoldoutLockORM

StrategyFactory = Callable[[Mapping[str, Any]], StrategyEvaluator | StrategyCallable]


def compute_bars_slice_sha256(bars: Sequence[Bar]) -> str:
    """Compute a deterministic SHA-256 digest for a slice of market bars."""
    h = hashlib.sha256()
    for b in bars:
        row = (
            f"{b.symbol}|{b.timeframe.value}|{b.open_time_utc.isoformat()}|"
            f"{b.open:.8f}|{b.high:.8f}|{b.low:.8f}|{b.close:.8f}|{b.volume:.6f}\n"
        )
        h.update(row.encode("utf-8"))
    return h.hexdigest()


class HoldoutGuard:
    """Persists and enforces locked final holdout slices in Lab DB `holdout_locks`."""

    def __init__(self, storage: StorageEngines) -> None:
        self._storage = storage

    def register_lock(
        self,
        *,
        dataset_id: str,
        symbol: str,
        timeframe: Timeframe,
        holdout_bars: Sequence[Bar],
    ) -> HoldoutSlice:
        if not holdout_bars:
            raise ValueError("Holdout bars cannot be empty")
        slice_hash = compute_bars_slice_sha256(holdout_bars)
        start_utc = holdout_bars[0].open_time_utc
        end_utc = holdout_bars[-1].close_time_utc
        canon_sym = symbol.strip().upper()

        with self._storage.lab_session() as session:
            existing = (
                session.query(HoldoutLockORM)
                .filter(
                    HoldoutLockORM.dataset_id == dataset_id,
                    HoldoutLockORM.symbol == canon_sym,
                    HoldoutLockORM.timeframe == timeframe.value,
                )
                .first()
            )
            if existing is not None:
                if existing.slice_sha256 != slice_hash:
                    raise HoldoutContaminationError(
                        "Locked holdout slice hash mismatch: dataset boundary modified",
                        details={"dataset_id": dataset_id, "symbol": canon_sym},
                    )
                return HoldoutSlice(
                    dataset_id=existing.dataset_id,
                    symbol=existing.symbol,
                    timeframe=Timeframe(existing.timeframe),
                    holdout_start_utc=existing.holdout_start_utc,
                    holdout_end_utc=existing.holdout_end_utc,
                    slice_sha256=existing.slice_sha256,
                    locked=existing.locked,
                    access_count=existing.access_count,
                )

            row = HoldoutLockORM(
                lock_id=str(uuid4()),
                dataset_id=dataset_id,
                symbol=canon_sym,
                timeframe=timeframe.value,
                holdout_start_utc=start_utc,
                holdout_end_utc=end_utc,
                slice_sha256=slice_hash,
                access_count=0,
                locked=True,
            )
            session.add(row)
            session.flush()
            return HoldoutSlice(
                dataset_id=row.dataset_id,
                symbol=row.symbol,
                timeframe=Timeframe(row.timeframe),
                holdout_start_utc=row.holdout_start_utc,
                holdout_end_utc=row.holdout_end_utc,
                slice_sha256=row.slice_sha256,
                locked=row.locked,
                access_count=row.access_count,
            )

    def evaluate_once(
        self,
        *,
        dataset_id: str,
        symbol: str,
        timeframe: Timeframe,
        holdout_bars: Sequence[Bar],
        evaluator: Callable[[Sequence[Bar]], Any],
        is_tuning: bool = False,
    ) -> Any:
        """Execute a single final evaluation against a locked holdout; block tuning or repeat access."""
        if is_tuning:
            raise HoldoutContaminationError(
                "Tuning or parameter optimization against a locked final holdout is forbidden",
                details={"dataset_id": dataset_id, "symbol": symbol},
            )
        if not holdout_bars:
            raise ValueError("Holdout bars cannot be empty")
        slice_hash = compute_bars_slice_sha256(holdout_bars)
        canon_sym = symbol.strip().upper()

        with self._storage.lab_session() as session:
            row = (
                session.query(HoldoutLockORM)
                .filter(
                    HoldoutLockORM.dataset_id == dataset_id,
                    HoldoutLockORM.symbol == canon_sym,
                    HoldoutLockORM.timeframe == timeframe.value,
                )
                .first()
            )
            if row is None:
                row = HoldoutLockORM(
                    lock_id=str(uuid4()),
                    dataset_id=dataset_id,
                    symbol=canon_sym,
                    timeframe=timeframe.value,
                    holdout_start_utc=holdout_bars[0].open_time_utc,
                    holdout_end_utc=holdout_bars[-1].close_time_utc,
                    slice_sha256=slice_hash,
                    access_count=0,
                    locked=True,
                )
                session.add(row)
                session.flush()
            elif row.slice_sha256 != slice_hash:
                raise HoldoutContaminationError(
                    "Holdout slice SHA-256 mismatch against locked record",
                    details={"dataset_id": dataset_id, "symbol": canon_sym},
                )

            if row.locked and row.access_count >= 1:
                raise HoldoutContaminationError(
                    f"Locked final holdout for {dataset_id}/{canon_sym} already accessed "
                    f"{row.access_count} time(s); repeated evaluation forbidden",
                    details={
                        "dataset_id": dataset_id,
                        "symbol": canon_sym,
                        "access_count": row.access_count,
                    },
                )

            row.access_count += 1
            session.flush()

        return evaluator(holdout_bars)


def chronological_split(
    bars: Sequence[Bar],
    *,
    train_ratio: float = 0.60,
    val_ratio: float = 0.20,
    test_ratio: float = 0.20,
) -> tuple[list[Bar], list[Bar], list[Bar]]:
    """Split bars strictly chronologically into non-overlapping train, validation, and holdout sets."""
    if abs((train_ratio + val_ratio + test_ratio) - 1.0) > 1e-6:
        raise ValueError("train_ratio + val_ratio + test_ratio must equal 1.0")
    if train_ratio <= 0 or val_ratio <= 0 or test_ratio <= 0:
        raise ValueError("All split ratios must be positive")
    ordered = sorted(bars, key=lambda b: b.open_time_utc)
    n = len(ordered)
    if n < 3:
        raise ValueError("At least 3 bars are required for train/val/test split")
    i_train = max(1, int(n * train_ratio))
    i_val = max(i_train + 1, int(n * (train_ratio + val_ratio)))
    if i_val >= n:
        i_val = n - 1
        i_train = min(i_train, i_val - 1)
    return ordered[:i_train], ordered[i_train:i_val], ordered[i_val:]


def _score_backtest(res: BacktestResult) -> float:
    sr = res.metrics.sharpe_ratio
    if sr.status == "OK" and sr.value is not None:
        return float(sr.value)
    ret = res.metrics.total_return_pct
    if ret.status == "OK" and ret.value is not None:
        return float(ret.value) * 0.01
    return float(res.metrics.net_pnl_acct) * 1e-5


def run_walk_forward(
    strategy_factory: StrategyFactory,
    param_grid: Mapping[str, Sequence[Any]],
    bars: Sequence[Bar],
    symbol: str,
    timeframe: Timeframe,
    *,
    n_splits: int = 4,
    train_ratio: float = 0.50,
    window_type: Literal["anchored", "rolling"] = "anchored",
    assumptions: BacktestAssumptions | None = None,
    simulator: EventDrivenSimulator | None = None,
) -> WalkForwardResult:
    """Anchored or rolling Walk-Forward Analysis with strictly causal parameter selection."""
    if n_splits < 2:
        raise ValueError("Walk-forward requires at least 2 splits")
    if not (0.2 <= train_ratio <= 0.85):
        raise ValueError("train_ratio must be in [0.2, 0.85]")

    ordered = sorted(bars, key=lambda b: b.open_time_utc)
    n = len(ordered)
    initial_train = int(n * train_ratio)
    remaining = n - initial_train
    if initial_train < 10 or remaining < 2 * n_splits:
        raise ValueError(
            f"Not enough bars ({n}) for walk-forward with {n_splits} splits"
        )

    sim = simulator or EventDrivenSimulator()
    cfg = assumptions or BacktestAssumptions()
    keys = list(param_grid.keys())
    combos = (
        [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*param_grid.values())]
        if keys
        else [{}]
    )
    if not combos:
        raise ValueError("param_grid produced zero candidate parameter combinations")

    folds: list[WalkForwardFold] = []
    stitched_trades: list[BacktestTrade] = []
    stitched_equity: list[EquityPoint] = []
    running_equity_offset = 0.0

    for k in range(n_splits):
        test_start = initial_train + (k * remaining) // n_splits
        test_end = initial_train + ((k + 1) * remaining) // n_splits
        train_start = 0 if window_type == "anchored" else max(0, test_start - initial_train)
        train_bars = ordered[train_start:test_start]
        test_bars = ordered[test_start:test_end]
        if len(train_bars) < 3 or len(test_bars) < 2:
            raise ValueError(f"Walk-forward fold {k + 1} has insufficient bars")

        best_params = combos[0]
        best_obj = -math.inf
        for params in combos:
            strat = strategy_factory(params)
            train_res = sim.run_single(strat, train_bars, symbol, timeframe, assumptions=cfg)
            obj = _score_backtest(train_res)
            if obj > best_obj:
                best_obj = obj
                best_params = params

        winner_strat = strategy_factory(best_params)
        oos_res = sim.run_single(winner_strat, test_bars, symbol, timeframe, assumptions=cfg)

        stitched_trades.extend(oos_res.trades)
        if oos_res.equity_curve:
            base_cap = float(cfg.initial_capital_acct)
            for pt in oos_res.equity_curve:
                adj_eq = pt.equity_acct + running_equity_offset
                adj_bal = pt.balance_acct + running_equity_offset
                stitched_equity.append(
                    EquityPoint(
                        ts_utc=pt.ts_utc,
                        balance_acct=round(adj_bal, 6),
                        equity_acct=round(adj_eq, 6),
                        drawdown_pct=pt.drawdown_pct,
                        open_positions=pt.open_positions,
                        exposure_notional_acct=pt.exposure_notional_acct,
                    )
                )
            running_equity_offset += oos_res.equity_curve[-1].balance_acct - base_cap

        folds.append(
            WalkForwardFold(
                fold_index=k + 1,
                window_type=window_type,
                train_start_utc=train_bars[0].open_time_utc,
                train_end_utc=train_bars[-1].close_time_utc,
                test_start_utc=test_bars[0].open_time_utc,
                test_end_utc=test_bars[-1].close_time_utc,
                selected_params=dict(best_params),
                train_objective=round(best_obj, 6),
                oos_metrics=oos_res.metrics,
                oos_trades_count=len(oos_res.trades),
            )
        )

    stitched_metrics = compute_performance_metrics(
        stitched_trades, stitched_equity, assumptions=cfg
    )
    pos_folds = sum(1 for f in folds if f.oos_metrics.net_pnl_acct > 0.0)
    return WalkForwardResult(
        symbol=symbol.strip().upper(),
        timeframe=timeframe,
        window_type=window_type,
        folds=folds,
        stitched_oos_metrics=stitched_metrics,
        positive_folds=pos_folds,
        total_folds=len(folds),
    )


def purged_embargoed_cv_splits(
    n_obs: int,
    *,
    n_folds: int = 5,
    purge_bars: int = 5,
    embargo_bars: int = 24,
) -> list[tuple[list[int], list[int], int, int]]:
    """Generate Purged & Embargoed K-Fold chronological index splits."""
    if n_folds < 2:
        raise ValueError("n_folds must be >= 2")
    if n_obs < n_folds * 2:
        raise ValueError(f"Not enough observations ({n_obs}) for {n_folds} folds")

    splits: list[tuple[list[int], list[int], int, int]] = []
    for k in range(n_folds):
        t_start = (k * n_obs) // n_folds
        t_end = ((k + 1) * n_obs) // n_folds
        test_idx = list(range(t_start, t_end))

        purge_start = max(0, t_start - purge_bars)
        embargo_end = min(n_obs, t_end + embargo_bars)

        train_idx = [
            i for i in range(n_obs) if i < purge_start or i >= embargo_end
        ]
        purged_cnt = t_start - purge_start
        embargoed_cnt = embargo_end - t_end
        splits.append((train_idx, test_idx, purged_cnt, embargoed_cnt))
    return splits


def run_purged_cv(
    strategy: StrategyEvaluator | StrategyCallable,
    bars: Sequence[Bar],
    symbol: str,
    timeframe: Timeframe,
    *,
    n_folds: int = 5,
    purge_bars: int = 5,
    embargo_bars: int = 24,
    assumptions: BacktestAssumptions | None = None,
    simulator: EventDrivenSimulator | None = None,
) -> PurgedCVResult:
    """Evaluate a strategy across Purged & Embargoed K-Fold out-of-sample segments."""
    ordered = sorted(bars, key=lambda b: b.open_time_utc)
    splits = purged_embargoed_cv_splits(
        len(ordered), n_folds=n_folds, purge_bars=purge_bars, embargo_bars=embargo_bars
    )
    sim = simulator or EventDrivenSimulator()
    cfg = assumptions or BacktestAssumptions()

    folds: list[PurgedCVFold] = []
    sharpes: list[float] = []
    returns: list[float] = []

    for idx, (train_idx, test_idx, purged_cnt, embargoed_cnt) in enumerate(splits):
        test_bars = [ordered[i] for i in test_idx]
        if len(test_bars) < 2:
            continue
        res = sim.run_single(strategy, test_bars, symbol, timeframe, assumptions=cfg)
        folds.append(
            PurgedCVFold(
                fold_index=idx + 1,
                train_indices_count=len(train_idx),
                test_indices_count=len(test_idx),
                purged_count=purged_cnt,
                embargoed_count=embargoed_cnt,
                oos_metrics=res.metrics,
            )
        )
        if res.metrics.sharpe_ratio.status == "OK" and res.metrics.sharpe_ratio.value is not None:
            sharpes.append(res.metrics.sharpe_ratio.value)
        if (
            res.metrics.total_return_pct.status == "OK"
            and res.metrics.total_return_pct.value is not None
        ):
            returns.append(res.metrics.total_return_pct.value)

    mean_sr = (
        MetricValue(value=round(sum(sharpes) / len(sharpes), 6), status="OK")
        if sharpes
        else MetricValue(
            value=None,
            status="INSUFFICIENT_DATA",
            reason="No purged CV fold produced a valid Sharpe ratio",
        )
    )
    mean_ret = round(sum(returns) / len(returns), 6) if returns else 0.0

    return PurgedCVResult(
        symbol=symbol.strip().upper(),
        timeframe=timeframe,
        n_folds=n_folds,
        purge_bars=purge_bars,
        embargo_bars=embargo_bars,
        folds=folds,
        mean_oos_sharpe=mean_sr,
        mean_oos_return_pct=mean_ret,
    )


def run_monte_carlo_permutation(
    trades: Sequence[BacktestTrade],
    *,
    initial_capital: float = 100000.0,
    n_sims: int = 500,
    seed: int = 42,
) -> MonteCarloResult:
    """Trade-order permutation Monte Carlo to test path-dependent drawdown bounds."""
    if not trades:
        raise ValueError("Monte Carlo permutation requires at least 1 trade")
    if initial_capital <= 0:
        raise ValueError("initial_capital must be positive")

    pnls = np.asarray([float(t.net_pnl_acct) for t in trades], dtype=np.float64)
    rng = np.random.default_rng(seed)

    term_returns = np.empty(n_sims, dtype=np.float64)
    max_dds = np.empty(n_sims, dtype=np.float64)

    for i in range(n_sims):
        perm = rng.permutation(pnls)
        eq = initial_capital + np.cumsum(perm)
        curve = np.insert(eq, 0, initial_capital)
        peaks = np.maximum.accumulate(curve)
        dds = np.where(peaks > 0.0, ((peaks - curve) / peaks) * 100.0, 0.0)
        term_returns[i] = ((eq[-1] / initial_capital) - 1.0) * 100.0
        max_dds[i] = float(np.max(dds))

    return MonteCarloResult(
        simulations=n_sims,
        seed=seed,
        trades_count=len(trades),
        return_p05_pct=round(float(np.percentile(term_returns, 5)), 6),
        return_p50_pct=round(float(np.percentile(term_returns, 50)), 6),
        return_p95_pct=round(float(np.percentile(term_returns, 95)), 6),
        max_dd_p05_pct=round(float(np.percentile(max_dds, 5)), 6),
        max_dd_p50_pct=round(float(np.percentile(max_dds, 50)), 6),
        max_dd_p95_pct=round(float(np.percentile(max_dds, 95)), 6),
        probability_of_loss_pct=round(float(np.mean(term_returns < 0.0) * 100.0), 4),
    )


def run_block_bootstrap(
    daily_returns: Sequence[float] | np.ndarray,
    *,
    n_sims: int = 500,
    block_size: int = 5,
    horizon_days: int = 60,
    seed: int = 42,
) -> BootstrapCI:
    """Block-bootstrap resampling preserving autocorrelation in daily returns."""
    rets = np.asarray(daily_returns, dtype=np.float64)
    n = len(rets)
    if n < 2:
        raise ValueError("Block bootstrap requires at least 2 daily return observations")
    eff_block = max(1, min(block_size, n, horizon_days))
    rng = np.random.default_rng(seed)

    sim_returns = np.empty(n_sims, dtype=np.float64)
    sim_dds = np.empty(n_sims, dtype=np.float64)
    n_blocks = math.ceil(horizon_days / eff_block)

    for i in range(n_sims):
        starts = rng.integers(0, n, size=n_blocks)
        sampled = []
        for s in starts:
            for offset in range(eff_block):
                sampled.append(rets[(s + offset) % n])
        path_rets = np.asarray(sampled[:horizon_days], dtype=np.float64)
        eq = np.cumprod(1.0 + path_rets)
        curve = np.insert(eq, 0, 1.0)
        peaks = np.maximum.accumulate(curve)
        dds = np.where(peaks > 0.0, ((peaks - curve) / peaks) * 100.0, 0.0)
        sim_returns[i] = (eq[-1] - 1.0) * 100.0
        sim_dds[i] = float(np.max(dds))

    return BootstrapCI(
        simulations=n_sims,
        block_size=eff_block,
        horizon_days=horizon_days,
        seed=seed,
        return_p05_pct=round(float(np.percentile(sim_returns, 5)), 6),
        return_p50_pct=round(float(np.percentile(sim_returns, 50)), 6),
        return_p95_pct=round(float(np.percentile(sim_returns, 95)), 6),
        max_dd_p50_pct=round(float(np.percentile(sim_dds, 50)), 6),
        max_dd_p95_pct=round(float(np.percentile(sim_dds, 95)), 6),
        probability_of_loss_pct=round(float(np.mean(sim_returns < 0.0) * 100.0), 4),
    )


def analyze_parameter_stability(
    param_results: Sequence[tuple[Mapping[str, Any], float]],
    best_params: Mapping[str, Any],
    *,
    neighbor_threshold: float = 0.70,
    min_plateau_ratio: float = 0.50,
) -> ParamStabilityResult:
    """Measure neighboring plateau ratio around `best_params` in a parameter grid."""
    if not param_results:
        raise ValueError("param_results cannot be empty")

    keys = sorted(best_params.keys())
    axis_values: dict[str, list[Any]] = {k: [] for k in keys}
    for params, _ in param_results:
        for k in keys:
            val = params.get(k)
            if val not in axis_values[k]:
                axis_values[k].append(val)
    for k in keys:
        with contextlib.suppress(TypeError):
            axis_values[k].sort()

    best_coord = tuple(axis_values[k].index(best_params[k]) for k in keys)
    best_obj = -math.inf
    coord_map: dict[tuple[int, ...], float] = {}
    for params, obj in param_results:
        coord = tuple(axis_values[k].index(params[k]) for k in keys)
        coord_map[coord] = float(obj)
        if coord == best_coord:
            best_obj = float(obj)

    if not math.isfinite(best_obj):
        best_obj = max(float(o) for _, o in param_results)

    neighbors: list[float] = []
    for coord, obj in coord_map.items():
        if coord == best_coord:
            continue
        l1_dist = sum(abs(a - b) for a, b in zip(coord, best_coord, strict=True))
        if l1_dist == 1:
            neighbors.append(obj)

    if not neighbors:
        return ParamStabilityResult(
            best_params=dict(best_params),
            best_objective=round(best_obj, 6),
            neighbor_count=0,
            plateau_neighbors=0,
            plateau_ratio=1.0 if best_obj > 0 else 0.0,
            threshold_ratio=neighbor_threshold,
            is_stable=best_obj > 0,
        )

    if best_obj <= 0.0:
        plateau = 0
    else:
        cutoff = neighbor_threshold * best_obj
        plateau = sum(1 for v in neighbors if v >= cutoff)

    ratio = plateau / len(neighbors)
    return ParamStabilityResult(
        best_params=dict(best_params),
        best_objective=round(best_obj, 6),
        neighbor_count=len(neighbors),
        plateau_neighbors=plateau,
        plateau_ratio=round(ratio, 6),
        threshold_ratio=neighbor_threshold,
        is_stable=(best_obj > 0.0 and ratio >= min_plateau_ratio),
    )


def analyze_parameter_sensitivity(
    strategy_factory: StrategyFactory,
    base_params: Mapping[str, Any],
    bars: Sequence[Bar],
    symbol: str,
    timeframe: Timeframe,
    *,
    perturbations: Sequence[float] = (-0.25, -0.10, 0.10, 0.25),
    max_degradation_pct: float = 50.0,
    assumptions: BacktestAssumptions | None = None,
    simulator: EventDrivenSimulator | None = None,
) -> ParamSensitivityResult:
    """Test sensitivity of numeric parameters to +/-10% and +/-25% perturbations."""
    sim = simulator or EventDrivenSimulator()
    cfg = assumptions or BacktestAssumptions()

    base_res = sim.run_single(
        strategy_factory(base_params), bars, symbol, timeframe, assumptions=cfg
    )
    base_obj = _score_backtest(base_res)

    items: list[ParamSensitivityItem] = []
    worst_deg = 0.0

    for k, v in base_params.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if v == 0:
            continue
        for pct in perturbations:
            raw_new = v * (1.0 + pct)
            if isinstance(v, int):
                new_val: int | float = max(1, round(raw_new)) if v >= 1 else round(raw_new)
                if new_val == v:
                    new_val = v + (1 if pct > 0 else -1)
                    if v >= 1:
                        new_val = max(1, new_val)
            else:
                new_val = round(raw_new, 6)

            mod_params = dict(base_params)
            mod_params[k] = new_val
            try:
                res = sim.run_single(
                    strategy_factory(mod_params), bars, symbol, timeframe, assumptions=cfg
                )
                obj = _score_backtest(res)
            except Exception:
                obj = -abs(base_obj) - 1.0

            if abs(base_obj) > 1e-9:
                deg_pct = max(0.0, ((base_obj - obj) / abs(base_obj)) * 100.0)
            else:
                deg_pct = 0.0 if obj >= base_obj else 100.0
            worst_deg = max(worst_deg, deg_pct)

            items.append(
                ParamSensitivityItem(
                    param_name=k,
                    perturbation_pct=round(pct * 100.0, 2),
                    base_value=float(v),
                    perturbed_value=float(new_val),
                    objective_value=round(obj, 6),
                    degradation_pct=round(deg_pct, 4),
                )
            )

    return ParamSensitivityResult(
        base_objective=round(base_obj, 6),
        items=items,
        worst_degradation_pct=round(worst_deg, 4),
        is_robust=worst_deg <= max_degradation_pct,
    )


def run_cost_stress_test(
    strategy: StrategyEvaluator | StrategyCallable,
    bars: Sequence[Bar],
    symbol: str,
    timeframe: Timeframe,
    *,
    multipliers: Sequence[float] = (1.0, 1.5, 2.0, 3.0),
    base_assumptions: BacktestAssumptions | None = None,
    simulator: EventDrivenSimulator | None = None,
) -> CostStressResult:
    """Run transaction cost stress tests across 1.0x, 1.5x, 2.0x, 3.0x cost multipliers."""
    sim = simulator or EventDrivenSimulator()
    base = base_assumptions or BacktestAssumptions()
    levels: list[CostStressLevel] = []

    for mult in multipliers:
        stressed = base.model_copy(
            update={
                "spread_multiplier": base.spread_multiplier * mult,
                "slippage_pips": base.slippage_pips * mult,
                "commission_multiplier": base.commission_multiplier * mult,
            }
        )
        res = sim.run_single(strategy, bars, symbol, timeframe, assumptions=stressed)
        m = res.metrics
        levels.append(
            CostStressLevel(
                multiplier=mult,
                net_pnl_acct=m.net_pnl_acct,
                total_return_pct=m.total_return_pct,
                sharpe_ratio=m.sharpe_ratio,
                profit_factor=m.profit_factor,
                max_drawdown_pct=m.max_drawdown_pct,
                profitable=m.net_pnl_acct > 0.0,
            )
        )

    survives_2x = any(lvl.multiplier >= 2.0 and lvl.profitable for lvl in levels)
    survives_3x = any(lvl.multiplier >= 3.0 and lvl.profitable for lvl in levels)
    return CostStressResult(
        levels=levels,
        survives_2x=survives_2x,
        survives_3x=survives_3x,
    )


def analyze_regime_breakdown(
    trades: Sequence[BacktestTrade],
    *,
    regime_overrides: Mapping[datetime, MarketRegime] | None = None,
) -> list[RegimeBreakdown]:
    """Compute per-regime performance breakdown across closed backtest trades."""
    grouped: dict[MarketRegime, list[BacktestTrade]] = defaultdict(list)
    for t in trades:
        reg = regime_overrides.get(t.entry_time_utc, t.regime) if regime_overrides else t.regime
        grouped[reg].append(t)

    out: list[RegimeBreakdown] = []
    for reg, r_trades in sorted(grouped.items(), key=lambda kv: kv[0].value):
        n = len(r_trades)
        wins = [t.net_pnl_acct for t in r_trades if t.net_pnl_acct > 0]
        losses = [t.net_pnl_acct for t in r_trades if t.net_pnl_acct < 0]
        net = float(sum(t.net_pnl_acct for t in r_trades))
        gross_win = float(sum(wins))
        gross_loss = float(abs(sum(losses)))

        wr = MetricValue(value=round((len(wins) / n) * 100.0, 4), status="OK")
        exp = MetricValue(value=round(net / n, 6), status="OK")
        if gross_loss <= 1e-12:
            pf = MetricValue(value=None, status="NOT_APPLICABLE", reason="Gross loss is zero")
        else:
            pf = MetricValue(value=round(gross_win / gross_loss, 6), status="OK")

        out.append(
            RegimeBreakdown(
                regime=reg,
                trades_count=n,
                win_rate_pct=wr,
                net_pnl_acct=round(net, 6),
                profit_factor=pf,
                expectancy_acct=exp,
            )
        )
    return out


def run_cross_instrument_robustness(
    strategy: StrategyEvaluator | StrategyCallable,
    bars_by_symbol: Mapping[str, Sequence[Bar]],
    timeframe: Timeframe,
    *,
    assumptions: BacktestAssumptions | None = None,
    simulator: EventDrivenSimulator | None = None,
) -> CrossInstrumentResult:
    """Evaluate strategy consistency across multiple FX/Gold instruments."""
    if not bars_by_symbol:
        raise ValueError("bars_by_symbol cannot be empty")
    sim = simulator or EventDrivenSimulator()
    cfg = assumptions or BacktestAssumptions()

    items: list[CrossInstrumentItem] = []
    for sym, bars in bars_by_symbol.items():
        res = sim.run_single(strategy, bars, sym, timeframe, assumptions=cfg)
        m = res.metrics
        items.append(
            CrossInstrumentItem(
                symbol=sym.strip().upper(),
                trades_count=m.total_trades,
                net_pnl_acct=m.net_pnl_acct,
                sharpe_ratio=m.sharpe_ratio,
                max_drawdown_pct=m.max_drawdown_pct,
                profitable=m.net_pnl_acct > 0.0,
            )
        )

    prof_cnt = sum(1 for item in items if item.profitable)
    total = len(items)
    return CrossInstrumentResult(
        items=items,
        profitable_count=prof_cnt,
        total_instruments=total,
        pass_rate=round(prof_cnt / total, 6) if total > 0 else 0.0,
    )
