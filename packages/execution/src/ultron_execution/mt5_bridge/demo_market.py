"""Read-only demo terminal Market Watch and chart history for the desktop."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from threading import Lock
from typing import Any

from fastapi import HTTPException

from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar
from ultron_common.time_utils import ensure_utc, now_utc, timeframe_seconds
from ultron_execution.mt5_bridge.demo_history import _demo_login
from ultron_universe import default_universe

_LOCK = Lock()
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


@contextmanager
def _terminal() -> Iterator[Any]:
    """Initialize only a read session; never enable trading or select an account."""
    with _LOCK:
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise HTTPException(503, "MT5 Python connection unavailable") from exc
        if not mt5.initialize(timeout=1500):
            raise HTTPException(503, "MT5 terminal unavailable")
        try:
            terminal = mt5.terminal_info()
            if terminal is None or not terminal.connected:
                raise HTTPException(503, "MT5 terminal disconnected")
            login = _demo_login(mt5)
            yield mt5
            terminal = mt5.terminal_info()
            if terminal is None or not terminal.connected or _demo_login(mt5) != login:
                raise HTTPException(503, "MT5 demo connection changed during read")
        finally:
            mt5.shutdown()


def market_watch() -> dict[str, Any]:
    """Read currently visible names, intersected with the configured instrument universe."""
    with _terminal() as terminal:
        watch = terminal.symbols_get()
        if watch is None:
            raise HTTPException(503, "MT5 Market Watch unavailable")
        visible = {str(info.name) for info in watch if info.visible}
        mapping = {
            spec.canonical_symbol: spec.broker_symbol("mt5")
            for spec in default_universe().all_specs()
        }
        supported = [symbol for symbol, broker in mapping.items() if broker in visible]
        return {
            "connected": True,
            "source": "MT5_DEMO",
            "symbols": supported,
            "excluded": sorted(visible - set(mapping.values())),
            "checked_at_utc": now_utc().isoformat(),
        }


def chart_history(symbol: str, timeframe: Timeframe, count: int) -> dict[str, Any]:
    """Return closed candles and the observable last broker tick, with their timestamps."""
    spec = default_universe().get(symbol)
    canonical = spec.canonical_symbol
    broker_name = spec.broker_symbol("mt5")
    if timeframe not in _TIMEFRAMES:
        raise HTTPException(400, "Unsupported MT5 chart timeframe")
    with _terminal() as terminal:
        info = terminal.symbol_info(broker_name)
        if info is None or not info.visible:
            raise HTTPException(404, "Instrument is not visible in MT5 Market Watch")
        if float(info.point) <= 0:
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
                    spread_pips=float(row["spread"]) * float(info.point) / spec.pip_size,
                    feed_state=DataFeedState.REPLAY,
                )
            )
        if not bars:
            raise HTTPException(503, "No completed MT5 chart candles available")
        tick = terminal.symbol_info_tick(broker_name)
        quote = None
        if tick is not None and tick.bid > 0 and tick.ask >= tick.bid:
            observed = ensure_utc(int(tick.time))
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
            "bars": [bar.model_dump(mode="json") for bar in bars],
            "quote": quote,
        }
