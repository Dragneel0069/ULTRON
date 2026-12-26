"""Candidate Strategy 9: Liquidity Sweep & Market Structure Reversal (HYPOTHESIS_TESTABLE)."""

from __future__ import annotations

import math

from ultron_common.enums import SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import StrategyMarketContext, StrategyPlugin, atr_series


class LiquiditySweepStructureStrategy(StrategyPlugin):
    """Testable ICT/SMC hypothesis: causal swing liquidity sweep + close reclaim + displacement."""

    strategy_id = "liquidity_sweep_structure"
    version = "0.1.0"
    hypothesis_type = "HYPOTHESIS_TESTABLE"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "swing_radius": 2,
        "atr_period": 14,
        "min_sweep_atr": 0.05,
        "min_displacement_atr": 0.30,
        "sl_atr_buffer": 0.5,
        "tp_rr": 2.0,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        radius = int(p["swing_radius"])
        atr_period = int(p["atr_period"])
        min_bars = max(2 * radius + 8, atr_period + 5)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for liquidity_sweep_structure, got {len(bars)}",
            )

        atr = float(atr_series(bars, period=atr_period)[-1])
        if not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(ctx, reason="ATR unavailable")

        # Only consider swing fractals strictly confirmed BEFORE the final bar (i + radius <= n - 2)
        n = len(bars)
        confirmed_highs: list[tuple[int, float]] = []
        confirmed_lows: list[tuple[int, float]] = []
        for i in range(radius, n - 1 - radius):
            window = bars[i - radius : i + radius + 1]
            win_hi = max(b.high for b in window)
            win_lo = min(b.low for b in window)
            if bars[i].high == win_hi and sum(1 for b in window if b.high == win_hi) == 1:
                confirmed_highs.append((i, bars[i].high))
            if bars[i].low == win_lo and sum(1 for b in window if b.low == win_lo) == 1:
                confirmed_lows.append((i, bars[i].low))

        if not confirmed_highs or not confirmed_lows:
            return self.make_insufficient_data_signal(
                ctx, reason="No causally confirmed prior swing highs/lows available"
            )

        last = bars[-1]
        prev = bars[-2]
        prior_swing_high = confirmed_highs[-1][1]
        prior_swing_low = confirmed_lows[-1][1]
        min_sweep = float(p["min_sweep_atr"]) * atr
        min_body = float(p["min_displacement_atr"]) * atr
        body = abs(last.close - last.open)
        sl_buf = float(p["sl_atr_buffer"]) * atr
        rr = float(p["tp_rr"])

        # Bullish sell-side liquidity sweep & reclaim:
        # Wick sweeps below prior confirmed swing low, closes back above swing low with bullish displacement
        bull_sweep = (
            last.low <= prior_swing_low - min_sweep
            and last.close > prior_swing_low
            and last.close > last.open
            and body >= min_body
            and last.close > prev.low
        )
        # Bearish buy-side liquidity sweep & reclaim:
        bear_sweep = (
            last.high >= prior_swing_high + min_sweep
            and last.close < prior_swing_high
            and last.close < last.open
            and body >= min_body
            and last.close < prev.high
        )

        if bull_sweep:
            sl = max(ctx.resolved_tick_size(), last.low - sl_buf)
            risk = max(ctx.resolved_tick_size(), last.close - sl)
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=last.close,
                stop_loss=sl,
                take_profit=last.close + rr * risk,
                confidence=0.64,
                reason=f"Bullish sell-side liquidity sweep below {prior_swing_low:.5f} and reclaim",
                metadata={
                    "swept_level": prior_swing_low,
                    "sweep_low": last.low,
                    "atr": round(atr, 6),
                },
            )
        if bear_sweep:
            sl = last.high + sl_buf
            risk = max(ctx.resolved_tick_size(), sl - last.close)
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=last.close,
                stop_loss=sl,
                take_profit=max(ctx.resolved_tick_size(), last.close - rr * risk),
                confidence=0.64,
                reason=f"Bearish buy-side liquidity sweep above {prior_swing_high:.5f} and reclaim",
                metadata={
                    "swept_level": prior_swing_high,
                    "sweep_high": last.high,
                    "atr": round(atr, 6),
                },
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=last.close,
            confidence=0.2,
            reason="No causal liquidity sweep + structure reclaim on latest closed bar",
            metadata={"prior_swing_high": prior_swing_high, "prior_swing_low": prior_swing_low},
        )
