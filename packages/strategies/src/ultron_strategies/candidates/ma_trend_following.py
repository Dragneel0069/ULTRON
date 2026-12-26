"""Candidate Strategy 2: Moving Average & Trend Following."""

from __future__ import annotations

import math

from ultron_common.enums import SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import (
    StrategyMarketContext,
    StrategyPlugin,
    adx_last,
    atr_series,
    ema_series,
)


class MaTrendFollowingStrategy(StrategyPlugin):
    """Triple-EMA alignment with ADX trend-strength filter and ATR risk brackets."""

    strategy_id = "ma_trend_following"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "fast_ema": 9,
        "slow_ema": 21,
        "macro_ema": 50,
        "adx_period": 14,
        "adx_min": 20.0,
        "atr_period": 14,
        "sl_atr_mult": 1.8,
        "tp_atr_mult": 3.2,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        fast_p = int(p["fast_ema"])
        slow_p = int(p["slow_ema"])
        macro_p = int(p["macro_ema"])
        adx_p = int(p["adx_period"])
        atr_p = int(p["atr_period"])
        min_bars = max(macro_p + 2, 2 * adx_p + 2, atr_p + 2)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for ma_trend_following, got {len(bars)}",
            )

        closes = [b.close for b in bars]
        fast = ema_series(closes, fast_p)
        slow = ema_series(closes, slow_p)
        macro = ema_series(closes, macro_p)
        adx = adx_last(bars, period=adx_p)
        atr = float(atr_series(bars, period=atr_p)[-1])

        if (
            adx is None
            or not math.isfinite(atr)
            or atr <= 0
            or math.isnan(fast[-1])
            or math.isnan(slow[-1])
            or math.isnan(macro[-1])
        ):
            return self.make_insufficient_data_signal(
                ctx, reason="EMA/ADX/ATR indicators incomplete for ma_trend_following"
            )

        entry = float(closes[-1])
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])
        adx_min = float(p["adx_min"])

        bull_aligned = fast[-1] > slow[-1] > macro[-1] and entry > fast[-1]
        bear_aligned = fast[-1] < slow[-1] < macro[-1] and entry < fast[-1]

        if adx >= adx_min and bull_aligned:
            conf = min(0.95, 0.4 + (adx - adx_min) / 40.0)
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=conf,
                reason=f"Bullish triple-EMA alignment with ADX={adx:.2f} >= {adx_min}",
                metadata={"adx": round(adx, 2), "fast_ema": round(float(fast[-1]), 6)},
            )
        if adx >= adx_min and bear_aligned:
            conf = min(0.95, 0.4 + (adx - adx_min) / 40.0)
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=conf,
                reason=f"Bearish triple-EMA alignment with ADX={adx:.2f} >= {adx_min}",
                metadata={"adx": round(adx, 2), "fast_ema": round(float(fast[-1]), 6)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.25,
            reason=f"No aligned EMA trend or ADX={adx:.2f} < {adx_min}",
            metadata={"adx": round(adx, 2)},
        )
