"""Candidate Strategy 7: Currency Carry & Interest Rate Differentials."""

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
from ultron_universe.instruments import parse_and_validate_pair

_RATE_SERIES_MARKERS = ("RATE", "FED_FUNDS", "ECB_DFR", "POLICY", "CASH_RATE", "BANK_RATE")


class FxCarryRateDiffStrategy(StrategyPlugin):
    """Point-in-time central bank rate differential carry strategy with trend filter."""

    strategy_id = "fx_carry_rate_diff"
    version = "0.1.0"
    hypothesis_type = "RESEARCH_ONLY"
    research_only = True
    required_data = ("bars", "macro_series")
    default_params = {
        "min_rate_diff_pct": 0.50,
        "trend_ema": 20,
        "atr_period": 14,
        "sl_atr_mult": 2.2,
        "tp_atr_mult": 3.5,
    }

    def evaluate(self, ctx: StrategyMarketContext) -> Signal:
        blocked = self.preflight_check(ctx)
        if blocked is not None:
            return blocked

        base_ccy, quote_ccy, _, canonical = parse_and_validate_pair(ctx.symbol)
        if canonical.startswith("XAU"):
            return self.make_insufficient_data_signal(
                ctx, reason="fx_carry_rate_diff applies only to fiat FX pairs, not XAU"
            )

        pit_macro = ctx.pit_macro_series()
        latest_rates: dict[str, MacroSeriesPoint] = {}
        for pt in pit_macro:
            sid_upper = pt.series_id.upper()
            if any(marker in sid_upper for marker in _RATE_SERIES_MARKERS):
                latest_rates[pt.currency.upper()] = pt

        base_rate = latest_rates.get(base_ccy)
        quote_rate = latest_rates.get(quote_ccy)
        if base_rate is None or quote_rate is None:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Missing point-in-time policy rate series for {base_ccy}/{quote_ccy}",
            )

        p = self.merged_params(ctx)
        ema_p = int(p["trend_ema"])
        atr_p = int(p["atr_period"])
        min_bars = max(ema_p + 2, atr_p + 2)
        bars = ctx.closed_bars()
        if len(bars) < min_bars:
            return self.make_insufficient_data_signal(
                ctx,
                reason=f"Requires >= {min_bars} closed bars for fx_carry_rate_diff, got {len(bars)}",
            )

        closes = [b.close for b in bars]
        ema_val = float(ema_series(closes, ema_p)[-1])
        atr = float(atr_series(bars, period=atr_p)[-1])
        if not math.isfinite(ema_val) or not math.isfinite(atr) or atr <= 0:
            return self.make_insufficient_data_signal(
                ctx, reason="EMA/ATR unavailable for fx_carry_rate_diff"
            )

        rate_diff = base_rate.value - quote_rate.value
        min_diff = float(p["min_rate_diff_pct"])
        entry = float(closes[-1])
        sl_dist = atr * float(p["sl_atr_mult"])
        tp_dist = atr * float(p["tp_atr_mult"])

        if rate_diff >= min_diff and entry > ema_val:
            return self.make_active_signal(
                ctx,
                action=SignalAction.BUY,
                entry_price=entry,
                stop_loss=max(ctx.resolved_tick_size(), entry - sl_dist),
                take_profit=entry + tp_dist,
                confidence=min(0.9, 0.45 + abs(rate_diff) / 6.0),
                reason=f"Positive carry ({base_ccy}={base_rate.value}% > {quote_ccy}={quote_rate.value}%) aligned with EMA({ema_p})",
                metadata={
                    "base_rate": base_rate.value,
                    "quote_rate": quote_rate.value,
                    "rate_diff_pct": round(rate_diff, 4),
                },
            )
        if rate_diff <= -min_diff and entry < ema_val:
            return self.make_active_signal(
                ctx,
                action=SignalAction.SELL,
                entry_price=entry,
                stop_loss=entry + sl_dist,
                take_profit=max(ctx.resolved_tick_size(), entry - tp_dist),
                confidence=min(0.9, 0.45 + abs(rate_diff) / 6.0),
                reason=f"Negative carry ({base_ccy}={base_rate.value}% < {quote_ccy}={quote_rate.value}%) aligned with EMA({ema_p})",
                metadata={
                    "base_rate": base_rate.value,
                    "quote_rate": quote_rate.value,
                    "rate_diff_pct": round(rate_diff, 4),
                },
            )

        return self.make_active_signal(
            ctx,
            action=SignalAction.HOLD,
            entry_price=entry,
            confidence=0.2,
            reason=f"Carry diff={rate_diff:+.2f}% or price unaligned with EMA({ema_p})",
            metadata={"rate_diff_pct": round(rate_diff, 4)},
        )
