"""Documented external market data, calendar, and macro adapters.

Fail-closed behavior: when credentials/endpoints are unconfigured or offline,
capabilities() explicitly returns AdapterStatus.OFFLINE or AdapterStatus.BLOCKED
with a reason, and fetch_* explicitly raises FeedDegradedError without silently
substituting fixture, replay, or cached data.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from ultron_common.enums import AdapterStatus, DataFeedState, Timeframe
from ultron_common.errors import FeedDegradedError
from ultron_common.schemas import (
    AdapterCapabilities,
    Bar,
    BrokerHealthState,
    CalendarBlackoutWindow,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    Tick,
)
from ultron_market_data.protocol import CalendarAndMacroAdapter, MarketDataAdapter
from ultron_universe import parse_and_validate_pair


class _FailClosedExternalMarketAdapter(MarketDataAdapter):
    """Base implementation for external live/historical market feeds."""

    _supports_live: bool = True
    _supports_history: bool = True
    _supports_ticks: bool = True
    _requires_credentials: bool = True

    def __init__(
        self,
        *,
        offline: bool = True,
        configured: bool = False,
        reason: str | None = None,
    ) -> None:
        self._offline = offline
        self._configured = configured
        self._custom_reason = reason

    def _status_and_reason(self) -> tuple[AdapterStatus, str]:
        if not self._configured:
            return (
                AdapterStatus.BLOCKED,
                self._custom_reason
                or f"{self.adapter_id} credentials or endpoint are not configured",
            )
        if self._offline:
            return (
                AdapterStatus.OFFLINE,
                self._custom_reason or f"{self.adapter_id} is offline or network disabled",
            )
        return (
            AdapterStatus.OFFLINE,
            self._custom_reason or f"{self.adapter_id} live transport is not attached",
        )

    def capabilities(self) -> AdapterCapabilities:
        status, reason = self._status_and_reason()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=self._supports_live,
            supports_history=self._supports_history,
            supports_ticks=self._supports_ticks,
            requires_credentials=self._requires_credentials,
            status=status,
            reason=reason,
        )

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=False,
            status=caps.status,
            message=caps.reason or f"{self.adapter_id} unavailable",
        )

    def _raise_unavailable(self, symbol: str, operation: str) -> None:
        parse_and_validate_pair(symbol)
        caps = self.capabilities()
        raise FeedDegradedError(
            f"{self.adapter_id} cannot execute {operation} for {symbol}: "
            f"{caps.status.value} ({caps.reason})",
            details={
                "adapter_id": self.adapter_id,
                "status": caps.status.value,
                "feed_state": DataFeedState.OFFLINE.value,
                "symbol": symbol,
            },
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
        self._raise_unavailable(symbol, f"fetch_bars({timeframe.value})")
        return []  # unreachable

    def fetch_ticks(
        self,
        symbol: str,
        *,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int | None = None,
        requested_feed_state: DataFeedState | None = None,
    ) -> list[Tick]:
        self._raise_unavailable(symbol, "fetch_ticks")
        return []  # unreachable


class MT5DataAdapter(_FailClosedExternalMarketAdapter):
    """MetaTrader 5 market data adapter (direct terminal on Windows or HTTP bridge)."""

    def __init__(
        self,
        *,
        bridge_url: str | None = None,
        bridge_token: str | None = None,
        offline: bool = True,
    ) -> None:
        configured = bool(bridge_url and bridge_token)
        reason = (
            None
            if configured
            else "MT5 terminal/bridge URL and token are not configured"
        )
        super().__init__(offline=offline, configured=configured, reason=reason)
        self.bridge_url = bridge_url
        self._has_token = bool(bridge_token)

    @property
    def adapter_id(self) -> str:
        return "mt5_data"


class OandaDataAdapter(_FailClosedExternalMarketAdapter):
    """OANDA v20 REST/Streaming market data adapter (supports practice and live)."""

    def __init__(
        self,
        *,
        api_token: str | None = None,
        account_id: str | None = None,
        environment: Literal["practice", "live"] = "practice",
        offline: bool = True,
    ) -> None:
        configured = bool(api_token and account_id)
        reason = (
            None
            if configured
            else "OANDA v20 API token and account_id are not configured"
        )
        super().__init__(offline=offline, configured=configured, reason=reason)
        self.environment = environment
        self.account_id_present = bool(account_id)
        self._has_token = bool(api_token)

    @property
    def adapter_id(self) -> str:
        return "oanda_data"


class DukascopyAdapter(_FailClosedExternalMarketAdapter):
    """Dukascopy historical tick/bar feed adapter (bi5 tick archive)."""

    _supports_live = False
    _supports_history = True
    _supports_ticks = True
    _requires_credentials = False

    def __init__(
        self,
        *,
        endpoint_url: str | None = None,
        offline: bool = True,
    ) -> None:
        configured = bool(endpoint_url)
        reason = (
            None
            if configured
            else "Dukascopy historical feed endpoint is disabled/unconfigured in offline mode"
        )
        super().__init__(offline=offline, configured=configured, reason=reason)
        self.endpoint_url = endpoint_url

    @property
    def adapter_id(self) -> str:
        return "dukascopy"


class _FailClosedExternalMacroAdapter(CalendarAndMacroAdapter):
    """Base implementation for external macro and economic calendar feeds."""

    def __init__(
        self,
        *,
        offline: bool = True,
        configured: bool = False,
        reason: str | None = None,
    ) -> None:
        self._offline = offline
        self._configured = configured
        self._custom_reason = reason

    def _status_and_reason(self) -> tuple[AdapterStatus, str]:
        if not self._configured:
            return (
                AdapterStatus.BLOCKED,
                self._custom_reason
                or f"{self.adapter_id} API credentials/endpoints are not configured",
            )
        if self._offline:
            return (
                AdapterStatus.OFFLINE,
                self._custom_reason or f"{self.adapter_id} is offline",
            )
        return (
            AdapterStatus.OFFLINE,
            self._custom_reason or f"{self.adapter_id} external transport is not attached",
        )

    def capabilities(self) -> AdapterCapabilities:
        status, reason = self._status_and_reason()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=False,
            requires_credentials=True,
            status=status,
            reason=reason,
        )

    def health_check(self) -> BrokerHealthState:
        caps = self.capabilities()
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=False,
            status=caps.status,
            message=caps.reason or f"{self.adapter_id} unavailable",
        )

    def _raise_unavailable(self, operation: str) -> None:
        caps = self.capabilities()
        raise FeedDegradedError(
            f"{self.adapter_id} cannot execute {operation}: {caps.status.value} ({caps.reason})",
            details={
                "adapter_id": self.adapter_id,
                "status": caps.status.value,
                "feed_state": DataFeedState.OFFLINE.value,
            },
        )

    def fetch_calendar_events(
        self,
        *,
        as_of_utc: datetime,
        currency: str | None = None,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] | None = None,
    ) -> list[EconomicCalendarEvent]:
        self._raise_unavailable("fetch_calendar_events")
        return []  # unreachable

    def fetch_macro_series(
        self,
        *,
        as_of_utc: datetime,
        series_id: str | None = None,
        currency: str | None = None,
    ) -> list[MacroSeriesPoint]:
        self._raise_unavailable("fetch_macro_series")
        return []  # unreachable

    def blackout_windows(
        self,
        as_of_utc: datetime,
        currency: str | None = None,
        pre_minutes: int = 30,
        post_minutes: int = 30,
        impacts: Sequence[Literal["LOW", "MEDIUM", "HIGH"]] = ("HIGH",),
    ) -> list[CalendarBlackoutWindow]:
        self._raise_unavailable("blackout_windows")
        return []  # unreachable


class FredMacroAdapter(_FailClosedExternalMacroAdapter):
    """Federal Reserve Economic Data (FRED) API adapter for ALFRED point-in-time macro series."""

    def __init__(self, *, api_key: str | None = None, offline: bool = True) -> None:
        configured = bool(api_key)
        reason = None if configured else "FRED API key is not configured"
        super().__init__(offline=offline, configured=configured, reason=reason)
        self._has_key = bool(api_key)

    @property
    def adapter_id(self) -> str:
        return "fred_macro"


class CentralBankRateAdapter(_FailClosedExternalMacroAdapter):
    """Official central bank policy-rate feed adapter (FED/ECB/BOE/BOJ/RBA/BOC/SNB/RBNZ)."""

    def __init__(self, *, endpoint_url: str | None = None, offline: bool = True) -> None:
        configured = bool(endpoint_url)
        reason = (
            None
            if configured
            else "Central bank official rate endpoint is not configured in offline mode"
        )
        super().__init__(offline=offline, configured=configured, reason=reason)
        self.endpoint_url = endpoint_url

    @property
    def adapter_id(self) -> str:
        return "central_bank_rates"

    def capabilities(self) -> AdapterCapabilities:
        status, reason = self._status_and_reason()
        return AdapterCapabilities(
            adapter_id=self.adapter_id,
            supports_live=False,
            supports_history=True,
            supports_ticks=False,
            requires_credentials=False,
            status=status,
            reason=reason,
        )


class EconomicCalendarAdapter(_FailClosedExternalMacroAdapter):
    """Licensed external economic calendar adapter with release/revision timestamps."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        endpoint_url: str | None = None,
        offline: bool = True,
    ) -> None:
        configured = bool(api_key and endpoint_url)
        reason = (
            None
            if configured
            else "Licensed economic calendar API credentials/endpoint are not configured"
        )
        super().__init__(offline=offline, configured=configured, reason=reason)
        self.endpoint_url = endpoint_url
        self._has_key = bool(api_key)

    @property
    def adapter_id(self) -> str:
        return "economic_calendar"
