# MARKET_INTELLIGENCE.md — Deterministic Quantitative & Market Structure Intelligence

All technical indicators, market-structure primitives, and Forex/Gold macro intelligence live in `packages/intelligence` (`ultron_intelligence`). Every function is **100% deterministic** and enforces **zero-lookahead invariants**.

---

## 1. Zero-Lookahead Invariant

1. **Strict Closed-Bar Slicing (`_slice_bars`):** If `as_of_utc` is supplied, any bar with `close_time_utc > as_of_utc` or `is_closed == False` is excluded, and out-of-order timestamps raise `LookaheadViolationError`.
2. **Confirmed Pivot Timestamping:** A swing high or swing low at bar index `i` with `swing_radius = R` (default `2`) requires inspecting `R` bars to the left and `R` bars to the right (`[i - R, i + R]`). Therefore, the pivot is **never** emitted at bar `i`; its `confirmed_at_bar` is stamped strictly as `i + R`, and structure breaks (`BOS`, `CHoCH`) cannot reference a swing prior to its confirmation bar.

---

## 2. Causal Technical Indicator Catalog (`indicators.py`)

`compute_indicator_snapshot(bars, timeframe, as_of_utc=...)` produces an `IndicatorSnapshot` from:
- **`log_returns`**: $\ln(C_t / C_{t-1})$
- **`sma` & `ema`**: Simple & Exponential Moving Averages (Wilder/standard initialization; default fast `20`, slow `50`, trend `200`).
- **`rsi`**: Wilder's Relative Strength Index (period `14`).
- **`atr`**: Wilder's Average True Range (period `14`), plus `atr_pct = atr / close`.
- **`macd`**: `MACDResult(macd_line, signal_line, histogram)` (12, 26, 9).
- **`adx`**: `ADXResult(adx, plus_di, minus_di)` (period `14`).
- **`bollinger_bands`**: `BollingerResult(upper, middle, lower, bandwidth, percent_b)` (20, $2.0\sigma$).
- **`keltner_channel`**: `ChannelResult(upper, middle, lower)` (EMA 20 $\pm 1.5 \times \text{ATR}_{10}$), enabling squeeze detection (`bb_width < kc_width`).
- **`donchian_channel`**: `ChannelResult(upper, middle, lower)` (period `20`).
- **`rolling_zscore`**: $(C_t - \mu_{t,n}) / \sigma_{t,n}$ (period `20`).
- **`kaufman_efficiency_ratio`**: $|C_t - C_{t-n}| / \sum_{k=t-n+1}^{t} |C_k - C_{k-1}| \in [0, 1]$ (period `10`).
- **`realized_volatility`**: Annualized log-return volatility scaled by timeframe bars-per-year (252 trading days).

---

## 3. Mathematical Market Structure (`market_structure.py`)

`analyze_market_structure(bars, config=MarketStructureConfig(), as_of_utc=...)` converts raw price action into verifiable geometric objects (`MarketStructureSnapshot`):

### Configurable Parameters (`MarketStructureConfig`)
- `swing_radius = 2` (pivot confirmation half-window $R$)
- `equal_hl_tolerance_atr = 0.25` (max price distance as fraction of ATR to cluster equal highs/lows)
- `min_fvg_atr = 0.15` (minimum 3-candle imbalance gap size relative to ATR)
- `displacement_atr = 0.70` (minimum body displacement relative to ATR)
- `sr_cluster_atr = 0.35` (Support/Resistance clustering tolerance)
- `sr_min_touches = 2`

### Extracted Structural Primitives
1. **`SwingPoint` (`HH`, `HL`, `LH`, `LL`)**: Classified against prior confirmed same-side swing; carries `bar_index` and `confirmed_at_bar = bar_index + swing_radius`.
2. **`StructureBreak` (`BOS` / `CHoCH`)**:
   - `BOS` (Break of Structure): Close breaks beyond prior confirmed swing in the direction of current bias.
   - `CHoCH` (Change of Character): Close breaks prior counter-trend confirmed swing, flipping directional bias.
3. **`SRZone` (Support / Resistance Zones)**: Price clusters with $\ge 2$ swing touches within `sr_cluster_atr * ATR`, scored by touch count and recency.
4. **`LiquidityPool` & `LiquiditySweep`**:
   - Equal highs (`EQH`) and equal lows (`EQL`) within `equal_hl_tolerance_atr * ATR`.
   - `LiquiditySweep`: Wick pierces pool level (`high > level` or `low < level`) while candle closes back inside the pool level, stamped with sweep bar index.
5. **`FairValueGap` (FVG)**: Bullish gap (`low[t] > high[t-2]`) or bearish gap (`high[t] < low[t-2]`) exceeding `min_fvg_atr * ATR`, tracking fill/mitigation status without lookahead.
6. **`SessionLevels`**: Highs and lows computed per UTC session (`ASIA`, `LONDON`, `NEW_YORK`).

---

## 4. Forex & Gold Macro Intelligence (`macro_intel.py`)

### 4.1 `compute_forex_intelligence(...)` → `ForexIntelligenceSnapshot`
- **Currency Strength Matrix:** Aggregates cross-sectional normalized log-returns across all available FX pairs into per-currency scores (`USD`, `EUR`, `GBP`, `JPY`, `CHF`, `AUD`, `NZD`, `CAD`).
- **Rate Differential / Carry Map:** Uses point-in-time `MacroSeriesPoint` policy rates (`select_point_in_time_macro(..., as_of_utc)`) to compute base-minus-quote carry spreads. Explicitly reports unavailable pairs when rate series are absent.
- **Rolling Pairwise Correlation Matrix:** Causal Pearson return correlations across active FX symbols and `XAUUSD`.
- **Session Liquidity State:** Current UTC session (`ASIA`, `LONDON`, `LONDON_NY_OVERLAP`, `NEW_YORK`, `OFF_SESSION`) and active liquidity regime.

### 4.2 `compute_gold_intelligence(...)` → `GoldIntelligenceSnapshot`
- **`XAUUSD` Trend State:** Multi-period EMA alignment + ADX trend strength.
- **USD / DXY Proxy Divergence:** Causal rolling correlation and divergence between `XAUUSD` and a USD strength proxy constructed from `EURUSD`, `GBPUSD`, `USDJPY` (when available).
- **Real-Yield Macro Regime:** Point-in-time US real-yield / CPI macro spread when `MacroSeriesPoint` data is available; explicitly marks macro regime as `UNAVAILABLE` if offline/absent rather than fabricating values.
- **Session Volatility Ratio:** Current ATR relative to trailing baseline ATR for Gold session transitions.
