"""Candidate Strategy 3: Donchian Channel Breakout."""

from __future__ import annotations

import math

from ultron_common.enums import SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import StrategyMarketContext, StrategyPlugin, atr_series


class DonchianBreakoutStrategy(StrategyPlugin):
    """Causal N-bar Donchian Channel breakout (strictly prior N bars vs current close)."""

    strategy_id = "donchian_breakout"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "channel_period": 20,
        "exit_channel_period": 10,
        "atr_period": 14,
        "sl_atr_mult": 2.0,
        "tp_atr_mult": 4.0,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        ch_period = int(p["channel_period"])
        atr_period = int(p["atr_period"])
        min_bars = max(ch_period + 1, atr_period + 2)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for donchian_breakout, got {len(bars)}",
            )

        # Strictly exclude current bar [-1] from reference channel to preserve zero-lookahead
        prior_window = bars[-1 - ch_period : -1]
        upper = max(b.high for b in prior_window)
        lower = min(b.low for b in prior_window)
        current = bars[-1]
        atr = float(atr_series(bars, period=atr_period)[-1])
        if not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(ctx, reason="ATR unavailable for donchian_breakout")

        entry = current.close
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])

        if entry > upper:
            breakout_strength = (entry - upper) / atr
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=min(0.9, 0.5 + breakout_strength * 0.25),
                reason=f"Close {entry:.5f} broke above {ch_period}-bar Donchian high {upper:.5f}",
                metadata={"donchian_upper": upper, "donchian_lower": lower, "atr": round(atr, 6)},
            )
        if entry < lower:
            breakout_strength = (lower - entry) / atr
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=min(0.9, 0.5 + breakout_strength * 0.25),
                reason=f"Close {entry:.5f} broke below {ch_period}-bar Donchian low {lower:.5f}",
                metadata={"donchian_upper": upper, "donchian_lower": lower, "atr": round(atr, 6)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"Price inside {ch_period}-bar Donchian channel [{lower:.5f}, {upper:.5f}]",
            metadata={"donchian_upper": upper, "donchian_lower": lower},
        )
