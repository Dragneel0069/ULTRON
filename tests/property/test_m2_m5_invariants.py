"""Hypothesis property-based tests for M2-M5 invariants."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from ultron_common.enums import (
    AdapterStatus,
    DataFeedState,
    OperatingMode,
    OrderSide,
    RegistryState,
    Timeframe,
    UserRole,
)
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    MacroSeriesPoint,
    MarketSnapshot,
    OrderRequest,
)
from ultron_execution import ExecutionEngine, SimulatedBroker
from ultron_intelligence import analyze_market_structure, atr, ema, rsi, select_point_in_time_macro
from ultron_risk import RiskConfig, RiskEngine, RiskPortfolioState
from ultron_security.rbac import can_transition_registry
from ultron_storage.db import StorageEngines


def _make_bars_from_closes(closes: list[float], symbol: str = "EURUSD") -> list[Bar]:
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    bars: list[Bar] = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        hi = max(o, c) + 0.0005
        lo = max(1e-5, min(o, c) - 0.0005)
        bars.append(
            Bar(
                symbol=symbol,
                timeframe=Timeframe.H1,
                open_time_utc=t0 + timedelta(hours=i),
                close_time_utc=t0 + timedelta(hours=i + 1),
                open=o,
                high=hi,
                low=lo,
                close=c,
                volume=1000.0,
                spread_pips=1.0,
                feed_state=DataFeedState.PAPER,
                is_closed=True,
            )
        )
    return bars


@given(
    symbol=st.sampled_from(["EURUSD", "USDJPY", "XAUUSD"]),
    equity=st.floats(min_value=10_000.0, max_value=500_000.0, allow_nan=False, allow_infinity=False),
    risk_pct=st.floats(min_value=0.05, max_value=0.50, allow_nan=False, allow_infinity=False),
    sl_pips=st.floats(min_value=15.0, max_value=120.0, allow_nan=False, allow_infinity=False),
    side=st.sampled_from([OrderSide.BUY, OrderSide.SELL]),
)
@settings(max_examples=80)
def test_property_position_risk_bounds_never_exceed_configured_cap(
    symbol: str,
    equity: float,
    risk_pct: float,
    sl_pips: float,
    side: OrderSide,
) -> None:
    cfg = RiskConfig()
    risk = RiskEngine(cfg)
    base_px = {"EURUSD": 1.0850, "USDJPY": 150.00, "XAUUSD": 2640.00}[symbol]
    pip = {"EURUSD": 0.0001, "USDJPY": 0.01, "XAUUSD": 0.10}[symbol]
    sl_dist = sl_pips * pip
    spread = 1.0 * pip
    bid = base_px
    ask = base_px + spread
    entry_est = ask if side == OrderSide.BUY else bid
    sl = entry_est - sl_dist if side == OrderSide.BUY else entry_est + sl_dist

    snap = MarketSnapshot(
        symbol=symbol,
        ts_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        bid=bid,
        ask=ask,
        mid=(bid + ask) * 0.5,
        spread_pips=1.0,
        last_bar_close_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        quote_age_seconds=1.0,
        bar_age_seconds=1.0,
        feed_state=DataFeedState.PAPER,
    )
    req = OrderRequest(
        client_order_id="prop-risk-ord",
        strategy_id="ts_momentum",
        symbol=symbol,
        side=side,
        stop_loss=sl,
        risk_pct=risk_pct,
        created_at_utc=snap.ts_utc,
    )
    port = RiskPortfolioState(
        equity_acct=equity,
        free_margin_acct=equity,
        operating_mode=OperatingMode.PAPER,
    )
    health = BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE)

    dec = risk.evaluate_order(
        req,
        portfolio=port,
        market_snapshot=snap,
        fx_rates={"EURUSD": 1.0850, "USDJPY": 150.00, "XAUUSD": 2640.00},
        broker_health=health,
    )
    if dec.approved:
        assert dec.estimated_risk_pct <= cfg.trade_limits.max_risk_per_trade_pct + 1e-6
        assert dec.approved_lots > 0


@given(
    feed_state=st.sampled_from([DataFeedState.OFFLINE, DataFeedState.FIXTURE, DataFeedState.DELAYED]),
    quote_age=st.floats(min_value=0.0, max_value=600.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=50)
def test_property_invalid_or_stale_data_execution_rejected(
    feed_state: DataFeedState, quote_age: float
) -> None:
    cfg = RiskConfig()
    risk = RiskEngine(cfg)
    snap = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        bid=1.0850,
        ask=1.0851,
        mid=1.08505,
        spread_pips=1.0,
        quote_age_seconds=quote_age,
        bar_age_seconds=quote_age,
        feed_state=feed_state,
    )
    req = OrderRequest(
        client_order_id="prop-stale",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        stop_loss=1.0800,
        created_at_utc=snap.ts_utc,
    )
    dec = risk.evaluate_order(
        req,
        portfolio=RiskPortfolioState(equity_acct=100_000.0, free_margin_acct=100_000.0),
        market_snapshot=snap,
        broker_health=BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE),
    )
    assert dec.approved is False


@given(
    strategy_id=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=3, max_size=20
    )
)
@settings(max_examples=40)
def test_property_disabled_strategy_order_blocked(strategy_id: str) -> None:
    risk = RiskEngine(RiskConfig())
    snap = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        bid=1.0850,
        ask=1.0851,
        mid=1.08505,
        spread_pips=1.0,
        quote_age_seconds=1.0,
        bar_age_seconds=1.0,
        feed_state=DataFeedState.PAPER,
    )
    req = OrderRequest(
        client_order_id=f"dis-{strategy_id}",
        strategy_id=strategy_id,
        symbol="EURUSD",
        side=OrderSide.BUY,
        stop_loss=1.0800,
        created_at_utc=snap.ts_utc,
    )
    port = RiskPortfolioState(
        equity_acct=100_000.0,
        free_margin_acct=100_000.0,
        disabled_strategies={strategy_id},
    )
    dec = risk.evaluate_order(
        req,
        portfolio=port,
        market_snapshot=snap,
        broker_health=BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE),
    )
    assert dec.approved is False
    assert any("STRATEGY_DISABLED" in r for r in dec.veto_reasons)


@given(
    repeats=st.integers(min_value=2, max_value=6),
    client_order_id=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=6, max_size=24
    ),
)
@settings(max_examples=25, deadline=None)
def test_property_duplicate_event_client_order_id_idempotency(
    tmp_path_factory, repeats: int, client_order_id: str
) -> None:
    db_dir = tmp_path_factory.mktemp("idem")
    storage = StorageEngines(
        core_url=f"sqlite:///{(db_dir / 'core.db').as_posix()}",
        lab_url=f"sqlite:///{(db_dir / 'lab.db').as_posix()}",
    )
    storage.create_all_tables()
    try:
        broker = SimulatedBroker()
        snap = MarketSnapshot(
            symbol="EURUSD",
            ts_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
            bid=1.0850,
            ask=1.0851,
            mid=1.08505,
            spread_pips=1.0,
            quote_age_seconds=1.0,
            bar_age_seconds=1.0,
            feed_state=DataFeedState.REPLAY,
        )
        broker.update_quote(snap)
        engine = ExecutionEngine(
            broker=broker, risk_engine=RiskEngine(RiskConfig(), storage=storage), storage=storage
        )
        req = OrderRequest(
            client_order_id=client_order_id,
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            requested_lots=0.10,
            stop_loss=1.0800,
            created_at_utc=snap.ts_utc,
        )
        first = engine.submit_order(req, market_snapshot=snap)
        assert first.idempotent_replay is False
        for _ in range(repeats - 1):
            replay = engine.submit_order(req, market_snapshot=snap)
            assert replay.idempotent_replay is True
            assert replay.order.order_id == first.order.order_id
        assert len(broker.get_positions()) == 1
    finally:
        storage.dispose()


@given(
    role=st.sampled_from([UserRole.VIEWER, UserRole.RESEARCHER]),
    current=st.sampled_from(list(RegistryState)),
    target=st.sampled_from([RegistryState.APPROVED, RegistryState.LIVE_CHAMPION]),
)
def test_property_research_to_live_isolation_enforced(
    role: UserRole, current: RegistryState, target: RegistryState
) -> None:
    """VIEWER and RESEARCHER can never approve or promote strategies to LIVE_CHAMPION."""
    assert can_transition_registry(role, current, target) is False


@given(
    prefix_closes=st.lists(
        st.floats(min_value=1.02, max_value=1.18, allow_nan=False, allow_infinity=False),
        min_size=35,
        max_size=45,
    ),
    future_closes=st.lists(
        st.floats(min_value=0.90, max_value=1.35, allow_nan=False, allow_infinity=False),
        min_size=10,
        max_size=25,
    ),
)
@settings(max_examples=40)
def test_property_zero_future_data_leakage_indicators_and_structure(
    prefix_closes: list[float], future_closes: list[float]
) -> None:
    """Appending arbitrary future bars must NEVER alter causal indicators or confirmed swings up to T."""
    full_bars = _make_bars_from_closes(prefix_closes + future_closes)
    cutoff_idx = len(prefix_closes) - 1
    prefix_bars = full_bars[: cutoff_idx + 1]

    assert ema(full_bars, 12, up_to_idx=cutoff_idx) == ema(prefix_bars, 12)
    assert rsi(full_bars, 14, up_to_idx=cutoff_idx) == rsi(prefix_bars, 14)
    assert atr(full_bars, 14, up_to_idx=cutoff_idx) == atr(prefix_bars, 14)

    ms_full = analyze_market_structure(full_bars, up_to_idx=cutoff_idx)
    ms_pref = analyze_market_structure(prefix_bars)
    assert ms_full.swings == ms_pref.swings
    assert ms_full.structure_breaks == ms_pref.structure_breaks


@given(
    cutoff_day=st.integers(min_value=1, max_value=20),
    future_val=st.floats(min_value=0.1, max_value=10.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=30)
def test_property_zero_future_revision_leakage_macro(
    cutoff_day: int, future_val: float
) -> None:
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    as_of = t0 + timedelta(days=cutoff_day)
    pts = [
        MacroSeriesPoint(
            series_id="FED_FUNDS",
            currency="USD",
            period_label="2026-11",
            release_time_utc=t0,
            available_at_utc=t0,
            revision_seq=0,
            value=4.50,
        ),
        MacroSeriesPoint(
            series_id="FED_FUNDS",
            currency="USD",
            period_label="2026-11",
            release_time_utc=t0,
            available_at_utc=as_of + timedelta(days=1),
            revision_seq=1,
            value=future_val,
        ),
    ]
    selected = select_point_in_time_macro(pts, as_of)
    assert len(selected) == 1
    assert selected[0].revision_seq == 0
    assert selected[0].value == 4.50
