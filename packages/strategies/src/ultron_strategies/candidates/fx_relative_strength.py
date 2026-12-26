"""Candidate Strategy 8: Currency Relative Strength Momentum."""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from ultron_common.enums import SignalAction
from ultron_common.errors import UniverseValidationError
from ultron_common.schemas import Bar, Signal
from ultron_strategies.base import StrategyMarketContext, StrategyPlugin, atr_series
from ultron_universe.instruments import parse_and_validate_pair


class FxRelativeStrengthStrategy(StrategyPlugin):
    """Cross-sectional FX currency strength momentum computed across ctx.cross_bars."""

    strategy_id = "fx_relative_strength"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars", "cross_bars")
    default_params = {
        "lookback": 20,
        "min_cross_pairs": 2,
        "strength_threshold": 0.5,
        "atr_period": 14,
        "sl_atr_mult": 1.8,
        "tp_atr_mult": 3.2,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        p = self.merged_params(ctx)
        lookback = int(p["lookback"])
        min_cross = int(p["min_cross_pairs"])
        atr_period = int(p["atr_period"])

        bars = ctx.closed_bars()
        if len(bars) < max(lookback + 2, atr_period + 2):
            return self.make_insufficient_data_signal(
                ctx, reason=f"Insufficient primary bars ({len(bars)}) for fx_relative_strength"
            )

        base_ccy, quote_ccy, _, sym = parse_and_validate_pair(ctx.symbol)

        # Build currency return z-scores from all valid closed cross_bars (+ target symbol)
        pair_map: dict[str, list[Bar]] = {}
        for k, v in ctx.cross_bars.items():
            try:
                _, _, _, k_canon = parse_and_validate_pair(k)
            except UniverseValidationError:
                continue
            pair_map[k_canon] = ctx.closed_bars(v)
        pair_map[sym] = bars

        scores: dict[str, list[float]] = defaultdict(list)
        usable_cross_count = 0
        for pair_sym, p_bars in pair_map.items():
            if len(p_bars) < lookback + 2:
                continue
            closes = np.asarray([b.close for b in p_bars], dtype=float)
            rets = np.diff(np.log(closes[-(lookback + 1) :]))
            vol = float(np.std(rets, ddof=1))
            if not math.isfinite(vol) or vol <= 1e-10:
                continue
            z_move = float(np.log(closes[-1] / closes[-1 - lookback])) / (vol * math.sqrt(lookback))
            p_base, p_quote, _, _ = parse_and_validate_pair(pair_sym)
            scores[p_base].append(z_move)
            scores[p_quote].append(-z_move)
            if pair_sym != sym:
                usable_cross_count += 1

        if usable_cross_count < min_cross or not scores[base_ccy] or not scores[quote_ccy]:
            return self.make_insufficient_data_signal(
                ctx,
                reason=(
                    f"Requires >= {min_cross} cross pairs with >= {lookback + 2} bars covering "
                    f"{base_ccy}/{quote_ccy}; got {usable_cross_count}"
                ),
            )

        base_strength = float(np.mean(scores[base_ccy]))
        quote_strength = float(np.mean(scores[quote_ccy]))
        spread_strength = base_strength - quote_strength
        thresh = float(p["strength_threshold"])

        atr = float(atr_series(bars, period=atr_period)[-1])
        if not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(ctx, reason="ATR unavailable")

        entry = bars[-1].close
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])

        if spread_strength >= thresh:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=min(0.92, 0.4 + abs(spread_strength) * 0.2),
                reason=f"{base_ccy} outperforming {quote_ccy} (relative strength={spread_strength:+.3f})",
                metadata={
                    "base_strength": round(base_strength, 4),
                    "quote_strength": round(quote_strength, 4),
                    "cross_pairs_used": usable_cross_count,
                },
            )
        if spread_strength <= -thresh:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=min(0.92, 0.4 + abs(spread_strength) * 0.2),
                reason=f"{base_ccy} underperforming {quote_ccy} (relative strength={spread_strength:+.3f})",
                metadata={
                    "base_strength": round(base_strength, 4),
                    "quote_strength": round(quote_strength, 4),
                    "cross_pairs_used": usable_cross_count,
                },
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"Relative strength spread={spread_strength:+.3f} inside +/-{thresh}",
            metadata={"cross_pairs_used": usable_cross_count},
        )
