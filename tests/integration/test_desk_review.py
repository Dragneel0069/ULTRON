import csv
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scripts.desk_review import research, review
from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar
from ultron_core.runtime import CoreRuntime
from ultron_execution.mt5_bridge.demo_history import (
    _repair_gap_rows,
    create_demo_app,
    demo_history,
)


def test_mt5_demo_read_only(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    import httpx
    from fastapi.testclient import TestClient

    from ultron_execution.mt5_bridge import demo_history as history_module

    monkeypatch.setenv("MT5_BRIDGE_URL", "https://testserver")
    monkeypatch.setenv("MT5_BRIDGE_TOKEN", "test-only")
    monkeypatch.setenv("MT5_BRIDGE_HMAC_SECRET", "test-only")
    account = SimpleNamespace(trade_mode=0, login=1, server="Demo")

    def rates(symbol, tf, start, count):
        assert (symbol, tf, start, count) == ("EURUSD", 60, 1, 500)
        return [
            dict(time=1578276000, open=1.2, high=1.3, low=1.1, close=1.2, tick_volume=20, spread=10)
        ]

    terminal = SimpleNamespace(
        ACCOUNT_TRADE_MODE_DEMO=0,
        TIMEFRAME_H1=60,
        account_info=lambda: account,
        terminal_info=lambda: SimpleNamespace(connected=True),
        symbols_get=lambda: [SimpleNamespace(
            name="EURUSD", visible=True, point=0.00001, currency_base="EUR",
            currency_profit="USD", trade_calc_mode=0,
        )],
        copy_rates_from_pos=rates,
    )
    @contextmanager
    def mock_terminal(_terminal_id=None):
        yield terminal, SimpleNamespace(terminal_id="test-demo")

    monkeypatch.setattr(history_module, "demo_terminal", mock_terminal)
    with TestClient(create_demo_app()) as client:
        monkeypatch.setattr(httpx, "post", client.post)
        bars = demo_history("EURUSD")
        assert len(bars) == 1 and bars[0].feed_state == DataFeedState.REPLAY
        assert bars[0].spread_pips == pytest.approx(1)
        assert client.post("/bridge/v1/orders").status_code == 404
        account.login = 2
        with pytest.raises(httpx.HTTPStatusError) as changed:
            demo_history("EURUSD")
        assert changed.value.response.status_code == 403
        account.login = 1
        account.trade_mode = 2
        with pytest.raises(httpx.HTTPStatusError) as refusal:
            demo_history("EURUSD")
        assert refusal.value.response.status_code == 403
        monkeypatch.setenv("MT5_BRIDGE_TOKEN", "invalid")
        with pytest.raises(httpx.HTTPStatusError) as denied:
            demo_history("EURUSD")
        assert denied.value.response.status_code == 401


def test_screen_rejects_duplicates_and_preserves_provenance():
    with Path("data/fixtures/EURUSD_1h.csv").open() as f:
        bars = [Bar.model_validate(row) for row in csv.DictReader(f)][:200]
    with pytest.raises(ValueError):
        research([bars[0], *bars], "ts_momentum")
    report = research(bars, "ts_momentum")
    assert report["source"] == "FIXTURE" and report["research_only"]
    assert report["segments"]["earlier"]["end"] <= report["segments"]["later"]["start"]


def test_paper_review_cannot_authorize(isolated_storage):
    core = CoreRuntime(storage=isolated_storage)
    core.startup()
    path = Path(isolated_storage.core_url.removeprefix("sqlite:///"))
    report = review(path, core.broker.get_account().account_id, "ts_momentum")
    assert report["production_ready"] is False
    assert "INSUFFICIENT_SAMPLE" in report["blockers"]

def _synthetic_bars(
    gap_start: datetime | None = None,
    gap_end: datetime | None = None,
) -> list[Bar]:
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    end = datetime(2026, 1, 11, 0, 0, tzinfo=UTC)
    bars: list[Bar] = []
    ts = start
    while ts < end:
        if gap_start is not None and gap_start <= ts < gap_end:
            ts = gap_end
            continue
        close = round(1.1000 + 0.0010 * math.sin((ts - start).total_seconds() / 43200), 6)
        bars.append(
            Bar(
                symbol="EURUSD",
                timeframe=Timeframe.H1,
                open_time_utc=ts,
                close_time_utc=ts + timedelta(hours=1),
                open=close,
                high=round(close + 0.0004, 6),
                low=round(close - 0.0004, 6),
                close=close,
                volume=1000.0,
                spread_pips=1.0,
                feed_state=DataFeedState.REPLAY,
            )
        )
        ts += timedelta(hours=1)
    return bars


def test_research_accepts_scheduled_weekend_open_gap():
    gap_start = datetime(2026, 1, 3, 0, 0, tzinfo=UTC)
    gap_end = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
    report = research(_synthetic_bars(gap_start, gap_end), "ts_momentum")
    assert report["data_complete"] is False
    assert len(report["gap_windows"]) == 1
    assert report["quality"]["missing_bars"] > 0
    assert report["research_only"] is True


def test_research_rejects_intraday_gap():
    gap_start = datetime(2026, 1, 7, 12, 0, tzinfo=UTC)
    gap_end = datetime(2026, 1, 7, 16, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="missing bar"):
        research(_synthetic_bars(gap_start, gap_end), "ts_momentum")


def test_scheduled_weekend_does_not_hide_single_missing_open_hour():
    bars = _synthetic_bars(
        datetime(2026, 1, 3, 0, tzinfo=UTC), datetime(2026, 1, 5, 0, tzinfo=UTC)
    )
    missing = datetime(2026, 1, 7, 12, tzinfo=UTC)
    with pytest.raises(ValueError, match="missing bar"):
        research([bar for bar in bars if bar.open_time_utc != missing], "ts_momentum")


def test_repair_gap_rows_fills_open_market_slots():
    gap_start = datetime(2026, 1, 3, 0, 0, tzinfo=UTC)
    gap_end = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
    sunday_open = gap_end - timedelta(hours=2)
    rows = [
        {"time": int((gap_start - timedelta(hours=1)).timestamp())},
        {"time": int(gap_end.timestamp())},
    ]
    missing = [
        {"time": int((sunday_open + timedelta(hours=hour)).timestamp())}
        for hour in range(2)
    ]

    class Terminal:
        def copy_rates_range(self, symbol, timeframe, start, end):
            assert start == gap_start
            assert end == gap_end
            return missing

    repaired, filled = _repair_gap_rows(
        Terminal(), "EURUSD", 60, rows, is_gold=False
    )
    assert filled is True
    assert len(repaired) == 4
    assert [int(row["time"]) for row in repaired] == sorted(
        int(row["time"]) for row in repaired
    )

def test_paper_review_counts_swap_in_pnl_and_commission_as_cost(isolated_storage, tmp_path):
    from datetime import UTC, datetime

    from ultron_storage.models import BrokerAccountORM, PositionORM

    account_id = "paper-usd-001"
    opened = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    closed = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    with isolated_storage.core_session() as session:
        session.add(
            BrokerAccountORM(
                account_id=account_id,
                adapter_name="paper",
                operating_mode="PAPER",
                account_currency="USD",
                initial_balance=100_000.0,
                balance=100_070.0,
                equity=100_070.0,
                free_margin=100_000.0,
                reconciliation_required=False,
            )
        )
        session.add(
            PositionORM(
                position_id="pos-1",
                account_id=account_id,
                strategy_id="ts_momentum",
                symbol="EURUSD",
                side="BUY",
                status="CLOSED",
                lots=1.0,
                entry_price=1.1000,
                current_price=1.1070,
                exit_price=1.1070,
                unrealized_pnl_acct=0.0,
                realized_pnl_acct=100.0,
                swap_acct=20.0,
                commission_acct=30.0,
                risk_amount_acct=100.0,
                opened_at_utc=opened,
                closed_at_utc=closed,
            )
        )
    report = review(
        Path(isolated_storage.core_url.removeprefix("sqlite:///")),
        account_id,
        "ts_momentum",
        tmp_path,
    )
    second = review(
        Path(isolated_storage.core_url.removeprefix("sqlite:///")),
        account_id,
        "ts_momentum",
        tmp_path,
    )
    assert report["paper_outcome_snapshot_sha256"] == second["paper_outcome_snapshot_sha256"]
    assert len(list(tmp_path.glob("*.json"))) == 1
    assert sum(report["by_session"].values()) == pytest.approx(70)
    attribution = report["diagnosis"]["attribution"]
    assert attribution["sample_size"] == 1
    assert attribution["net_pnl_acct"] == pytest.approx(70.0)
    assert attribution["total_cost_drag_acct"] == pytest.approx(30.0)
    assert attribution["by_symbol"] == {"EURUSD": 70.0}
