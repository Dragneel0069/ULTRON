"""Authenticated history-only bridge for a Windows MT5 demo terminal."""

import math
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar
from ultron_common.time_utils import (
    ensure_utc,
    is_fx_weekend_closed,
    is_gold_daily_break,
    now_utc,
)
from ultron_execution.mt5_bridge.bridge_server import MT5BridgeService
from ultron_execution.mt5_bridge.demo_symbols import resolve_symbol
from ultron_execution.mt5_bridge.demo_terminal import demo_login, demo_terminal
from ultron_execution.mt5_bridge.protocol import compute_hmac_signature
from ultron_universe import default_universe

PATH = "/bridge/v1/demo/history"


class HistoryRequest(BaseModel):
    symbol: str
    count: int = Field(default=500, ge=1, le=5000)
    terminal_id: str | None = None
    broker_symbol: str | None = None


def _missing_open_slots(
    prev_close_utc: datetime,
    next_open_utc: datetime,
    *,
    is_gold: bool,
) -> list[datetime]:
    """Open-market hourly slots absent between two consecutive bars."""
    slots: list[datetime] = []
    cursor = prev_close_utc
    while cursor < next_open_utc:
        closed = is_fx_weekend_closed(cursor)
        if is_gold:
            closed = closed or is_gold_daily_break(cursor)
        if not closed:
            slots.append(cursor)
        cursor += timedelta(hours=1)
    return slots


def _repair_gap_rows(
    terminal: Any,
    symbol: str,
    timeframe: int,
    rows: Any,
    *,
    is_gold: bool,
) -> tuple[list[dict[str, Any]], bool]:
    """Fill open-market bars the position series omits by querying a time range."""
    by_time = {int(row["time"]): row for row in rows}
    windows: list[tuple[int, int]] = []
    for prev, curr in zip(rows, rows[1:], strict=False):
        prev_close = int(prev["time"]) + 3600
        next_open = int(curr["time"])
        if next_open <= prev_close:
            continue
        if _missing_open_slots(
            datetime.fromtimestamp(prev_close, tz=UTC),
            datetime.fromtimestamp(next_open, tz=UTC),
            is_gold=is_gold,
        ):
            windows.append((prev_close, next_open))
    if not windows:
        return list(rows), False

    filled = list(rows)
    for start, end in windows:
        rates = terminal.copy_rates_range(
            symbol,
            timeframe,
            datetime.fromtimestamp(start, tz=UTC),
            datetime.fromtimestamp(end, tz=UTC),
        )
        if rates is None:
            continue
        for row in rates:
            ts = int(row["time"])
            if start <= ts < end and ts not in by_time:
                by_time[ts] = row
                filled.append(row)
    if len(filled) == len(rows):
        return list(rows), False
    return sorted(filled, key=lambda row: int(row["time"])), True


def _read(terminal: Any, query: HistoryRequest) -> list[Bar]:
    spec = default_universe().get(query.symbol)
    login = demo_login(terminal)
    info = resolve_symbol(terminal, spec, query.broker_symbol)
    symbol = str(info.name)
    if not terminal.terminal_info().connected:
        raise HTTPException(503, "Connect MT5 demo and enable the symbol in Market Watch")
    point = float(info.point)
    if not math.isfinite(point) or point <= 0:
        raise ValueError("Invalid MT5 point")
    is_gold = spec.canonical_symbol.startswith("XAU")

    def fetch(count: int) -> list[dict[str, Any]]:
        # Position zero is the current candle, which may still change.
        rates = terminal.copy_rates_from_pos(symbol, terminal.TIMEFRAME_H1, 1, count)
        if rates is None or not len(rates) or demo_login(terminal) != login:
            raise HTTPException(503, "History unavailable or terminal account changed")
        rows, gap_filled = _repair_gap_rows(
            terminal, symbol, terminal.TIMEFRAME_H1, rates, is_gold=is_gold
        )
        if gap_filled and len(rows) != count:
            # Gap fill grows the window; refetch with slack and keep the newest
            # `count` closed bars so the series stays anchored and complete.
            wider = terminal.copy_rates_from_pos(
                symbol, terminal.TIMEFRAME_H1, 1, count + 64
            )
            if wider is not None and len(wider) >= count:
                rows, _ = _repair_gap_rows(
                    terminal, symbol, terminal.TIMEFRAME_H1, wider, is_gold=is_gold
                )
        return rows[-count:] if len(rows) > count else rows

    rows = fetch(query.count)
    if not rows:
        raise HTTPException(503, "Insufficient closed H1 history")
    bars = []
    for row in rows:
        start = ensure_utc(int(row["time"]))
        spread = float(row["spread"]) * point / spec.pip_size
        if not math.isfinite(spread) or spread <= 0 or start + timedelta(hours=1) > now_utc():
            raise ValueError("Invalid MT5 spread or incomplete candle")
        bars.append(
            Bar(
                symbol=spec.canonical_symbol,
                timeframe=Timeframe.H1,
                open_time_utc=start,
                close_time_utc=start + timedelta(hours=1),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row["tick_volume"]),
                spread_pips=spread,
                feed_state=DataFeedState.REPLAY,
            )
        )
    if demo_login(terminal) != login or not terminal.terminal_info().connected:
        raise HTTPException(503, "Terminal disconnected or account changed during history read")
    return bars


def create_demo_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    auth = MT5BridgeService()
    expected_login: tuple[str, str, int] | None = None

    @app.post(PATH)
    async def history(query: HistoryRequest, request: Request) -> list[Bar]:
        nonlocal expected_login
        auth.verify_auth(
            token=request.headers.get("X-Bridge-Token"),
            timestamp_iso=request.headers.get("X-Bridge-Timestamp"),
            signature=request.headers.get("X-Bridge-Signature"),
            method="POST",
            path=PATH,
            body_bytes=await request.body(),
        )
        try:
            with demo_terminal(query.terminal_id) as (terminal, candidate):
                login = (candidate.terminal_id, *demo_login(terminal))
                if expected_login is None:
                    expected_login = login
                elif expected_login != login:
                    raise HTTPException(403, "MT5 demo account changed during bridge session")
                return _read(terminal, query)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, "MT5 demo history unavailable") from exc

    return app


def demo_history(
    symbol: str, count: int = 500, *,
    terminal_id: str | None = None, broker_symbol: str | None = None,
) -> list[Bar]:
    import httpx

    base = os.environ.get("MT5_BRIDGE_URL", "").rstrip("/")
    token = os.environ.get("MT5_BRIDGE_TOKEN", "")
    secret = os.environ.get("MT5_BRIDGE_HMAC_SECRET", "")
    url = urlsplit(base)
    if (
        not (token and secret and url.hostname)
        or url.username
        or url.query
        or url.fragment
        or url.path
    ):
        raise ValueError(
            "Configure MT5_BRIDGE_URL (origin only), MT5_BRIDGE_TOKEN and MT5_BRIDGE_HMAC_SECRET"
        )
    if url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in {"127.0.0.1", "::1"}
    ):
        raise ValueError("Remote MT5 bridges require HTTPS")
    canonical = default_universe().get(symbol).canonical_symbol
    body = HistoryRequest(
        symbol=canonical, count=count, terminal_id=terminal_id, broker_symbol=broker_symbol
    ).model_dump_json().encode()
    timestamp = now_utc().isoformat()
    signature = compute_hmac_signature(
        secret=secret, method="POST", path=PATH, timestamp_iso=timestamp, body_bytes=body
    )
    response = httpx.post(
        base + PATH,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Bridge-Token": token,
            "X-Bridge-Timestamp": timestamp,
            "X-Bridge-Signature": signature,
        },
        follow_redirects=False,
        timeout=20,
    )
    response.raise_for_status()
    bars = [Bar.model_validate(item) for item in response.json()]
    if (
        not bars
        or len(bars) > count
        or any(
            b.symbol != canonical
            or b.timeframe != Timeframe.H1
            or not b.is_closed
            or b.feed_state != DataFeedState.REPLAY
            for b in bars
        )
    ):
        raise ValueError("Unexpected demo history response")
    return bars

