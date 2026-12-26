"""10-Regime probabilistic classifier with hysteresis and fail-closed NO_TRADE overrides."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import Field

from ultron_common.enums import (
    QUANTITATIVE_REGIMES,
    DataFeedState,
    MarketRegime,
    MarketSession,
)
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import (
    Bar,
    CalendarBlackoutWindow,
    MarketSnapshot,
    RegimeState,
    UltronDTO,
    VolatilityState,
)
from ultron_common.time_utils import (
    classify_market_session,
    is_fx_weekend_closed,
    is_gold_daily_break,
)
from ultron_intelligence.indicators import (
    adx,
    atr,
    bollinger_bands,
    donchian_channel,
    ema,
    kaufman_efficiency_ratio,
    keltner_channel,
    realized_volatility,
    rolling_zscore,
)
from ultron_universe import InstrumentSpec, default_universe


class RegimeClassifierConfig(UltronDTO):
    """Configuration for 10-regime detection, hysteresis, and operational NO_TRADE gates."""

    min_dwell_bars: int = Field(default=3, ge=1, le=50)
    confirm_bars: int = Field(default=2, ge=1, le=20)
    switch_margin: float = Field(default=0.10, ge=0.0, le=0.9)
    max_stale_seconds: float = Field(default=300.0, gt=0.0)
    max_spread_atr_ratio: float = Field(default=0.60, gt=0.0)
    abnormal_bar_atr_mult: float = Field(default=4.0, gt=1.0)
    macro_shock_bar_atr_mult: float = Field(default=2.3, gt=1.0)
    softmax_temperature: float = Field(default=0.85, gt=0.05)


@dataclass
class _HysteresisState:
    current_regime: MarketRegime | None = None
    dwell_bars: int = 0
    pending_regime: MarketRegime | None = None
    pending_count: int = 0


class RegimeClassifier:
    """Deterministic 10-regime classifier with hysteresis and operational NO_TRADE overrides."""

    def __init__(
        self,
        config: RegimeClassifierConfig | None = None,
        *,
        universe: InstrumentSpec | None = None,
    ) -> None:
        self.config = config or RegimeClassifierConfig()
        self._default_spec = universe
        self._universe_registry = default_universe()
        self._states: dict[tuple[str, str], _HysteresisState] = {}

    def reset(self, symbol: str | None = None) -> None:
        if symbol is None:
            self._states.clear()
        else:
            norm = symbol.strip().upper()
            for k in [key for key in self._states if key[0] == norm]:
                del self._states[k]

    def _get_pip_size(self, symbol: str) -> float:
        if self._default_spec is not None and self._default_spec.canonical_symbol == symbol:
            return self._default_spec.pip_size
        try:
            return self._universe_registry.get(symbol).pip_size
        except Exception:
            return 0.01 if symbol.endswith("JPY") else (0.10 if symbol.startswith("XAU") else 0.0001)

    @staticmethod
    def _softmax(scores: dict[MarketRegime, float], temperature: float) -> dict[MarketRegime, float]:
        max_s = max(scores.values())
        exps = {
            reg: math.exp(max(-50.0, min(50.0, (val - max_s) / temperature)))
            for reg, val in scores.items()
        }
        total = sum(exps.values())
        probs = {reg: exps[reg] / total for reg in QUANTITATIVE_REGIMES}
        # Guarantee exact normalization within 1e-12
        diff = 1.0 - sum(probs.values())
        top_reg = max(QUANTITATIVE_REGIMES, key=lambda r: probs[r])
        probs[top_reg] = max(0.0, min(1.0, probs[top_reg] + diff))
        return probs

    def _compute_raw_scores(
        self,
        bars: Sequence[Bar],
        *,
        as_of_utc: datetime,
        macro_shock_detected: bool,
    ) -> dict[MarketRegime, float]:
        n = len(bars)
        last = bars[-1]
        session = classify_market_session(as_of_utc)

        ema20 = ema(bars, min(20, max(2, n // 2)), require_closed=False)
        ema50 = ema(bars, min(50, max(3, n)), require_closed=False)
        atr14 = atr(bars, min(14, max(2, n)), require_closed=False)
        adx14 = adx(bars, min(14, max(2, n // 2)), require_closed=False)
        bb = bollinger_bands(bars, min(20, max(2, n)), 2.0, require_closed=False)
        kc = keltner_channel(bars, min(20, max(2, n)), min(10, max(2, n)), 2.0, require_closed=False)
        dc = donchian_channel(bars, min(20, max(2, n)), require_closed=False)
        ker = kaufman_efficiency_ratio(bars, min(10, max(2, n - 1)), require_closed=False)
        z20 = rolling_zscore(bars, min(20, max(2, n)), require_closed=False)
        rvol = realized_volatility(bars, min(20, max(2, n - 1)), require_closed=False) if n >= 5 else [None]

        cur_atr = atr14[-1] or max(1e-9, last.high - last.low)
        valid_atrs = [a for a in atr14[-30:] if a is not None and a > 0]
        mean_atr = (sum(valid_atrs) / len(valid_atrs)) if valid_atrs else cur_atr
        atr_ratio = cur_atr / mean_atr if mean_atr > 0 else 1.0

        cur_adx = adx14.adx[-1] if adx14.adx[-1] is not None else 18.0
        cur_pdi = adx14.plus_di[-1] if adx14.plus_di[-1] is not None else 20.0
        cur_mdi = adx14.minus_di[-1] if adx14.minus_di[-1] is not None else 20.0
        cur_ker = ker[-1] if ker[-1] is not None else 0.35
        cur_bw = bb.bandwidth[-1] if bb.bandwidth[-1] is not None else 0.01
        cur_pct_b = bb.pct_b[-1] if bb.pct_b[-1] is not None else 0.5
        cur_z = z20[-1] if z20[-1] is not None else 0.0

        e20 = ema20[-1] if ema20[-1] is not None else last.close
        e50 = ema50[-1] if ema50[-1] is not None else last.close
        bull_aligned = last.close > e20 >= e50
        bear_aligned = last.close < e20 <= e50

        squeeze = (
            bb.upper[-1] is not None
            and bb.lower[-1] is not None
            and kc.upper[-1] is not None
            and kc.lower[-1] is not None
            and bb.upper[-1] < kc.upper[-1]
            and bb.lower[-1] > kc.lower[-1]
        )

        donchian_break = False
        if n >= 2 and dc.upper[-2] is not None and dc.lower[-2] is not None:
            donchian_break = last.close > dc.upper[-2] or last.close < dc.lower[-2]

        bar_range_mult = (last.high - last.low) / max(cur_atr, 1e-9)
        flip_count = 0
        if n >= 8:
            dirs = [1 if b.close >= b.open else -1 for b in bars[-8:]]
            flip_count = sum(1 for a, b in zip(dirs[:-1], dirs[1:], strict=True) if a != b)

        # Initialize balanced baseline scores
        scores: dict[MarketRegime, float] = {reg: 0.0 for reg in QUANTITATIVE_REGIMES}

        # 1. Strong Bull Trend
        if bull_aligned and cur_pdi > cur_mdi:
            scores[MarketRegime.STRONG_BULL_TREND] += 1.2 + max(0.0, (cur_adx - 20.0) / 15.0) + cur_ker * 1.4
        elif cur_pdi > cur_mdi and last.close > e20:
            scores[MarketRegime.STRONG_BULL_TREND] += 0.4

        # 2. Strong Bear Trend
        if bear_aligned and cur_mdi > cur_pdi:
            scores[MarketRegime.STRONG_BEAR_TREND] += 1.2 + max(0.0, (cur_adx - 20.0) / 15.0) + cur_ker * 1.4
        elif cur_mdi > cur_pdi and last.close < e20:
            scores[MarketRegime.STRONG_BEAR_TREND] += 0.4

        # 3. Weak Trend Drift
        if 14.0 <= cur_adx <= 26.0 and 0.25 <= cur_ker <= 0.65:
            scores[MarketRegime.WEAK_TREND_DRIFT] += 1.5
        elif bull_aligned or bear_aligned:
            scores[MarketRegime.WEAK_TREND_DRIFT] += 0.8

        # 4. Ranging Mean Reversion
        if cur_adx < 22.0 and cur_ker < 0.35 and 0.75 <= atr_ratio <= 1.25:
            scores[MarketRegime.RANGING_MEAN_REVERSION] += 1.6 + (1.0 - cur_ker) * 0.6
        if abs(cur_z) >= 1.2 and cur_adx < 22.0:
            scores[MarketRegime.RANGING_MEAN_REVERSION] += 0.5

        # 5. Low-Vol Compression
        if squeeze:
            scores[MarketRegime.LOW_VOL_COMPRESSION] += 2.1
        if atr_ratio < 0.80:
            scores[MarketRegime.LOW_VOL_COMPRESSION] += (0.85 - atr_ratio) * 3.0
        if cur_bw < 0.004:
            scores[MarketRegime.LOW_VOL_COMPRESSION] += 0.6

        # 6. High-Vol Expansion
        if atr_ratio > 1.25:
            scores[MarketRegime.HIGH_VOL_EXPANSION] += 1.4 + (atr_ratio - 1.25) * 2.2
        if rvol[-1] is not None and rvol[-1] > 0.22:
            scores[MarketRegime.HIGH_VOL_EXPANSION] += 0.5

        # 7. Breakout Transition
        if donchian_break or cur_pct_b > 0.98 or cur_pct_b < 0.02:
            scores[MarketRegime.BREAKOUT_TRANSITION] += 1.5
            if atr_ratio >= 1.05:
                scores[MarketRegime.BREAKOUT_TRANSITION] += 0.8

        # 8. Macro Event Shock (bar-spike heuristic; explicit macro_shock_detected dominates below)
        if not macro_shock_detected and (
            bar_range_mult >= self.config.macro_shock_bar_atr_mult and abs(cur_z) >= 2.2
        ):
            scores[MarketRegime.MACRO_EVENT_SHOCK] += 3.5

        # 9. Illiquid Off Session
        if session == MarketSession.OFF_SESSION:
            scores[MarketRegime.ILLIQUID_OFF_SESSION] += 2.6
        elif session == MarketSession.ASIA and atr_ratio < 0.85:
            scores[MarketRegime.ILLIQUID_OFF_SESSION] += 0.9

        # 10. Choppy Whipsaw
        if flip_count >= 4 and cur_ker < 0.30 and atr_ratio >= 0.95:
            scores[MarketRegime.CHOPPY_WHIPSAW] += 1.8 + (flip_count - 3) * 0.35

        if macro_shock_detected:
            max_other = max(scores.values())
            scores[MarketRegime.MACRO_EVENT_SHOCK] = max_other + 4.0

        return scores

    def classify(
        self,
        bars: Sequence[Bar],
        *,
        snapshot: MarketSnapshot | None = None,
        vol_state: VolatilityState | None = None,
        blackout_windows: Sequence[CalendarBlackoutWindow] = (),
        macro_shock_detected: bool = False,
        feed_state: DataFeedState | None = None,
    ) -> RegimeState:
        """Classify current market regime with 10-regime probabilities, hysteresis, and NO_TRADE."""
        if not bars:
            raise ValueError("Cannot classify regime without closed bars")
        for idx, b in enumerate(bars):
            if not b.is_closed:
                raise LookaheadViolationError(
                    f"Unclosed bar at index {idx} ({b.open_time_utc.isoformat()}) in RegimeClassifier"
                )
        last_bar = bars[-1]
        symbol = last_bar.symbol
        timeframe = last_bar.timeframe
        as_of = snapshot.ts_utc if snapshot is not None else last_bar.close_time_utc
        effective_feed = feed_state or (snapshot.feed_state if snapshot else last_bar.feed_state)

        no_trade_reasons: list[str] = []
        if effective_feed == DataFeedState.OFFLINE:
            no_trade_reasons.append("Market data feed is OFFLINE")

        if snapshot is not None:
            if snapshot.quote_age_seconds > self.config.max_stale_seconds:
                no_trade_reasons.append(
                    f"Quote stale ({snapshot.quote_age_seconds:.1f}s > {self.config.max_stale_seconds:.1f}s)"
                )
            if snapshot.bar_age_seconds > self.config.max_stale_seconds:
                no_trade_reasons.append(
                    f"Bar feed stale ({snapshot.bar_age_seconds:.1f}s > {self.config.max_stale_seconds:.1f}s)"
                )

        # Compute ATR for spread-to-ATR & bar-range checks
        atr14 = atr(bars, min(14, max(2, len(bars))), require_closed=False)
        cur_atr = atr14[-1] or max(1e-9, last_bar.high - last_bar.low)
        pip_size = self._get_pip_size(symbol)
        spread_pips = snapshot.spread_pips if snapshot is not None else last_bar.spread_pips
        spread_price = spread_pips * pip_size
        spread_atr_ratio = (
            vol_state.spread_atr_ratio
            if vol_state is not None
            else (spread_price / cur_atr if cur_atr > 0 else 0.0)
        )
        if spread_atr_ratio > self.config.max_spread_atr_ratio:
            no_trade_reasons.append(
                f"Excessive spread/ATR ratio ({spread_atr_ratio:.2f} > {self.config.max_spread_atr_ratio:.2f})"
            )

        if vol_state is not None and vol_state.is_abnormal_volatility:
            no_trade_reasons.append("Abnormal volatility state flagged")
        if cur_atr > 0 and (last_bar.high - last_bar.low) > self.config.abnormal_bar_atr_mult * cur_atr:
            no_trade_reasons.append(
                f"Abnormal bar range ({(last_bar.high - last_bar.low) / cur_atr:.2f}x ATR)"
            )

        if blackout_windows:
            titles = ", ".join(w.title for w in blackout_windows[:3])
            no_trade_reasons.append(f"Economic calendar blackout active ({titles})")

        if is_fx_weekend_closed(as_of):
            no_trade_reasons.append("FX weekend market closure")
        elif symbol.startswith("XAU") and is_gold_daily_break(as_of):
            no_trade_reasons.append("XAUUSD daily rollover break (22:00-23:00 UTC)")

        raw_scores = self._compute_raw_scores(
            bars,
            as_of_utc=as_of,
            macro_shock_detected=macro_shock_detected,
        )
        probs = self._softmax(raw_scores, self.config.softmax_temperature)
        best_quant = max(QUANTITATIVE_REGIMES, key=lambda r: probs[r])

        key = (symbol, timeframe.value)
        st = self._states.setdefault(key, _HysteresisState())

        if no_trade_reasons:
            st.pending_regime = None
            st.pending_count = 0
            return RegimeState(
                symbol=symbol,
                timeframe=timeframe,
                as_of_utc=as_of,
                regime_probabilities=probs,
                selected_regime=MarketRegime.NO_TRADE,
                confidence=0.0,
                is_no_trade=True,
                no_trade_reasons=no_trade_reasons,
                dwell_bars=1,
            )

        # Immediate override for MACRO_EVENT_SHOCK
        if macro_shock_detected or (
            best_quant == MarketRegime.MACRO_EVENT_SHOCK
            and probs[MarketRegime.MACRO_EVENT_SHOCK] >= 0.35
        ):
            st.current_regime = MarketRegime.MACRO_EVENT_SHOCK
            st.dwell_bars = 1
            st.pending_regime = None
            st.pending_count = 0
            return RegimeState(
                symbol=symbol,
                timeframe=timeframe,
                as_of_utc=as_of,
                regime_probabilities=probs,
                selected_regime=MarketRegime.MACRO_EVENT_SHOCK,
                confidence=round(probs[MarketRegime.MACRO_EVENT_SHOCK], 6),
                is_no_trade=False,
                no_trade_reasons=[],
                dwell_bars=1,
            )

        if st.current_regime is None:
            st.current_regime = best_quant
            st.dwell_bars = 1
            st.pending_regime = None
            st.pending_count = 0
        elif best_quant == st.current_regime:
            st.dwell_bars += 1
            st.pending_regime = None
            st.pending_count = 0
        else:
            st.dwell_bars += 1
            margin_ok = (probs[best_quant] - probs[st.current_regime]) >= self.config.switch_margin
            dwell_ok = st.dwell_bars >= self.config.min_dwell_bars
            if dwell_ok and margin_ok:
                if st.pending_regime == best_quant:
                    st.pending_count += 1
                else:
                    st.pending_regime = best_quant
                    st.pending_count = 1
                if st.pending_count >= self.config.confirm_bars:
                    st.current_regime = best_quant
                    st.dwell_bars = 1
                    st.pending_regime = None
                    st.pending_count = 0
            else:
                st.pending_regime = None
                st.pending_count = 0

        selected = st.current_regime
        return RegimeState(
            symbol=symbol,
            timeframe=timeframe,
            as_of_utc=as_of,
            regime_probabilities=probs,
            selected_regime=selected,
            confidence=round(probs[selected], 6),
            is_no_trade=False,
            no_trade_reasons=[],
            dwell_bars=st.dwell_bars,
        )
