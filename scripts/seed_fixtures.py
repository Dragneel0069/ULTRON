"""Deterministic fixture generator and initial SQLite Core/Lab seeder for ULTRON."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ultron_common.config import get_settings
from ultron_common.enums import DataFeedState, OperatingMode, Timeframe, UserRole
from ultron_common.schemas import Bar, EconomicCalendarEvent, MacroSeriesPoint, Tick
from ultron_common.time_utils import is_fx_weekend_closed, is_gold_daily_break, timeframe_seconds
from ultron_security.integrity import compute_sha256
from ultron_security.passwords import hash_password
from ultron_storage.db import CoreBase, LabBase, StorageEngines
from ultron_storage.duckdb_store import write_bars_parquet, write_ticks_parquet
from ultron_storage.models import (
    BrokerAccountORM,
    DatasetORM,
    EconomicCalendarEventORM,
    InstrumentORM,
    KillSwitchStateORM,
    MacroSeriesORM,
    UserRoleORM,
)
from ultron_universe import InstrumentSpec, default_universe

FIXTURE_SYMBOLS: tuple[str, ...] = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY", "AUDUSD")
FIXTURE_TIMEFRAMES: tuple[Timeframe, ...] = (
    Timeframe.M1,
    Timeframe.M5,
    Timeframe.M15,
    Timeframe.H1,
    Timeframe.H4,
    Timeframe.D1,
)
BAR_COUNTS: dict[Timeframe, int] = {
    Timeframe.M1: 1440,
    Timeframe.M5: 1200,
    Timeframe.M15: 960,
    Timeframe.H1: 720,
    Timeframe.H4: 480,
    Timeframe.D1: 260,
}

REPLAY_SYMBOLS: tuple[str, ...] = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY")
REPLAY_TIMEFRAMES: tuple[Timeframe, ...] = (Timeframe.M15, Timeframe.H1)

ANCHOR_PRICES: dict[str, float] = {
    "XAUUSD": 2640.00,
    "EURUSD": 1.08500,
    "GBPUSD": 1.27200,
    "USDJPY": 152.400,
    "EURJPY": 165.350,
    "AUDUSD": 0.65800,
}

BASE_SIGMA_1H: dict[str, float] = {
    "XAUUSD": 0.0028,
    "EURUSD": 0.0011,
    "GBPUSD": 0.0013,
    "USDJPY": 0.0014,
    "EURJPY": 0.0016,
    "AUDUSD": 0.0014,
}


def _seed_for(*parts: str) -> int:
    digest = hashlib.sha256(":".join(parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _build_open_times(
    end_anchor_utc: datetime, timeframe: Timeframe, count: int, *, is_gold: bool
) -> list[datetime]:
    step = timedelta(seconds=timeframe_seconds(timeframe))
    times: list[datetime] = []
    cursor = end_anchor_utc
    while len(times) < count:
        closed = is_gold_daily_break(cursor) if (is_gold and step < timedelta(days=1)) else is_fx_weekend_closed(cursor)
        if step >= timedelta(days=1):
            closed = cursor.weekday() >= 5
        if not closed:
            times.append(cursor)
        cursor -= step
    times.reverse()
    return times


def generate_deterministic_bars(
    spec: InstrumentSpec,
    timeframe: Timeframe,
    count: int,
    *,
    feed_state: DataFeedState,
    end_anchor_utc: datetime,
    seed_salt: str = "fixture",
) -> list[Bar]:
    rng = np.random.default_rng(_seed_for(seed_salt, spec.canonical_symbol, timeframe.value))
    step_sec = timeframe_seconds(timeframe)
    scale = math.sqrt(step_sec / 3600.0)
    sigma = BASE_SIGMA_1H[spec.canonical_symbol] * scale
    open_times = _build_open_times(
        end_anchor_utc, timeframe, count, is_gold=(spec.canonical_symbol == "XAUUSD")
    )

    price = ANCHOR_PRICES[spec.canonical_symbol]
    bars: list[Bar] = []
    for idx, open_dt in enumerate(open_times):
        # Multi-regime wave: trending + ranging + volatility expansion bursts
        phase = (idx // max(1, count // 6)) % 6
        drift = {0: 0.18, 1: -0.14, 2: 0.0, 3: 0.24, 4: -0.20, 5: 0.03}[phase] * sigma
        vol_mult = {0: 1.0, 1: 1.1, 2: 0.55, 3: 1.65, 4: 1.45, 5: 0.85}[phase]
        ret = drift + float(rng.normal(0.0, sigma * vol_mult))

        o = spec.round_price(price)
        c = spec.round_price(max(spec.tick_size * 10, o * math.exp(ret)))
        wick_up = abs(float(rng.normal(0.0, sigma * vol_mult * 0.65))) * o
        wick_dn = abs(float(rng.normal(0.0, sigma * vol_mult * 0.65))) * o
        h = spec.round_price(max(o, c) + wick_up)
        lo = spec.round_price(max(spec.tick_size * 5, min(o, c) - wick_dn))
        spread = round(spec.default_spread_pips * (1.0 + 0.15 * abs(float(rng.normal()))), 3)
        volume = round(float(rng.integers(120, 2400)) * vol_mult, 2)

        bars.append(
            Bar(
                symbol=spec.canonical_symbol,
                timeframe=timeframe,
                open_time_utc=open_dt,
                close_time_utc=open_dt + timedelta(seconds=step_sec),
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=volume,
                spread_pips=spread,
                feed_state=feed_state,
                is_closed=True,
            )
        )
        price = c
    return bars


def generate_deterministic_ticks(
    spec: InstrumentSpec,
    count: int,
    *,
    feed_state: DataFeedState,
    end_anchor_utc: datetime,
) -> list[Tick]:
    rng = np.random.default_rng(_seed_for("ticks", spec.canonical_symbol))
    start_dt = end_anchor_utc - timedelta(seconds=count * 2)
    mid = ANCHOR_PRICES[spec.canonical_symbol]
    ticks: list[Tick] = []
    for i in range(count):
        ts = start_dt + timedelta(seconds=i * 2)
        mid = max(spec.tick_size * 10, mid * (1.0 + float(rng.normal(0.0, 0.00012))))
        half_spread = max(spec.tick_size, (spec.default_spread_pips * spec.pip_size) * 0.5)
        bid = spec.round_price(mid - half_spread)
        ask = spec.round_price(max(bid + spec.tick_size, mid + half_spread))
        ticks.append(
            Tick(
                symbol=spec.canonical_symbol,
                ts_utc=ts,
                bid=bid,
                ask=ask,
                last=spec.round_price(mid),
                volume=round(float(rng.uniform(1.0, 25.0)), 2),
                feed_state=feed_state,
                source="seed_fixtures",
            )
        )
    return ticks


def _write_bars_csv(bars: list[Bar], csv_path: Path) -> Path:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "symbol",
                "timeframe",
                "open_time_utc",
                "close_time_utc",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "spread_pips",
                "feed_state",
                "is_closed",
            ]
        )
        for b in bars:
            writer.writerow(
                [
                    b.symbol,
                    b.timeframe.value,
                    b.open_time_utc.isoformat(),
                    b.close_time_utc.isoformat(),
                    b.open,
                    b.high,
                    b.low,
                    b.close,
                    b.volume,
                    b.spread_pips,
                    b.feed_state.value,
                    b.is_closed,
                ]
            )
    return csv_path


def _write_ticks_csv(ticks: list[Tick], csv_path: Path) -> Path:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "ts_utc", "bid", "ask", "last", "volume", "feed_state", "source"])
        for t in ticks:
            writer.writerow(
                [
                    t.symbol,
                    t.ts_utc.isoformat(),
                    t.bid,
                    t.ask,
                    t.last,
                    t.volume,
                    t.feed_state.value,
                    t.source,
                ]
            )
    return csv_path


def build_point_in_time_calendar() -> list[EconomicCalendarEvent]:
    """Build realistic FX/Gold calendar events with revision_seq and available_at_utc."""
    return [
        EconomicCalendarEvent(
            event_id="US_NFP_2026_11",
            currency="USD",
            title="US Non-Farm Payrolls",
            impact="HIGH",
            period_label="2026-10",
            release_time_utc=datetime(2026, 11, 6, 13, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 11, 6, 13, 30, tzinfo=UTC),
            revision_seq=0,
            actual=185.0,
            forecast=180.0,
            previous=172.0,
            revised_previous=None,
            source="bls_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="US_NFP_2026_11",
            currency="USD",
            title="US Non-Farm Payrolls (Revised)",
            impact="HIGH",
            period_label="2026-10",
            release_time_utc=datetime(2026, 11, 6, 13, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 4, 13, 30, tzinfo=UTC),
            revision_seq=1,
            actual=178.0,
            forecast=180.0,
            previous=172.0,
            revised_previous=175.0,
            source="bls_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="US_CPI_2026_11",
            currency="USD",
            title="US CPI YoY",
            impact="HIGH",
            period_label="2026-10",
            release_time_utc=datetime(2026, 11, 13, 13, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 11, 13, 13, 30, tzinfo=UTC),
            revision_seq=0,
            actual=2.7,
            forecast=2.6,
            previous=2.6,
            source="bls_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="FOMC_RATE_2026_12",
            currency="USD",
            title="FOMC Federal Funds Rate Decision",
            impact="HIGH",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 16, 19, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 16, 19, 0, tzinfo=UTC),
            revision_seq=0,
            actual=4.25,
            forecast=4.25,
            previous=4.50,
            source="fed_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="ECB_RATE_2026_12",
            currency="EUR",
            title="ECB Deposit Facility Rate",
            impact="HIGH",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 17, 13, 15, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 17, 13, 15, tzinfo=UTC),
            revision_seq=0,
            actual=2.75,
            forecast=2.75,
            previous=3.00,
            source="ecb_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="BOE_RATE_2026_12",
            currency="GBP",
            title="BoE Official Bank Rate",
            impact="HIGH",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            revision_seq=0,
            actual=4.50,
            forecast=4.50,
            previous=4.75,
            source="boe_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="BOJ_RATE_2026_12",
            currency="JPY",
            title="BoJ Policy Balance Rate",
            impact="HIGH",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 18, 3, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 18, 3, 0, tzinfo=UTC),
            revision_seq=0,
            actual=0.50,
            forecast=0.50,
            previous=0.25,
            source="boj_calendar_fixture",
        ),
        EconomicCalendarEvent(
            event_id="RBA_RATE_2026_12",
            currency="AUD",
            title="RBA Cash Rate Target",
            impact="MEDIUM",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 8, 3, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 8, 3, 30, tzinfo=UTC),
            revision_seq=0,
            actual=4.10,
            forecast=4.10,
            previous=4.35,
            source="rba_calendar_fixture",
        ),
    ]


def build_point_in_time_macro_series() -> list[MacroSeriesPoint]:
    """Build point-in-time policy rates and real yields for FX carry and Gold macro models."""
    points = [
        ("FED_FUNDS", "USD", "2026-10", datetime(2026, 11, 1, 18, 0, tzinfo=UTC), datetime(2026, 11, 1, 18, 0, tzinfo=UTC), 0, 4.50, 4.75, None, "%", "fred_fixture"),
        ("FED_FUNDS", "USD", "2026-12", datetime(2026, 12, 16, 19, 0, tzinfo=UTC), datetime(2026, 12, 16, 19, 0, tzinfo=UTC), 0, 4.25, 4.50, None, "%", "fred_fixture"),
        ("ECB_DFR", "EUR", "2026-10", datetime(2026, 10, 17, 12, 15, tzinfo=UTC), datetime(2026, 10, 17, 12, 15, tzinfo=UTC), 0, 3.00, 3.25, None, "%", "ecb_fixture"),
        ("ECB_DFR", "EUR", "2026-12", datetime(2026, 12, 17, 13, 15, tzinfo=UTC), datetime(2026, 12, 17, 13, 15, tzinfo=UTC), 0, 2.75, 3.00, None, "%", "ecb_fixture"),
        ("BOE_BANK_RATE", "GBP", "2026-11", datetime(2026, 11, 7, 12, 0, tzinfo=UTC), datetime(2026, 11, 7, 12, 0, tzinfo=UTC), 0, 4.75, 5.00, None, "%", "boe_fixture"),
        ("BOE_BANK_RATE", "GBP", "2026-12", datetime(2026, 12, 17, 12, 0, tzinfo=UTC), datetime(2026, 12, 17, 12, 0, tzinfo=UTC), 0, 4.50, 4.75, None, "%", "boe_fixture"),
        ("BOJ_POLICY_RATE", "JPY", "2026-10", datetime(2026, 10, 31, 3, 0, tzinfo=UTC), datetime(2026, 10, 31, 3, 0, tzinfo=UTC), 0, 0.25, 0.25, None, "%", "boj_fixture"),
        ("BOJ_POLICY_RATE", "JPY", "2026-12", datetime(2026, 12, 18, 3, 0, tzinfo=UTC), datetime(2026, 12, 18, 3, 0, tzinfo=UTC), 0, 0.50, 0.25, None, "%", "boj_fixture"),
        ("RBA_CASH_RATE", "AUD", "2026-12", datetime(2026, 12, 8, 3, 30, tzinfo=UTC), datetime(2026, 12, 8, 3, 30, tzinfo=UTC), 0, 4.10, 4.35, None, "%", "rba_fixture"),
        ("US10Y_REAL_YIELD", "USD", "2026-10", datetime(2026, 11, 1, 21, 0, tzinfo=UTC), datetime(2026, 11, 1, 21, 0, tzinfo=UTC), 0, 1.88, 1.92, None, "%", "fred_fixture"),
        ("US10Y_REAL_YIELD", "USD", "2026-11", datetime(2026, 12, 1, 21, 0, tzinfo=UTC), datetime(2026, 12, 1, 21, 0, tzinfo=UTC), 0, 1.74, 1.88, None, "%", "fred_fixture"),
        ("US10Y_REAL_YIELD", "USD", "2026-11", datetime(2026, 12, 1, 21, 0, tzinfo=UTC), datetime(2026, 12, 15, 21, 0, tzinfo=UTC), 1, 1.71, 1.88, 1.86, "%", "fred_fixture"),
    ]
    return [
        MacroSeriesPoint(
            series_id=sid,
            currency=ccy,
            period_label=per,
            release_time_utc=rel,
            available_at_utc=avail,
            revision_seq=rev,
            value=val,
            previous=prev,
            revised_previous=rev_prev,
            unit=unit,
            source=src,
        )
        for sid, ccy, per, rel, avail, rev, val, prev, rev_prev, unit, src in points
    ]


def _write_calendar_and_macro(
    fixtures_dir: Path,
    events: list[EconomicCalendarEvent],
    macro: list[MacroSeriesPoint],
) -> None:
    cal_df = pd.DataFrame(
        [
            {
                "event_id": e.event_id,
                "currency": e.currency,
                "title": e.title,
                "impact": e.impact,
                "period_label": e.period_label,
                "release_time_utc": e.release_time_utc.isoformat(),
                "available_at_utc": e.available_at_utc.isoformat(),
                "revision_seq": e.revision_seq,
                "actual": e.actual,
                "forecast": e.forecast,
                "previous": e.previous,
                "revised_previous": e.revised_previous,
                "source": e.source,
            }
            for e in events
        ]
    )
    cal_df.to_csv(fixtures_dir / "economic_calendar.csv", index=False)

    macro_df = pd.DataFrame(
        [
            {
                "series_id": m.series_id,
                "currency": m.currency,
                "period_label": m.period_label,
                "release_time_utc": m.release_time_utc.isoformat(),
                "available_at_utc": m.available_at_utc.isoformat(),
                "revision_seq": m.revision_seq,
                "value": m.value,
                "previous": m.previous,
                "revised_previous": m.revised_previous,
                "unit": m.unit,
                "source": m.source,
            }
            for m in macro
        ]
    )
    macro_df.to_csv(fixtures_dir / "macro_series.csv", index=False)


def seed_all(root_dir: Path | None = None) -> dict[str, int]:
    """Generate deterministic fixtures/replay datasets and seed Core & Lab SQLite DBs."""
    root = root_dir or Path(".")
    fixtures_dir = root / "data" / "fixtures"
    replay_dir = root / "data" / "replay"
    registry_dir = root / "data" / "registry"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    replay_dir.mkdir(parents=True, exist_ok=True)
    registry_dir.mkdir(parents=True, exist_ok=True)

    universe = default_universe()
    end_anchor = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)

    dataset_rows: list[DatasetORM] = []

    # 1. Fixture OHLCV bars (CSV + Parquet)
    for sym in FIXTURE_SYMBOLS:
        spec = universe.get(sym)
        for tf in FIXTURE_TIMEFRAMES:
            bars = generate_deterministic_bars(
                spec,
                tf,
                BAR_COUNTS[tf],
                feed_state=DataFeedState.FIXTURE,
                end_anchor_utc=end_anchor,
                seed_salt="fixture",
            )
            csv_path = fixtures_dir / f"{sym}_{tf.value}.csv"
            pq_path = fixtures_dir / f"{sym}_{tf.value}.parquet"
            _write_bars_csv(bars, csv_path)
            write_bars_parquet(bars, pq_path)
            dataset_rows.append(
                DatasetORM(
                    dataset_id=f"fixture_{sym}_{tf.value}",
                    symbol=sym,
                    timeframe=tf.value,
                    version="1.0.0",
                    sha256=compute_sha256(pq_path),
                    storage_path=pq_path.as_posix(),
                    file_format="parquet",
                    row_count=len(bars),
                    start_utc=bars[0].open_time_utc,
                    end_utc=bars[-1].close_time_utc,
                    source_adapter="fixture_generator",
                    quality_passed=True,
                    quality_report={"missing_bars": 0, "duplicate_bars": 0, "passed": True},
                )
            )

    # 2. Tick fixtures (XAUUSD & EURUSD)
    for sym in ("XAUUSD", "EURUSD"):
        spec = universe.get(sym)
        ticks = generate_deterministic_ticks(
            spec, 1000, feed_state=DataFeedState.FIXTURE, end_anchor_utc=end_anchor
        )
        t_csv = fixtures_dir / f"{sym}_TICK.csv"
        t_pq = fixtures_dir / f"{sym}_TICK.parquet"
        _write_ticks_csv(ticks, t_csv)
        write_ticks_parquet(ticks, t_pq)
        dataset_rows.append(
            DatasetORM(
                dataset_id=f"fixture_{sym}_TICK",
                symbol=sym,
                timeframe=Timeframe.TICK.value,
                version="1.0.0",
                sha256=compute_sha256(t_pq),
                storage_path=t_pq.as_posix(),
                file_format="parquet",
                row_count=len(ticks),
                start_utc=ticks[0].ts_utc,
                end_utc=ticks[-1].ts_utc,
                source_adapter="fixture_generator",
                quality_passed=True,
                quality_report={"duplicate_ticks": 0, "passed": True},
            )
        )

    # 3. Replay datasets (CSV + Parquet + manifest)
    replay_manifest: dict[str, dict[str, str | int]] = {}
    for sym in REPLAY_SYMBOLS:
        spec = universe.get(sym)
        for tf in REPLAY_TIMEFRAMES:
            count = 480 if tf == Timeframe.M15 else 360
            bars = generate_deterministic_bars(
                spec,
                tf,
                count,
                feed_state=DataFeedState.REPLAY,
                end_anchor_utc=end_anchor,
                seed_salt="replay",
            )
            r_csv = replay_dir / f"{sym}_{tf.value}.csv"
            r_pq = replay_dir / f"{sym}_{tf.value}.parquet"
            _write_bars_csv(bars, r_csv)
            write_bars_parquet(bars, r_pq)
            pq_sha = compute_sha256(r_pq)
            replay_manifest[f"{sym}_{tf.value}"] = {
                "symbol": sym,
                "timeframe": tf.value,
                "rows": len(bars),
                "parquet_path": r_pq.as_posix(),
                "csv_path": r_csv.as_posix(),
                "sha256": pq_sha,
            }
            dataset_rows.append(
                DatasetORM(
                    dataset_id=f"replay_{sym}_{tf.value}",
                    symbol=sym,
                    timeframe=tf.value,
                    version="1.0.0",
                    sha256=pq_sha,
                    storage_path=r_pq.as_posix(),
                    file_format="parquet",
                    row_count=len(bars),
                    start_utc=bars[0].open_time_utc,
                    end_utc=bars[-1].close_time_utc,
                    source_adapter="replay_generator",
                    quality_passed=True,
                    quality_report={"missing_bars": 0, "duplicate_bars": 0, "passed": True},
                )
            )
    (replay_dir / "replay_manifest.json").write_text(
        json.dumps(replay_manifest, indent=2), encoding="utf-8"
    )

    # 4. Point-in-time Economic Calendar & Macro Series
    cal_events = build_point_in_time_calendar()
    macro_points = build_point_in_time_macro_series()
    _write_calendar_and_macro(fixtures_dir, cal_events, macro_points)

    # 5. Seed Core & Lab SQLite Databases
    settings = get_settings()
    engines = StorageEngines(settings.core_database_url, settings.lab_database_url)
    CoreBase.metadata.create_all(engines.core_engine)
    LabBase.metadata.create_all(engines.lab_engine)

    with engines.core_session() as session:
        for spec in universe.all_specs():
            session.merge(
                InstrumentORM(
                    canonical_symbol=spec.canonical_symbol,
                    base_currency=spec.base_currency,
                    quote_currency=spec.quote_currency,
                    asset_class=spec.asset_class.value,
                    pip_size=spec.pip_size,
                    tick_size=spec.tick_size,
                    tick_value_quote=spec.tick_value_quote,
                    contract_size=spec.contract_size,
                    min_lot=spec.min_lot,
                    max_lot=spec.max_lot,
                    lot_step=spec.lot_step,
                    margin_rate=spec.margin_rate,
                    default_spread_pips=spec.default_spread_pips,
                    commission_per_lot=spec.commission_per_lot,
                    swap_long_points=spec.swap_long_points,
                    swap_short_points=spec.swap_short_points,
                    swap_calc_mode=spec.swap_calc_mode.value,
                    rollover_time_utc=spec.rollover_time_utc,
                    triple_swap_day=spec.triple_swap_day,
                    trading_hours_utc=spec.trading_hours_utc,
                    broker_symbol_map=spec.broker_symbol_map,
                    is_active=True,
                )
            )

        if session.get(BrokerAccountORM, "paper-usd-001") is None:
            session.add(
                BrokerAccountORM(
                    account_id="paper-usd-001",
                    adapter_name="paper",
                    operating_mode=OperatingMode.PAPER.value,
                    account_currency="USD",
                    initial_balance=100000.0,
                    balance=100000.0,
                    equity=100000.0,
                    realized_pnl=0.0,
                    margin_used=0.0,
                    free_margin=100000.0,
                    leverage=30.0,
                    reconciliation_required=False,
                    is_active=True,
                )
            )

        if session.get(KillSwitchStateORM, 1) is None:
            session.add(
                KillSwitchStateORM(
                    id=1,
                    active=False,
                    reason="Initial seeded state",
                    triggered_by="seed_fixtures",
                )
            )

        for ds in dataset_rows:
            session.merge(ds)

        default_users = [
            ("usr-viewer", "viewer", UserRole.VIEWER, "ultron-viewer-dev"),
            ("usr-researcher", "researcher", UserRole.RESEARCHER, "ultron-researcher-dev"),
            ("usr-operator", "operator", UserRole.OPERATOR, "ultron-operator-dev"),
            ("usr-admin", "admin", UserRole.ADMIN, "ultron-admin-dev"),
        ]
        for uid, uname, role, raw_pw in default_users:
            if session.get(UserRoleORM, uid) is None:
                session.add(
                    UserRoleORM(
                        user_id=uid,
                        username=uname,
                        password_hash=hash_password(raw_pw, iterations=100_000),
                        role=role.value,
                        is_active=True,
                    )
                )

        for e in cal_events:
            exists = (
                session.query(EconomicCalendarEventORM)
                .filter_by(event_id=e.event_id, revision_seq=e.revision_seq)
                .first()
            )
            if exists is None:
                session.add(
                    EconomicCalendarEventORM(
                        event_id=e.event_id,
                        currency=e.currency,
                        title=e.title,
                        impact=e.impact,
                        period_label=e.period_label,
                        release_time_utc=e.release_time_utc,
                        available_at_utc=e.available_at_utc,
                        revision_seq=e.revision_seq,
                        actual=e.actual,
                        forecast=e.forecast,
                        previous=e.previous,
                        revised_previous=e.revised_previous,
                        source=e.source,
                    )
                )

        for m in macro_points:
            exists_m = (
                session.query(MacroSeriesORM)
                .filter_by(
                    series_id=m.series_id,
                    period_label=m.period_label,
                    revision_seq=m.revision_seq,
                )
                .first()
            )
            if exists_m is None:
                session.add(
                    MacroSeriesORM(
                        series_id=m.series_id,
                        currency=m.currency,
                        period_label=m.period_label,
                        release_time_utc=m.release_time_utc,
                        available_at_utc=m.available_at_utc,
                        revision_seq=m.revision_seq,
                        value=m.value,
                        previous=m.previous,
                        revised_previous=m.revised_previous,
                        unit=m.unit,
                        source=m.source,
                    )
                )

    engines.dispose()
    return {
        "instruments": len(universe.all_specs()),
        "datasets": len(dataset_rows),
        "calendar_events": len(cal_events),
        "macro_points": len(macro_points),
    }


def main() -> None:
    counts = seed_all()
    print(f"ULTRON fixtures and databases seeded successfully: {counts}")


if __name__ == "__main__":
    main()
