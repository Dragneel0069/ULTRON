# DATA_ARCHITECTURE.md — Market Data, Quality Auditing & Point-in-Time Pipeline

ULTRON's market data layer (`packages/market_data`) provides a unified adapter protocol with strict UTC timestamp normalization, explicit feed-state provenance, automated quality auditing, reconnection backoff, and zero-leakage point-in-time macro/calendar retrieval.

---

## 1. Feed State Provenance & Never-Substitute Policy

Every `Tick`, `Bar`, and feed health report carries an explicit `DataFeedState`:

| `DataFeedState` | Meaning & Permitted Modes |
|---|---|
| `LIVE` | Real-time authenticated broker/feed data; required for `LIVE_AUTOMATIC` and `SEMI_AUTOMATIC`. |
| `DELAYED` | Delayed external feed; unsafe for `LIVE_AUTOMATIC` (triggers downgrade to `SIGNAL_ONLY`). |
| `REPLAY` | Chronological cursor replay from `data/replay/` (`DeterministicReplayEngine`). |
| `PAPER` | Local/practice market stream driving `PAPER` execution. |
| `FIXTURE` | Deterministic generated fixtures (`data/fixtures/`) for testing and lab screening. |
| `OFFLINE` | Unconfigured, disconnected, or network-unreachable adapter. |

**Critical Safety Rule (`validate_feed_for_mode` & `_FailClosedExternalMarketAdapter`):**
ULTRON **never** silently substitutes `FIXTURE`, `REPLAY`, or stale cached bars when `LIVE` data is requested (`requested_feed_state=DataFeedState.LIVE`). If an external feed is unconfigured or disconnected, it returns `AdapterStatus.BLOCKED` / `AdapterStatus.OFFLINE` and raises `FeedDegradedError`.

```mermaid
flowchart LR
    Req["Feed Request (symbol, timeframe, requested_feed_state)"] --> CheckCfg{"Adapter Configured & Connected?"}
    CheckCfg -- "No" --> Blocked["AdapterStatus.BLOCKED / OFFLINE -> Raise FeedDegradedError (No Fixture Fallback)"]
    CheckCfg -- "Yes" --> ModeCheck{"requested_feed_state == LIVE and source != LIVE?"}
    ModeCheck -- "Yes (Unsafe Substitution)" --> RaiseErr["Raise FeedDegradedError"]
    ModeCheck -- "No" --> Quality["MarketDataQualityAuditor.audit_bars()"]
    Quality --> QualityOK{"Passed & Fresh?"}
    QualityOK -- "No (Stale / Gaps / Invalid OHLC)" --> Degraded["Return Degraded DataQualityReport -> Core Veto / NO_TRADE"]
    QualityOK -- "Yes" --> Deliver["Deliver Closed UTC Bars + DatasetManifest SHA-256"]
```

---

## 2. Pluggable Adapter Ecosystem (`packages/market_data`)

### 2.1 Operational Offline Adapters (`local_adapters.py`)
1. **`CSVMarketDataAdapter`**: Reads UTC-normalized OHLCV bars and bid/ask ticks from `data/fixtures/*.csv`, enforces `UniverseRegistry` closed-scope validation, and builds `DatasetManifest` with file SHA-256.
2. **`ParquetMarketDataAdapter`**: Reads columnar Parquet datasets (`pyarrow` / `polars` / `duckdb`) with fast time-range slicing and schema validation.
3. **`DeterministicReplayEngine`**: Cursor-based multi-symbol, multi-timeframe replay engine advancing strictly step-by-step across `data/replay/` (`ReplayStepFrame`), preventing any future bar beyond the current replay cursor from being exposed.
4. **`LocalCalendarAndMacroAdapter`**: Loads `data/fixtures/economic_calendar.csv` and `data/fixtures/macro_series.csv`, enforcing point-in-time filtering (`available_at_utc <= as_of_utc`) and selecting the maximum `revision_seq` known at `as_of_utc`.

### 2.2 Documented External Adapters (`external_adapters.py`)
All external adapters implement `MarketDataAdapter` or `CalendarAndMacroAdapter` and report explicit `BLOCKED` / `OFFLINE` diagnostics when credentials or endpoints are unconfigured:

| Class | `adapter_id` | Intended Source | Current Local Status |
|---|---|---|---|
| `MT5DataAdapter` | `mt5_data` | Direct Windows MT5 terminal or `mt5_bridge` | `BLOCKED` (bridge URL/token unset) |
| `OandaDataAdapter` | `oanda_data` | OANDA v20 REST/Streaming (`practice` / `live`) | `BLOCKED` (`OANDA_API_TOKEN`/`ACCOUNT_ID` unset) |
| `DukascopyAdapter` | `dukascopy` | Dukascopy historical `.bi5` tick archive | `BLOCKED` (endpoint unconfigured offline) |
| `FredMacroAdapter` | `fred_macro` | FRED / ALFRED point-in-time macro series | `BLOCKED` (`FRED_API_KEY` unset) |
| `CentralBankRateAdapter` | `central_bank_rates` | Official FED/ECB/BOE/BOJ/RBA/BOC/SNB/RBNZ rates | `BLOCKED` (endpoint unconfigured offline) |
| `EconomicCalendarAdapter` | `economic_calendar` | Licensed external economic calendar feed | `BLOCKED` (credentials/endpoint unset) |

---

## 3. Data Quality Auditing (`quality.py` — `MarketDataQualityAuditor`)

Before bars enter `packages/intelligence` or `packages/strategies`, `MarketDataQualityAuditor` checks:
- **Invalid OHLC:** `high < max(open, close)`, `low > min(open, close)`, non-positive prices, or `volume < 0`.
- **Non-Monotonic Timestamps:** Out-of-order `open_time_utc`.
- **Duplicate Bars:** Repeated `(symbol, timeframe, open_time_utc)`.
- **Missing Bars (Gaps):** Unexpected gaps exceeding timeframe step outside `is_fx_weekend_closed` / `is_gold_daily_break`.
- **Outliers:** Extreme single-bar return spikes exceeding configurable z-score/ATR bounds.
- **Staleness:** Age of latest closed bar or quote exceeding `max_bar_age_sec` / `max_quote_age_sec`.

Results populate `DataQualityReport` (`missing_bars`, `duplicate_bars`, `non_monotonic_count`, `invalid_ohlc_count`, `outlier_count`, `stale_seconds`, `passed`, `issues`) and are persisted in `datasets.quality_report` and exposed via `GET /api/v1/market/datasets/{dataset_id}/quality`.

---

## 4. Point-in-Time Macro & Revision Handling

Economic releases and macro indicators (CPI, NFP, GDP, central bank policy rates) are frequently revised after initial publication. ULTRON prevents revision lookahead using two timestamps on `EconomicCalendarEvent` and `MacroSeriesPoint`:
- `release_time_utc`: Official release schedule timestamp.
- `available_at_utc`: Exact timestamp when a specific `revision_seq` became known (`0` = initial print, `1+` = subsequent revision).

Every historical backtest, replay step, and intelligence query executes `select_point_in_time_macro(..., as_of_utc)`:
1. Filter strictly to rows with `available_at_utc <= as_of_utc`.
2. Group by `(series_id, period_label)` (or `event_id`).
3. Retain **only** the highest `revision_seq` whose `available_at_utc <= as_of_utc`.

---

## 5. Deterministic Seeded Fixtures (`scripts/seed_fixtures.py`)

`ultron seed` generates reproducible CSV and Parquet datasets (`sha256`-manifested):
- **Fixtures (`data/fixtures/`):** `XAUUSD`, `EURUSD`, `GBPUSD`, `USDJPY`, `EURJPY`, `AUDUSD` across `1m` (1,440 bars), `5m` (1,200), `15m` (960), `1h` (720), `4h` (480), `1d` (260), plus `XAUUSD_TICK` / `EURUSD_TICK`, `economic_calendar.csv`, and `macro_series.csv`.
- **Replay (`data/replay/`):** `XAUUSD`, `EURUSD`, `GBPUSD`, `USDJPY` across `15m` (480 bars) and `1h` (360 bars) with `replay_manifest.json`.
- **DuckDB Lakehouse (`packages/storage/duckdb_store.py`):** Supports direct SQL analytical queries (`query_parquet_sql`) over Parquet partitions.
