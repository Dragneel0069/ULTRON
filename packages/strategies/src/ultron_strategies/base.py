"""Plugin framework, StrategyMarketContext, zero-lookahead helpers, and causal math primitives."""

from __future__ import annotations

import hashlib
import json
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

import numpy as np

from ultron_common.enums import (
    DataFeedState,
    MarketRegime,
    SignalAction,
    SignalStatus,
    Timeframe,
)
from ultron_common.errors import UniverseValidationError
from ultron_common.schemas import (
    Bar,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    RegimeState,
    Signal,
)
from ultron_common.time_utils import ensure_utc
from ultron_universe.instruments import parse_and_validate_pair

HypothesisTag = Literal["RESEARCH_ONLY", "HYPOTHESIS_TESTABLE"]


@dataclass(frozen=True)
class StrategyMarketContext:
    """Self-contained market & macro context passed to StrategyPlugin.evaluate().

    Intentionally decoupled from ultron_market_data and ultron_intelligence internals.
    """

    symbol: str
    timeframe: Timeframe
    as_of_utc: datetime
    bars: Sequence[Bar] = ()
    regime: RegimeState | None = None
    indicators: dict[str, Any] = field(default_factory=dict)
    market_structure: dict[str, Any] = field(default_factory=dict)
    macro_series: Sequence[MacroSeriesPoint] = ()
    calendar_events: Sequence[EconomicCalendarEvent] = ()
    cross_bars: dict[str, Sequence[Bar]] = field(default_factory=dict)
    instrument_pip_size: float | None = None
    instrument_tick_size: float | None = None
    params: dict[str, Any] = field(default_factory=dict)

    def resolved_as_of(self) -> datetime:
        return ensure_utc(self.as_of_utc)

    def resolved_pip_size(self) -> float:
        if self.instrument_pip_size is not None and self.instrument_pip_size > 0:
            return float(self.instrument_pip_size)
        sym = self.symbol.strip().upper()
        if sym.startswith("XAU"):
            return 0.10
        if sym.endswith("JPY"):
            return 0.01
        return 0.0001

    def resolved_tick_size(self) -> float:
        if self.instrument_tick_size is not None and self.instrument_tick_size > 0:
            return float(self.instrument_tick_size)
        return self.resolved_pip_size() / 10.0

    def closed_bars(self, bars: Sequence[Bar] | None = None) -> list[Bar]:
        """Return strictly closed bars with close_time_utc <= as_of_utc (zero lookahead)."""
        cutoff = self.resolved_as_of()
        src = self.bars if bars is None else bars
        filtered = [b for b in src if b.is_closed and ensure_utc(b.close_time_utc) <= cutoff]
        filtered.sort(key=lambda b: ensure_utc(b.close_time_utc))
        return filtered

    def pit_macro_series(self) -> list[MacroSeriesPoint]:
        """Return point-in-time macro series (available_at_utc <= as_of_utc, highest revision)."""
        cutoff = self.resolved_as_of()
        latest: dict[tuple[str, str], MacroSeriesPoint] = {}
        for pt in self.macro_series:
            if ensure_utc(pt.available_at_utc) <= cutoff:
                key = (pt.series_id, pt.period_label)
                prev = latest.get(key)
                if prev is None or (pt.revision_seq, ensure_utc(pt.available_at_utc)) > (
                    prev.revision_seq,
                    ensure_utc(prev.available_at_utc),
                ):
                    latest[key] = pt
        return sorted(
            latest.values(),
            key=lambda p: (ensure_utc(p.release_time_utc), p.period_label),
        )

    def pit_calendar_events(self) -> list[EconomicCalendarEvent]:
        """Return point-in-time calendar events known at or before as_of_utc."""
        cutoff = self.resolved_as_of()
        latest: dict[str, EconomicCalendarEvent] = {}
        for ev in self.calendar_events:
            if ensure_utc(ev.available_at_utc) > cutoff:
                continue
            prev = latest.get(ev.event_id)
            if prev is None or (ev.revision_seq, ensure_utc(ev.available_at_utc)) > (
                prev.revision_seq,
                ensure_utc(prev.available_at_utc),
            ):
                latest[ev.event_id] = ev
        return sorted(latest.values(), key=lambda e: ensure_utc(e.release_time_utc))


def signal_fingerprint(
    *,
    strategy_id: str,
    strategy_version: str,
    symbol: str,
    timeframe: Timeframe,
    ts_utc: datetime,
    action: SignalAction,
) -> str:
    """Deterministic fingerprint for duplicate-signal prevention."""
    payload = {
        "strategy_id": strategy_id,
        "strategy_version": strategy_version,
        "symbol": symbol.upper(),
        "timeframe": timeframe.value,
        "ts_utc": ensure_utc(ts_utc).isoformat(),
        "action": action.value,
    }
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


class StrategyPlugin(ABC):
    """Abstract base class for all ULTRON strategy plugins."""

    strategy_id: str
    version: str = "0.1.0"
    hypothesis_type: HypothesisTag = "RESEARCH_ONLY"
    research_only: bool = True
    required_data: tuple[str, ...] = ("bars",)
    default_params: dict[str, Any] = {}

    def merged_params(self, ctx: StrategyMarketContext) -> dict[str, Any]:
        merged = dict(self.default_params)
        merged.update(ctx.params)
        return merged

    def preflight_check(self, ctx: StrategyMarketContext) -> Signal | None:
        """Enforce closed-scope FX/Gold universe, feed state, and regime NO_TRADE gates."""
        try:
            _, _, _, canonical = parse_and_validate_pair(ctx.symbol)
        except UniverseValidationError as exc:
            return self.make_blocked_signal(ctx, reason=f"Universe rejection: {exc.message}")

        bars = ctx.closed_bars()
        if bars and bars[-1].feed_state == DataFeedState.OFFLINE:
            return self.make_blocked_signal(
                ctx, reason=f"Feed state OFFLINE for {canonical}"
            )

        if ctx.regime is not None and ctx.regime.is_no_trade:
            reasons = "; ".join(ctx.regime.no_trade_reasons) or "Regime NO_TRADE gate active"
            return self.make_blocked_signal(ctx, reason=reasons)

        return None

    def make_blocked_signal(
        self,
        ctx: StrategyMarketContext,
        *,
        reason: str,
        metadata: dict[str, Any] | None = None,
    ) -> Signal:
        ts = ctx.resolved_as_of()
        regime_val = ctx.regime.selected_regime if ctx.regime else MarketRegime.NO_TRADE
        return Signal(
            signal_id=str(uuid4()),
            strategy_id=self.strategy_id,
            strategy_version=self.version,
            symbol=ctx.symbol.strip().upper(),
            timeframe=ctx.timeframe,
            ts_utc=ts,
            action=SignalAction.NO_TRADE,
            status=SignalStatus.BLOCKED,
            confidence=0.0,
            regime=regime_val,
            reason=reason,
            signal_fingerprint=signal_fingerprint(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                symbol=ctx.symbol,
                timeframe=ctx.timeframe,
                ts_utc=ts,
                action=SignalAction.NO_TRADE,
            ),
            metadata={
                "hypothesis_type": self.hypothesis_type,
                "research_only": self.research_only,
                **(metadata or {}),
            },
        )

    def make_insufficient_data_signal(
        self,
        ctx: StrategyMarketContext,
        *,
        reason: str,
        metadata: dict[str, Any] | None = None,
    ) -> Signal:
        ts = ctx.resolved_as_of()
        regime_val = ctx.regime.selected_regime if ctx.regime else MarketRegime.NO_TRADE
        return Signal(
            signal_id=str(uuid4()),
            strategy_id=self.strategy_id,
            strategy_version=self.version,
            symbol=ctx.symbol.strip().upper(),
            timeframe=ctx.timeframe,
            ts_utc=ts,
            action=SignalAction.NO_TRADE,
            status=SignalStatus.INSUFFICIENT_DATA,
            confidence=0.0,
            regime=regime_val,
            reason=reason,
            signal_fingerprint=signal_fingerprint(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                symbol=ctx.symbol,
                timeframe=ctx.timeframe,
                ts_utc=ts,
                action=SignalAction.NO_TRADE,
            ),
            metadata={
                "hypothesis_type": self.hypothesis_type,
                "research_only": self.research_only,
                **(metadata or {}),
            },
        )

    def make_active_signal(
        self,
        ctx: StrategyMarketContext,
        *,
        action: Literal[SignalAction.BUY, SignalAction.SELL, SignalAction.HOLD],
        entry_price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        confidence: float = 0.5,
        reason: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> Signal:
        ts = ctx.resolved_as_of()
        regime_val = ctx.regime.selected_regime if ctx.regime else MarketRegime.NO_TRADE
        clamped_conf = max(0.0, min(1.0, float(confidence)))
        return Signal(
            signal_id=str(uuid4()),
            strategy_id=self.strategy_id,
            strategy_version=self.version,
            symbol=ctx.symbol.strip().upper(),
            timeframe=ctx.timeframe,
            ts_utc=ts,
            action=action,
            status=SignalStatus.ACTIVE,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=clamped_conf,
            regime=regime_val,
            reason=reason,
            signal_fingerprint=signal_fingerprint(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                symbol=ctx.symbol,
                timeframe=ctx.timeframe,
                ts_utc=ts,
                action=action,
            ),
            metadata={
                "hypothesis_type": self.hypothesis_type,
                "research_only": self.research_only,
                **(metadata or {}),
            },
        )

    @abstractmethod
    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        """Evaluate market context strictly up to ctx.as_of_utc and return a standardized Signal."""


# ============================================================================
# Causal Mathematical Primitives (Zero Lookahead, Zero M2 Internal Imports)
# ============================================================================


def ema_series(values: Sequence[float], period: int) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    out = np.full(len(arr), np.nan, dtype=float)
    if len(arr) < period or period <= 0:
        return out
    alpha = 2.0 / (period + 1.0)
    val = float(np.mean(arr[:period]))
    out[period - 1] = val
    for i in range(period, len(arr)):
        val = alpha * float(arr[i]) + (1.0 - alpha) * val
        out[i] = val
    return out


def sma_series(values: Sequence[float], period: int) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    out = np.full(len(arr), np.nan, dtype=float)
    if len(arr) < period or period <= 0:
        return out
    csum = np.cumsum(arr, dtype=float)
    out[period - 1] = csum[period - 1] / period
    for i in range(period, len(arr)):
        out[i] = (csum[i] - csum[i - period]) / period
    return out


def atr_series(bars: Sequence[Bar], period: int = 14) -> np.ndarray:
    n = len(bars)
    out = np.full(n, np.nan, dtype=float)
    if n < period + 1 or period <= 0:
        return out
    tr = np.zeros(n, dtype=float)
    tr[0] = bars[0].high - bars[0].low
    for i in range(1, n):
        hi = bars[i].high
        lo = bars[i].low
        pc = bars[i - 1].close
        tr[i] = max(hi - lo, abs(hi - pc), abs(lo - pc))
    val = float(np.mean(tr[1 : period + 1]))
    out[period] = val
    for i in range(period + 1, n):
        val = ((period - 1) * val + float(tr[i])) / period
        out[i] = val
    return out


def adx_last(bars: Sequence[Bar], period: int = 14) -> float | None:
    n = len(bars)
    if n < 2 * period + 1 or period <= 0:
        return None
    tr = np.zeros(n, dtype=float)
    plus_dm = np.zeros(n, dtype=float)
    minus_dm = np.zeros(n, dtype=float)
    for i in range(1, n):
        up = bars[i].high - bars[i - 1].high
        dn = bars[i - 1].low - bars[i].low
        plus_dm[i] = up if (up > dn and up > 0.0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0.0) else 0.0
        tr[i] = max(
            bars[i].high - bars[i].low,
            abs(bars[i].high - bars[i - 1].close),
            abs(bars[i].low - bars[i - 1].close),
        )

    atr_sm = float(np.sum(tr[1 : period + 1]))
    pdm_sm = float(np.sum(plus_dm[1 : period + 1]))
    mdm_sm = float(np.sum(minus_dm[1 : period + 1]))
    dx_vals: list[float] = []
    for i in range(period + 1, n):
        atr_sm = atr_sm - (atr_sm / period) + float(tr[i])
        pdm_sm = pdm_sm - (pdm_sm / period) + float(plus_dm[i])
        mdm_sm = mdm_sm - (mdm_sm / period) + float(minus_dm[i])
        if atr_sm <= 1e-12:
            continue
        pdi = 100.0 * pdm_sm / atr_sm
        mdi = 100.0 * mdm_sm / atr_sm
        denom = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / denom if denom > 1e-12 else 0.0
        dx_vals.append(dx)
    if len(dx_vals) < period:
        return None
    adx = float(np.mean(dx_vals[:period]))
    for dx in dx_vals[period:]:
        adx = ((period - 1) * adx + dx) / period
    return adx


def rolling_std_last(values: Sequence[float], period: int) -> float | None:
    if len(values) < period or period <= 1:
        return None
    window = np.asarray(values[-period:], dtype=float)
    std = float(np.std(window, ddof=1))
    return std if math.isfinite(std) else None
