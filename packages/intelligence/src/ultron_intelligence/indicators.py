"""Deterministic, zero-lookahead technical analysis indicators for Forex and Gold."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ultron_common.enums import Timeframe
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import Bar, UltronDTO
from ultron_common.time_utils import timeframe_seconds


@dataclass(frozen=True)
class MACDResult:
    macd_line: list[float | None]
    signal_line: list[float | None]
    histogram: list[float | None]


@dataclass(frozen=True)
class ADXResult:
    adx: list[float | None]
    plus_di: list[float | None]
    minus_di: list[float | None]


@dataclass(frozen=True)
class BollingerResult:
    upper: list[float | None]
    middle: list[float | None]
    lower: list[float | None]
    bandwidth: list[float | None]
    pct_b: list[float | None]


@dataclass(frozen=True)
class ChannelResult:
    upper: list[float | None]
    middle: list[float | None]
    lower: list[float | None]


class IndicatorSnapshot(UltronDTO):
    """Latest causal indicator readings at bar `as_of_idx`."""

    symbol: str
    timeframe: Timeframe
    as_of_utc: datetime
    bar_index: int
    close: float
    log_return: float | None = None
    sma_20: float | None = None
    ema_20: float | None = None
    ema_50: float | None = None
    ema_200: float | None = None
    rsi_14: float | None = None
    atr_14: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    macd_hist: float | None = None
    adx_14: float | None = None
    plus_di_14: float | None = None
    minus_di_14: float | None = None
    bb_upper: float | None = None
    bb_middle: float | None = None
    bb_lower: float | None = None
    bb_bandwidth: float | None = None
    bb_pct_b: float | None = None
    keltner_upper: float | None = None
    keltner_lower: float | None = None
    donchian_upper: float | None = None
    donchian_lower: float | None = None
    zscore_20: float | None = None
    ker_10: float | None = None
    realized_vol_20: float | None = None


def _slice_bars(
    bars: Sequence[Bar],
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[Bar]:
    if up_to_idx is not None:
        if up_to_idx < 0 or up_to_idx >= len(bars):
            raise LookaheadViolationError(
                f"up_to_idx={up_to_idx} out of valid range [0, {len(bars) - 1}]"
            )
        sliced = list(bars[: up_to_idx + 1])
    else:
        sliced = list(bars)

    if require_closed:
        for idx, b in enumerate(sliced):
            if not b.is_closed:
                raise LookaheadViolationError(
                    f"Unclosed bar at index {idx} ({b.open_time_utc.isoformat()}) violates zero-lookahead guard"
                )
    return sliced


def _extract_values(
    series_or_bars: Sequence[Bar] | Sequence[float | int | None],
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    if not series_or_bars:
        return []
    first = series_or_bars[0]
    if isinstance(first, Bar):
        bars = _slice_bars(
            series_or_bars,  # type: ignore[arg-type]
            up_to_idx=up_to_idx,
            require_closed=require_closed,
        )
        return [float(b.close) for b in bars]

    end = len(series_or_bars) if up_to_idx is None else up_to_idx + 1
    if up_to_idx is not None and (up_to_idx < 0 or up_to_idx >= len(series_or_bars)):
        raise LookaheadViolationError(
            f"up_to_idx={up_to_idx} out of valid range [0, {len(series_or_bars) - 1}]"
        )
    out: list[float | None] = []
    for v in series_or_bars[:end]:  # type: ignore[index]
        if v is None:
            out.append(None)
        else:
            fv = float(v)  # type: ignore[arg-type]
            out.append(fv if math.isfinite(fv) else None)
    return out


def log_returns(
    bars: Sequence[Bar],
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal bar-to-bar close log returns: ln(C_t / C_{t-1})."""
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    out: list[float | None] = [None] * len(sliced)
    for i in range(1, len(sliced)):
        prev_c = sliced[i - 1].close
        curr_c = sliced[i].close
        if prev_c > 0 and curr_c > 0:
            out[i] = math.log(curr_c / prev_c)
    return out


def sma(
    series_or_bars: Sequence[Bar] | Sequence[float | int | None],
    period: int = 20,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal Simple Moving Average over the trailing `period` valid samples."""
    if period < 1:
        raise ValueError("SMA period must be >= 1")
    vals = _extract_values(series_or_bars, up_to_idx=up_to_idx, require_closed=require_closed)
    out: list[float | None] = [None] * len(vals)
    for i in range(period - 1, len(vals)):
        win = vals[i - period + 1 : i + 1]
        if any(x is None for x in win):
            continue
        out[i] = sum(x for x in win if x is not None) / period
    return out


def ema(
    series_or_bars: Sequence[Bar] | Sequence[float | int | None],
    period: int = 20,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal Exponential Moving Average seeded by first valid SMA window."""
    if period < 1:
        raise ValueError("EMA period must be >= 1")
    vals = _extract_values(series_or_bars, up_to_idx=up_to_idx, require_closed=require_closed)
    out: list[float | None] = [None] * len(vals)
    alpha = 2.0 / (period + 1.0)
    prev_ema: float | None = None

    # Find first contiguous block of `period` non-None values to seed EMA causally
    for i in range(period - 1, len(vals)):
        if prev_ema is None:
            win = vals[i - period + 1 : i + 1]
            if any(x is None for x in win):
                continue
            prev_ema = sum(x for x in win if x is not None) / period
            out[i] = prev_ema
        else:
            curr = vals[i]
            if curr is None:
                continue
            prev_ema = alpha * curr + (1.0 - alpha) * prev_ema
            out[i] = prev_ema
    return out


def rsi(
    bars: Sequence[Bar],
    period: int = 14,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal Wilder Relative Strength Index in [0, 100]."""
    if period < 1:
        raise ValueError("RSI period must be >= 1")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    gains: list[float] = [0.0] * n
    losses: list[float] = [0.0] * n
    for i in range(1, n):
        delta = sliced[i].close - sliced[i - 1].close
        if delta > 0:
            gains[i] = delta
        elif delta < 0:
            losses[i] = -delta

    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period

    def _calc_rsi(ag: float, al: float) -> float:
        if al == 0.0 and ag == 0.0:
            return 50.0
        if al == 0.0:
            return 100.0
        rs = ag / al
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = _calc_rsi(avg_gain, avg_loss)
    for i in range(period + 1, n):
        avg_gain = ((avg_gain * (period - 1)) + gains[i]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[i]) / period
        out[i] = _calc_rsi(avg_gain, avg_loss)
    return out


def atr(
    bars: Sequence[Bar],
    period: int = 14,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal Wilder Average True Range."""
    if period < 1:
        raise ValueError("ATR period must be >= 1")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    out: list[float | None] = [None] * n
    if n < period:
        return out

    trs: list[float] = []
    for i, b in enumerate(sliced):
        if i == 0:
            trs.append(b.high - b.low)
        else:
            prev_c = sliced[i - 1].close
            trs.append(max(b.high - b.low, abs(b.high - prev_c), abs(b.low - prev_c)))

    curr_atr = sum(trs[:period]) / period
    out[period - 1] = curr_atr
    for i in range(period, n):
        curr_atr = ((curr_atr * (period - 1)) + trs[i]) / period
        out[i] = curr_atr
    return out


def macd(
    bars: Sequence[Bar],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> MACDResult:
    """Causal MACD line, signal EMA, and histogram."""
    if fast < 1 or slow <= fast or signal < 1:
        raise ValueError("MACD requires 1 <= fast < slow and signal >= 1")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    ema_fast = ema(sliced, fast, require_closed=False)
    ema_slow = ema(sliced, slow, require_closed=False)

    macd_line: list[float | None] = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(ema_fast, ema_slow, strict=True)
    ]
    signal_line = ema(macd_line, signal, require_closed=False)
    histogram: list[float | None] = [
        (m - sig) if (m is not None and sig is not None) else None
        for m, sig in zip(macd_line, signal_line, strict=True)
    ]
    return MACDResult(macd_line=macd_line, signal_line=signal_line, histogram=histogram)


def adx(
    bars: Sequence[Bar],
    period: int = 14,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> ADXResult:
    """Causal Wilder ADX, +DI, and -DI."""
    if period < 2:
        raise ValueError("ADX period must be >= 2")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    adx_line: list[float | None] = [None] * n
    plus_di: list[float | None] = [None] * n
    minus_di: list[float | None] = [None] * n
    if n <= period:
        return ADXResult(adx=adx_line, plus_di=plus_di, minus_di=minus_di)

    trs: list[float] = [0.0] * n
    plus_dms: list[float] = [0.0] * n
    minus_dms: list[float] = [0.0] * n
    for i in range(1, n):
        curr = sliced[i]
        prev = sliced[i - 1]
        trs[i] = max(curr.high - curr.low, abs(curr.high - prev.close), abs(curr.low - prev.close))
        up_move = curr.high - prev.high
        down_move = prev.low - curr.low
        plus_dms[i] = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dms[i] = down_move if (down_move > up_move and down_move > 0) else 0.0

    sm_tr = sum(trs[1 : period + 1])
    sm_pdm = sum(plus_dms[1 : period + 1])
    sm_mdm = sum(minus_dms[1 : period + 1])

    dxs: list[float | None] = [None] * n
    for i in range(period, n):
        if i > period:
            sm_tr = sm_tr - (sm_tr / period) + trs[i]
            sm_pdm = sm_pdm - (sm_pdm / period) + plus_dms[i]
            sm_mdm = sm_mdm - (sm_mdm / period) + minus_dms[i]
        if sm_tr > 0:
            pdi = 100.0 * (sm_pdm / sm_tr)
            mdi = 100.0 * (sm_mdm / sm_tr)
        else:
            pdi = 0.0
            mdi = 0.0
        plus_di[i] = pdi
        minus_di[i] = mdi
        di_sum = pdi + mdi
        dxs[i] = 100.0 * abs(pdi - mdi) / di_sum if di_sum > 0 else 0.0

    first_adx_idx = 2 * period - 1
    if n > first_adx_idx:
        init_dxs = [
            dx_v for j in range(period, first_adx_idx + 1) if (dx_v := dxs[j]) is not None
        ]
        if len(init_dxs) == period:
            curr_adx = sum(init_dxs) / period
            adx_line[first_adx_idx] = curr_adx
            for i in range(first_adx_idx + 1, n):
                dx_val = dxs[i]
                if dx_val is not None:
                    curr_adx = ((curr_adx * (period - 1)) + dx_val) / period
                    adx_line[i] = curr_adx

    return ADXResult(adx=adx_line, plus_di=plus_di, minus_di=minus_di)


def bollinger_bands(
    bars: Sequence[Bar],
    period: int = 20,
    num_std: float = 2.0,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> BollingerResult:
    """Causal Bollinger Bands with bandwidth and %B."""
    if period < 2 or num_std <= 0:
        raise ValueError("Bollinger Bands require period >= 2 and num_std > 0")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    upper: list[float | None] = [None] * n
    middle: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    bandwidth: list[float | None] = [None] * n
    pct_b: list[float | None] = [None] * n

    closes = [b.close for b in sliced]
    for i in range(period - 1, n):
        win = closes[i - period + 1 : i + 1]
        mean_v = sum(win) / period
        var_v = sum((x - mean_v) ** 2 for x in win) / period
        std_v = math.sqrt(var_v)
        up = mean_v + num_std * std_v
        lo = mean_v - num_std * std_v
        middle[i] = mean_v
        upper[i] = up
        lower[i] = lo
        bandwidth[i] = (up - lo) / mean_v if mean_v > 0 else 0.0
        pct_b[i] = (closes[i] - lo) / (up - lo) if (up - lo) > 1e-12 else 0.5

    return BollingerResult(
        upper=upper, middle=middle, lower=lower, bandwidth=bandwidth, pct_b=pct_b
    )


def keltner_channel(
    bars: Sequence[Bar],
    ema_period: int = 20,
    atr_period: int = 10,
    atr_mult: float = 2.0,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> ChannelResult:
    """Causal Keltner Channel (EMA middle +/- atr_mult * ATR)."""
    if atr_mult <= 0:
        raise ValueError("Keltner atr_mult must be > 0")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    mid = ema(sliced, ema_period, require_closed=False)
    atr_vals = atr(sliced, atr_period, require_closed=False)
    n = len(sliced)
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    for i in range(n):
        m = mid[i]
        a = atr_vals[i]
        if m is not None and a is not None:
            upper[i] = m + atr_mult * a
            lower[i] = m - atr_mult * a
    return ChannelResult(upper=upper, middle=mid, lower=lower)


def donchian_channel(
    bars: Sequence[Bar],
    period: int = 20,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> ChannelResult:
    """Causal Donchian Channel (trailing `period` high/low envelope)."""
    if period < 1:
        raise ValueError("Donchian period must be >= 1")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    upper: list[float | None] = [None] * n
    middle: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    for i in range(period - 1, n):
        win = sliced[i - period + 1 : i + 1]
        hi = max(b.high for b in win)
        lo = min(b.low for b in win)
        upper[i] = hi
        lower[i] = lo
        middle[i] = (hi + lo) * 0.5
    return ChannelResult(upper=upper, middle=middle, lower=lower)


def rolling_zscore(
    series_or_bars: Sequence[Bar] | Sequence[float | int | None],
    period: int = 20,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal rolling z-score over trailing `period` observations."""
    if period < 2:
        raise ValueError("rolling_zscore period must be >= 2")
    vals = _extract_values(series_or_bars, up_to_idx=up_to_idx, require_closed=require_closed)
    out: list[float | None] = [None] * len(vals)
    for i in range(period - 1, len(vals)):
        win = vals[i - period + 1 : i + 1]
        if any(x is None for x in win):
            continue
        nums = [x for x in win if x is not None]
        mean_v = sum(nums) / period
        var_v = sum((x - mean_v) ** 2 for x in nums) / period
        std_v = math.sqrt(var_v)
        out[i] = (nums[-1] - mean_v) / std_v if std_v > 1e-12 else 0.0
    return out


def kaufman_efficiency_ratio(
    bars: Sequence[Bar],
    period: int = 10,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal Kaufman Efficiency Ratio in [0, 1] measuring trend efficiency vs noise."""
    if period < 1:
        raise ValueError("Kaufman efficiency ratio period must be >= 1")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        direction = abs(sliced[i].close - sliced[i - period].close)
        volatility = sum(
            abs(sliced[j].close - sliced[j - 1].close) for j in range(i - period + 1, i + 1)
        )
        out[i] = min(1.0, direction / volatility) if volatility > 1e-12 else 0.0
    return out


def _infer_periods_per_year(timeframe: Timeframe) -> float:
    tf_sec = timeframe_seconds(timeframe)
    if tf_sec <= 0:
        return 252.0
    if tf_sec < 86400:
        return 252.0 * (86400.0 / tf_sec)
    if timeframe == Timeframe.D1:
        return 252.0
    if timeframe == Timeframe.W1:
        return 52.0
    return 12.0


def realized_volatility(
    bars: Sequence[Bar],
    period: int = 20,
    periods_per_year: float | None = None,
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> list[float | None]:
    """Causal annualized realized volatility from trailing `period` log returns."""
    if period < 2:
        raise ValueError("realized_volatility period must be >= 2")
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    n = len(sliced)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    ann_factor = math.sqrt(
        periods_per_year
        if periods_per_year is not None
        else _infer_periods_per_year(sliced[0].timeframe)
    )
    rets = log_returns(sliced, require_closed=False)
    for i in range(period, n):
        win = rets[i - period + 1 : i + 1]
        if any(r is None for r in win):
            continue
        nums = [r for r in win if r is not None]
        mean_r = sum(nums) / period
        var_r = sum((r - mean_r) ** 2 for r in nums) / max(1, period - 1)
        out[i] = math.sqrt(var_r) * ann_factor
    return out


def compute_indicator_snapshot(
    bars: Sequence[Bar],
    *,
    up_to_idx: int | None = None,
    require_closed: bool = True,
) -> IndicatorSnapshot:
    """Compute all core indicators causally up to `up_to_idx` and return the latest snapshot."""
    sliced = _slice_bars(bars, up_to_idx=up_to_idx, require_closed=require_closed)
    if not sliced:
        raise ValueError("Cannot compute IndicatorSnapshot on empty bar sequence")

    last_idx = len(sliced) - 1
    last_bar = sliced[last_idx]

    rets = log_returns(sliced, require_closed=False)
    sma20 = sma(sliced, 20, require_closed=False)
    ema20 = ema(sliced, 20, require_closed=False)
    ema50 = ema(sliced, 50, require_closed=False)
    ema200 = ema(sliced, 200, require_closed=False)
    rsi14 = rsi(sliced, 14, require_closed=False)
    atr14 = atr(sliced, 14, require_closed=False)
    macd_res = macd(sliced, require_closed=False)
    adx_res = adx(sliced, 14, require_closed=False)
    bb_res = bollinger_bands(sliced, 20, 2.0, require_closed=False)
    kc_res = keltner_channel(sliced, 20, 10, 2.0, require_closed=False)
    dc_res = donchian_channel(sliced, 20, require_closed=False)
    z20 = rolling_zscore(sliced, 20, require_closed=False)
    ker10 = kaufman_efficiency_ratio(sliced, 10, require_closed=False)
    rvol20 = realized_volatility(sliced, 20, require_closed=False)

    return IndicatorSnapshot(
        symbol=last_bar.symbol,
        timeframe=last_bar.timeframe,
        as_of_utc=last_bar.close_time_utc,
        bar_index=last_idx,
        close=last_bar.close,
        log_return=rets[last_idx],
        sma_20=sma20[last_idx],
        ema_20=ema20[last_idx],
        ema_50=ema50[last_idx],
        ema_200=ema200[last_idx],
        rsi_14=rsi14[last_idx],
        atr_14=atr14[last_idx],
        macd=macd_res.macd_line[last_idx],
        macd_signal=macd_res.signal_line[last_idx],
        macd_hist=macd_res.histogram[last_idx],
        adx_14=adx_res.adx[last_idx],
        plus_di_14=adx_res.plus_di[last_idx],
        minus_di_14=adx_res.minus_di[last_idx],
        bb_upper=bb_res.upper[last_idx],
        bb_middle=bb_res.middle[last_idx],
        bb_lower=bb_res.lower[last_idx],
        bb_bandwidth=bb_res.bandwidth[last_idx],
        bb_pct_b=bb_res.pct_b[last_idx],
        keltner_upper=kc_res.upper[last_idx],
        keltner_lower=kc_res.lower[last_idx],
        donchian_upper=dc_res.upper[last_idx],
        donchian_lower=dc_res.lower[last_idx],
        zscore_20=z20[last_idx],
        ker_10=ker10[last_idx],
        realized_vol_20=rvol20[last_idx],
    )
