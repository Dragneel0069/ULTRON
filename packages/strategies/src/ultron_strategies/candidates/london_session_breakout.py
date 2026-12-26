"""Candidate Strategy 6: London Session Breakout."""

from __future__ import annotations

import math

from ultron_common.enums import MarketSession, SignalAction, Timeframe
from ultron_common.schemas import Signal
from ultron_common.time_utils import classify_market_session, ensure_utc, to_display_tz
from ultron_strategies.base import StrategyMarketContext, StrategyPlugin, atr_series


class LondonSessionBreakoutStrategy(StrategyPlugin):
    """Asian-range box breakout evaluated during London open / overlap hours (DST-aware)."""

    strategy_id = "london_session_breakout"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "min_asia_bars": 4,
        "atr_period": 14,
        "min_box_atr_mult": 0.25,
        "max_box_atr_mult": 2.5,
        "london_active_hours": (7, 13),
        "tp_box_mult": 1.5,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        if ctx.timeframe in (Timeframe.D1, Timeframe.W1, Timeframe.MN1):
            return self.make_insufficient_data_signal(
                ctx, reason=f"London session breakout requires intraday timeframe, got {ctx.timeframe.value}"
            )

        bars = ctx.closed_bars()
        p = self.merged_params(ctx)
        atr_period = int(p["atr_period"])
        if len(bars) < atr_period + int(p["min_asia_bars"]):
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Insufficient closed intraday bars ({len(bars)}) for london_session_breakout",
            )

        as_of = ctx.resolved_as_of()
        ldn_now = to_display_tz(as_of, "Europe/London")
        current_date_utc = as_of.date()
        # Exclude the current breakout bar from the reference Asian box
        prior_bars = bars[:-1]
        asia_today = [
            b
            for b in prior_bars
            if ensure_utc(b.open_time_utc).date() == current_date_utc
            and classify_market_session(b.open_time_utc) == MarketSession.ASIA
        ]
        if len(asia_today) < int(p["min_asia_bars"]):
            return self.make_insufficient_data_signal(
                ctx,
                reason=(
                    f"Requires >= {p['min_asia_bars']} closed Asia-session bars on {current_date_utc}, "
                    f"got {len(asia_today)}"
                ),
            )

        start_h, end_h = p["london_active_hours"]
        if not (ldn_now.weekday() < 5 and int(start_h) <= ldn_now.hour < int(end_h)):
            return self.make_active_signal(
                ctx,
                action=SignalAction.HOLD,
                entry_price=bars[-1].close,
                confidence=0.15,
                reason=f"Outside London breakout window (Europe/London hour={ldn_now.hour})",
            )

        asia_high = max(b.high for b in asia_today)
        asia_low = min(b.low for b in asia_today)
        box_height = asia_high - asia_low
        atr = float(atr_series(bars, period=atr_period)[-1])
        if not math.isfinite(atr) or atr <= 0 or box_height <= 0:
            return self.make_insufficient_data_signal(ctx, reason="Invalid ATR or Asia box height")

        if box_height < float(p["min_box_atr_mult"]) * atr or box_height > float(p["max_box_atr_mult"]) * atr:
            return self.make_active_signal(
                ctx,
                action=SignalAction.HOLD,
                entry_price=bars[-1].close,
                confidence=0.2,
                reason=f"Asia box ({box_height:.5f}) outside ATR sanity range",
                metadata={"asia_high": asia_high, "asia_low": asia_low, "atr": round(atr, 6)},
            )

        entry = bars[-1].close
        tp_mult = float(p["tp_box_mult"])
        if entry > asia_high:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), asia_low),
                take_profit=entry + tp_mult * box_height,
                confidence=0.68,
                reason=f"London session breakout above Asia high {asia_high:.5f}",
                metadata={"asia_high": asia_high, "asia_low": asia_low, "box_height": round(box_height, 6)},
            )
        if entry < asia_low:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=asia_high,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_mult * box_height),
                confidence=0.68,
                reason=f"London session breakdown below Asia low {asia_low:.5f}",
                metadata={"asia_high": asia_high, "asia_low": asia_low, "box_height": round(box_height, 6)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"Price inside Asia range [{asia_low:.5f}, {asia_high:.5f}]",
            metadata={"asia_high": asia_high, "asia_low": asia_low},
        )
