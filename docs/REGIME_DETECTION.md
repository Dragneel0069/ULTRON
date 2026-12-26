# REGIME_DETECTION.md — 10-Regime Probabilistic Engine & Hysteresis

`packages/intelligence/src/ultron_intelligence/regime.py` implements `RegimeClassifier`, which classifies every `(symbol, timeframe)` bar into a normalized probability distribution across **10 quantitative market regimes** plus an explicit fail-closed **`NO_TRADE`** operational state.

---

## 1. The 10 Quantitative Regimes + `NO_TRADE`

| # | `MarketRegime` | Quantitative Signature |
|---|---|---|
| 1 | `STRONG_BULL_TREND` | Positive EMA alignment ($EMA_{20} > EMA_{50} > EMA_{200}$), high ADX with $+DI > -DI$, high Kaufman Efficiency Ratio (KER). |
| 2 | `STRONG_BEAR_TREND` | Negative EMA alignment ($EMA_{20} < EMA_{50} < EMA_{200}$), high ADX with $-DI > +DI$, high KER. |
| 3 | `WEAK_TREND_DRIFT` | Moderate directional slope, low-to-moderate ADX (`15–25`), modest KER. |
| 4 | `RANGING_MEAN_REVERSION` | Low ADX (`< 20`), flat EMA slope, price oscillating within Bollinger Bands / moderate $|z\text{-score}|$. |
| 5 | `LOW_VOL_COMPRESSION` | Bollinger Bandwidth inside Keltner Channel (squeeze), depressed realized volatility percentile & ATR ratio. |
| 6 | `HIGH_VOL_EXPANSION` | Elevated realized volatility and ATR expansion (`ATR / median_ATR > 1.5`) with wide candle ranges. |
| 7 | `BREAKOUT_TRANSITION` | Recent compression releasing (`BB_width` expanding above Keltner), Donchian boundary break, rising ADX. |
| 8 | `MACRO_EVENT_SHOCK` | Extreme bar displacement (`range > macro_shock_bar_atr_mult * ATR`, default `2.3x`) or active high-impact macro release shock. |
| 9 | `ILLIQUID_OFF_SESSION` | `OFF_SESSION` hours (`21:00–00:00 UTC`), Gold daily break (`22:00–23:00 UTC`), or depressed tick volume with wide spreads. |
| 10 | `CHOPPY_WHIPSAW` | Low KER (`< 0.25`), frequent directional sign flips, elevated bar-to-bar noise without sustained trend. |
| — | `NO_TRADE` | Fail-closed operational veto triggered immediately by unsafe feed, spread, volatility, or calendar blackout gates. |

---

## 2. Probabilistic Scoring & Normalization

1. `RegimeClassifier._compute_raw_scores()` computes deterministic feature scores for all 10 `QUANTITATIVE_REGIMES` using strictly closed bars `<= as_of_utc`.
2. `_softmax(scores, temperature=0.85)` converts raw scores into `regime_probabilities: dict[MarketRegime, float]` such that:
   $$\sum_{r \in \text{QUANTITATIVE\_REGIMES}} P(r) = 1.0 \quad (\text{tolerance } \le 10^{-6})$$
3. `confidence` reports the probability of the active selected regime in $[0.0, 1.0]$.

---

## 3. Hysteresis, Stability Rules & Immediate Overrides

To prevent rapid regime flickering on marginal bar-to-bar fluctuations, `RegimeClassifier` maintains per-`(symbol, timeframe)` state (`_HysteresisState`) governed by `RegimeClassifierConfig`:

- `min_dwell_bars = 3`: A non-emergency regime must persist for at least 3 closed bars before switching away.
- `confirm_bars = 2`: A challenger regime must remain the top-probability regime for 2 consecutive bars before transition.
- `switch_margin = 0.10`: The challenger's probability must exceed the incumbent regime's probability by at least `+0.10` (`P(challenger) - P(current) >= 0.10`).

### Immediate (Zero-Hysteresis) Overrides
Two conditions bypass hysteresis immediately:
1. **`NO_TRADE` Operational Gates:**
   - `DataFeedState.OFFLINE` or `DELAYED` (when live/paper requires fresh data)
   - Weekend close (`is_fx_weekend_closed`) or Gold daily break (`is_gold_daily_break`)
   - Stale market data (`age > max_stale_seconds`, default `300s`)
   - Excessive spread (`spread / ATR > max_spread_atr_ratio`, default `0.60`)
   - Abnormal volatility spike (`bar_range > abnormal_bar_atr_mult * ATR`, default `4.0x`)
   - Active `CalendarBlackoutWindow` (high-impact economic event window)
2. **`MACRO_EVENT_SHOCK`:** Overrides dwell/confirm bars immediately when bar range exceeds `macro_shock_bar_atr_mult * ATR` (`2.3x`).

```mermaid
stateDiagram-v2
    [*] --> Init: First closed bar
    Init --> QuantRegime: Select argmax(P(r))

    state "Quantitative Regime Active" as QuantRegime {
        [*] --> Dwelling
        Dwelling --> CandidatePending: argmax != current AND dwell >= min_dwell_bars AND margin >= 0.10
        CandidatePending --> Dwelling: argmax reverts to current
        CandidatePending --> Switched: pending_count >= confirm_bars
        Switched --> Dwelling: Reset dwell_bars = 1
    }

    QuantRegime --> MACRO_EVENT_SHOCK: Immediate override (bar range > 2.3x ATR)
    QuantRegime --> NO_TRADE: Immediate veto (OFFLINE/Stale/Spread/Blackout/Weekend/Abnormal Vol)
    MACRO_EVENT_SHOCK --> NO_TRADE: Operational gate fails
    NO_TRADE --> QuantRegime: All operational gates clear
```
