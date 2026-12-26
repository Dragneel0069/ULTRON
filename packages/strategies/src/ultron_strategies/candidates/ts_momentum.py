"""Candidate Strategy 1: Time-Series Momentum (TSMOM)."""

from __future__ import annotations

import math

import numpy as np

from ultron_common.enums import SignalAction
from ultron_common.schemas import Signal
from ultron_strategies.base import StrategyMarketContext, StrategyPlugin, atr_series


class TsMomentumStrategy(StrategyPlugin):
    """Volatility-scaled multi-horizon log-return time-series momentum."""

    strategy_id = "ts_momentum"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars",)
    default_params = {
        "short_lookback": 12,
        "medium_lookback": 24,
        "long_lookback": 48,
        "vol_lookback": 24,
        "atr_period": 14,
        "score_threshold": 0.35,
        "sl_atr_mult": 2.0,
        "tp_atr_mult": 3.5,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        long_lb = int(p["long_lookback"])
        med_lb = int(p["medium_lookback"])
        short_lb = int(p["short_lookback"])
        vol_lb = int(p["vol_lookback"])
        atr_period = int(p["atr_period"])
        min_bars = max(long_lb + 2, vol_lb + 2, atr_period + 2)

        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for ts_momentum, got {len(bars)}",
            )

        closes = np.asarray([b.close for b in bars], dtype=float)
        log_rets = np.diff(np.log(closes))
        realized_vol = float(np.std(log_rets[-vol_lb:], ddof=1))
        if not math.isfinite(realized_vol) or realized_vol <= 1e-10:
            return self.make_insufficient_data_signal(
                ctx, reason="Zero or non-finite realized volatility in ts_momentum"
            )

        z_short = float(np.log(closes[-1] / closes[-1 - short_lb])) / (realized_vol * math.sqrt(short_lb))
        z_med = float(np.log(closes[-1] / closes[-1 - med_lb])) / (realized_vol * math.sqrt(med_lb))
        z_long = float(np.log(closes[-1] / closes[-1 - long_lb])) / (realized_vol * math.sqrt(long_lb))
        composite_score = 0.25 * z_short + 0.35 * z_med + 0.40 * z_long

        atr_vals = atr_series(bars, period=atr_period)
        atr = float(atr_vals[-1])
        if not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(ctx, reason="ATR unavailable for ts_momentum")

        entry = float(closes[-1])
        thresh = float(p["score_threshold"])
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])

        if composite_score >= thresh and z_short > 0:
            conf = min(0.95, max(0.1, abs(composite_score) / 2.5))
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=conf,
                reason=f"Positive vol-scaled TSMOM score={composite_score:.3f}",
                metadata={"composite_score": round(composite_score, 4), "atr": round(atr, 6)},
            )
        if composite_score <= -thresh and z_short < 0:
            conf = min(0.95, max(0.1, abs(composite_score) / 2.5))
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=conf,
                reason=f"Negative vol-scaled TSMOM score={composite_score:.3f}",
                metadata={"composite_score": round(composite_score, 4), "atr": round(atr, 6)},
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"TSMOM score={composite_score:.3f} inside neutral band (+/-{thresh})",
            metadata={"composite_score": round(composite_score, 4), "atr": round(atr, 6)},
        )
