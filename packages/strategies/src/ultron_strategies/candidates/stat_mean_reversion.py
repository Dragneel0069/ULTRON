"""Candidate Strategy 4: Statistical Mean Reversion."""

from __future__ import annotations

import math

import numpy as np

from ultron_common.enums import MarketRegime, SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import (
    StrategyMarketContext,
    StrategyPlugin,
    atr_series,
    rolling_std_last,
    sma_series,
)


class StatMeanReversionStrategy(StrategyPlugin):
    """Rolling Z-score & Bollinger mean-reversion model gated against strong trends."""

    strategy_id = "stat_mean_reversion"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "lookback": 20,
        "z_entry": 2.0,
        "atr_period": 14,
        "sl_atr_mult": 1.6,
        "block_strong_trends": True,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        if (
            bool(p["block_strong_trends"])
            and ctx.regime is not None
            and ctx.regime.selected_regime
            in (
                MarketRegime.STRONG_BULL_TREND,
                MarketRegime.STRONG_BEAR_TREND,
                MarketRegime.MACRO_EVENT_SHOCK,
            )
        ):
            return self.make_blocked_signal(
                ctx,
                reason=f"Mean reversion blocked in {ctx.regime.selected_regime.value} regime",
            )

        lookback = int(p["lookback"])
        atr_period = int(p["atr_period"])
        min_bars = max(lookback + 2, atr_period + 2)
        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for stat_mean_reversion, got {len(bars)}",
            )

        closes = [b.close for b in bars]
        mean = float(sma_series(closes, lookback)[-1])
        std = rolling_std_last(closes, lookback)
        atr = float(atr_series(bars, period=atr_period)[-1])
        if std is None or std <= 1e-12 or not math.isfinite(mean) or not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(
                ctx, reason="Rolling mean/std/ATR invalid for stat_mean_reversion"
            )

        entry = float(closes[-1])
        z_score = (entry - mean) / std
        z_entry = float(p["z_entry"])
        sl_dist = atr * float(p["sl_atr_mult"])

        # Estimate simple AR(1) mean-reversion speed check over lookback window
        win = np.asarray(closes[-lookback:], dtype=float)
        dx = np.diff(win)
        x_lag = win[:-1] - np.mean(win[:-1])
        denom = float(np.dot(x_lag, x_lag))
        beta = float(np.dot(x_lag, dx) / denom) if denom > 1e-12 else 0.0
        mean_reverting = beta < 0.0

        if z_score <= -z_entry and mean_reverting:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=mean,
                confidence=min(0.9, 0.45 + abs(z_score - z_entry) * 0.2),
                reason=f"Oversold z={z_score:.2f} <= -{z_entry} with AR(1) beta={beta:.3f}",
                metadata={"z_score": round(z_score, 3), "rolling_mean": round(mean, 6), "ar1_beta": round(beta, 4)},
            )
        if z_score >= z_entry and mean_reverting:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=mean,
                confidence=min(0.9, 0.45 + abs(z_score - z_entry) * 0.2),
                reason=f"Overbought z={z_score:.2f} >= +{z_entry} with AR(1) beta={beta:.3f}",
                metadata={"z_score": round(z_score, 3), "rolling_mean": round(mean, 6), "ar1_beta": round(beta, 4)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"Z-score={z_score:.2f} inside +/-{z_entry} or non-reverting beta={beta:.3f}",
            metadata={"z_score": round(z_score, 3), "ar1_beta": round(beta, 4)},
        )
