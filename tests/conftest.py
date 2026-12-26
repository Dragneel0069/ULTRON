"""Shared pytest fixtures and workspace import-origin guards for ULTRON."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar, FxRateLookup, Tick
from ultron_storage.db import StorageEngines
from ultron_universe import UniverseRegistry, default_universe

ULTRON_ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_REFERENCE_DIR = Path(r"C:\Users\lenovo\ULTRON").resolve()
M1_PACKAGES: tuple[str, ...] = (
    "ultron_common",
    "ultron_universe",
    "ultron_storage",
    "ultron_observability",
    "ultron_security",
)


class FakeMonotonicClock:
    """Deterministic monotonic clock for rate-limiter and TTL tests."""

    def __init__(self, initial: float = 1000.0) -> None:
        self._now = float(initial)

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += float(seconds)
        return self._now


class FakeUtcClock:
    """Deterministic UTC wall clock."""

    def __init__(self, initial: datetime | None = None) -> None:
        self._now = initial or datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self._now

    def advance(self, **kwargs: float) -> datetime:
        self._now = self._now + timedelta(**kwargs)
        return self._now


def assert_ultron_imports_in_workspace(extra_modules: tuple[str, ...] = ()) -> None:
    """Verify every loaded `ultron_*` module resolves inside `F:\\jk_Ultron`."""
    for name in (*M1_PACKAGES, *extra_modules):
        importlib.import_module(name)

    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("ultron_"):
            continue
        mod_file = getattr(mod, "__file__", None)
        if mod_file is None:
            continue
        resolved = Path(mod_file).resolve()
        assert not resolved.is_relative_to(FORBIDDEN_REFERENCE_DIR), (
            f"Module {mod_name} resolved inside forbidden reference repo: {resolved}"
        )
        assert resolved.is_relative_to(ULTRON_ROOT), (
            f"Module {mod_name} resolved outside workspace {ULTRON_ROOT}: {resolved}"
        )


@pytest.fixture(scope="session", autouse=True)
def verify_workspace_import_origin() -> None:
    """Session-wide guard ensuring all `ultron_*` imports resolve inside F:\\jk_Ultron."""
    assert_ultron_imports_in_workspace()


@pytest.fixture()
def fake_monotonic_clock() -> FakeMonotonicClock:
    return FakeMonotonicClock()


@pytest.fixture()
def fake_utc_clock() -> FakeUtcClock:
    return FakeUtcClock()


@pytest.fixture()
def isolated_storage(tmp_path: Path) -> Iterator[StorageEngines]:
    """Provide isolated temporary Core and Lab SQLite WAL databases with all tables created."""
    core_db = tmp_path / "ultron_core_test.db"
    lab_db = tmp_path / "ultron_lab_test.db"
    engines = StorageEngines(
        core_url=f"sqlite:///{core_db.as_posix()}",
        lab_url=f"sqlite:///{lab_db.as_posix()}",
    )
    engines.create_all_tables()
    try:
        yield engines
    finally:
        engines.dispose()


@pytest.fixture(scope="session")
def sample_universe() -> UniverseRegistry:
    """Return the validated 12-instrument Forex + Gold universe."""
    return default_universe()


@pytest.fixture()
def sample_fx_rates() -> FxRateLookup:
    """Sample consistent FX rate table for conversion tests."""
    return FxRateLookup(
        as_of_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        rates={
            "EURUSD": 1.0800,
            "GBPUSD": 1.2600,
            "USDJPY": 150.00,
            "USDCHF": 0.8800,
            "USDCAD": 1.3600,
            "AUDUSD": 0.6500,
            "NZDUSD": 0.5900,
            "XAUUSD": 2640.00,
        },
    )


@pytest.fixture()
def sample_bars() -> list[Bar]:
    """Deterministic sequence of 10 valid 1h EURUSD bars."""
    start = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    bars: list[Bar] = []
    price = 1.08500
    for idx in range(10):
        open_dt = start + timedelta(hours=idx)
        close_dt = open_dt + timedelta(hours=1)
        close_p = round(price + 0.00050 * (1 if idx % 2 == 0 else -0.5), 5)
        high_p = round(max(price, close_p) + 0.00030, 5)
        low_p = round(min(price, close_p) - 0.00025, 5)
        bars.append(
            Bar(
                symbol="EURUSD",
                timeframe=Timeframe.H1,
                open_time_utc=open_dt,
                close_time_utc=close_dt,
                open=price,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=1200.0 + idx * 10,
                spread_pips=0.9,
                feed_state=DataFeedState.FIXTURE,
                is_closed=True,
            )
        )
        price = close_p
    return bars


@pytest.fixture()
def sample_ticks() -> list[Tick]:
    """Deterministic sequence of 5 valid XAUUSD ticks."""
    start = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    return [
        Tick(
            symbol="XAUUSD",
            ts_utc=start + timedelta(seconds=i * 2),
            bid=round(2640.00 + i * 0.15, 2),
            ask=round(2640.25 + i * 0.15, 2),
            last=round(2640.12 + i * 0.15, 2),
            volume=10.0 + i,
            feed_state=DataFeedState.FIXTURE,
            source="test_fixture",
        )
        for i in range(5)
    ]
