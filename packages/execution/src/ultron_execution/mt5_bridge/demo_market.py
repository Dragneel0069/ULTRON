"""Read-only demo terminal Market Watch and chart history for the desktop."""

import hmac
import math
import secrets
from datetime import timedelta
from typing import Any

from fastapi import HTTPException

from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar
from ultron_common.time_utils import ensure_utc, now_utc, timeframe_seconds
from ultron_execution.mt5_bridge.demo_symbols import broker_spec, discover_symbols, resolve_symbol
from ultron_execution.mt5_bridge.demo_terminal import demo_login, demo_terminal
from ultron_universe import default_universe

_CONNECTION_SECRET = secrets.token_bytes(32)


def connection_id(terminal: Any, terminal_id: str) -> str:
    server, login = demo_login(terminal)
    return hmac.digest(_CONNECTION_SECRET, f"{terminal_id}:{server}:{login}".encode(), "sha256").hex()


_TIMEFRAMES = {
    Timeframe.M1: "TIMEFRAME_M1",
    Timeframe.M5: "TIMEFRAME_M5",
    Timeframe.M15: "TIMEFRAME_M15",
    Timeframe.M30: "TIMEFRAME_M30",
    Timeframe.H1: "TIMEFRAME_H1",
    Timeframe.H4: "TIMEFRAME_H4",
    Timeframe.D1: "TIMEFRAME_D1",
    Timeframe.W1: "TIMEFRAME_W1",
    Timeframe.MN1: "TIMEFRAME_MN1",
}


def market_watch(terminal_id: str | None = None) -> dict[str, Any]:
    """Read visible names and broker variants intersected with the configured universe."""
    with demo_terminal(terminal_id) as (terminal, candidate):
        mapping, excluded = discover_symbols(terminal)
        server, _login = demo_login(terminal)
        defaults = {}
        for symbol, options in mapping.items():
            preferred = default_universe().get(symbol).broker_symbol("mt5")
            exact = next((str(info.name) for info in options if str(info.name) == preferred), None)
            defaults[symbol] = exact or (str(options[0].name) if len(options) == 1 else None)
        return {
            "connected": True,
            "source": "MT5_DEMO",
            "terminal_id": candidate.terminal_id,
            "connection_id": connection_id(terminal, candidate.terminal_id),
            "server": server,
            "symbols": list(mapping),
            "defaults": defaults,
            "variants": {symbol: [str(info.name) for info in options] for symbol, options in mapping.items()},
            "excluded": excluded,
            "checked_at_utc": now_utc().isoformat(),
        }


def chart_history(
    symbol: str, timeframe: Timeframe, count: int,
    terminal_id: str | None = None, broker_symbol: str | None = None,
    expected_connection: str | None = None,
) -> dict[str, Any]:
    """Return closed candles and the observable last broker tick, with their timestamps."""
    spec = default_universe().get(symbol)
    canonical = spec.canonical_symbol
    if timeframe not in _TIMEFRAMES:
        raise HTTPException(400, "Unsupported MT5 chart timeframe")
    with demo_terminal(terminal_id) as (terminal, candidate):
        current_connection = connection_id(terminal, candidate.terminal_id)
        if expected_connection is not None and not hmac.compare_digest(expected_connection, current_connection):
            raise HTTPException(409, "MT5 demo connection changed; refresh Market Watch")
        info = resolve_symbol(terminal, spec, broker_symbol)
        broker_name = str(info.name)
        point = float(info.point)
        if not math.isfinite(point) or point <= 0:
            raise HTTPException(503, "MT5 instrument point unavailable")
        rows = terminal.copy_rates_from_pos(
            broker_name, getattr(terminal, _TIMEFRAMES[timeframe]), 1, count
        )
        if rows is None or not len(rows):
            raise HTTPException(503, "Closed MT5 chart history unavailable")
        bars = []
        for row in rows:
            start = ensure_utc(int(row["time"]))
            if timeframe == Timeframe.MN1:
                end = start.replace(
                    year=start.year + (start.month == 12),
                    month=1 if start.month == 12 else start.month + 1,
                )
            else:
                end = start + timedelta(seconds=timeframe_seconds(timeframe))
            if end > now_utc():
                continue
            bars.append(
                Bar(
                    symbol=canonical,
                    timeframe=timeframe,
                    open_time_utc=start,
                    close_time_utc=end,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["tick_volume"]),
                    spread_pips=float(row["spread"]) * point / spec.pip_size,
                    feed_state=DataFeedState.REPLAY,
                )
            )
        if any(curr.open_time_utc <= prev.open_time_utc for prev, curr in zip(bars, bars[1:], strict=False)):
            raise HTTPException(503, "MT5 returned duplicate or unordered chart candles")
        if not bars:
            raise HTTPException(503, "No completed MT5 chart candles available")
        tick = terminal.symbol_info_tick(broker_name)
        quote = None
        if (
            tick is not None
            and math.isfinite(float(tick.bid))
            and math.isfinite(float(tick.ask))
            and tick.bid > 0
            and tick.ask >= tick.bid
        ):
            observed = ensure_utc(int(tick.time))
            if observed > now_utc():
                raise HTTPException(503, "MT5 tick timestamp is ahead of the local UTC clock")
            quote = {
                "bid": float(tick.bid),
                "ask": float(tick.ask),
                "ts_utc": observed.isoformat(),
                "age_seconds": max(0, (now_utc() - observed).total_seconds()),
            }
        return {
            "symbol": canonical,
            "timeframe": timeframe.value,
            "feed_state": DataFeedState.REPLAY.value,
            "source": "MT5_DEMO",
            "terminal_id": candidate.terminal_id,
            "broker_spec": broker_spec(info),
            "bars": [bar.model_dump(mode="json") for bar in bars],
            "quote": quote,
        }
