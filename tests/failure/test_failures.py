"""Failure-scenario and resilience tests across M1-M5."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ultron_ai import (
    AgentContext,
    CircuitBreaker,
    LLMGateway,
    LLMGatewayError,
    LLMRequest,
    LLMTransientError,
    run_multi_agent_analysis,
)
from ultron_backtest import EventDrivenSimulator
from ultron_common.enums import (
    AdapterStatus,
    DataFeedState,
    MarketRegime,
    MarketSession,
    OrderSide,
    OrderStatus,
    Timeframe,
    UserRole,
)
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    MarketSnapshot,
    OrderRequest,
    VolatilityState,
)
from ultron_common.time_utils import classify_market_session, to_display_tz
from ultron_execution import (
    ExecutionEngine,
    SimulatedBroker,
)
from ultron_execution.adapters.oanda import OandaBrokerAdapter
from ultron_intelligence import RegimeClassifier
from ultron_market_data import MarketDataQualityAuditor
from ultron_risk import KillSwitchManager, RiskConfig, RiskEngine, RiskPortfolioState
from ultron_storage.db import StorageEngines
from ultron_strategies import ApprovedManifestLoader


def _snap(
    *,
    feed_state: DataFeedState = DataFeedState.PAPER,
    spread_pips: float = 1.0,
    quote_age: float = 1.0,
    bar_age: float = 1.0,
) -> MarketSnapshot:
    ts = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    return MarketSnapshot(
        symbol="EURUSD",
        ts_utc=ts,
        bid=1.0850,
        ask=round(1.0850 + spread_pips * 0.0001, 5),
        mid=1.08505,
        spread_pips=spread_pips,
        last_bar_close_utc=ts,
        quote_age_seconds=quote_age,
        bar_age_seconds=bar_age,
        feed_state=feed_state,
    )


def test_failure_broker_disconnect_blocks_orders(isolated_storage: StorageEngines) -> None:
    broker = SimulatedBroker(connected=False)
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    engine = ExecutionEngine(broker=broker, risk_engine=risk, storage=isolated_storage)

    res = engine.submit_order(
        OrderRequest(
            client_order_id="fail-disc-1",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        ),
        market_snapshot=_snap(feed_state=DataFeedState.REPLAY),
    )
    assert res.order.status == OrderStatus.RISK_REJECTED
    assert "BROKER_DISCONNECTED" in res.order.reason


def test_failure_stale_missing_duplicate_non_monotonic_candles() -> None:
    t0 = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    bars = [
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=t0 + timedelta(hours=i),
            close_time_utc=t0 + timedelta(hours=i + 1),
            open=1.085,
            high=1.086,
            low=1.084,
            close=1.0855,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        )
        for i in range(6)
    ]

    # Duplicate/non-monotonic timestamp rejected by EventDrivenSimulator
    dup_bars = [*bars[:3], bars[2], *bars[3:]]
    sim = EventDrivenSimulator()
    with pytest.raises(LookaheadViolationError):
        sim.run_single(lambda s, t, h, c: None, dup_bars, "EURUSD", Timeframe.H1)

    # Quality auditor flags missing + duplicate + stale
    gapped = [bars[0], bars[2], bars[2], bars[4]]
    rep = MarketDataQualityAuditor().audit_bars(
        gapped,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=bars[4].close_time_utc + timedelta(seconds=900),
        max_stale_seconds=60.0,
    )
    assert rep.passed is False
    assert rep.missing_bars >= 2
    assert rep.duplicate_bars == 1
    assert rep.stale_seconds == pytest.approx(900.0)

    # Stale snapshot rejected by RiskEngine
    risk = RiskEngine(RiskConfig())
    dec = risk.evaluate_order(
        OrderRequest(
            client_order_id="fail-stale",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=t0,
        ),
        portfolio=RiskPortfolioState(equity_acct=100_000.0, free_margin_acct=100_000.0),
        market_snapshot=_snap(quote_age=45.0, bar_age=300.0),
        broker_health=BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE),
    )
    assert dec.approved is False
    assert any("STALE_QUOTE" in r for r in dec.veto_reasons)
    assert any("STALE_BAR" in r for r in dec.veto_reasons)


def test_failure_timeouts_and_malformed_api_responses(tmp_path: Path) -> None:
    # 1. LLM timeout -> transient error -> circuit breaker -> deterministic fallback
    class _TimeoutProvider:
        provider_name = "timeout_llm"
        provider_mode = "remote"
        status = AdapterStatus.ONLINE

        def complete(self, request: LLMRequest):
            raise LLMTransientError("Read timed out after 20s")

    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_seconds=60.0)
    gw = LLMGateway(provider=_TimeoutProvider(), circuit_breaker=cb, max_retries=0)
    req = LLMRequest(
        agent_id="SentimentNewsAnalyst",
        run_id="r-to",
        prompt_version="1.0",
        system_prompt="sys",
        user_payload={"deterministic_summary": "Fallback ok"},
    )
    resp, parsed = gw.invoke_structured(req)
    assert resp.fallback_used is True
    assert cb.state == "OPEN"
    assert parsed is not None

    # 2. Malformed LLM JSON when fallback disabled raises LLMGatewayError
    class _BadJsonProvider:
        provider_name = "bad_json"
        provider_mode = "remote"
        status = AdapterStatus.ONLINE

        def complete(self, request: LLMRequest):
            from ultron_ai.gateway import LLMResponse

            return LLMResponse(
                provider_name="bad_json",
                provider_mode="remote",
                model="m",
                status=AdapterStatus.ONLINE,
                raw_text="not-json{{{",
                parsed_json={},
            )

    gw_strict = LLMGateway(provider=_BadJsonProvider(), fallback_to_deterministic=False, max_retries=0)
    with pytest.raises(LLMGatewayError):
        gw_strict.invoke_structured(req)

    # 3. Malformed OANDA response returns UNKNOWN_OUTCOME (never silent success)
    oanda = OandaBrokerAdapter(
        api_token="tok",
        account_id="acct",
        http_transport=lambda m, u, h, p: {"unexpected": "garbage"},
    )
    o_resp = oanda.submit_order(
        OrderRequest(
            client_order_id="mal-oanda",
            strategy_id="s",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.08,
            created_at_utc=datetime(2026, 12, 18, tzinfo=UTC),
        ),
        "mal-oanda",
    )
    assert o_resp.status == OrderStatus.UNKNOWN_OUTCOME

    # 4. Corrupt manifest JSON handled truthfully with zero approved count
    bad_idx = tmp_path / "corrupt_manifest.json"
    bad_idx.write_text("{corrupt json", encoding="utf-8")
    man = ApprovedManifestLoader(bad_idx).load()
    assert man.approved_count == 0
    assert man.integrity_errors


def test_failure_db_interruption_kill_switch_fails_closed(
    isolated_storage: StorageEngines,
) -> None:
    ks = KillSwitchManager(storage=isolated_storage)
    assert ks.is_active() is False

    # Simulate DB interruption during kill-switch read -> must FAIL CLOSED (is_active() == True)
    def _broken_session():
        raise RuntimeError("SQLite disk I/O error")

    isolated_storage.core_session = _broken_session  # type: ignore[method-assign]
    assert ks.is_active() is True


def test_failure_ai_provider_failure_never_disables_risk_controls(
    isolated_storage: StorageEngines,
) -> None:
    class _BrokenAIProvider:
        provider_name = "broken"
        provider_mode = "remote"
        status = AdapterStatus.ONLINE

        def complete(self, request: LLMRequest):
            raise RuntimeError("AI provider crashed")

    gw = LLMGateway(provider=_BrokenAIProvider(), max_retries=0, fallback_to_deterministic=True)
    ctx = AgentContext(run_id="ai-fail", symbol="EURUSD", timeframe=Timeframe.H1)
    wf_res, _store, reports = run_multi_agent_analysis(ctx, gateway=gw)
    assert wf_res.completed is True
    assert len(reports) == 17

    # RiskEngine remains completely independent and still vetoes bad orders (e.g. wide spread)
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    dec = risk.evaluate_order(
        OrderRequest(
            client_order_id="risk-after-ai-fail",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        ),
        portfolio=RiskPortfolioState(equity_acct=100_000.0, free_margin_acct=100_000.0),
        market_snapshot=_snap(spread_pips=12.0),
        broker_health=BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE),
    )
    assert dec.approved is False
    assert any("SPREAD_TOO_WIDE" in r for r in dec.veto_reasons)


def test_failure_excessive_spread_and_abnormal_volatility_vetoed() -> None:
    t0 = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    bars = [
        Bar(
            symbol="XAUUSD",
            timeframe=Timeframe.H1,
            open_time_utc=t0 + timedelta(hours=i),
            close_time_utc=t0 + timedelta(hours=i + 1),
            open=2640.0,
            high=2642.0 if i < 19 else 2695.0,
            low=2638.0 if i < 19 else 2625.0,
            close=2641.0,
            spread_pips=2.0 if i < 19 else 20.0,
            feed_state=DataFeedState.PAPER,
            is_closed=True,
        )
        for i in range(20)
    ]
    reg = RegimeClassifier().classify(bars)
    assert reg.is_no_trade is True
    assert reg.selected_regime == MarketRegime.NO_TRADE

    risk = RiskEngine(RiskConfig())
    vol = VolatilityState(
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=t0,
        atr=0.0010,
        current_bar_range=0.0060,
        spread_atr_ratio=0.50,
        is_abnormal_volatility=True,
    )
    dec = risk.evaluate_order(
        OrderRequest(
            client_order_id="fail-vol",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=t0,
        ),
        portfolio=RiskPortfolioState(equity_acct=100_000.0, free_margin_acct=100_000.0),
        market_snapshot=_snap(spread_pips=6.0),
        volatility_state=vol,
        broker_health=BrokerHealthState(adapter_id="paper", connected=True, status=AdapterStatus.ONLINE),
    )
    assert dec.approved is False
    assert any("ABNORMAL_VOLATILITY" in r for r in dec.veto_reasons)
    assert any("SPREAD_ATR_RATIO_EXCEEDED" in r for r in dec.veto_reasons)


def test_failure_unknown_order_outcome_triggers_freeze_no_blind_retry_and_reconciles(
    isolated_storage: StorageEngines,
) -> None:
    class _CrashOnSubmitBroker(SimulatedBroker):
        def __init__(self) -> None:
            super().__init__()
            self.submit_calls = 0

        def submit_order(self, order, idempotency_key, *, approved_lots=None):
            self.submit_calls += 1
            raise ConnectionResetError("Socket reset mid-order")

    broker = _CrashOnSubmitBroker()
    snap = _snap(feed_state=DataFeedState.REPLAY)
    broker.update_quote(snap)
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    engine = ExecutionEngine(broker=broker, risk_engine=risk, storage=isolated_storage)

    res = engine.submit_order(
        OrderRequest(
            client_order_id="fail-unknown-1",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=snap.ts_utc,
        ),
        market_snapshot=snap,
    )
    assert broker.submit_calls == 1  # NO blind retry!
    assert res.order.status == OrderStatus.RECONCILIATION_REQUIRED
    assert res.reconciliation_freeze_triggered is True

    # Subsequent order blocked while frozen
    blocked = engine.submit_order(
        OrderRequest(
            client_order_id="fail-unknown-2",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=snap.ts_utc,
        ),
        market_snapshot=snap,
    )
    assert blocked.order.status == OrderStatus.RISK_REJECTED
    assert "RECONCILIATION_FREEZE" in blocked.order.reason

    # ADMIN manual reconcile lifts freeze
    resolved = engine.reconcile_service.reconcile_order(
        res.order.order_id,
        actor="admin_1",
        actor_role=UserRole.ADMIN,
        rationale="Verified broker never received order",
        manual_target_status=OrderStatus.CANCELLED,
    )
    assert resolved.status == OrderStatus.CANCELLED


def test_failure_clock_dst_spring_forward_and_session_shift() -> None:
    # Before US DST (2026-03-04 13:30 UTC): NY is 08:30 EST, London is 13:30 GMT -> OVERLAP_LDN_NY
    winter_overlap = datetime(2026, 3, 4, 13, 30, tzinfo=UTC)
    assert classify_market_session(winter_overlap) == MarketSession.OVERLAP_LDN_NY

    # During US DST / UK pre-DST gap (2026-03-18 12:30 UTC): NY is 08:30 EDT, London is 12:30 GMT -> OVERLAP_LDN_NY
    gap_overlap = datetime(2026, 3, 18, 12, 30, tzinfo=UTC)
    assert classify_market_session(gap_overlap) == MarketSession.OVERLAP_LDN_NY

    # Asia/Kolkata never observes DST (+05:30 year-round)
    assert to_display_tz(winter_overlap, "Asia/Kolkata").utcoffset() == timedelta(hours=5, minutes=30)
    assert to_display_tz(gap_overlap, "Asia/Kolkata").utcoffset() == timedelta(hours=5, minutes=30)
