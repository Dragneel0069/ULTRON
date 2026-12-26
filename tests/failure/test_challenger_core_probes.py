"""Adversarial Gate 2 Challenger regression probes for Core, Universe, AI, Risk & Execution."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from ultron_ai import AgentContext, TokenBudget
from ultron_common.enums import (
    AdapterStatus,
    DataFeedState,
    OrderSide,
    OrderType,
    Timeframe,
)
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    MarketSnapshot,
    OrderRequest,
    PositionRecord,
)
from ultron_market_data import LocalCalendarAndMacroAdapter
from ultron_risk import RiskConfig, RiskEngine, RiskPortfolioState
from ultron_strategies import StrategyMarketContext


def _make_bars(
    symbol: str = "EURUSD",
    n: int = 40,
    base_price: float = 1.1000,
    step: float = 0.0005,
) -> list[Bar]:
    t0 = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
    bars: list[Bar] = []
    for i in range(n):
        o = base_price + i * step
        c = o + step * 0.8
        h = max(o, c) + abs(step) * 0.6 + 0.0005
        lo = min(o, c) - abs(step) * 0.4 - 0.0005
        bars.append(
            Bar(
                symbol=symbol,
                timeframe=Timeframe.H1,
                open_time_utc=t0 + timedelta(hours=i),
                close_time_utc=t0 + timedelta(hours=i + 1),
                open=round(o, 5),
                high=round(h, 5),
                low=round(lo, 5),
                close=round(c, 5),
                volume=1000.0,
                spread_pips=1.0,
                feed_state=DataFeedState.PAPER,
                is_closed=True,
            )
        )
    return bars


def test_pit_macro_series_orders_by_release_time_not_revision_available_at() -> None:
    """Revising an older macro period later must not overwrite the latest period at index [-1]."""
    macro_points = [
        MacroSeriesPoint(
            series_id="US_REAL_YIELD",
            currency="USD",
            period_label="2025-11",
            release_time_utc=datetime(2025, 12, 1, tzinfo=UTC),
            available_at_utc=datetime(2025, 12, 1, tzinfo=UTC),
            revision_seq=0,
            value=1.50,
            previous=1.40,
        ),
        MacroSeriesPoint(
            series_id="US_REAL_YIELD",
            currency="USD",
            period_label="2025-12",
            release_time_utc=datetime(2026, 1, 5, tzinfo=UTC),
            available_at_utc=datetime(2026, 1, 5, tzinfo=UTC),
            revision_seq=0,
            value=2.10,
            previous=1.50,
        ),
        MacroSeriesPoint(
            series_id="US_REAL_YIELD",
            currency="USD",
            period_label="2025-11",
            release_time_utc=datetime(2025, 12, 1, tzinfo=UTC),
            available_at_utc=datetime(2026, 1, 15, tzinfo=UTC),
            revision_seq=1,
            value=1.60,
            previous=1.40,
        ),
    ]
    as_of = datetime(2026, 1, 20, tzinfo=UTC)

    sctx = StrategyMarketContext(
        symbol="XAUUSD",
        timeframe=Timeframe.H1,
        as_of_utc=as_of,
        bars=_make_bars("XAUUSD", n=40, base_price=2600.0, step=-2.0),
        macro_series=macro_points,
    )
    strat_pit = sctx.pit_macro_series()
    assert strat_pit[-1].period_label == "2025-12"
    assert strat_pit[-1].value == 2.10

    actx = AgentContext(
        run_id="pit-macro-order",
        symbol="XAUUSD",
        as_of_utc=as_of,
        macro_series=macro_points,
    )
    ai_pit = actx.pit_macro()
    assert ai_pit[-1].period_label == "2025-12"
    assert ai_pit[-1].value == 2.10


def test_pit_calendar_rejects_future_revisions_even_when_actual_is_none() -> None:
    """Future calendar revisions with actual=None must not leak before available_at_utc."""
    events = [
        EconomicCalendarEvent(
            event_id="EV_FCST",
            currency="USD",
            title="CPI Preview",
            impact="HIGH",
            release_time_utc=datetime(2026, 1, 21, 13, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 1, 18, 0, 0, tzinfo=UTC),
            revision_seq=0,
            actual=None,
            forecast=2.5,
        ),
        EconomicCalendarEvent(
            event_id="EV_FCST",
            currency="USD",
            title="CPI Preview",
            impact="HIGH",
            release_time_utc=datetime(2026, 1, 21, 13, 30, tzinfo=UTC),
            available_at_utc=datetime(2026, 1, 20, 12, 0, tzinfo=UTC),
            revision_seq=1,
            actual=None,
            forecast=9.9,
        ),
    ]
    as_of = datetime(2026, 1, 19, 0, 0, tzinfo=UTC)

    sctx = StrategyMarketContext(
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=as_of,
        calendar_events=events,
    )
    strat_cal = sctx.pit_calendar_events()
    assert len(strat_cal) == 1
    assert strat_cal[0].forecast == 2.5

    actx = AgentContext(
        run_id="pit-cal-leak",
        symbol="EURUSD",
        as_of_utc=as_of,
        calendar_events=events,
    )
    ai_cal = actx.pit_calendar()
    assert len(ai_cal) == 1
    assert ai_cal[0].forecast == 2.5


def test_blackout_windows_do_not_leak_future_impact_upgrades(tmp_path: Path) -> None:
    """An event upgraded from LOW to HIGH in a future revision must not trigger blackout early."""
    cal_csv = tmp_path / "cal.csv"
    mac_csv = tmp_path / "mac.csv"
    cal_csv.write_text(
        "event_id,currency,title,impact,period_label,release_time_utc,available_at_utc,"
        "revision_seq,actual,forecast,previous,revised_previous,source\n"
        "E_UPG,USD,Minor Event,LOW,2026-01,2026-01-12T14:00:00Z,2026-01-01T00:00:00Z,0,,1.0,1.0,,cal\n"
        "E_UPG,USD,Minor Event,HIGH,2026-01,2026-01-12T14:00:00Z,2026-01-12T14:05:00Z,1,2.0,1.0,1.0,,cal\n",
        encoding="utf-8",
    )
    mac_csv.write_text(
        "series_id,currency,period_label,release_time_utc,available_at_utc,"
        "revision_seq,value,previous,revised_previous,unit,source\n",
        encoding="utf-8",
    )
    adapter = LocalCalendarAndMacroAdapter(cal_csv, mac_csv)
    windows = adapter.blackout_windows(
        datetime(2026, 1, 12, 13, 50, tzinfo=UTC),
        currency="USD",
        impacts=("HIGH",),
    )
    assert windows == []


def test_risk_prohibited_averaging_down_cannot_be_bypassed_by_noncanonical_symbol() -> None:
    """Non-canonical symbol formats like 'EUR/USD' must not bypass averaging-down/grid checks."""
    t0 = datetime(2026, 1, 7, 14, 0, tzinfo=UTC)
    cfg = RiskConfig()
    cfg.portfolio_limits.max_positions_per_symbol = 3
    risk = RiskEngine(config=cfg)

    losing_pos = PositionRecord(
        position_id="pos-loss-1",
        account_id="paper_default",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        lots=0.10,
        entry_price=1.1050,
        current_price=1.1000,
        stop_loss=1.0950,
        unrealized_pnl_acct=-50.0,
        risk_amount_acct=100.0,
        opened_at_utc=t0 - timedelta(hours=1),
    )
    snap = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=t0,
        bid=1.1000,
        ask=1.1001,
        mid=1.10005,
        spread_pips=1.0,
        quote_age_seconds=1.0,
        bar_age_seconds=5.0,
        feed_state=DataFeedState.PAPER,
    )
    decision = risk.evaluate_order(
        OrderRequest(
            client_order_id="avg-down-slash-1",
            strategy_id="ts_momentum",
            symbol="EUR/USD",
            side=OrderSide.BUY,
            stop_loss=1.0950,
            requested_lots=0.10,
            created_at_utc=t0,
        ),
        portfolio=RiskPortfolioState(
            equity_acct=100_000.0,
            free_margin_acct=90_000.0,
            open_positions=[losing_pos],
        ),
        market_snapshot=snap,
        broker_health=BrokerHealthState(
            adapter_id="paper", connected=True, status=AdapterStatus.ONLINE
        ),
        as_of_utc=t0,
    )
    assert not decision.approved
    assert any("PROHIBITED_AVERAGING_DOWN" in r for r in decision.veto_reasons)


def test_risk_market_order_must_size_against_live_quote_not_stale_entry_price() -> None:
    """MARKET orders with stale request.entry_price must not breach max_risk_per_trade_pct at fill."""
    t0 = datetime(2026, 1, 7, 14, 0, tzinfo=UTC)
    risk = RiskEngine(RiskConfig())  # default max_risk_per_trade_pct = 0.50%
    snap = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=t0,
        bid=1.1000,
        ask=1.1001,
        mid=1.10005,
        spread_pips=1.0,
        quote_age_seconds=1.0,
        bar_age_seconds=5.0,
        feed_state=DataFeedState.PAPER,
    )
    decision = risk.evaluate_order(
        OrderRequest(
            client_order_id="stale-market-entry-1",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            entry_price=1.0955,  # 5 pips above SL vs actual ask 1.1001 (51 pips above SL)
            stop_loss=1.0950,
            created_at_utc=t0,
        ),
        portfolio=RiskPortfolioState(equity_acct=100_000.0, free_margin_acct=100_000.0),
        market_snapshot=snap,
        broker_health=BrokerHealthState(
            adapter_id="paper", connected=True, status=AdapterStatus.ONLINE
        ),
        as_of_utc=t0,
    )
    if decision.approved:
        actual_fill_risk_acct = decision.approved_lots * ((1.1001 - 1.0950) / 0.00001) * 1.0
        assert actual_fill_risk_acct <= 500.0 + 1e-6


def test_token_budget_stops_once_daily_usd_cost_limit_reached() -> None:
    """Once daily_cost_usd reaches max_daily_cost_usd (> 0), check_allowance must return False."""
    budget = TokenBudget(
        max_tokens_per_run=10_000,
        max_daily_tokens=50_000,
        max_daily_cost_usd=0.01,
    )
    budget.record("run-1", prompt_tokens=10, completion_tokens=10, cost_usd=0.01)
    assert budget.check_allowance("run-1", 10) is False
