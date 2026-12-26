"""Forex and Gold quantitative macro & cross-pair intelligence (zero-lookahead)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal

from ultron_common.enums import MarketSession, Timeframe
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import Bar, MacroSeriesPoint, UltronDTO
from ultron_common.time_utils import (
    classify_market_session,
    ensure_utc,
    is_fx_weekend_closed,
    is_gold_daily_break,
)
from ultron_intelligence.indicators import (
    adx,
    atr,
    ema,
    log_returns,
    realized_volatility,
)
from ultron_universe import parse_and_validate_pair

G10_CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD")

_POLICY_SERIES_MAP: dict[str, str] = {
    "FED_FUNDS": "USD",
    "ECB_DFR": "EUR",
    "BOE_BANK_RATE": "GBP",
    "BOJ_POLICY_RATE": "JPY",
    "RBA_CASH_RATE": "AUD",
    "BOC_POLICY_RATE": "CAD",
    "SNB_POLICY_RATE": "CHF",
    "RBNZ_OCR": "NZD",
}


class ForexIntelligenceSnapshot(UltronDTO):
    """Cross-sectional G10 currency strength, carry differentials, correlations, and session state."""

    as_of_utc: datetime
    timeframe: Timeframe
    currency_strength: dict[str, float]
    policy_rates: dict[str, float]
    carry_differentials: dict[str, float]
    pair_correlations: dict[str, dict[str, float]]
    session: MarketSession
    session_liquidity_state: Literal["HIGH", "NORMAL", "THIN", "CLOSED"]


class GoldIntelligenceSnapshot(UltronDTO):
    """XAUUSD trend, USD proxy inverse correlation, real-yield macro regime, and session vol."""

    as_of_utc: datetime
    timeframe: Timeframe
    symbol: str = "XAUUSD"
    trend_state: Literal["STRONG_BULL", "BULLISH", "NEUTRAL", "BEARISH", "STRONG_BEAR"]
    ema_slope_pct: float
    adx_14: float | None = None
    usd_proxy_correlation: float | None = None
    real_yield_level: float | None = None
    real_yield_change: float | None = None
    real_yield_regime: Literal[
        "FALLING_TAILWIND", "RISING_HEADWIND", "NEUTRAL", "UNAVAILABLE"
    ] = "UNAVAILABLE"
    session: MarketSession
    session_volatility_annualized: float | None = None
    atr_pct_of_price: float | None = None
    in_daily_rollover_break: bool = False


def select_point_in_time_macro(
    macro_points: Sequence[MacroSeriesPoint],
    as_of_utc: datetime,
) -> list[MacroSeriesPoint]:
    """Filter MacroSeriesPoint records to `available_at_utc <= as_of_utc` and highest `revision_seq`."""
    cutoff = ensure_utc(as_of_utc)
    best: dict[tuple[str, str], MacroSeriesPoint] = {}
    for pt in macro_points:
        if pt.available_at_utc > cutoff:
            continue
        key = (pt.series_id.upper(), pt.period_label)
        existing = best.get(key)
        if existing is None or (pt.revision_seq, pt.available_at_utc) > (
            existing.revision_seq,
            existing.available_at_utc,
        ):
            best[key] = pt
    return sorted(best.values(), key=lambda p: (p.series_id, p.release_time_utc))


def _filter_closed_bars_as_of(
    bars: Sequence[Bar],
    as_of: datetime | None,
) -> list[Bar]:
    filtered: list[Bar] = []
    for b in bars:
        if not b.is_closed:
            raise LookaheadViolationError(
                f"Unclosed bar {b.symbol} at {b.open_time_utc.isoformat()} in macro intelligence"
            )
        if as_of is None or b.close_time_utc <= as_of:
            filtered.append(b)
    filtered.sort(key=lambda b: b.close_time_utc)
    return filtered


def _pearson_corr(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 5:
        return None
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = sum((x - mx) ** 2 for x in xs)
    dy = sum((y - my) ** 2 for y in ys)
    denom = math.sqrt(dx * dy)
    if denom <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / denom))


def _session_liquidity_state(
    as_of: datetime,
    session: MarketSession,
) -> Literal["HIGH", "NORMAL", "THIN", "CLOSED"]:
    if is_fx_weekend_closed(as_of):
        return "CLOSED"
    if session == MarketSession.OVERLAP_LDN_NY:
        return "HIGH"
    if session in (MarketSession.LONDON, MarketSession.NEW_YORK):
        return "NORMAL"
    return "THIN"


def compute_forex_intelligence(
    bars_by_symbol: Mapping[str, Sequence[Bar]],
    *,
    as_of_utc: datetime | None = None,
    macro_points: Sequence[MacroSeriesPoint] = (),
    lookback_bars: int = 24,
    corr_window: int = 48,
) -> ForexIntelligenceSnapshot:
    """Compute G10 currency strength, point-in-time carry proxy, pair correlations, and liquidity."""
    if lookback_bars < 1 or corr_window < 5:
        raise ValueError("Invalid lookback_bars or corr_window")

    sliced_map: dict[str, list[Bar]] = {}
    inferred_times: list[datetime] = []
    inferred_tf = Timeframe.H1

    for raw_sym, seq in bars_by_symbol.items():
        _, _, _, canonical = parse_and_validate_pair(raw_sym)
        closed = _filter_closed_bars_as_of(seq, ensure_utc(as_of_utc) if as_of_utc else None)
        if closed:
            sliced_map[canonical] = closed
            inferred_times.append(closed[-1].close_time_utc)
            inferred_tf = closed[-1].timeframe

    if as_of_utc is not None:
        cutoff = ensure_utc(as_of_utc)
    elif inferred_times:
        cutoff = max(inferred_times)
    else:
        raise ValueError("No closed bars or as_of_utc provided for Forex intelligence")

    # 1. G10 currency strength matrix (in bps of cumulative lookback return)
    strength_accum: dict[str, list[float]] = {c: [] for c in G10_CURRENCIES}
    for sym, bars in sliced_map.items():
        base, quote, _, _ = parse_and_validate_pair(sym)
        if base == "XAU" or len(bars) < 2:
            continue
        k = min(lookback_bars, len(bars) - 1)
        ret = math.log(bars[-1].close / bars[-1 - k].close) * 10000.0
        strength_accum.setdefault(base, []).append(ret)
        strength_accum.setdefault(quote, []).append(-ret)

    currency_strength: dict[str, float] = {}
    for ccy, vals in strength_accum.items():
        currency_strength[ccy] = round(sum(vals) / len(vals), 4) if vals else 0.0

    # 2. Point-in-time policy rates & carry differentials
    pit_macro = select_point_in_time_macro(macro_points, cutoff)
    latest_by_series: dict[str, MacroSeriesPoint] = {}
    for pt in pit_macro:
        sid = pt.series_id.upper()
        prev = latest_by_series.get(sid)
        if prev is None or (pt.release_time_utc, pt.revision_seq) > (
            prev.release_time_utc,
            prev.revision_seq,
        ):
            latest_by_series[sid] = pt

    policy_rates: dict[str, float] = {}
    for sid, ccy in _POLICY_SERIES_MAP.items():
        if sid in latest_by_series:
            policy_rates[ccy] = latest_by_series[sid].value

    carry_differentials: dict[str, float] = {}
    for sym in sliced_map:
        base, quote, _, _ = parse_and_validate_pair(sym)
        if base in policy_rates and quote in policy_rates:
            carry_differentials[sym] = round(policy_rates[base] - policy_rates[quote], 4)

    # 3. Rolling pair log-return correlation matrix aligned by close_time_utc
    ret_maps: dict[str, dict[datetime, float]] = {}
    for sym, bars in sliced_map.items():
        rets = log_returns(bars, require_closed=False)
        rmap: dict[datetime, float] = {}
        for b, r in zip(bars, rets, strict=True):
            if r is not None:
                rmap[b.close_time_utc] = r
        ret_maps[sym] = rmap

    symbols = sorted(sliced_map.keys())
    pair_correlations: dict[str, dict[str, float]] = {s: {} for s in symbols}
    for i, s1 in enumerate(symbols):
        pair_correlations[s1][s1] = 1.0
        for s2 in symbols[i + 1 :]:
            common_ts = sorted(set(ret_maps[s1].keys()) & set(ret_maps[s2].keys()))[-corr_window:]
            xs = [ret_maps[s1][t] for t in common_ts]
            ys = [ret_maps[s2][t] for t in common_ts]
            corr = _pearson_corr(xs, ys)
            val = round(corr, 4) if corr is not None else 0.0
            pair_correlations[s1][s2] = val
            pair_correlations[s2][s1] = val

    session = classify_market_session(cutoff)
    return ForexIntelligenceSnapshot(
        as_of_utc=cutoff,
        timeframe=inferred_tf,
        currency_strength=currency_strength,
        policy_rates=policy_rates,
        carry_differentials=carry_differentials,
        pair_correlations=pair_correlations,
        session=session,
        session_liquidity_state=_session_liquidity_state(cutoff, session),
    )


def compute_gold_intelligence(
    xau_bars: Sequence[Bar],
    fx_bars_by_symbol: Mapping[str, Sequence[Bar]] | None = None,
    *,
    as_of_utc: datetime | None = None,
    macro_points: Sequence[MacroSeriesPoint] = (),
    corr_window: int = 48,
) -> GoldIntelligenceSnapshot:
    """Compute XAUUSD trend, USD/DXY proxy correlation, real-yield regime, and session vol."""
    cutoff = ensure_utc(as_of_utc) if as_of_utc is not None else None
    closed_xau = _filter_closed_bars_as_of(xau_bars, cutoff)
    if not closed_xau:
        raise ValueError("Cannot compute GoldIntelligenceSnapshot without closed XAUUSD bars")

    effective_cutoff = cutoff or closed_xau[-1].close_time_utc
    tf = closed_xau[-1].timeframe
    last_close = closed_xau[-1].close

    ema20 = ema(closed_xau, 20, require_closed=False)
    ema50 = ema(closed_xau, 50, require_closed=False)
    adx_res = adx(closed_xau, 14, require_closed=False)
    atr14 = atr(closed_xau, 14, require_closed=False)
    rvol20 = realized_volatility(closed_xau, 20, require_closed=False)

    e20_curr = ema20[-1]
    e20_prev = ema20[-4] if len(ema20) >= 4 else None
    ema_slope_pct = (
        ((e20_curr - e20_prev) / e20_prev) * 100.0
        if (e20_curr is not None and e20_prev is not None and e20_prev > 0)
        else 0.0
    )
    e50_curr = ema50[-1]
    adx_curr = adx_res.adx[-1]

    trend_state: Literal["STRONG_BULL", "BULLISH", "NEUTRAL", "BEARISH", "STRONG_BEAR"] = "NEUTRAL"
    if e20_curr is not None and e50_curr is not None:
        if last_close > e20_curr > e50_curr and ema_slope_pct > 0:
            trend_state = (
                "STRONG_BULL" if (adx_curr is not None and adx_curr >= 25.0) else "BULLISH"
            )
        elif last_close < e20_curr < e50_curr and ema_slope_pct < 0:
            trend_state = (
                "STRONG_BEAR" if (adx_curr is not None and adx_curr >= 25.0) else "BEARISH"
            )
    elif ema_slope_pct > 0.05:
        trend_state = "BULLISH"
    elif ema_slope_pct < -0.05:
        trend_state = "BEARISH"

    # USD / DXY proxy return basket correlation
    usd_proxy_corr: float | None = None
    if fx_bars_by_symbol:
        xau_rets = log_returns(closed_xau, require_closed=False)
        xau_ret_map = {
            b.close_time_utc: r for b, r in zip(closed_xau, xau_rets, strict=True) if r is not None
        }
        usd_basket_by_ts: dict[datetime, list[float]] = {}
        for raw_sym, seq in fx_bars_by_symbol.items():
            base, quote, _, canonical = parse_and_validate_pair(raw_sym)
            if base == "XAU" or ("USD" not in (base, quote)):
                continue
            fx_closed = _filter_closed_bars_as_of(seq, effective_cutoff)
            fx_rets = log_returns(fx_closed, require_closed=False)
            sign = 1.0 if base == "USD" else -1.0
            for b, r in zip(fx_closed, fx_rets, strict=True):
                if r is not None:
                    usd_basket_by_ts.setdefault(b.close_time_utc, []).append(sign * r)

        common_ts = sorted(set(xau_ret_map.keys()) & set(usd_basket_by_ts.keys()))[-corr_window:]
        if len(common_ts) >= 5:
            xs = [xau_ret_map[t] for t in common_ts]
            ys = [sum(usd_basket_by_ts[t]) / len(usd_basket_by_ts[t]) for t in common_ts]
            corr_val = _pearson_corr(xs, ys)
            usd_proxy_corr = round(corr_val, 4) if corr_val is not None else None

    # Point-in-time real-yield macro regime
    pit_macro = select_point_in_time_macro(macro_points, effective_cutoff)
    real_yields = [pt for pt in pit_macro if pt.series_id.upper() == "US10Y_REAL_YIELD"]
    real_yield_level: float | None = None
    real_yield_change: float | None = None
    real_yield_regime: Literal[
        "FALLING_TAILWIND", "RISING_HEADWIND", "NEUTRAL", "UNAVAILABLE"
    ] = "UNAVAILABLE"

    if real_yields:
        latest_ry = max(real_yields, key=lambda p: (p.release_time_utc, p.revision_seq))
        real_yield_level = latest_ry.value
        prev_val = latest_ry.revised_previous if latest_ry.revised_previous is not None else latest_ry.previous
        if prev_val is not None:
            real_yield_change = round(latest_ry.value - prev_val, 4)
            if real_yield_change <= -0.03:
                real_yield_regime = "FALLING_TAILWIND"
            elif real_yield_change >= 0.03:
                real_yield_regime = "RISING_HEADWIND"
            else:
                real_yield_regime = "NEUTRAL"
        else:
            real_yield_regime = "NEUTRAL"

    atr_pct = (
        round((atr14[-1] / last_close) * 100.0, 4)
        if (atr14[-1] is not None and last_close > 0)
        else None
    )
    session = classify_market_session(effective_cutoff)

    return GoldIntelligenceSnapshot(
        as_of_utc=effective_cutoff,
        timeframe=tf,
        symbol=closed_xau[-1].symbol,
        trend_state=trend_state,
        ema_slope_pct=round(ema_slope_pct, 4),
        adx_14=round(adx_curr, 4) if adx_curr is not None else None,
        usd_proxy_correlation=usd_proxy_corr,
        real_yield_level=real_yield_level,
        real_yield_change=real_yield_change,
        real_yield_regime=real_yield_regime,
        session=session,
        session_volatility_annualized=round(rvol20[-1], 4) if rvol20[-1] is not None else None,
        atr_pct_of_price=atr_pct,
        in_daily_rollover_break=is_gold_daily_break(effective_cutoff),
    )
