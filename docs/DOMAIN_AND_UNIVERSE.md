# DOMAIN_AND_UNIVERSE.md — Exclusive Forex & Gold Domain Specification

ULTRON enforces a **closed-scope asset universe** restricted exclusively to **Spot Gold (`XAUUSD`)** and **Forex currency pairs** across 10 canonical timeframes (`TICK`, `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`, `1w`, `1M`). All universe definitions and FX conversion math live in `packages/universe` (`ultron_universe`) and `configs/universe.yaml`.

---

## 1. Closed-Scope Asset Universe Policy

### 1.1 Permitted Instruments
- **Spot Gold:** `XAUUSD` (`AssetClass.GOLD`, base `XAU`, quote `USD`).
- **Default 11 Forex Majors & Crosses (`DEFAULT_FOREX_MAJORS_CROSSES`):**
  - Majors: `EURUSD`, `GBPUSD`, `USDJPY`, `USDCHF`, `USDCAD`, `AUDUSD`, `NZDUSD`
  - Crosses: `EURJPY`, `GBPJPY`, `EURGBP`, `AUDJPY`
- **Validated Additional FX/Gold Pairs (`parse_and_validate_pair`):**
  - Any 6-character pair (or `/` / `_` delimited symbol normalized to canonical 6-char form, e.g. `EUR_USD` → `EURUSD`) where:
    - `base != quote`
    - Both `base` and `quote` belong to `ALLOWED_FIAT_CURRENCIES` (`USD`, `EUR`, `GBP`, `JPY`, `CHF`, `CAD`, `AUD`, `NZD`, `SEK`, `NOK`, `DKK`, `SGD`, `HKD`, `CNH`, `ZAR`, `MXN`, `PLN`, `CZK`, `HUF`, `INR`) OR `base == "XAU"` with `quote` in `ALLOWED_FIAT_CURRENCIES`.

### 1.2 Hard-Rejected Asset Classes
`parse_and_validate_pair()` and `UniverseRegistry.get()` immediately raise `UniverseValidationError` for:
- Cryptocurrencies (`BTCUSD`, `ETHUSDT`, `SOLUSD`, etc.)
- Equities & ETFs (`AAPL`, `MSFT`, `SPY`)
- Equity indices (`NIFTY`, `SPX500`, `NDX`, `US30`, `DAX40`)
- Non-Gold precious metals (`XAGUSD`, `XPTUSD`, `XPDUSD`)
- Energy & other commodities (`WTI`, `BRENT`, `NGAS`)
- Bonds, rates futures, and options

---

## 2. Canonical Instrument Metadata (`InstrumentSpec`)

ULTRON prohibits universal hardcoded pip sizes (`0.0001`), universal tick values (`$10`), or fixed lot multipliers. Every symbol resolves an explicit `InstrumentSpec` (`packages/universe/src/ultron_universe/instruments.py`) persisted in `configs/universe.yaml` and Core DB `instruments`:

| Field | Type | Description | Example (`XAUUSD`) | Example (`USDJPY`) |
|---|---|---|---|---|
| `canonical_symbol` | `str` | Canonical uppercase pair ID | `XAUUSD` | `USDJPY` |
| `base_currency` | `str` | Base asset (`XAU` or ISO-4217) | `XAU` | `USD` |
| `quote_currency` | `str` | Quote fiat currency | `USD` | `JPY` |
| `asset_class` | `AssetClass` | `GOLD` or `FOREX` | `GOLD` | `FOREX` |
| `pip_size` | `float` | Price increment per pip | `0.10` | `0.01` |
| `tick_size` | `float` | Minimum price tick | `0.01` | `0.001` |
| `tick_value_quote` | `float` | Value of 1 tick per 1.0 lot in quote ccy | `1.0` (`$1.00`) | `100.0` (`¥100`) |
| `contract_size` | `float` | Units per 1.0 standard lot | `100.0` oz | `100,000.0` USD |
| `min_lot` / `max_lot` / `lot_step` | `float` | Order volume bounds & rounding step | `0.01` / `50.0` / `0.01` | `0.01` / `100.0` / `0.01` |
| `margin_rate` | `float` | Required margin fraction (`1 / leverage`) | `0.05` (20:1) | `0.0333` (30:1) |
| `default_spread_pips` | `float` | Baseline spread assumption | `2.5` | `1.0` |
| `commission_per_lot` | `float` | Round-trip commission in quote currency | `3.5` | `3.5` |
| `swap_long_points` / `swap_short_points` | `float` | Overnight financing rates | `-18.5` / `6.2` | `8.4` / `-14.2` |
| `swap_calc_mode` | `SwapCalcMode` | `POINTS`, `PERCENTAGE`, or `QUOTE_CURRENCY` | `POINTS` | `POINTS` |
| `rollover_time_utc` | `str` | Daily rollover boundary | `"22:00:00"` | `"22:00:00"` |
| `triple_swap_day` | `str` | 3× swap weekday (weekend settlement) | `"WEDNESDAY"` | `"WEDNESDAY"` |
| `trading_hours_utc` | `str` | Market open/close schedule | `Sun 23:00 - Fri 21:55` (daily break `22:00–23:00 UTC`) | `Sun 22:00 - Fri 22:00 UTC` |
| `broker_symbol_map` | `dict[str, str]` | Per-adapter symbol translation | `{"oanda": "XAU_USD", "mt5": "XAUUSD"}` | `{"oanda": "USD_JPY", "mt5": "USDJPY"}` |

### Lot Normalization (`InstrumentSpec.normalize_lot`)
All lot sizes are rounded **strictly downward** (`math.floor`) to `lot_step` and clamped to `[0.0, max_lot]` so rounding never increases risk above the computed budget.

---

## 3. Account Currency Conversion (`packages/universe/converter.py`)

When an instrument's quote currency differs from the account currency (e.g., `USDJPY` quoted in `JPY` or `EURGBP` quoted in `GBP` on a `USD`-denominated account), `solve_conversion_rate(from_ccy, to_ccy, rates)` performs a deterministic **breadth-first search (BFS)** across direct, inverse (`1 / rate`), and multi-hop FX paths:

- `solve_conversion_rate("USD", "USD", ...)` → `(1.0, ("USD=1.0",))`
- `solve_conversion_rate("JPY", "USD", {"USDJPY": 152.40})` → `(1 / 152.40, ("1/USDJPY",))`
- Multi-hop cross conversion (e.g., `CHF` → `USD` → `INR` when `USDCHF` and `USDINR` are supplied) resolves cleanly via shortest hop path, raising `UniverseValidationError` if no finite path exists (fail-closed).

---

## 4. Timeframes, Sessions, Rollover & Display Timezones (`packages/common/time_utils.py`)

- **Internal Storage & Calculation:** Every timestamp uses timezone-aware UTC (`ensure_utc()`).
- **Display & Reporting Timezone:** Configurable via `ULTRON_DISPLAY_TIMEZONE` (default `Asia/Kolkata`, IST `UTC+05:30`) using Python's `zoneinfo.ZoneInfo` + `tzdata` for accurate DST transitions across `Europe/London` and `America/New_York`.
- **Canonical Timeframes (`Timeframe`):** `TICK` (0s), `1m` (60s), `5m` (300s), `15m` (900s), `30m` (1800s), `1h` (3600s), `4h` (14400s), `1d` (86400s), `1w` (604800s), `1M` (2592000s).
- **Session Classification (`classify_market_session`):**
  - `ASIA`: `00:00–07:00 UTC`
  - `LONDON`: `07:00–12:00 UTC`
  - `LONDON_NY_OVERLAP`: `12:00–16:00 UTC`
  - `NEW_YORK`: `16:00–21:00 UTC`
  - `OFF_SESSION`: `21:00–00:00 UTC`
  - `WEEKEND_CLOSED`: Friday `22:00 UTC` through Sunday `22:00 UTC` (`is_fx_weekend_closed`)
  - `GOLD_DAILY_BREAK`: `22:00–23:00 UTC` daily for `XAUUSD` (`is_gold_daily_break`)
