"""Offline local adapters: CSV, Parquet, Deterministic Replay, and Point-in-Time Calendar/Macro."""

from __future__ import annotations

import csv
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import duckdb
import pyarrow.parquet as pq

from ultron_common.enums import AdapterStatus, DataFeedState, Timeframe
from ultron_common.errors import FeedDegradedError, LookaheadViolationError, StateTransitionError
from ultron_common.schemas import (
    AdapterCapabilities,
    Bar,
    BrokerHealthState,
    CalendarBlackoutWindow,
    DatasetManifest,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    MarketSnapshot,
    Tick,
)
from ultron_common.time_utils import classify_market_session, ensure_utc
from ultron_market_data.protocol import (
    CalendarAndMacroAdapter,
    MarketDataAdapter,
    build_dataset_manifest,
)
from ultron_universe import UniverseRegistry, default_universe, parse_and_validate_pair


def _validate_local_feed_request(
    requested_feed_state: DataFeedState | None,
    default_feed_state: DataFeedState,
    adapter_id: str,
) -> DataFeedState:
    if requested_feed_state is None:
        return default_feed_state
    if requested_feed_state in (DataFeedState.FIXTURE, DataFeedState.REPLAY):
        return requested_feed_state
    raise FeedDegradedError(
        f"Adapter '{adapter_id}' cannot serve requested feed state '{requested_feed_state.value}'; "
        "never silently substituting local FIXTURE/REPLAY data for LIVE/PAPER feeds",
        details={"adapter_id": adapter_id, "requested_feed_state": requested_feed_state.value},
    )


def _parse_optional_float(raw: str | float | int | None) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    cleaned = raw.strip()
    if cleaned == "" or cleaned.lower() in ("none", "null", "nan"):
        return None
    return float(cleaned)


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in ("true", "1", "yes", "t")
    return bool(raw)


class CSVMarketDataAdapter(MarketDataAdapter):
    """Reads deterministic CSV bar/tick files from data/fixtures and data/replay."""

    def __init__(
        self,
        fixtures_dir: str | Path = "data/fixtures",
        replay_dir: str | Path = "data/replay",
        *,
        default_feed_state: DataFeedState = DataFeedState.FIXTURE,
    ) -> None:
        if default_feed_state not in (DataFeedState.FIXTURE, DataFeedState.REPLAY):
            raise ValueError("CSVMarketDataAdapter default_feed_state must be FIXTURE or REPLAY")
        self.fixtures_dir = Path(fixtures_dir)
        self.replay_dir = Path(replay_dir)
        self.default_feed_state = default_feed_state

    @property
    def adapter_id(self) -> str:
        return "local_csv"

    def capabilities(self) -> AdapterCapabilities:
        available = self.fixtures_dir.is_dir() or self.replay_dir.is_dir()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=True,
            requires_credentials=False,
            status=AdapterStatus.ONLINE if available else AdapterStatus.OFFLINE,
            reason=None if available else "Local fixture/replay CSV directories not found",
        )

    def _resolve_bar_path(
        self, symbol: str, timeframe: Timeframe, feed_state: DataFeedState
    ) -> Path:
        base_dir = self.replay_dir if feed_state == DataFeedState.REPLAY else self.fixtures_dir
        path = base_dir / f"{symbol}_{timeframe.value}.csv"
        if not path.is_file():
            raise FeedDegradedError(
                f"CSV dataset not found for {symbol} {timeframe.value} ({feed_state.value}): {path}",
                details={"symbol": symbol, "timeframe": timeframe.value, "path": str(path)},
            )
        return path

    def _resolve_tick_path(self, symbol: str, feed_state: DataFeedState) -> Path:
        base_dir = self.replay_dir if feed_state == DataFeedState.REPLAY else self.fixtures_dir
        path = base_dir / f"{symbol}_TICK.csv"
        if not path.is_file():
            raise FeedDegradedError(
                f"CSV tick dataset not found for {symbol} ({feed_state.value}): {path}",
                details={"symbol": symbol, "path": str(path)},
            )
        return path

    def fetch_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Bar]:
        """Fetch bars sorted ascending; `limit` caps to the earliest `limit` bars in range."""
        if timeframe == Timeframe.TICK:
            raise FeedDegradedError("Use fetch_ticks() for Timeframe.TICK")
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            requested_feed_state, self.default_feed_state, self.adapter_id
        )
        csv_path = self._resolve_bar_path(canonical, timeframe, effective_state)

        start_dt = ensure_utc(start_utc) if start_utc is not None else None
        end_dt = ensure_utc(end_utc) if end_utc is not None else None

        bars: list[Bar] = []
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                open_dt = ensure_utc(row["open_time_utc"])
                if start_dt is not None and open_dt < start_dt:
                    continue
                if end_dt is not None and open_dt > end_dt:
                    continue
                bars.append(
                    Bar(
                        symbol=canonical,
                        timeframe=Timeframe(row["timeframe"]),
                        open_time_utc=open_dt,
                        close_time_utc=ensure_utc(row["close_time_utc"]),
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=float(row.get("volume", 0.0)),
                        spread_pips=float(row.get("spread_pips", 0.0)),
                        feed_state=effective_state,
                        is_closed=_parse_bool(row.get("is_closed", True)),
                    )
                )
        bars.sort(key=lambda b: b.open_time_utc)
        if limit is not None and limit >= 0:
            bars = bars[:limit]
        return bars

    def fetch_ticks(
        self,
        symbol: str,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Tick]:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            requested_feed_state, self.default_feed_state, self.adapter_id
        )
        csv_path = self._resolve_tick_path(canonical, effective_state)

        start_dt = ensure_utc(start_utc) if start_utc is not None else None
        end_dt = ensure_utc(end_utc) if end_utc is not None else None

        ticks: list[Tick] = []
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                ts = ensure_utc(row["ts_utc"])
                if start_dt is not None and ts < start_dt:
                    continue
                if end_dt is not None and ts > end_dt:
                    continue
                ticks.append(
                    Tick(
                        symbol=canonical,
                        ts_utc=ts,
                        bid=float(row["bid"]),
                        ask=float(row["ask"]),
                        last=_parse_optional_float(row.get("last")),
                        volume=float(row.get("volume", 0.0)),
                        feed_state=effective_state,
                        source=row.get("source") or self.adapter_id,
                    )
                )
        ticks.sort(key=lambda t: t.ts_utc)
        if limit is not None and limit >= 0:
            ticks = ticks[:limit]
        return ticks

    def build_manifest(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        feed_state: DataFeedState | None = None,
        version: str = "1.0.0",
    ) -> DatasetManifest:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            feed_state, self.default_feed_state, self.adapter_id
        )
        if timeframe == Timeframe.TICK:
            path = self._resolve_tick_path(canonical, effective_state)
            ticks = self.fetch_ticks(canonical, requested_feed_state=effective_state)
            return build_dataset_manifest(
                dataset_id=f"{effective_state.value.lower()}_{canonical}_TICK_csv",
                symbol=canonical,
                timeframe=Timeframe.TICK,
                source_path=path,
                ticks=ticks,
                source_adapter=self.adapter_id,
                version=version,
            )
        path = self._resolve_bar_path(canonical, timeframe, effective_state)
        bars = self.fetch_bars(canonical, timeframe, requested_feed_state=effective_state)
        return build_dataset_manifest(
            dataset_id=f"{effective_state.value.lower()}_{canonical}_{timeframe.value}_csv",
            symbol=canonical,
            timeframe=timeframe,
            source_path=path,
            bars=bars,
            source_adapter=self.adapter_id,
            version=version,
        )

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=caps.status == AdapterStatus.ONLINE,
            status=caps.status,
            message=caps.reason or "Local CSV adapter online",
        )


class ParquetMarketDataAdapter(MarketDataAdapter):
    """Reads deterministic Parquet bar/tick datasets via DuckDB/PyArrow."""

    def __init__(
        self,
        fixtures_dir: str | Path = "data/fixtures",
        replay_dir: str | Path = "data/replay",
        *,
        default_feed_state: DataFeedState = DataFeedState.FIXTURE,
        backend: Literal["pyarrow", "duckdb"] = "pyarrow",
    ) -> None:
        if default_feed_state not in (DataFeedState.FIXTURE, DataFeedState.REPLAY):
            raise ValueError("ParquetMarketDataAdapter default_feed_state must be FIXTURE or REPLAY")
        self.fixtures_dir = Path(fixtures_dir)
        self.replay_dir = Path(replay_dir)
        self.default_feed_state = default_feed_state
        self.backend = backend

    @property
    def adapter_id(self) -> str:
        return "local_parquet"

    def capabilities(self) -> AdapterCapabilities:
        available = self.fixtures_dir.is_dir() or self.replay_dir.is_dir()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=True,
            requires_credentials=False,
            status=AdapterStatus.ONLINE if available else AdapterStatus.OFFLINE,
            reason=None if available else "Local fixture/replay Parquet directories not found",
        )

    def _resolve_bar_path(
        self, symbol: str, timeframe: Timeframe, feed_state: DataFeedState
    ) -> Path:
        base_dir = self.replay_dir if feed_state == DataFeedState.REPLAY else self.fixtures_dir
        path = base_dir / f"{symbol}_{timeframe.value}.parquet"
        if not path.is_file():
            raise FeedDegradedError(
                f"Parquet dataset not found for {symbol} {timeframe.value} ({feed_state.value}): {path}",
                details={"symbol": symbol, "timeframe": timeframe.value, "path": str(path)},
            )
        return path

    def _resolve_tick_path(self, symbol: str, feed_state: DataFeedState) -> Path:
        base_dir = self.replay_dir if feed_state == DataFeedState.REPLAY else self.fixtures_dir
        path = base_dir / f"{symbol}_TICK.parquet"
        if not path.is_file():
            raise FeedDegradedError(
                f"Parquet tick dataset not found for {symbol} ({feed_state.value}): {path}",
                details={"symbol": symbol, "path": str(path)},
            )
        return path

    def fetch_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Bar]:
        """Fetch bars sorted ascending; `limit` caps to the earliest `limit` bars in range."""
        if timeframe == Timeframe.TICK:
            raise FeedDegradedError("Use fetch_ticks() for Timeframe.TICK")
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            requested_feed_state, self.default_feed_state, self.adapter_id
        )
        pq_path = self._resolve_bar_path(canonical, timeframe, effective_state)

        start_dt = ensure_utc(start_utc) if start_utc is not None else None
        end_dt = ensure_utc(end_utc) if end_utc is not None else None

        if self.backend == "pyarrow":
            table = pq.read_table(pq_path)
            raw_rows = table.to_pylist()
            bars = []
            for r in raw_rows:
                open_dt = ensure_utc(r["open_time_utc"])
                if start_dt is not None and open_dt < start_dt:
                    continue
                if end_dt is not None and open_dt > end_dt:
                    continue
                bars.append(
                    Bar(
                        symbol=canonical,
                        timeframe=Timeframe(r["timeframe"]),
                        open_time_utc=open_dt,
                        close_time_utc=ensure_utc(r["close_time_utc"]),
                        open=float(r["open"]),
                        high=float(r["high"]),
                        low=float(r["low"]),
                        close=float(r["close"]),
                        volume=float(r["volume"]),
                        spread_pips=float(r["spread_pips"]),
                        feed_state=effective_state,
                        is_closed=bool(r["is_closed"]),
                    )
                )
            bars.sort(key=lambda b: b.open_time_utc)
            if limit is not None and limit >= 0:
                bars = bars[:limit]
            return bars

        con = duckdb.connect(
            database=":memory:",
            config={"threads": "1", "memory_limit": "128MB"},
        )
        try:
            clauses: list[str] = []
            params: list[Any] = [str(pq_path)]
            if start_dt is not None:
                clauses.append("CAST(open_time_utc AS TIMESTAMPTZ) >= CAST(? AS TIMESTAMPTZ)")
                params.append(start_dt.isoformat())
            if end_dt is not None:
                clauses.append("CAST(open_time_utc AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)")
                params.append(end_dt.isoformat())
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            limit_sql = f"LIMIT {int(limit)}" if limit is not None and limit >= 0 else ""
            sql = (
                "SELECT timeframe, open_time_utc, close_time_utc, open, high, low, close, "
                "volume, spread_pips, is_closed "
                f"FROM read_parquet(?) {where_sql} ORDER BY open_time_utc ASC {limit_sql}"
            )
            rows = con.execute(sql, params).fetchall()
        finally:
            con.close()

        return [
            Bar(
                symbol=canonical,
                timeframe=Timeframe(r[0]),
                open_time_utc=ensure_utc(r[1]),
                close_time_utc=ensure_utc(r[2]),
                open=float(r[3]),
                high=float(r[4]),
                low=float(r[5]),
                close=float(r[6]),
                volume=float(r[7]),
                spread_pips=float(r[8]),
                feed_state=effective_state,
                is_closed=bool(r[9]),
            )
            for r in rows
        ]

    def fetch_ticks(
        self,
        symbol: str,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Tick]:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            requested_feed_state, self.default_feed_state, self.adapter_id
        )
        pq_path = self._resolve_tick_path(canonical, effective_state)

        start_dt = ensure_utc(start_utc) if start_utc is not None else None
        end_dt = ensure_utc(end_utc) if end_utc is not None else None

        if self.backend == "pyarrow":
            table = pq.read_table(pq_path)
            raw_rows = table.to_pylist()
            ticks: list[Tick] = []
            for r in raw_rows:
                ts = ensure_utc(r["ts_utc"])
                if start_dt is not None and ts < start_dt:
                    continue
                if end_dt is not None and ts > end_dt:
                    continue
                ticks.append(
                    Tick(
                        symbol=canonical,
                        ts_utc=ts,
                        bid=float(r["bid"]),
                        ask=float(r["ask"]),
                        last=float(r["last"]) if r["last"] is not None else None,
                        volume=float(r["volume"]),
                        feed_state=effective_state,
                        source=str(r["source"] or self.adapter_id),
                    )
                )
            ticks.sort(key=lambda t: t.ts_utc)
            if limit is not None and limit >= 0:
                ticks = ticks[:limit]
            return ticks

        con = duckdb.connect(
            database=":memory:",
            config={"threads": "1", "memory_limit": "128MB"},
        )
        try:
            clauses: list[str] = []
            params: list[Any] = [str(pq_path)]
            if start_dt is not None:
                clauses.append("CAST(ts_utc AS TIMESTAMPTZ) >= CAST(? AS TIMESTAMPTZ)")
                params.append(start_dt.isoformat())
            if end_dt is not None:
                clauses.append("CAST(ts_utc AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)")
                params.append(end_dt.isoformat())
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            limit_sql = f"LIMIT {int(limit)}" if limit is not None and limit >= 0 else ""
            sql = (
                "SELECT ts_utc, bid, ask, last, volume, source "
                f"FROM read_parquet(?) {where_sql} ORDER BY ts_utc ASC {limit_sql}"
            )
            rows = con.execute(sql, params).fetchall()
        finally:
            con.close()

        return [
            Tick(
                symbol=canonical,
                ts_utc=ensure_utc(r[0]),
                bid=float(r[1]),
                ask=float(r[2]),
                last=float(r[3]) if r[3] is not None else None,
                volume=float(r[4]),
                feed_state=effective_state,
                source=str(r[5] or self.adapter_id),
            )
            for r in rows
        ]

    def build_manifest(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        feed_state: DataFeedState | None = None,
        version: str = "1.0.0",
    ) -> DatasetManifest:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        effective_state = _validate_local_feed_request(
            feed_state, self.default_feed_state, self.adapter_id
        )
        if timeframe == Timeframe.TICK:
            path = self._resolve_tick_path(canonical, effective_state)
            ticks = self.fetch_ticks(canonical, requested_feed_state=effective_state)
            return build_dataset_manifest(
                dataset_id=f"{effective_state.value.lower()}_{canonical}_TICK_parquet",
                symbol=canonical,
                timeframe=Timeframe.TICK,
                source_path=path,
                ticks=ticks,
                source_adapter=self.adapter_id,
                version=version,
            )
        path = self._resolve_bar_path(canonical, timeframe, effective_state)
        bars = self.fetch_bars(canonical, timeframe, requested_feed_state=effective_state)
        return build_dataset_manifest(
            dataset_id=f"{effective_state.value.lower()}_{canonical}_{timeframe.value}_parquet",
            symbol=canonical,
            timeframe=timeframe,
            source_path=path,
            bars=bars,
            source_adapter=self.adapter_id,
            version=version,
        )

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=caps.status == AdapterStatus.ONLINE,
            status=caps.status,
            message=caps.reason or "Local Parquet adapter online",
        )


@dataclass(frozen=True)
class ReplayStepFrame:
    """Single deterministic replay step output at `cursor_utc`."""

    step_index: int
    total_steps: int
    cursor_utc: datetime
    bars: list[Bar]
    ticks: list[Tick]


class DeterministicReplayEngine(MarketDataAdapter):
    """Step-by-step zero-lookahead replay cursor across symbols and timeframes."""

    def __init__(
        self,
        bars_by_key: Mapping[tuple[str, Timeframe], Sequence[Bar]] | None = None,
        ticks_by_symbol: Mapping[str, Sequence[Tick]] | None = None,
        *,
        replay_dir: str | Path = "data/replay",
        speed: float = 1.0,
        universe: UniverseRegistry | None = None,
    ) -> None:
        if speed <= 0:
            raise ValueError("Replay speed must be > 0")
        self._universe = universe or default_universe()
        self._replay_dir = Path(replay_dir)
        self._speed = float(speed)
        self._paused = False
        self._bars: dict[tuple[str, Timeframe], list[Bar]] = {}
        self._bar_close_times: dict[tuple[str, Timeframe], list[datetime]] = {}
        self._ticks: dict[str, list[Tick]] = {}
        self._tick_times: dict[str, list[datetime]] = {}
        self._bars_at_ts: dict[datetime, list[Bar]] = {}
        self._ticks_at_ts: dict[datetime, list[Tick]] = {}

        if bars_by_key:
            for (sym, tf), seq in bars_by_key.items():
                self.add_bars(sym, tf, seq)
        if ticks_by_symbol:
            for sym, tick_seq in ticks_by_symbol.items():
                self.add_ticks(sym, tick_seq)

        self._timeline: list[datetime] = sorted(
            set(self._bars_at_ts.keys()) | set(self._ticks_at_ts.keys())
        )
        self._cursor_index: int = -1

    @classmethod
    def from_directory(
        cls,
        replay_dir: str | Path = "data/replay",
        *,
        symbols: Sequence[str] | None = None,
        timeframes: Sequence[Timeframe] | None = None,
        prefer_parquet: bool = True,
        speed: float = 1.0,
    ) -> DeterministicReplayEngine:
        """Load replay bars/ticks from a replay directory (Parquet or CSV)."""
        rdir = Path(replay_dir)
        adapter: MarketDataAdapter = (
            ParquetMarketDataAdapter(
                fixtures_dir=rdir, replay_dir=rdir, default_feed_state=DataFeedState.REPLAY
            )
            if prefer_parquet
            else CSVMarketDataAdapter(
                fixtures_dir=rdir, replay_dir=rdir, default_feed_state=DataFeedState.REPLAY
            )
        )
        engine = cls(replay_dir=rdir, speed=speed)
        target_symbols = list(symbols) if symbols else ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]
        target_tfs = list(timeframes) if timeframes else [Timeframe.M15, Timeframe.H1]
        for sym in target_symbols:
            for tf in target_tfs:
                ext = "parquet" if prefer_parquet else "csv"
                candidate = rdir / f"{sym}_{tf.value}.{ext}"
                if candidate.is_file():
                    bars = adapter.fetch_bars(
                        sym, tf, requested_feed_state=DataFeedState.REPLAY
                    )
                    engine.add_bars(sym, tf, bars)
            tick_ext = "parquet" if prefer_parquet else "csv"
            tick_candidate = rdir / f"{sym}_TICK.{tick_ext}"
            if tick_candidate.is_file():
                ticks = adapter.fetch_ticks(sym, requested_feed_state=DataFeedState.REPLAY)
                engine.add_ticks(sym, ticks)
        return engine

    def add_bars(self, symbol: str, timeframe: Timeframe, bars: Sequence[Bar]) -> None:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        normalized = sorted(
            (b.model_copy(update={"symbol": canonical, "feed_state": DataFeedState.REPLAY}) for b in bars),
            key=lambda b: b.close_time_utc,
        )
        self._bars[(canonical, timeframe)] = normalized
        self._bar_close_times[(canonical, timeframe)] = [b.close_time_utc for b in normalized]
        for b in normalized:
            self._bars_at_ts.setdefault(b.close_time_utc, []).append(b)
        self._timeline = sorted(set(self._bars_at_ts.keys()) | set(self._ticks_at_ts.keys()))

    def add_ticks(self, symbol: str, ticks: Sequence[Tick]) -> None:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        normalized = sorted(
            (t.model_copy(update={"symbol": canonical, "feed_state": DataFeedState.REPLAY}) for t in ticks),
            key=lambda t: t.ts_utc,
        )
        self._ticks[canonical] = normalized
        self._tick_times[canonical] = [t.ts_utc for t in normalized]
        for t in normalized:
            self._ticks_at_ts.setdefault(t.ts_utc, []).append(t)
        self._timeline = sorted(set(self._bars_at_ts.keys()) | set(self._ticks_at_ts.keys()))

    @property
    def adapter_id(self) -> str:
        return "deterministic_replay"

    @property
    def cursor_index(self) -> int:
        return self._cursor_index

    @property
    def total_steps(self) -> int:
        return len(self._timeline)

    @property
    def cursor_utc(self) -> datetime | None:
        if 0 <= self._cursor_index < len(self._timeline):
            return self._timeline[self._cursor_index]
        return None

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def is_finished(self) -> bool:
        return len(self._timeline) == 0 or self._cursor_index >= len(self._timeline) - 1

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def set_speed(self, speed: float) -> None:
        if speed <= 0:
            raise ValueError("Replay speed must be > 0")
        self._speed = float(speed)

    def reset(self) -> None:
        self._cursor_index = -1

    def seek(self, target_utc: datetime | str | float | int) -> datetime | None:
        target = ensure_utc(target_utc)
        if not self._timeline:
            self._cursor_index = -1
            return None
        pos = bisect_right(self._timeline, target) - 1
        self._cursor_index = pos
        return self.cursor_utc

    def step(self, *, allow_when_paused: bool = True) -> ReplayStepFrame | None:
        if self._paused and not allow_when_paused:
            return None
        if self.is_finished:
            return None
        self._cursor_index += 1
        ts = self._timeline[self._cursor_index]
        return ReplayStepFrame(
            step_index=self._cursor_index,
            total_steps=len(self._timeline),
            cursor_utc=ts,
            bars=list(self._bars_at_ts.get(ts, ())),
            ticks=list(self._ticks_at_ts.get(ts, ())),
        )

    def auto_step(self) -> ReplayStepFrame | None:
        """Advance one step only if replay is not paused."""
        if self._paused:
            raise StateTransitionError("Cannot auto_step while DeterministicReplayEngine is paused")
        return self.step(allow_when_paused=True)

    def _guard_as_of(self, as_of_utc: datetime | None) -> datetime:
        if self.cursor_utc is None:
            raise LookaheadViolationError(
                "Replay cursor has not started; cannot query bars/ticks before first step"
            )
        if as_of_utc is None:
            return self.cursor_utc
        req = ensure_utc(as_of_utc)
        if req > self.cursor_utc:
            raise LookaheadViolationError(
                f"Future peek rejected: requested {req.isoformat()} > cursor {self.cursor_utc.isoformat()}",
                details={"requested_utc": req.isoformat(), "cursor_utc": self.cursor_utc.isoformat()},
            )
        return req

    def visible_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        as_of_utc: datetime | None = None,
        limit: int | None = None,
    ) -> list[Bar]:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        cutoff = self._guard_as_of(as_of_utc)
        key = (canonical, timeframe)
        bars = self._bars.get(key, [])
        closes = self._bar_close_times.get(key, [])
        end_idx = bisect_right(closes, cutoff)
        result = bars[:end_idx]
        if limit is not None and limit >= 0:
            result = result[-limit:]
        return list(result)

    def visible_ticks(
        self,
        symbol: str,
        *,
        as_of_utc: datetime | None = None,
        limit: int | None = None,
    ) -> list[Tick]:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        cutoff = self._guard_as_of(as_of_utc)
        ticks = self._ticks.get(canonical, [])
        times = self._tick_times.get(canonical, [])
        end_idx = bisect_right(times, cutoff)
        result = ticks[:end_idx]
        if limit is not None and limit >= 0:
            result = result[-limit:]
        return list(result)

    def to_market_snapshot(
        self,
        symbol: str,
        timeframe: Timeframe = Timeframe.M15,
    ) -> MarketSnapshot:
        """Build a point-in-time MarketSnapshot at the current replay cursor."""
        _, _, _, canonical = parse_and_validate_pair(symbol)
        cutoff = self._guard_as_of(None)
        spec = self._universe.get(canonical)
        ticks = self.visible_ticks(canonical, as_of_utc=cutoff, limit=1)
        bars = self.visible_bars(canonical, timeframe, as_of_utc=cutoff, limit=1)
        if ticks:
            t = ticks[-1]
            mid = (t.bid + t.ask) * 0.5
            spread_pips = round((t.ask - t.bid) / spec.pip_size, 4)
            return MarketSnapshot(
                symbol=canonical,
                ts_utc=cutoff,
                bid=t.bid,
                ask=t.ask,
                mid=mid,
                spread_pips=max(0.0, spread_pips),
                last_bar_close_utc=bars[-1].close_time_utc if bars else None,
                quote_age_seconds=max(0.0, (cutoff - t.ts_utc).total_seconds()),
                bar_age_seconds=(
                    max(0.0, (cutoff - bars[-1].close_time_utc).total_seconds()) if bars else 0.0
                ),
                feed_state=DataFeedState.REPLAY,
                session=classify_market_session(cutoff),
            )
        if not bars:
            raise FeedDegradedError(
                f"No replay bars or ticks available for {canonical} at {cutoff.isoformat()}"
            )
        b = bars[-1]
        spread_price = b.spread_pips * spec.pip_size
        bid = spec.round_price(b.close)
        ask = spec.round_price(max(bid + spec.tick_size, bid + spread_price))
        return MarketSnapshot(
            symbol=canonical,
            ts_utc=cutoff,
            bid=bid,
            ask=ask,
            mid=(bid + ask) * 0.5,
            spread_pips=b.spread_pips,
            last_bar_close_utc=b.close_time_utc,
            quote_age_seconds=max(0.0, (cutoff - b.close_time_utc).total_seconds()),
            bar_age_seconds=max(0.0, (cutoff - b.close_time_utc).total_seconds()),
            feed_state=DataFeedState.REPLAY,
            session=classify_market_session(cutoff),
        )

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=bool(self._ticks),
            requires_credentials=False,
            status=AdapterStatus.ONLINE if self._timeline else AdapterStatus.OFFLINE,
            reason=None if self._timeline else "No replay datasets loaded",
        )

    def fetch_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Bar]:
        """Fetch visible replay bars up to cursor/end_utc; `limit` returns the latest `limit` visible bars."""
        if requested_feed_state is not None and requested_feed_state != DataFeedState.REPLAY:
            raise FeedDegradedError(
                f"Replay engine only serves DataFeedState.REPLAY, not {requested_feed_state.value}"
            )
        cutoff = self._guard_as_of(end_utc)
        bars = self.visible_bars(symbol, timeframe, as_of_utc=cutoff)
        if start_utc is not None:
            start_dt = ensure_utc(start_utc)
            bars = [b for b in bars if b.open_time_utc >= start_dt]
        if limit is not None and limit >= 0:
            bars = bars[-limit:]
        return bars

    def fetch_ticks(
        self,
        symbol: str,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Tick]:
        if requested_feed_state is not None and requested_feed_state != DataFeedState.REPLAY:
            raise FeedDegradedError(
                f"Replay engine only serves DataFeedState.REPLAY, not {requested_feed_state.value}"
            )
        cutoff = self._guard_as_of(end_utc)
        ticks = self.visible_ticks(symbol, as_of_utc=cutoff)
        if start_utc is not None:
            start_dt = ensure_utc(start_utc)
            ticks = [t for t in ticks if t.ts_utc >= start_dt]
        if limit is not None and limit >= 0:
            ticks = ticks[-limit:]
        return ticks

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=caps.status == AdapterStatus.ONLINE,
            status=caps.status,
            message=(
                f"Replay cursor {self._cursor_index + 1}/{len(self._timeline)}"
                if self._timeline
                else "No replay data loaded"
            ),
        )


class LocalCalendarAndMacroAdapter(CalendarAndMacroAdapter):
    """Point-in-time CSV reader for economic_calendar.csv and macro_series.csv."""

    def __init__(
        self,
        calendar_csv_path: str | Path = "data/fixtures/economic_calendar.csv",
        macro_csv_path: str | Path = "data/fixtures/macro_series.csv",
    ) -> None:
        self.calendar_csv_path = Path(calendar_csv_path)
        self.macro_csv_path = Path(macro_csv_path)
        self._events_cache: list[EconomicCalendarEvent] | None = None
        self._macro_cache: list[MacroSeriesPoint] | None = None

    @property
    def adapter_id(self) -> str:
        return "local_calendar_macro"

    def capabilities(self) -> AdapterCapabilities:
        ready = self.calendar_csv_path.is_file() or self.macro_csv_path.is_file()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=False,
            requires_credentials=False,
            status=AdapterStatus.ONLINE if ready else AdapterStatus.OFFLINE,
            reason=None if ready else "Local calendar/macro CSV files not found",
        )

    def _load_events(self) -> list[EconomicCalendarEvent]:
        if self._events_cache is not None:
            return self._events_cache
        if not self.calendar_csv_path.is_file():
            raise FeedDegradedError(
                f"Economic calendar CSV not found: {self.calendar_csv_path}",
                details={"path": str(self.calendar_csv_path)},
            )
        loaded: list[EconomicCalendarEvent] = []
        with self.calendar_csv_path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                impact_raw = row["impact"].strip().upper()
                if impact_raw not in ("LOW", "MEDIUM", "HIGH"):
                    continue
                impact: Literal["LOW", "MEDIUM", "HIGH"] = impact_raw  # type: ignore[assignment]
                loaded.append(
                    EconomicCalendarEvent(
                        event_id=row["event_id"].strip(),
                        currency=row["currency"].strip().upper(),
                        title=row["title"].strip(),
                        impact=impact,
                        period_label=row.get("period_label", "").strip(),
                        release_time_utc=ensure_utc(row["release_time_utc"]),
                        available_at_utc=ensure_utc(row["available_at_utc"]),
                        revision_seq=int(row.get("revision_seq") or 0),
                        actual=_parse_optional_float(row.get("actual")),
                        forecast=_parse_optional_float(row.get("forecast")),
                        previous=_parse_optional_float(row.get("previous")),
                        revised_previous=_parse_optional_float(row.get("revised_previous")),
                        source=(row.get("source") or "calendar").strip(),
                    )
                )
        self._events_cache = loaded
        return loaded

    def _load_macro(self) -> list[MacroSeriesPoint]:
        if self._macro_cache is not None:
            return self._macro_cache
        if not self.macro_csv_path.is_file():
            raise FeedDegradedError(
                f"Macro series CSV not found: {self.macro_csv_path}",
                details={"path": str(self.macro_csv_path)},
            )
        loaded: list[MacroSeriesPoint] = []
        with self.macro_csv_path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                loaded.append(
                    MacroSeriesPoint(
                        series_id=row["series_id"].strip().upper(),
                        currency=row["currency"].strip().upper(),
                        period_label=row["period_label"].strip(),
                        release_time_utc=ensure_utc(row["release_time_utc"]),
                        available_at_utc=ensure_utc(row["available_at_utc"]),
                        revision_seq=int(row.get("revision_seq") or 0),
                        value=float(row["value"]),
                        previous=_parse_optional_float(row.get("previous")),
                        revised_previous=_parse_optional_float(row.get("revised_previous")),
                        unit=(row.get("unit") or "").strip(),
                        source=(row.get("source") or "macro").strip(),
                    )
                )
        self._macro_cache = loaded
        return loaded

    def fetch_calendar_events(
        self,
        *,
        as_of_utc: datetime,
        currency: str | None = None,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] | None = None,
    ) -> list[EconomicCalendarEvent]:
        as_of = ensure_utc(as_of_utc)
        ccy_filter = self._expand_currency_filter(currency)
        impact_set = set(impacts) if impacts else None
        start_dt = ensure_utc(start_utc) if start_utc is not None else None
        end_dt = ensure_utc(end_utc) if end_utc is not None else None

        best_by_event: dict[str, EconomicCalendarEvent] = {}
        for ev in self._load_events():
            if ev.available_at_utc > as_of:
                continue
            if ccy_filter is not None and ev.currency not in ccy_filter:
                continue
            if impact_set is not None and ev.impact not in impact_set:
                continue
            if start_dt is not None and ev.release_time_utc < start_dt:
                continue
            if end_dt is not None and ev.release_time_utc > end_dt:
                continue
            existing = best_by_event.get(ev.event_id)
            if existing is None or (ev.revision_seq, ev.available_at_utc) > (
                existing.revision_seq,
                existing.available_at_utc,
            ):
                best_by_event[ev.event_id] = ev

        return sorted(best_by_event.values(), key=lambda e: (e.release_time_utc, e.event_id))

    def fetch_macro_series(
        self,
        *,
        as_of_utc: datetime,
        series_id: str | None = None,
        currency: str | None = None,
    ) -> list[MacroSeriesPoint]:
        as_of = ensure_utc(as_of_utc)
        target_series = series_id.strip().upper() if series_id else None
        ccy_filter = self._expand_currency_filter(currency)

        best_by_key: dict[tuple[str, str], MacroSeriesPoint] = {}
        for pt in self._load_macro():
            if pt.available_at_utc > as_of:
                continue
            if target_series is not None and pt.series_id != target_series:
                continue
            if ccy_filter is not None and pt.currency not in ccy_filter:
                continue
            key = (pt.series_id, pt.period_label)
            existing = best_by_key.get(key)
            if existing is None or (pt.revision_seq, pt.available_at_utc) > (
                existing.revision_seq,
                existing.available_at_utc,
            ):
                best_by_key[key] = pt

        return sorted(
            best_by_key.values(),
            key=lambda p: (p.series_id, p.release_time_utc, p.period_label),
        )

    def latest_macro_value(self, series_id: str, as_of_utc: datetime) -> MacroSeriesPoint | None:
        """Return the most recent period's highest-revision MacroSeriesPoint known at `as_of_utc`."""
        points = self.fetch_macro_series(as_of_utc=as_of_utc, series_id=series_id)
        if not points:
            return None
        return max(points, key=lambda p: (p.release_time_utc, p.available_at_utc, p.revision_seq))

    def policy_rate_map(self, as_of_utc: datetime) -> dict[str, float]:
        """Return latest point-in-time policy interest rate per currency."""
        series_map = {
            "USD": "FED_FUNDS",
            "EUR": "ECB_DFR",
            "GBP": "BOE_BANK_RATE",
            "JPY": "BOJ_POLICY_RATE",
            "AUD": "RBA_CASH_RATE",
            "CAD": "BOC_POLICY_RATE",
            "CHF": "SNB_POLICY_RATE",
            "NZD": "RBNZ_OCR",
        }
        rates: dict[str, float] = {}
        for ccy, sid in series_map.items():
            pt = self.latest_macro_value(sid, as_of_utc)
            if pt is not None:
                rates[ccy] = pt.value
        return rates

    def blackout_windows(
        self,
        as_of_utc: datetime,
        currency: str | None = None,
        pre_minutes: int = 30,
        post_minutes: int = 30,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] = ("HIGH",),
    ) -> list[CalendarBlackoutWindow]:
        """Return active blackout windows [release - pre, release + post] containing `as_of_utc`.

        Enforces point-in-time availability (`available_at_utc <= as_of_utc`), selecting the
        highest `revision_seq` known at `as_of_utc` BEFORE filtering by `impact`, so future
        impact upgrades cannot leak before they are known.
        """
        as_of = ensure_utc(as_of_utc)
        ccy_filter = self._expand_currency_filter(currency)
        impact_set = set(impacts)
        pre_td = timedelta(minutes=max(0, pre_minutes))
        post_td = timedelta(minutes=max(0, post_minutes))

        # Select latest point-in-time revision known at as_of_utc BEFORE impact filtering
        best_by_id: dict[str, EconomicCalendarEvent] = {}
        for ev in self._load_events():
            if ev.available_at_utc > as_of:
                continue
            existing = best_by_id.get(ev.event_id)
            if existing is None or (ev.revision_seq, ev.available_at_utc) > (
                existing.revision_seq,
                existing.available_at_utc,
            ):
                best_by_id[ev.event_id] = ev

        windows: list[CalendarBlackoutWindow] = []
        for ev in best_by_id.values():
            if ccy_filter is not None and ev.currency not in ccy_filter:
                continue
            if ev.impact not in impact_set:
                continue
            start_utc = ev.release_time_utc - pre_td
            end_utc = ev.release_time_utc + post_td
            if start_utc <= as_of <= end_utc:
                windows.append(
                    CalendarBlackoutWindow(
                        event_id=ev.event_id,
                        currency=ev.currency,
                        title=ev.title,
                        impact=ev.impact,
                        start_utc=start_utc,
                        end_utc=end_utc,
                    )
                )
        windows.sort(key=lambda w: (w.start_utc, w.event_id))
        return windows

    @staticmethod
    def _expand_currency_filter(currency: str | None) -> set[str] | None:
        if currency is None or not currency.strip():
            return None
        cleaned = currency.strip().upper().replace("/", "").replace("_", "")
        if len(cleaned) == 6 and cleaned.isalpha():
            return {cleaned[:3], cleaned[3:]}
        return {cleaned}

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=caps.status == AdapterStatus.ONLINE,
            status=caps.status,
            message=caps.reason or "Local calendar/macro adapter online",
        )
