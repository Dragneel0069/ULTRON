"""Candidate Strategy 10: Gold Macroeconomic & Trend Model (XAUUSD)."""

from __future__ import annotations

import math

from ultron_common.enums import SignalAction
from ultron_common.schemas import MacroSeriesPoint, Signal
from ultron_strategies.base import (
    StrategyMarketContext,
    StrategyPlugin,
    atr_series,
    ema_series,
)


class GoldMacroTrendStrategy(StrategyPlugin):
    """XAUUSD trend model conditioned on point-in-time US real yields and/or USD proxy."""

    strategy_id = "gold_macro_trend"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars", "macro_series")
    default_params = {
        "fast_ema": 12,
        "slow_ema": 34,
        "atr_period": 14,
        "sl_atr_mult": 2.0,
        "tp_atr_mult": 3.5,
        "proxy_lookback": 12,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        sym = ctx.symbol.strip().upper()
        if not sym.startswith("XAU"):
            return self.make_insufficient_data_signal(
                ctx, reason=f"gold_macro_trend applies exclusively to Gold (XAU*), got {sym}"
            )

        p = self.merged_params(ctx)
        fast_p = int(p["fast_ema"])
        slow_p = int(p["slow_ema"])
        atr_p = int(p["atr_period"])
        min_bars = max(slow_p + 2, atr_p + 2)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx, reason=f"Requires >= {min_bars} closed XAUUSD bars, got {len(bars)}"
            )

        # Require either point-in-time US real yield macro series OR USD proxy cross_bars
        pit_macro = ctx.pit_macro_series()
        real_yields: list[MacroSeriesPoint] = [
            pt for pt in pit_macro if "REAL_YIELD" in pt.series_id.upper()
        ]
        ry_signal = 0  # +1 bullish gold (falling real yields), -1 bearish gold (rising real yields)
        ry_val: float | None = None
        if real_yields:
            latest_ry = real_yields[-1]
            ry_val = latest_ry.value
            ref_ry = (
                real_yields[-2].value
                if len(real_yields) >= 2
                else latest_ry.previous
            )
            if ref_ry is not None:
                if latest_ry.value < ref_ry:
                    ry_signal = 1
                elif latest_ry.value > ref_ry:
                    ry_signal = -1

        usd_proxy_signal = 0
        proxy_lb = int(p["proxy_lookback"])
        eurusd_bars = ctx.closed_bars(ctx.cross_bars.get("EURUSD", ()))
        if len(eurusd_bars) >= proxy_lb + 1:
            # EURUSD rising implies softer USD -> supportive for XAUUSD
            eur_ret = eurusd_bars[-1].close / eurusd_bars[-1 - proxy_lb].close - 1.0
            if eur_ret > 0.001:
                usd_proxy_signal = 1
            elif eur_ret < -0.001:
                usd_proxy_signal = -1

        if not real_yields and len(eurusd_bars) < proxy_lb + 1:
            return self.make_insufficient_data_signal(
                ctx,
                reason="Missing point-in-time US real-yield series and EURUSD/USD proxy cross_bars",
            )

        closes = [b.close for b in bars]
        fast = ema_series(closes, fast_p)
        slow = ema_series(closes, slow_p)
        atr = float(atr_series(bars, period=atr_p)[-1])
        if math.isnan(fast[-1]) or math.isnan(slow[-1]) or not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(ctx, reason="EMA/ATR incomplete for XAUUSD")

        entry = float(closes[-1])
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])
        macro_score = ry_signal + usd_proxy_signal

        if fast[-1] > slow[-1] and entry > fast[-1] and macro_score > 0:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=0.76 if macro_score == 2 else 0.62,
                reason="XAUUSD bullish EMA trend supported by falling real yields / softer USD proxy",
                metadata={"real_yield": ry_val, "macro_score": macro_score, "atr": round(atr, 4)},
            )
        if fast[-1] < slow[-1] and entry < fast[-1] and macro_score < 0:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=0.76 if macro_score == -2 else 0.62,
                reason="XAUUSD bearish EMA trend pressured by rising real yields / stronger USD proxy",
                metadata={"real_yield": ry_val, "macro_score": macro_score, "atr": round(atr, 4)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"XAUUSD trend and macro_score={macro_score} not aligned",
            metadata={"real_yield": ry_val, "macro_score": macro_score},
        )
