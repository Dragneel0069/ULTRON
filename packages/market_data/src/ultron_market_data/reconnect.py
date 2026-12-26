"""Exponential backoff reconnection manager and explicit DataFeedState resolver."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from ultron_common.enums import AdapterStatus, DataFeedState, OperatingMode
from ultron_common.errors import FeedDegradedError
from ultron_common.time_utils import ensure_utc, now_utc


@dataclass
class ReconnectState:
    """Snapshot of reconnect backoff status."""

    adapter_id: str
    connected: bool
    consecutive_failures: int
    last_error: str | None
    last_failure_utc: datetime | None
    last_success_utc: datetime | None
    next_retry_at_utc: datetime | None
    exhausted: bool


class ReconnectManager:
    """Tracks exponential backoff delays and connection health for market data adapters."""

    def __init__(
        self,
        adapter_id: str,
        *,
        base_delay_seconds: float = 1.0,
        max_delay_seconds: float = 60.0,
        backoff_factor: float = 2.0,
        max_attempts: int | None = None,
        jitter_ratio: float = 0.0,
    ) -> None:
        if base_delay_seconds <= 0 or max_delay_seconds < base_delay_seconds:
            raise ValueError("Invalid reconnect backoff delay bounds")
        if backoff_factor < 1.0:
            raise ValueError("backoff_factor must be >= 1.0")
        if not (0.0 <= jitter_ratio <= 0.5):
            raise ValueError("jitter_ratio must be in [0.0, 0.5]")

        self.adapter_id = adapter_id
        self.base_delay_seconds = base_delay_seconds
        self.max_delay_seconds = max_delay_seconds
        self.backoff_factor = backoff_factor
        self.max_attempts = max_attempts
        self.jitter_ratio = jitter_ratio

        self._connected: bool = False
        self._consecutive_failures: int = 0
        self._last_error: str | None = None
        self._last_failure_utc: datetime | None = None
        self._last_success_utc: datetime | None = None
        self._next_retry_at_utc: datetime | None = None

    def next_delay_seconds(self, attempt_number: int | None = None) -> float:
        """Compute exponential backoff delay (seconds) for the given failure count."""
        n = self._consecutive_failures if attempt_number is None else attempt_number
        if n <= 0:
            return 0.0
        raw = min(
            self.max_delay_seconds,
            self.base_delay_seconds * (self.backoff_factor ** (n - 1)),
        )
        if self.jitter_ratio <= 0.0:
            return round(raw, 6)
        # Deterministic pseudo-jitter keyed by adapter_id and attempt count
        digest = hashlib.sha256(f"{self.adapter_id}:{n}".encode()).digest()
        unit = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF  # [0, 1]
        signed = (unit * 2.0) - 1.0  # [-1, +1]
        return round(max(0.0, raw * (1.0 + signed * self.jitter_ratio)), 6)

    def record_failure(
        self,
        error: str,
        *,
        at_utc: datetime | None = None,
    ) -> ReconnectState:
        """Record a disconnect or fetch failure and schedule next exponential backoff retry."""
        ts = ensure_utc(at_utc) if at_utc is not None else now_utc()
        self._connected = False
        self._consecutive_failures += 1
        self._last_error = error
        self._last_failure_utc = ts
        delay = self.next_delay_seconds(self._consecutive_failures)
        self._next_retry_at_utc = ts + timedelta(seconds=delay)
        return self.state()

    def record_success(self, *, at_utc: datetime | None = None) -> ReconnectState:
        """Reset backoff state on successful connection/heartbeat."""
        ts = ensure_utc(at_utc) if at_utc is not None else now_utc()
        self._connected = True
        self._consecutive_failures = 0
        self._last_error = None
        self._last_success_utc = ts
        self._next_retry_at_utc = None
        return self.state()

    def is_exhausted(self) -> bool:
        if self.max_attempts is None:
            return False
        return self._consecutive_failures >= self.max_attempts

    def can_attempt(self, *, at_utc: datetime | None = None) -> bool:
        if self.is_exhausted():
            return False
        if self._next_retry_at_utc is None:
            return True
        ts = ensure_utc(at_utc) if at_utc is not None else now_utc()
        return ts >= self._next_retry_at_utc

    def state(self) -> ReconnectState:
        return ReconnectState(
            adapter_id=self.adapter_id,
            connected=self._connected,
            consecutive_failures=self._consecutive_failures,
            last_error=self._last_error,
            last_failure_utc=self._last_failure_utc,
            last_success_utc=self._last_success_utc,
            next_retry_at_utc=self._next_retry_at_utc,
            exhausted=self.is_exhausted(),
        )


def resolve_feed_state(
    *,
    source_feed_state: DataFeedState,
    adapter_status: AdapterStatus,
    age_seconds: float = 0.0,
    delayed_threshold_seconds: float = 15.0,
    offline_threshold_seconds: float = 120.0,
) -> DataFeedState:
    """Resolve explicit DataFeedState from adapter status, provenance, and freshness.

    Never upgrades FIXTURE/REPLAY/PAPER into LIVE, and degrades LIVE -> DELAYED -> OFFLINE
    when connectivity or freshness thresholds are breached.
    """
    if adapter_status in (AdapterStatus.OFFLINE, AdapterStatus.BLOCKED):
        return DataFeedState.OFFLINE
    if source_feed_state == DataFeedState.OFFLINE:
        return DataFeedState.OFFLINE
    if source_feed_state in (DataFeedState.FIXTURE, DataFeedState.REPLAY, DataFeedState.PAPER):
        return source_feed_state
    # LIVE or DELAYED provenance
    if age_seconds > offline_threshold_seconds:
        return DataFeedState.OFFLINE
    if age_seconds > delayed_threshold_seconds or source_feed_state == DataFeedState.DELAYED:
        return DataFeedState.DELAYED
    return DataFeedState.LIVE


def validate_feed_for_mode(
    operating_mode: OperatingMode,
    feed_state: DataFeedState,
) -> None:
    """Fail-closed guard preventing FIXTURE/REPLAY/OFFLINE feeds from driving live execution."""
    if feed_state == DataFeedState.OFFLINE:
        raise FeedDegradedError(
            f"Cannot operate in mode {operating_mode.value} with OFFLINE market data"
        )
    if operating_mode in (OperatingMode.LIVE_AUTOMATIC, OperatingMode.SEMI_AUTOMATIC):
        if feed_state != DataFeedState.LIVE:
            raise FeedDegradedError(
                f"Mode {operating_mode.value} strictly requires DataFeedState.LIVE, got {feed_state.value}; "
                "never substituting fixture/replay/delayed data for live execution"
            )
    elif operating_mode == OperatingMode.HISTORICAL_REPLAY and feed_state not in (
        DataFeedState.REPLAY,
        DataFeedState.FIXTURE,
    ):
        raise FeedDegradedError(
            f"Mode HISTORICAL_REPLAY expects REPLAY or FIXTURE data, got {feed_state.value}"
        )
