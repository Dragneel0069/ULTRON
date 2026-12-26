"""Fast NumPy/Polars vectorized multi-parameter screener with strict causal alignment."""

from __future__ import annotations

import importlib.util
import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import polars as pl

from ultron_backtest.models import MetricValue, ScreenerCandidate, ScreenerResult
from ultron_common.enums import Timeframe
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import BacktestAssumptions, Bar, FxRateLookup
from ultron_universe.converter import solve_conversion_rate
from ultron_universe.instruments import InstrumentSpec, default_universe

VectorSignalFn = Callable[[pl.DataFrame, Mapping[str, Any]], np.ndarray]


def is_vectorbt_available() -> bool:
    """Return True if optional `vectorbt` package is installed."""
    return importlib.util.find_spec("vectorbt") is not None


def bars_to_polars(bars: Sequence[Bar]) -> pl.DataFrame:
    """Convert closed Bar sequence to a chronologically sorted Polars DataFrame."""
    if not bars:
        raise ValueError("Cannot build Polars DataFrame from empty bar sequence")
    for idx in range(1, len(bars)):
        if bars[idx].open_time_utc <= bars[idx - 1].open_time_utc:
            raise LookaheadViolationError(
                "Non-monotonic or duplicate timestamps detected in vectorized bars"
            )
    for b in bars:
        if not b.is_closed:
            raise LookaheadViolationError("Vectorized screener accepts strictly closed bars only")
    return pl.DataFrame(
        {
            "open_time_utc": [b.open_time_utc for b in bars],
            "close_time_utc": [b.close_time_utc for b in bars],
            "open": [float(b.open) for b in bars],
            "high": [float(b.high) for b in bars],
            "low": [float(b.low) for b in bars],
            "close": [float(b.close) for b in bars],
            "volume": [float(b.volume) for b in bars],
            "spread_pips": [float(b.spread_pips) for b in bars],
        }
    )


def builtin_ma_crossover_signal(df: pl.DataFrame, params: Mapping[str, Any]) -> np.ndarray:
    """Causal dual-SMA crossover signal in {-1, 0, 1}."""
    fast = int(params.get("fast_period", 10))
    slow = int(params.get("slow_period", 30))
    if fast < 1 or slow <= fast:
        raise ValueError(f"Invalid MA parameters: fast={fast}, slow={slow}")
    closes = df["close"].to_numpy().astype(np.float64)
    n = len(closes)
    sig = np.zeros(n, dtype=np.int8)
    if n < slow:
        return sig
    csum = np.cumsum(np.insert(closes, 0, 0.0))
    fast_ma = np.empty(n, dtype=np.float64)
    slow_ma = np.empty(n, dtype=np.float64)
    fast_ma[:] = np.nan
    slow_ma[:] = np.nan
    fast_ma[fast - 1 :] = (csum[fast:] - csum[:-fast]) / fast
    slow_ma[slow - 1 :] = (csum[slow:] - csum[:-slow]) / slow
    valid = ~np.isnan(slow_ma)
    sig[valid & (fast_ma > slow_ma)] = 1
    sig[valid & (fast_ma < slow_ma)] = -1
    return sig


class VectorizedScreener:
    """Fast NumPy/Polars multi-parameter screener enforcing causal execution & cost drag."""

    def __init__(self, universe_registry: Any | None = None) -> None:
        self._universe = universe_registry or default_universe()

    def screen(
        self,
        bars: Sequence[Bar],
        symbol: str,
        timeframe: Timeframe,
        param_grid: Mapping[str, Sequence[Any]],
        *,
        signal_fn: VectorSignalFn = builtin_ma_crossover_signal,
        assumptions: BacktestAssumptions | None = None,
        spec: InstrumentSpec | None = None,
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        use_vectorbt_if_installed: bool = False,
    ) -> ScreenerResult:
        cfg = assumptions or BacktestAssumptions()
        inst = spec or self._universe.get(symbol)
        df = bars_to_polars(bars)

        opens = df["open"].to_numpy().astype(np.float64)
        closes = df["close"].to_numpy().astype(np.float64)
        spread_pips_arr = df["spread_pips"].to_numpy().astype(np.float64)
        n = len(closes)
        if n < 3:
            raise ValueError("Vectorized screener requires at least 3 bars")

        # Causal execution at bar t+1 open: position held from t+1 open to t+2 open
        # For the final bar n-1, exit mark is close[n-1].
        next_open = np.empty(n, dtype=np.float64)
        next_open[:-1] = opens[1:]
        next_open[-1] = closes[-1]
        bar_open_ret = np.where(opens > 0.0, (next_open - opens) / opens, 0.0)

        # Effective half-spread + slippage + commission cost per side in price/notional fraction
        default_spread = np.full(n, inst.default_spread_pips, dtype=np.float64)
        raw_spread_pips = (
            np.where(spread_pips_arr > 0.0, spread_pips_arr, default_spread)
            if cfg.spread_mode == "VARIABLE_DATA"
            else default_spread
        )
        half_spread_price = 0.5 * raw_spread_pips * cfg.spread_multiplier * inst.pip_size
        slippage_price = cfg.slippage_pips * inst.pip_size
        # Commission per 1.0 standard lot (in account currency) divided by notional in account currency
        acct_ccy = cfg.account_currency.strip().upper()
        if inst.quote_currency == acct_ccy:
            notional_acct = np.maximum(opens * inst.contract_size, 1e-9)
        elif inst.base_currency == acct_ccy:
            notional_acct = np.full(n, max(float(inst.contract_size), 1e-9), dtype=np.float64)
        else:
            rate_map: dict[str, float] = {}
            if isinstance(fx_rates, FxRateLookup):
                rate_map.update(fx_rates.rates)
            elif fx_rates is not None:
                rate_map.update({str(k): float(v) for k, v in fx_rates.items()})
            rate_map.setdefault(inst.canonical_symbol, float(opens[0]))
            q_to_acct, _ = solve_conversion_rate(inst.quote_currency, acct_ccy, rate_map)
            notional_acct = np.maximum(opens * inst.contract_size * q_to_acct, 1e-9)

        comm_per_side_frac = (
            inst.commission_per_lot * cfg.commission_multiplier
        ) / notional_acct
        one_way_cost_frac = ((half_spread_price + slippage_price) / np.maximum(opens, 1e-9)) + comm_per_side_frac

        keys = list(param_grid.keys())
        combos = (
            [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*param_grid.values())]
            if keys
            else [{}]
        )

        candidates: list[ScreenerCandidate] = []
        engine_used = "ultron_polars_numpy"

        ann_days = float(cfg.annualization_days)
        min_trades = int(cfg.min_trades_for_metrics)

        for params in combos:
            try:
                raw_sig = np.asarray(signal_fn(df, params), dtype=np.int8)
            except ValueError:
                continue
            if len(raw_sig) != n:
                raise ValueError(
                    f"signal_fn returned length {len(raw_sig)}, expected {n}"
                )

            # Strict causal shift: signal emitted at close[t] takes position at open[t+1]
            pos = np.zeros(n, dtype=np.int8)
            pos[1:] = np.clip(raw_sig[:-1], -1, 1)

            # Position transitions occur at bar t open when pos[t] != pos[t-1]
            prev_pos = np.zeros(n, dtype=np.int8)
            prev_pos[1:] = pos[:-1]
            turnover_units = np.abs(pos - prev_pos).astype(np.float64)

            gross_ret = pos.astype(np.float64) * bar_open_ret
            cost_drag = turnover_units * one_way_cost_frac
            net_ret = gross_ret - cost_drag

            equity = np.cumprod(1.0 + net_ret)
            total_ret_pct = float((equity[-1] - 1.0) * 100.0)
            running_peak = np.maximum.accumulate(np.maximum(equity, 1.0))
            dd_pct = np.where(running_peak > 0.0, (running_peak - equity) / running_peak * 100.0, 0.0)
            max_dd_pct = float(np.max(dd_pct))

            # Estimate trade entries and trade PnLs
            entries = np.where((pos != 0) & (pos != prev_pos))[0]
            trades_count = int(len(entries))
            wins_count = 0
            if trades_count > 0:
                trade_ends = np.append(entries[1:], n)
                for start_i, end_i in zip(entries, trade_ends, strict=True):
                    # End at first zero or reversal
                    seg_pos = pos[start_i:end_i]
                    non_match = np.where(seg_pos != pos[start_i])[0]
                    stop_i = start_i + int(non_match[0]) if len(non_match) > 0 else end_i
                    seg_ret = float(np.prod(1.0 + net_ret[start_i:stop_i]) - 1.0)
                    if seg_ret > 0.0:
                        wins_count += 1

            # Group by day for canonical 252-day Sharpe guard
            dates = df["close_time_utc"].dt.date().to_list()
            daily_eq: dict[object, float] = {}
            for d_val, eq_val in zip(dates, equity, strict=True):
                daily_eq[d_val] = float(eq_val)
            day_arr = np.asarray([1.0, *daily_eq.values()], dtype=np.float64)
            day_rets = np.diff(day_arr) / day_arr[:-1]

            if trades_count < min_trades:
                sharpe_mv = MetricValue(
                    value=None,
                    status="INSUFFICIENT_DATA",
                    reason=f"Requires >= {min_trades} trades (got {trades_count})",
                )
                wr_mv = MetricValue(
                    value=None,
                    status="INSUFFICIENT_DATA",
                    reason=f"Requires >= {min_trades} trades (got {trades_count})",
                )
            else:
                wr_mv = MetricValue(
                    value=round((wins_count / trades_count) * 100.0, 4),
                    status="OK",
                )
                if len(day_rets) < 2:
                    sharpe_mv = MetricValue(
                        value=None,
                        status="INSUFFICIENT_DATA",
                        reason=f"Requires >= 2 daily obs (got {len(day_rets)})",
                    )
                else:
                    std_d = float(np.std(day_rets, ddof=1))
                    if not math.isfinite(std_d) or std_d <= 1e-12:
                        sharpe_mv = MetricValue(
                            value=None,
                            status="NOT_APPLICABLE",
                            reason="Daily return volatility is zero",
                        )
                    else:
                        sr = (float(np.mean(day_rets)) / std_d) * math.sqrt(ann_days)
                        sharpe_mv = MetricValue(value=round(sr, 6), status="OK")

            candidates.append(
                ScreenerCandidate(
                    params=dict(params),
                    total_return_pct=round(total_ret_pct, 6),
                    sharpe_ratio=sharpe_mv,
                    max_drawdown_pct=round(max_dd_pct, 6),
                    trades_count=trades_count,
                    win_rate_pct=wr_mv,
                    total_cost_drag_pct=round(float(np.sum(cost_drag) * 100.0), 6),
                )
            )

        def _sort_key(c: ScreenerCandidate) -> tuple[int, float, float]:
            has_sr = 1 if c.sharpe_ratio.status == "OK" and c.sharpe_ratio.value is not None else 0
            sr_val = c.sharpe_ratio.value if c.sharpe_ratio.value is not None else -1e9
            return (has_sr, sr_val, c.total_return_pct)

        candidates.sort(key=_sort_key, reverse=True)
        best_params = dict(candidates[0].params) if candidates else None

        return ScreenerResult(
            symbol=inst.canonical_symbol,
            timeframe=timeframe,
            engine=engine_used,
            bars_count=n,
            candidates=candidates,
            best_params=best_params,
            causal_alignment_enforced=True,
        )
