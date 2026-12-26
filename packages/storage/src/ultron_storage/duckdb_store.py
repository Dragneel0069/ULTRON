"""DuckDB + Parquet analytical lakehouse helpers for OHLCV bars and ticks."""

from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from ultron_common.schemas import Bar, Tick
from ultron_common.time_utils import ensure_utc

_BARS_PARQUET_SCHEMA = pa.schema(
    [
        ("symbol", pa.string()),
        ("timeframe", pa.string()),
        ("open_time_utc", pa.string()),
        ("close_time_utc", pa.string()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.float64()),
        ("spread_pips", pa.float64()),
        ("feed_state", pa.string()),
        ("is_closed", pa.bool_()),
    ]
)

_TICKS_PARQUET_SCHEMA = pa.schema(
    [
        ("symbol", pa.string()),
        ("ts_utc", pa.string()),
        ("bid", pa.float64()),
        ("ask", pa.float64()),
        ("last", pa.float64()),
        ("volume", pa.float64()),
        ("feed_state", pa.string()),
        ("source", pa.string()),
    ]
)


def write_bars_parquet(bars: list[Bar], parquet_path: str | Path) -> Path:
    """Persist a sequence of validated Bar DTOs into a Parquet file using DuckDB/PyArrow."""
    target = Path(parquet_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "symbol": b.symbol,
            "timeframe": b.timeframe.value,
            "open_time_utc": b.open_time_utc.isoformat(),
            "close_time_utc": b.close_time_utc.isoformat(),
            "open": float(b.open),
            "high": float(b.high),
            "low": float(b.low),
            "close": float(b.close),
            "volume": float(b.volume),
            "spread_pips": float(b.spread_pips),
            "feed_state": b.feed_state.value,
            "is_closed": bool(b.is_closed),
        }
        for b in bars
    ]
    table = pa.Table.from_pylist(rows, schema=_BARS_PARQUET_SCHEMA)
    pq.write_table(table, target)
    return target


def read_bars_parquet(
    parquet_path: str | Path,
    *,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    limit: int | None = None,
) -> list[Bar]:
    """Query OHLCV bars from a Parquet file via DuckDB with optional UTC range filter."""
    path = Path(parquet_path)
    if not path.exists():
        return []
    con = duckdb.connect(database=":memory:")
    try:
        clauses: list[str] = []
        params: list[Any] = [str(path)]
        if start_utc is not None:
            clauses.append("CAST(open_time_utc AS TIMESTAMPTZ) >= CAST(? AS TIMESTAMPTZ)")
            params.append(ensure_utc(start_utc).isoformat())
        if end_utc is not None:
            clauses.append("CAST(open_time_utc AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)")
            params.append(ensure_utc(end_utc).isoformat())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_sql = f"LIMIT {int(limit)}" if limit is not None else ""
        query = (
            "SELECT symbol, timeframe, open_time_utc, close_time_utc, "
            "open, high, low, close, volume, spread_pips, feed_state, is_closed "
            f"FROM read_parquet(?) {where_sql} ORDER BY open_time_utc ASC {limit_sql}"
        )
        rows = con.execute(query, params).fetchall()
    finally:
        con.close()

    return [
        Bar(
            symbol=r[0],
            timeframe=r[1],
            open_time_utc=r[2],
            close_time_utc=r[3],
            open=r[4],
            high=r[5],
            low=r[6],
            close=r[7],
            volume=r[8],
            spread_pips=r[9],
            feed_state=r[10],
            is_closed=bool(r[11]),
        )
        for r in rows
    ]


def write_ticks_parquet(ticks: list[Tick], parquet_path: str | Path) -> Path:
    """Persist validated Tick DTOs into Parquet."""
    target = Path(parquet_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "symbol": t.symbol,
            "ts_utc": t.ts_utc.isoformat(),
            "bid": float(t.bid),
            "ask": float(t.ask),
            "last": float(t.last) if t.last is not None else None,
            "volume": float(t.volume),
            "feed_state": t.feed_state.value,
            "source": t.source,
        }
        for t in ticks
    ]
    table = pa.Table.from_pylist(rows, schema=_TICKS_PARQUET_SCHEMA)
    pq.write_table(table, target)
    return target


def read_ticks_parquet(
    parquet_path: str | Path,
    *,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    limit: int | None = None,
) -> list[Tick]:
    """Query Tick DTOs from Parquet via DuckDB."""
    path = Path(parquet_path)
    if not path.exists():
        return []
    con = duckdb.connect(database=":memory:")
    try:
        clauses: list[str] = []
        params: list[Any] = [str(path)]
        if start_utc is not None:
            clauses.append("CAST(ts_utc AS TIMESTAMPTZ) >= CAST(? AS TIMESTAMPTZ)")
            params.append(ensure_utc(start_utc).isoformat())
        if end_utc is not None:
            clauses.append("CAST(ts_utc AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)")
            params.append(ensure_utc(end_utc).isoformat())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit_sql = f"LIMIT {int(limit)}" if limit is not None else ""
        query = (
            "SELECT symbol, ts_utc, bid, ask, last, volume, feed_state, source "
            f"FROM read_parquet(?) {where_sql} ORDER BY ts_utc ASC {limit_sql}"
        )
        rows = con.execute(query, params).fetchall()
    finally:
        con.close()

    return [
        Tick(
            symbol=r[0],
            ts_utc=r[1],
            bid=r[2],
            ask=r[3],
            last=r[4],
            volume=r[5],
            feed_state=r[6],
            source=r[7],
        )
        for r in rows
    ]


def query_parquet_sql(
    parquet_glob: str | Path,
    sql: str,
    *,
    duckdb_path: str | Path = ":memory:",
) -> list[dict[str, Any]]:
    """Run an analytical read query against Parquet files via DuckDB."""
    con = duckdb.connect(database=str(duckdb_path))
    try:
        con.read_parquet(str(parquet_glob)).create_view("lakehouse_data", replace=True)
        cursor = con.execute(sql)
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row, strict=False)) for row in cursor.fetchall()]
    finally:
        con.close()
