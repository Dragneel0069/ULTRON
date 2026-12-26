"""Zero-lookahead mathematical market structure analysis for Forex and Gold."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import Field

from ultron_common.enums import MarketSession, Timeframe
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import Bar, UltronDTO
from ultron_common.time_utils import resolve_zone
from ultron_intelligence.indicators import atr


class MarketStructureConfig(UltronDTO):
    """Configurable parameters for mathematical market structure extraction."""

    swing_radius: int = Field(default=2, ge=1, le=10)
    equal_hl_tolerance_atr: float = Field(default=0.25, gt=0.0, le=2.0)
    min_fvg_atr: float = Field(default=0.15, ge=0.0, le=2.0)
    displacement_atr: float = Field(default=0.70, gt=0.0, le=5.0)
    sr_cluster_atr: float = Field(default=0.35, gt=0.0, le=3.0)
    max_fvgs: int = Field(default=16, ge=1, le=200)
    max_sr_zones: int = Field(default=12, ge=1, le=100)


class SwingPoint(UltronDTO):
    """Confirmed swing pivot stamped strictly at `confirmed_at_bar = index + swing_radius`."""

    index: int = Field(ge=0)
    confirmed_at_bar: int = Field(ge=0)
    ts_utc: datetime
    confirmed_at_utc: datetime
    side: Literal["HIGH", "LOW"]
    kind: Literal["HH", "HL", "LH", "LL"]
    price: float = Field(gt=0)
    is_initial: bool = False


class StructureBreak(UltronDTO):
    """Confirmed BOS or CHoCH event stamped with confirmation bar and timestamp."""

    break_type: Literal["BOS", "CHoCH"]
    direction: Literal[1, -1]
    level: float = Field(gt=0)
    broken_swing_index: int = Field(ge=0)
    bar_index: int = Field(ge=0)
    confirmed_at_bar: int = Field(ge=0)
    confirmed_at_utc: datetime
    is_displacement: bool = False


class SRZone(UltronDTO):
    """Horizontal support/resistance zone clustered from confirmed swings."""

    kind: Literal["SUPPORT", "RESISTANCE"]
    low: float = Field(gt=0)
    high: float = Field(gt=0)
    mid: float = Field(gt=0)
    touches: int = Field(ge=1)
    first_bar: int = Field(ge=0)
    last_bar: int = Field(ge=0)
    confirmed_at_bar: int = Field(ge=0)
    strength: float = Field(ge=0.0)


class LiquidityPool(UltronDTO):
    """Confirmed swing or equal-high/equal-low liquidity pool."""

    pool_id: str
    kind: Literal["EQUAL_HIGHS", "EQUAL_LOWS", "SWING_HIGH", "SWING_LOW"]
    side: Literal["HIGH", "LOW"]
    price: float = Field(gt=0)
    bar_indices: list[int]
    confirmed_at_bar: int = Field(ge=0)
    confirmed_at_utc: datetime
    swept: bool = False
    swept_at_bar: int | None = None


class LiquiditySweep(UltronDTO):
    """Closed-bar liquidity sweep and reclaim event."""

    pool_id: str
    pool_kind: Literal["EQUAL_HIGHS", "EQUAL_LOWS", "SWING_HIGH", "SWING_LOW"]
    direction: Literal[1, -1]
    level: float = Field(gt=0)
    extreme: float = Field(gt=0)
    sweep_bar: int = Field(ge=0)
    confirmed_at_bar: int = Field(ge=0)
    confirmed_at_utc: datetime
    reclaimed: bool = True


class FairValueGap(UltronDTO):
    """Three-candle Fair Value Gap confirmed strictly at `created_bar + 2`."""

    direction: Literal[1, -1]
    low: float = Field(gt=0)
    high: float = Field(gt=0)
    created_bar: int = Field(ge=0)
    confirmed_at_bar: int = Field(ge=0)
    confirmed_at_utc: datetime
    mitigated: bool = False
    mitigated_at_bar: int | None = None


class SessionLevels(UltronDTO):
    """Intraday FX/Gold session high/low levels."""

    session: MarketSession
    session_date: str
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    start_utc: datetime
    end_utc: datetime
    bar_count: int = Field(ge=1)
    is_complete: bool = False


class MarketStructureSnapshot(UltronDTO):
    """Full causal market structure snapshot up to `as_of_bar`."""

    symbol: str
    timeframe: Timeframe
    as_of_bar: int = Field(ge=0)
    as_of_utc: datetime
    trend_direction: Literal[1, -1, 0]
    bias: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    swings: list[SwingPoint] = Field(default_factory=list)
    structure_breaks: list[StructureBreak] = Field(default_factory=list)
    sr_zones: list[SRZone] = Field(default_factory=list)
    liquidity_pools: list[LiquidityPool] = Field(default_factory=list)
    liquidity_sweeps: list[LiquiditySweep] = Field(default_factory=list)
    fair_value_gaps: list[FairValueGap] = Field(default_factory=list)
    session_levels: list[SessionLevels] = Field(default_factory=list)


def _compute_session_levels(bars: Sequence[Bar]) -> list[SessionLevels]:
    ldn_tz = resolve_zone("Europe/London")
    nyc_tz = resolve_zone("America/New_York")
    grouped: dict[tuple[MarketSession, str], list[Bar]] = {}

    for b in bars:
        ts = b.open_time_utc
        if ts.weekday() >= 5:
            continue
        if 0 <= ts.hour < 9:
            grouped.setdefault((MarketSession.ASIA, ts.strftime("%Y-%m-%d")), []).append(b)
        ldn = ts.astimezone(ldn_tz)
        if ldn.weekday() < 5 and 8 <= ldn.hour < 17:
            grouped.setdefault((MarketSession.LONDON, ldn.strftime("%Y-%m-%d")), []).append(b)
        nyc = ts.astimezone(nyc_tz)
        if nyc.weekday() < 5 and 8 <= nyc.hour < 17:
            grouped.setdefault((MarketSession.NEW_YORK, nyc.strftime("%Y-%m-%d")), []).append(b)

    last_close = bars[-1].close_time_utc
    levels: list[SessionLevels] = []
    for (sess, sdate), sb in grouped.items():
        s_end = max(x.close_time_utc for x in sb)
        is_done = False
        if sess == MarketSession.ASIA:
            is_done = last_close.date() > sb[-1].open_time_utc.date() or last_close.hour >= 9
        elif sess == MarketSession.LONDON:
            last_ldn = last_close.astimezone(ldn_tz)
            is_done = last_ldn.strftime("%Y-%m-%d") > sdate or last_ldn.hour >= 17
        elif sess == MarketSession.NEW_YORK:
            last_nyc = last_close.astimezone(nyc_tz)
            is_done = last_nyc.strftime("%Y-%m-%d") > sdate or last_nyc.hour >= 17

        levels.append(
            SessionLevels(
                session=sess,
                session_date=sdate,
                high=max(x.high for x in sb),
                low=min(x.low for x in sb),
                start_utc=min(x.open_time_utc for x in sb),
                end_utc=s_end,
                bar_count=len(sb),
                is_complete=is_done,
            )
        )

    levels.sort(key=lambda lv: (lv.end_utc, lv.session.value))
    return levels[-12:]


def _build_sr_zones(
    swings: Sequence[SwingPoint],
    current_atr: float,
    config: MarketStructureConfig,
) -> list[SRZone]:
    tol = max(1e-9, config.sr_cluster_atr * current_atr)
    zones: list[SRZone] = []

    for side, z_kind in (("LOW", "SUPPORT"), ("HIGH", "RESISTANCE")):
        pts = [s for s in swings if s.side == side]
        clusters: list[list[SwingPoint]] = []
        for s in pts:
            placed = False
            for cluster in clusters:
                cluster_mid = sum(p.price for p in cluster) / len(cluster)
                if abs(s.price - cluster_mid) <= tol:
                    cluster.append(s)
                    placed = True
                    break
            if not placed:
                clusters.append([s])

        for cluster in clusters:
            lo = min(p.price for p in cluster)
            hi = max(p.price for p in cluster)
            mid = (lo + hi) * 0.5
            touches = len(cluster)
            first_bar = min(p.index for p in cluster)
            last_bar = max(p.index for p in cluster)
            conf_bar = max(p.confirmed_at_bar for p in cluster)
            zones.append(
                SRZone(
                    kind=z_kind,  # type: ignore[arg-type]
                    low=lo,
                    high=hi,
                    mid=mid,
                    touches=touches,
                    first_bar=first_bar,
                    last_bar=last_bar,
                    confirmed_at_bar=conf_bar,
                    strength=float(touches),
                )
            )

    zones.sort(key=lambda z: (-z.touches, -z.last_bar))
    return zones[: config.max_sr_zones]


def analyze_market_structure(
    bars: Sequence[Bar],
    config: MarketStructureConfig | None = None,
    *,
    up_to_idx: int | None = None,
) -> MarketStructureSnapshot:
    """Analyze market structure strictly causally up to `up_to_idx`.

    Confirmed swing pivot at index `i` becomes known ONLY at bar `i + swing_radius`.
    Three-candle FVG starting at `i` becomes known ONLY at bar `i + 2`.
    """
    cfg = config or MarketStructureConfig()
    if not bars:
        raise ValueError("Cannot analyze market structure on empty bars")

    if up_to_idx is not None:
        if up_to_idx < 0 or up_to_idx >= len(bars):
            raise LookaheadViolationError(
                f"up_to_idx={up_to_idx} out of valid range [0, {len(bars) - 1}]"
            )
        sliced = list(bars[: up_to_idx + 1])
    else:
        sliced = list(bars)

    for idx, b in enumerate(sliced):
        if not b.is_closed:
            raise LookaheadViolationError(
                f"Unclosed bar at index {idx} ({b.open_time_utc.isoformat()}) violates zero-lookahead guard"
            )

    n = len(sliced)
    r = cfg.swing_radius
    atr_series = atr(sliced, 14, require_closed=False)
    fallback_atr = sum(b.high - b.low for b in sliced[: min(n, 14)]) / min(n, 14)

    swings: list[SwingPoint] = []
    highs: list[SwingPoint] = []
    lows: list[SwingPoint] = []
    breaks: list[StructureBreak] = []

    trend: Literal[1, -1, 0] = 0
    protected_high: SwingPoint | None = None
    protected_low: SwingPoint | None = None
    used_swings: set[tuple[str, int]] = set()
    last_choch_bar: int | None = None

    pools: list[LiquidityPool] = []
    pool_keys: set[str] = set()
    sweeps: list[LiquiditySweep] = []
    fvgs: list[FairValueGap] = []

    for k in range(n):
        cur_bar = sliced[k]
        atr_val = atr_series[k]
        cur_atr: float = atr_val if atr_val is not None else fallback_atr

        # 1. Confirm pivots whose right-side `r` bars have closed at `k` (pivot index i = k - r)
        if k >= 2 * r:
            i = k - r
            cand = sliced[i]
            left = sliced[i - r : i]
            right = sliced[i + 1 : i + r + 1]

            is_swing_high = all(cand.high > x.high for x in left) and all(
                cand.high >= x.high for x in right
            )
            is_swing_low = all(cand.low < x.low for x in left) and all(
                cand.low <= x.low for x in right
            )

            if is_swing_high:
                prev_h = highs[-1] if highs else None
                h_kind: Literal["HH", "LH"] = (
                    "HH" if (prev_h is None or cand.high > prev_h.price) else "LH"
                )
                sp_h = SwingPoint(
                    index=i,
                    confirmed_at_bar=k,
                    ts_utc=cand.open_time_utc,
                    confirmed_at_utc=cur_bar.close_time_utc,
                    side="HIGH",
                    kind=h_kind,
                    price=cand.high,
                    is_initial=(prev_h is None),
                )
                swings.append(sp_h)
                highs.append(sp_h)

                # Register swing high pool & equal highs pool
                sh_id = f"SH:{i}"
                pools.append(
                    LiquidityPool(
                        pool_id=sh_id,
                        kind="SWING_HIGH",
                        side="HIGH",
                        price=cand.high,
                        bar_indices=[i],
                        confirmed_at_bar=k,
                        confirmed_at_utc=cur_bar.close_time_utc,
                    )
                )
                tol = cfg.equal_hl_tolerance_atr * max(cur_atr, 1e-9)
                for earlier in reversed(highs[:-1]):
                    if abs(earlier.price - cand.high) <= tol:
                        eq_id = f"EQH:{earlier.index}:{i}"
                        if eq_id not in pool_keys:
                            pool_keys.add(eq_id)
                            pools.append(
                                LiquidityPool(
                                    pool_id=eq_id,
                                    kind="EQUAL_HIGHS",
                                    side="HIGH",
                                    price=max(earlier.price, cand.high),
                                    bar_indices=[earlier.index, i],
                                    confirmed_at_bar=k,
                                    confirmed_at_utc=cur_bar.close_time_utc,
                                )
                            )
                        break

            if is_swing_low:
                prev_l = lows[-1] if lows else None
                l_kind: Literal["HL", "LL"] = (
                    "HL" if (prev_l is not None and cand.low > prev_l.price) else "LL"
                )
                sp_l = SwingPoint(
                    index=i,
                    confirmed_at_bar=k,
                    ts_utc=cand.open_time_utc,
                    confirmed_at_utc=cur_bar.close_time_utc,
                    side="LOW",
                    kind=l_kind,
                    price=cand.low,
                    is_initial=(prev_l is None),
                )
                swings.append(sp_l)
                lows.append(sp_l)

                sl_id = f"SL:{i}"
                pools.append(
                    LiquidityPool(
                        pool_id=sl_id,
                        kind="SWING_LOW",
                        side="LOW",
                        price=cand.low,
                        bar_indices=[i],
                        confirmed_at_bar=k,
                        confirmed_at_utc=cur_bar.close_time_utc,
                    )
                )
                tol = cfg.equal_hl_tolerance_atr * max(cur_atr, 1e-9)
                for earlier in reversed(lows[:-1]):
                    if abs(earlier.price - cand.low) <= tol:
                        eq_id = f"EQL:{earlier.index}:{i}"
                        if eq_id not in pool_keys:
                            pool_keys.add(eq_id)
                            pools.append(
                                LiquidityPool(
                                    pool_id=eq_id,
                                    kind="EQUAL_LOWS",
                                    side="LOW",
                                    price=min(earlier.price, cand.low),
                                    bar_indices=[earlier.index, i],
                                    confirmed_at_bar=k,
                                    confirmed_at_utc=cur_bar.close_time_utc,
                                )
                            )
                        break

        # 2. Initialize trend from confirmed HH/HL or LH/LL pairs
        if trend == 0 and len(highs) >= 2 and len(lows) >= 2:
            if highs[-1].price > highs[-2].price and lows[-1].price > lows[-2].price:
                trend = 1
                protected_low = lows[-1]
            elif highs[-1].price < highs[-2].price and lows[-1].price < lows[-2].price:
                trend = -1
                protected_high = highs[-1]

        # 3. Check BOS / CHoCH strictly on closed bar `k`
        if trend != 0 and k >= 1:
            prev_bar = sliced[k - 1]
            is_disp = cur_atr > 0 and abs(cur_bar.close - cur_bar.open) >= cfg.displacement_atr * cur_atr

            if trend == 1 and protected_low is not None:
                if cur_bar.close < protected_low.price <= prev_bar.close:
                    breaks.append(
                        StructureBreak(
                            break_type="CHoCH",
                            direction=-1,
                            level=protected_low.price,
                            broken_swing_index=protected_low.index,
                            bar_index=k,
                            confirmed_at_bar=k,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            is_displacement=is_disp,
                        )
                    )
                    used_swings.add(("LOW", protected_low.index))
                    trend = -1
                    last_choch_bar = k
                    # Protect highest confirmed high (or bar high) between broken low and break bar
                    cands_h = [h for h in highs if h.index > protected_low.index]
                    if cands_h:
                        protected_high = max(cands_h, key=lambda h: h.price)
                    else:
                        ext_idx = max(
                            range(protected_low.index + 1, k + 1),
                            key=lambda j: sliced[j].high,
                        )
                        protected_high = SwingPoint(
                            index=ext_idx,
                            confirmed_at_bar=k,
                            ts_utc=sliced[ext_idx].open_time_utc,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            side="HIGH",
                            kind="LH",
                            price=sliced[ext_idx].high,
                        )
                elif highs:
                    target_h = highs[-1]
                    if ("HIGH", target_h.index) not in used_swings and (
                        last_choch_bar is None or target_h.confirmed_at_bar >= last_choch_bar
                    ):
                        pb = next(
                            (p for p in reversed(lows) if target_h.index < p.index < k),
                            None,
                        )
                        if pb is not None and cur_bar.close > target_h.price >= prev_bar.close:
                            breaks.append(
                                StructureBreak(
                                    break_type="BOS",
                                    direction=1,
                                    level=target_h.price,
                                    broken_swing_index=target_h.index,
                                    bar_index=k,
                                    confirmed_at_bar=k,
                                    confirmed_at_utc=cur_bar.close_time_utc,
                                    is_displacement=is_disp,
                                )
                            )
                            used_swings.add(("HIGH", target_h.index))
                            protected_low = pb
            elif trend == -1 and protected_high is not None:
                if cur_bar.close > protected_high.price >= prev_bar.close:
                    breaks.append(
                        StructureBreak(
                            break_type="CHoCH",
                            direction=1,
                            level=protected_high.price,
                            broken_swing_index=protected_high.index,
                            bar_index=k,
                            confirmed_at_bar=k,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            is_displacement=is_disp,
                        )
                    )
                    used_swings.add(("HIGH", protected_high.index))
                    trend = 1
                    last_choch_bar = k
                    cands_l = [lo for lo in lows if lo.index > protected_high.index]
                    if cands_l:
                        protected_low = min(cands_l, key=lambda lo: lo.price)
                    else:
                        ext_idx = min(
                            range(protected_high.index + 1, k + 1),
                            key=lambda j: sliced[j].low,
                        )
                        protected_low = SwingPoint(
                            index=ext_idx,
                            confirmed_at_bar=k,
                            ts_utc=sliced[ext_idx].open_time_utc,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            side="LOW",
                            kind="HL",
                            price=sliced[ext_idx].low,
                        )
                elif lows:
                    target_l = lows[-1]
                    if ("LOW", target_l.index) not in used_swings and (
                        last_choch_bar is None or target_l.confirmed_at_bar >= last_choch_bar
                    ):
                        pb = next(
                            (p for p in reversed(highs) if target_l.index < p.index < k),
                            None,
                        )
                        if pb is not None and cur_bar.close < target_l.price <= prev_bar.close:
                            breaks.append(
                                StructureBreak(
                                    break_type="BOS",
                                    direction=-1,
                                    level=target_l.price,
                                    broken_swing_index=target_l.index,
                                    bar_index=k,
                                    confirmed_at_bar=k,
                                    confirmed_at_utc=cur_bar.close_time_utc,
                                    is_displacement=is_disp,
                                )
                            )
                            used_swings.add(("LOW", target_l.index))
                            protected_high = pb

        # 4. Liquidity sweep checks against already-confirmed unswept pools
        for idx_p, pool in enumerate(pools):
            if pool.swept or pool.confirmed_at_bar >= k:
                continue
            if pool.side == "LOW" and cur_bar.low < pool.price:
                reclaimed = cur_bar.close > pool.price
                pools[idx_p] = pool.model_copy(update={"swept": True, "swept_at_bar": k})
                if reclaimed:
                    sweeps.append(
                        LiquiditySweep(
                            pool_id=pool.pool_id,
                            pool_kind=pool.kind,
                            direction=1,
                            level=pool.price,
                            extreme=cur_bar.low,
                            sweep_bar=k,
                            confirmed_at_bar=k,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            reclaimed=True,
                        )
                    )
            elif pool.side == "HIGH" and cur_bar.high > pool.price:
                reclaimed = cur_bar.close < pool.price
                pools[idx_p] = pool.model_copy(update={"swept": True, "swept_at_bar": k})
                if reclaimed:
                    sweeps.append(
                        LiquiditySweep(
                            pool_id=pool.pool_id,
                            pool_kind=pool.kind,
                            direction=-1,
                            level=pool.price,
                            extreme=cur_bar.high,
                            sweep_bar=k,
                            confirmed_at_bar=k,
                            confirmed_at_utc=cur_bar.close_time_utc,
                            reclaimed=True,
                        )
                    )

        # 5. Update mitigation of existing FVGs before checking new FVG at `k`
        for idx_f, fvg in enumerate(fvgs):
            if fvg.mitigated or fvg.confirmed_at_bar >= k:
                continue
            if (fvg.direction == 1 and cur_bar.low <= fvg.low) or (
                fvg.direction == -1 and cur_bar.high >= fvg.high
            ):
                fvgs[idx_f] = fvg.model_copy(update={"mitigated": True, "mitigated_at_bar": k})

        # 6. 3-candle Fair Value Gap confirmed at bar `k` (= created_bar + 2)
        if k >= 2:
            bar_a = sliced[k - 2]
            min_gap = cfg.min_fvg_atr * cur_atr if cur_atr > 0 else 0.0
            if cur_bar.low > bar_a.high and (cur_bar.low - bar_a.high) >= min_gap:
                fvgs.append(
                    FairValueGap(
                        direction=1,
                        low=bar_a.high,
                        high=cur_bar.low,
                        created_bar=k - 2,
                        confirmed_at_bar=k,
                        confirmed_at_utc=cur_bar.close_time_utc,
                    )
                )
            elif cur_bar.high < bar_a.low and (bar_a.low - cur_bar.high) >= min_gap:
                fvgs.append(
                    FairValueGap(
                        direction=-1,
                        low=cur_bar.high,
                        high=bar_a.low,
                        created_bar=k - 2,
                        confirmed_at_bar=k,
                        confirmed_at_utc=cur_bar.close_time_utc,
                    )
                )

    last_atr_val = atr_series[-1]
    final_atr: float = last_atr_val if last_atr_val is not None else fallback_atr
    sr_zones = _build_sr_zones(swings, final_atr, cfg)
    session_levels = _compute_session_levels(sliced)
    bias: Literal["BULLISH", "BEARISH", "NEUTRAL"] = (
        "BULLISH" if trend == 1 else "BEARISH" if trend == -1 else "NEUTRAL"
    )

    return MarketStructureSnapshot(
        symbol=sliced[-1].symbol,
        timeframe=sliced[-1].timeframe,
        as_of_bar=n - 1,
        as_of_utc=sliced[-1].close_time_utc,
        trend_direction=trend,
        bias=bias,
        swings=swings,
        structure_breaks=breaks,
        sr_zones=sr_zones,
        liquidity_pools=pools,
        liquidity_sweeps=sweeps,
        fair_value_gaps=fvgs[-cfg.max_fvgs :],
        session_levels=session_levels,
    )
