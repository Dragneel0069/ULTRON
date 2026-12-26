"""Unified market data, macro, and calendar adapter protocols for ULTRON."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.errors import FeedDegradedError
from ultron_common.schemas import (
    AdapterCapabilities,
    Bar,
    BrokerHealthState,
    CalendarBlackoutWindow,
    DatasetManifest,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    Tick,
)
from ultron_common.time_utils import ensure_utc
from ultron_security.integrity import compute_sha256


class MarketDataAdapter(ABC):
    """Unified interface for local, replay, and external FX/Gold market data feeds."""

    @property
    @abstractmethod
    def adapter_id(self) -> str:
        """Stable identifier for this adapter."""

    @abstractmethod
    def capabilities(self) -> AdapterCapabilities:
        """Report adapter capabilities and explicit availability status."""

    @abstractmethod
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
        """Fetch OHLCV bars within [start_utc, end_utc]."""

    @abstractmethod
    def fetch_ticks(
        self,
        symbol: str,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Tick]:
        """Fetch tick quotes within [start_utc, end_utc]."""

    @abstractmethod
    def health_check(self) -> BrokerHealthState | AdapterCapabilities:
        """Return current operational health or adapter capability state."""


class CalendarAndMacroAdapter(ABC):
    """Point-in-time economic calendar and macroeconomic series interface."""

    @property
    @abstractmethod
    def adapter_id(self) -> str:
        """Stable identifier for this calendar/macro adapter."""

    @abstractmethod
    def capabilities(self) -> AdapterCapabilities:
        """Report adapter capabilities and explicit availability status."""

    @abstractmethod
    def fetch_calendar_events(
        self,
        *,
        as_of_utc: datetime,
        currency: str | None = None,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] | None = None,
    ) -> list[EconomicCalendarEvent]:
        """Return calendar events known strictly at or before `as_of_utc`."""

    @abstractmethod
    def fetch_macro_series(
        self,
        *,
        as_of_utc: datetime,
        series_id: str | None = None,
        currency: str | None = None,
    ) -> list[MacroSeriesPoint]:
        """Return macro series points known strictly at or before `as_of_utc`."""

    @abstractmethod
    def blackout_windows(
        self,
        as_of_utc: datetime,
        currency: str | None = None,
        pre_minutes: int = 30,
        post_minutes: int = 30,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] = ("HIGH",),
    ) -> list[CalendarBlackoutWindow]:
        """Return active or upcoming blackout windows known as of `as_of_utc`."""

    @abstractmethod
    def health_check(self) -> BrokerHealthState | AdapterCapabilities:
        """Return current operational health."""


def build_dataset_manifest(
    *,
    dataset_id: str,
    symbol: str,
    timeframe: Timeframe,
    source_path: str | Path,
    bars: Sequence[Bar] = (),
    ticks: Sequence[Tick] = (),
    source_adapter: str,
    version: str = "1.0.0",
) -> DatasetManifest:
    """Compute SHA-256 dataset manifest from a local CSV/Parquet source and loaded records."""
    path = Path(source_path)
    if not path.is_file():
        raise FeedDegradedError(
            f"Dataset source file not found for manifest: {path}",
            details={"dataset_id": dataset_id, "path": str(path)},
        )
    sha = compute_sha256(path)
    if bars:
        start_utc = min(ensure_utc(b.open_time_utc) for b in bars)
        end_utc = max(ensure_utc(b.close_time_utc) for b in bars)
        row_count = len(bars)
    elif ticks:
        start_utc = min(ensure_utc(t.ts_utc) for t in ticks)
        end_utc = max(ensure_utc(t.ts_utc) for t in ticks)
        row_count = len(ticks)
    else:
        raise FeedDegradedError(
            f"Cannot build manifest for empty dataset '{dataset_id}'",
            details={"dataset_id": dataset_id, "path": str(path)},
        )
    return DatasetManifest(
        dataset_id=dataset_id,
        symbol=symbol,
        timeframe=timeframe,
        version=version,
        sha256=sha,
        row_count=row_count,
        start_utc=start_utc,
        end_utc=end_utc,
        source_adapter=source_adapter,
    )


class AdapterRegistry:
    """Registry of market data, macro, and calendar adapters without silent fallback."""

    def __init__(self) -> None:
        self._market_adapters: dict[str, MarketDataAdapter] = {}
        self._macro_adapters: dict[str, CalendarAndMacroAdapter] = {}

    def register_market_adapter(self, adapter: MarketDataAdapter) -> None:
        self._market_adapters[adapter.adapter_id] = adapter

    def register_macro_adapter(self, adapter: CalendarAndMacroAdapter) -> None:
        self._macro_adapters[adapter.adapter_id] = adapter

    def get_market_adapter(self, adapter_id: str) -> MarketDataAdapter:
        if adapter_id not in self._market_adapters:
            raise FeedDegradedError(
                f"Market data adapter '{adapter_id}' is not registered",
                details={"adapter_id": adapter_id},
            )
        return self._market_adapters[adapter_id]

    def get_macro_adapter(self, adapter_id: str) -> CalendarAndMacroAdapter:
        if adapter_id not in self._macro_adapters:
            raise FeedDegradedError(
                f"Calendar/macro adapter '{adapter_id}' is not registered",
                details={"adapter_id": adapter_id},
            )
        return self._macro_adapters[adapter_id]

    def list_capabilities(self) -> list[AdapterCapabilities]:
        caps = [a.capabilities() for a in self._market_adapters.values()]
        caps.extend(a.capabilities() for a in self._macro_adapters.values())
        return caps
