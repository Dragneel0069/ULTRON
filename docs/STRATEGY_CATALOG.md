# STRATEGY_CATALOG.md — Strategy Plugin Framework & 10 Research Candidates

`packages/strategies` (`ultron_strategies`) provides ULTRON's plugin architecture, immutable approved-manifest loader, and **10 independently researched Forex & Gold candidate strategy families**.

---

## 1. Approved Manifest Verification & Zero-Champion Start

- `ApprovedManifestLoader` (`packages/strategies/src/ultron_strategies/registry_loader.py`) loads `data/registry/manifest_index.json` and verifies each `StrategyManifest` SHA-256 checksum (`config_sha256`).
- Because the repository audit ([`REPOSITORY_AUDIT.md`](REPOSITORY_AUDIT.md)) confirmed zero recoverable approved strategy manifests exist (`eligible: false`), ULTRON ships with **zero approved live strategies**:
  ```json
  {
    "schema_version": 1,
    "live_champion_version_id": null,
    "approved_manifests": []
  }
  ```
- Consequently, all 10 strategies below have `status = RESEARCH_ONLY` (`RegistryState.RESEARCH_ONLY`) and are **isolated from `LIVE_AUTOMATIC`** until independently validated in ULTRON Lab and explicitly promoted by an `ADMIN`.

---

## 2. `StrategyPlugin` Contract (`packages/strategies/base.py`)

Every strategy inherits from `StrategyPlugin` and implements `evaluate(context: StrategyMarketContext) -> Signal`:
- **Zero-Lookahead Input:** `StrategyMarketContext` provides strictly closed bars `<= as_of_utc`, `IndicatorSnapshot`, `MarketStructureSnapshot`, `RegimeState`, optional `ForexIntelligenceSnapshot` / `GoldIntelligenceSnapshot`, and point-in-time `MacroSeriesPoint` / `EconomicCalendarEvent` slices.
- **Explicit Degraded Reporting:** If required feeds or series are missing (e.g., central bank policy rates for Carry, or DXY/real-yield proxy for Gold Macro), the strategy **must** emit `Signal(action=SignalAction.NO_TRADE, status=SignalStatus.INSUFFICIENT_DATA, ...)` or `SignalStatus.BLOCKED` rather than guessing or fabricating defaults.
- **Mandatory Protective Stops:** Active directional signals (`BUY` / `SELL`) specify deterministic `entry_price`, `stop_loss`, and `take_profit` derived from ATR or structural levels, plus a deterministic `signal_fingerprint` SHA-256.

---

## 3. The 10 Research Candidate Strategy Families (`packages/strategies/candidates/`)

| # | `strategy_id` | Class | Core Quantitative Hypothesis | Required Data & Typical Regime Fit |
|---|---|---|---|---|
| 1 | `ts_momentum` | `TsMomentumStrategy` | Multi-horizon volatility-scaled time-series log-return momentum with ATR-scaled protective stop. | OHLCV (`bars`); `STRONG_BULL_TREND`, `STRONG_BEAR_TREND`, `WEAK_TREND_DRIFT`. |
| 2 | `ma_trend_following` | `MaTrendFollowingStrategy` | Fast/slow/trend EMA crossover aligned with `ADX > threshold` and directional `+DI`/`-DI` confirmation. | OHLCV (`bars`); `STRONG_BULL_TREND`, `STRONG_BEAR_TREND`. |
| 3 | `donchian_breakout` | `DonchianBreakoutStrategy` | Causal $N$-bar Donchian channel high/low breakout computed from `bars[:-1]` to avoid self-inclusion lookahead. | OHLCV (`bars`); `BREAKOUT_TRANSITION`, `STRONG_*_TREND`. |
| 4 | `stat_mean_reversion` | `StatMeanReversionStrategy` | Rolling z-score + Bollinger Band extreme fade gated strictly to `RANGING_MEAN_REVERSION` / `LOW_VOL_COMPRESSION` (suppressed in strong trends). | OHLCV (`bars`); `RANGING_MEAN_REVERSION`. |
| 5 | `vol_expansion_breakout` | `VolExpansionBreakoutStrategy` | Detects Bollinger-inside-Keltner volatility squeeze release accompanied by ATR expansion and directional close. | OHLCV (`bars`); `LOW_VOL_COMPRESSION` → `BREAKOUT_TRANSITION` / `HIGH_VOL_EXPANSION`. |
| 6 | `london_session_breakout` | `LondonSessionBreakoutStrategy` | Measures Asia session (`00:00–07:00 UTC`) range box and trades validated breakouts during London open (`07:00–11:00 UTC`). | Intraday UTC OHLCV (`5m`/`15m`/`1h`); `LONDON` session. |
| 7 | `fx_carry_rate_diff` | `FxCarryRateDiffStrategy` | Scores base-minus-quote policy-rate carry differential combined with trend confirmation. **Fails closed with `INSUFFICIENT_DATA` if point-in-time rate series are unavailable.** | FX OHLCV + point-in-time `MacroSeriesPoint` policy rates (`macro_series`). |
| 8 | `fx_relative_strength` | `FxRelativeStrengthStrategy` | Cross-sectional G10 currency strength ranking across available FX majors/crosses (`long strongest vs short weakest`). | Multi-symbol FX bars (`cross_symbol_bars`); requires $\ge 3$ FX pairs else `INSUFFICIENT_DATA`. |
| 9 | `liquidity_sweep_structure` | `LiquiditySweepStructureStrategy` | **Explicitly tagged `HYPOTHESIS_TESTABLE` (`is_hypothesis=True`):** Tests equal high/low liquidity sweep + reclaim + confirmed `CHoCH`/`BOS` + `FairValueGap` entry. | OHLCV + `MarketStructureSnapshot` (confirmed at `i + swing_radius`). |
| 10 | `gold_macro_trend` | `GoldMacroTrendStrategy` | Combines `XAUUSD` trend state with USD/DXY proxy divergence and point-in-time US real-yield macro series. Emits `INSUFFICIENT_DATA` if macro/USD context is missing. | `XAUUSD` bars + `GoldIntelligenceSnapshot` + `MacroSeriesPoint`. |
