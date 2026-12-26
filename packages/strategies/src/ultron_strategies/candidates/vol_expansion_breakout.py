"""Candidate Strategy 5: Volatility Expansion Breakout."""

from __future__ import annotations

import math

import numpy as np

from ultron_common.enums import SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import (
    StrategyMarketContext,
    StrategyPlugin,
    atr_series,
    ema_series,
    rolling_std_last,
    sma_series,
)


class VolExpansionBreakoutStrategy(StrategyPlugin):
    """Bollinger-inside-Keltner squeeze release followed by ATR range expansion."""

    strategy_id = "vol_expansion_breakout"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "bb_period": 20,
        "bb_std": 2.0,
        "kc_period": 20,
        "kc_atr_mult": 1.5,
        "atr_period": 14,
        "expansion_ratio": 1.2,
        "sl_atr_mult": 1.8,
        "tp_atr_mult": 3.4,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        bb_p = int(p["bb_period"])
        kc_p = int(p["kc_period"])
        atr_p = int(p["atr_period"])
        min_bars = max(bb_p + 5, kc_p + 5, atr_p + 5)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for vol_expansion_breakout, got {len(bars)}",
            )

        closes = [b.close for b in bars]
        atr_arr = atr_series(bars, period=atr_p)
        ema_arr = ema_series(closes, kc_p)
        sma_arr = sma_series(closes, bb_p)
        if (
            math.isnan(atr_arr[-1])
            or math.isnan(atr_arr[-2])
            or math.isnan(ema_arr[-2])
            or math.isnan(sma_arr[-1])
        ):
            return self.make_insufficient_data_signal(
                ctx, reason="Volatility indicators incomplete for vol_expansion_breakout"
            )

        # Check prior bar squeeze (BB width < KC width on prior window)
        prior_std = rolling_std_last(closes[:-1], bb_p)
        if prior_std is None:
            return self.make_insufficient_data_signal(ctx, reason="Prior BB std unavailable")

        bb_half_prev = float(p["bb_std"]) * prior_std
        kc_half_prev = float(p["kc_atr_mult"]) * float(atr_arr[-2])
        was_squeezed = bb_half_prev <= kc_half_prev

        cur_bar = bars[-1]
        cur_range = cur_bar.high - cur_bar.low
        atr_cur = float(atr_arr[-1])
        avg_atr = float(np.nanmean(atr_arr[-6:-1])) if not np.all(np.isnan(atr_arr[-6:-1])) else atr_cur
        expanding = cur_range >= float(p["expansion_ratio"]) * max(avg_atr, 1e-12)

        cur_std = rolling_std_last(closes, bb_p) or prior_std
        bb_upper = float(sma_arr[-1]) + float(p["bb_std"]) * cur_std
        bb_lower = float(sma_arr[-1]) - float(p["bb_std"]) * cur_std

        entry = cur_bar.close
        sl_dist = atr_cur * float(p["sl_atr_mult"])
        tp_dist = atr_cur * float(p["tp_atr_mult"])

        if was_squeezed and expanding and entry > bb_upper:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=0.72,
                reason="Squeeze release bullish volatility expansion above upper Bollinger Band",
                metadata={"was_squeezed": True, "cur_range": round(cur_range, 6), "atr": round(atr_cur, 6)},
            )
        if was_squeezed and expanding and entry < bb_lower:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=0.72,
                reason="Squeeze release bearish volatility expansion below lower Bollinger Band",
                metadata={"was_squeezed": True, "cur_range": round(cur_range, 6), "atr": round(atr_cur, 6)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"No squeeze-expansion breakout (was_squeezed={was_squeezed}, expanding={expanding})",
            metadata={"was_squeezed": was_squeezed, "expanding": expanding},
        )
