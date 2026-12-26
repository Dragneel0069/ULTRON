"""Integration tests across M2-M5: Replay, Intelligence, AI, Strategies, Risk, Execution, Lab."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from ultron_ai import (
    AgentContext,
    build_ai_evidence_records,
    build_ai_run_record,
    run_multi_agent_analysis,
)
from ultron_backtest import EventDrivenSimulator
from ultron_common.enums import (
    DataFeedState,
    OperatingMode,
    OrderSide,
    OrderStatus,
    OrderType,
    SignalAction,
    SignalStatus,
    Timeframe,
    UserRole,
)
from ultron_common.schemas import BacktestAssumptions, OrderRequest
from ultron_execution import (
    BrokerOrderResponse,
    ExecutionEngine,
    PaperBroker,
    SimulatedBroker,
)
from ultron_intelligence import (
    RegimeClassifier,
    analyze_market_structure,
    compute_indicator_snapshot,
)
from ultron_market_data import DeterministicReplayEngine, LocalCalendarAndMacroAdapter
from ultron_risk import RiskConfig, RiskEngine
from ultron_storage import (
    AiEvidenceORM,
    AiRunORM,
    BrokerAccountORM,
    FillORM,
    OrderEventORM,
    OrderORM,
    PositionORM,
    RiskDecisionORM,
    SignalORM,
    StorageEngines,
)
from ultron_strategies import (
    SignalArbitrator,
    StrategyMarketContext,
    TsMomentumStrategy,
    build_candidate_strategy_registry,
)


def test_end_to_end_replay_intelligence_strategy_risk_execution_db_persistence(
    isolated_storage: StorageEngines,
) -> None:
    replay = DeterministicReplayEngine.from_directory(
        Path("data/replay"), symbols=["EURUSD", "XAUUSD"], timeframes=[Timeframe.H1]
    )
    # Advance replay 80 steps so indicators and strategies have full warmup
    for _ in range(80):
        frame = replay.step()
        assert frame is not None

    eur_bars = replay.visible_bars("EURUSD", Timeframe.H1)
    assert len(eur_bars) >= 50
    snap = replay.to_market_snapshot("EURUSD", Timeframe.H1)

    ind = compute_indicator_snapshot(eur_bars)
    ms = analyze_market_structure(eur_bars)
    reg = RegimeClassifier().classify(eur_bars, snapshot=snap)

    # Evaluate all 10 candidate strategies and arbitrate
    registry = build_candidate_strategy_registry()
    cal_macro = LocalCalendarAndMacroAdapter(
        "data/fixtures/economic_calendar.csv", "data/fixtures/macro_series.csv"
    )
    macro_pts = cal_macro.fetch_macro_series(as_of_utc=snap.ts_utc)
    ctx = StrategyMarketContext(
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=snap.ts_utc,
        bars=eur_bars,
        regime=reg,
        indicators=ind.model_dump(),
        market_structure=ms.model_dump(),
        macro_series=macro_pts,
    )
    signals = [strat.evaluate(ctx) for strat in registry.values()]
    arb_res = SignalArbitrator().arbitrate(signals)
    resolved = arb_res.outcomes_by_symbol["EURUSD"].resolved_signal

    # Persist resolved signal into Core DB
    with isolated_storage.core_session() as s:
        s.add(
            SignalORM(
                signal_id=resolved.signal_id,
                strategy_id=resolved.strategy_id,
                strategy_version=resolved.strategy_version,
                symbol=resolved.symbol,
                timeframe=resolved.timeframe.value,
                ts_utc=resolved.ts_utc,
                action=resolved.action.value,
                status=resolved.status.value,
                entry_price=resolved.entry_price,
                stop_loss=resolved.stop_loss,
                take_profit=resolved.take_profit,
                confidence=resolved.confidence,
                regime=resolved.regime.value,
                reason=resolved.reason,
                signal_fingerprint=resolved.signal_fingerprint,
                metadata_json=resolved.metadata,
            )
        )

    # Submit an order via ExecutionEngine -> RiskEngine -> SimulatedBroker
    broker = SimulatedBroker(operating_mode=OperatingMode.HISTORICAL_REPLAY)
    broker.update_quote(snap)
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    exec_engine = ExecutionEngine(broker=broker, risk_engine=risk, storage=isolated_storage)

    sl_px = round(snap.ask - 0.0030, 5)
    tp_px = round(snap.ask + 0.0060, 5)
    req = OrderRequest(
        client_order_id="int-ord-1",
        signal_id=resolved.signal_id,
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        stop_loss=sl_px,
        take_profit=tp_px,
        created_at_utc=snap.ts_utc,
    )
    exec_res = exec_engine.submit_order(req, market_snapshot=snap)
    assert exec_res.risk_decision is not None
    assert exec_res.risk_decision.approved is True
    assert exec_res.order.status == OrderStatus.FILLED
    assert len(exec_res.fills) == 1

    with isolated_storage.core_session() as s:
        assert s.get(OrderORM, exec_res.order.order_id) is not None
        assert len(s.scalars(select(OrderEventORM)).all()) >= 4
        assert len(s.scalars(select(FillORM)).all()) == 1
        assert len(s.scalars(select(PositionORM)).all()) == 1
        assert len(s.scalars(select(RiskDecisionORM)).all()) == 1


def test_crash_recovery_and_reconcile_service_unlock_flow(
    isolated_storage: StorageEngines,
) -> None:
    broker = PaperBroker(storage=isolated_storage, account_id="paper-recov")
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    engine = ExecutionEngine(broker=broker, risk_engine=risk, storage=isolated_storage)

    ts = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    # Seed 1 unsent PERSISTED_INTENT and 1 ambiguous UNKNOWN_OUTCOME directly in DB (simulating crash)
    with isolated_storage.core_session() as s:
        s.add(
            OrderORM(
                order_id="ord-unsent",
                client_order_id="cid-unsent",
                account_id="paper-recov",
                strategy_id="ts_momentum",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                status=OrderStatus.PERSISTED_INTENT.value,
                requested_lots=0.10,
                stop_loss=1.0800,
                created_at_utc=ts,
                updated_at_utc=ts,
            )
        )
        s.add(
            OrderORM(
                order_id="ord-unknown",
                client_order_id="cid-unknown",
                account_id="paper-recov",
                strategy_id="ts_momentum",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                status=OrderStatus.UNKNOWN_OUTCOME.value,
                requested_lots=0.10,
                stop_loss=1.0800,
                created_at_utc=ts,
                updated_at_utc=ts,
            )
        )

    report = engine.recover_on_startup(account_id="paper-recov")
    assert "ord-unsent" in report.cancelled_unsent_ids
    assert "ord-unknown" in report.reconciliation_required_ids
    assert report.freeze_active is True

    # While frozen, new orders are vetoed with RECONCILIATION_FREEZE
    from ultron_common.schemas import MarketSnapshot

    snap = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=ts,
        bid=1.0850,
        ask=1.0851,
        mid=1.08505,
        spread_pips=1.0,
        feed_state=DataFeedState.PAPER,
    )
    frozen_res = engine.submit_order(
        OrderRequest(
            client_order_id="cid-blocked-while-frozen",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=ts,
        ),
        market_snapshot=snap,
    )
    assert frozen_res.order.status == OrderStatus.RISK_REJECTED
    assert "RECONCILIATION_FREEZE" in frozen_res.order.reason

    # Reconcile via ReconcileService using matched broker record -> unfreezes account
    reconciled = engine.reconcile_service.reconcile_order(
        "ord-unknown",
        actor="operator_1",
        actor_role=UserRole.OPERATOR,
        rationale="Confirmed cancelled at broker",
        broker_response=BrokerOrderResponse(
            client_order_id="cid-unknown",
            broker_order_id="P-99",
            status=OrderStatus.CANCELLED,
            message="Broker confirmed cancel",
        ),
    )
    assert reconciled.status == OrderStatus.CANCELLED
    with isolated_storage.core_session() as s:
        acct = s.get(BrokerAccountORM, "paper-recov")
        assert acct is not None and acct.reconciliation_required is False

    # New order now succeeds
    broker.update_quote(snap)
    unfrozen_res = engine.submit_order(
        OrderRequest(
            client_order_id="cid-after-reconcile",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1.0800,
            created_at_utc=ts,
        ),
        market_snapshot=snap,
    )
    assert unfrozen_res.order.status == OrderStatus.FILLED


def test_ai_17_agent_persistence_and_backtest_with_candidate_strategy(
    isolated_storage: StorageEngines,
) -> None:
    replay = DeterministicReplayEngine.from_directory(
        Path("data/replay"), symbols=["EURUSD"], timeframes=[Timeframe.H1]
    )
    for _ in range(90):
        replay.step()
    bars = replay.visible_bars("EURUSD", Timeframe.H1)

    # Persist AI workflow reports and evidence into Core DB
    ctx = AgentContext(
        run_id="ai-int-run",
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=bars[-1].close_time_utc,
        bars=bars,
    )
    wf_res, store, reports = run_multi_agent_analysis(ctx)
    assert wf_res.completed is True

    with isolated_storage.core_session() as s:
        seen_ev_ids: set[str] = set()
        pending_ev: list[dict] = []
        for aid, rep in reports.items():
            row_data = build_ai_run_record(rep)
            row_data["run_id"] = f"{rep.run_id}:{aid}"
            s.add(AiRunORM(**row_data))
            for ev_row in build_ai_evidence_records(store, rep.evidence_ids):
                ev_pk = f"{aid}:{ev_row['evidence_id']}"
                if ev_pk not in seen_ev_ids:
                    seen_ev_ids.add(ev_pk)
                    ev_row["evidence_id"] = ev_pk
                    ev_row["run_id"] = row_data["run_id"]
                    pending_ev.append(ev_row)
        s.flush()
        for ev_row in pending_ev:
            s.add(AiEvidenceORM(**ev_row))

    with isolated_storage.core_session() as s:
        assert len(s.scalars(select(AiRunORM)).all()) == 17
        assert len(s.scalars(select(AiEvidenceORM)).all()) >= 17

    # Integrate TsMomentumStrategy into EventDrivenSimulator
    ts_strat = TsMomentumStrategy()

    class _Adapter:
        strategy_id = ts_strat.strategy_id

        def evaluate(self, symbol, timeframe, bars_history, context=None):
            sig = ts_strat.evaluate(
                StrategyMarketContext(
                    symbol=symbol,
                    timeframe=timeframe,
                    as_of_utc=bars_history[-1].close_time_utc,
                    bars=bars_history,
                )
            )
            if sig.status == SignalStatus.ACTIVE and sig.action in (
                SignalAction.BUY,
                SignalAction.SELL,
            ):
                return sig
            return None

    sim = EventDrivenSimulator()
    bt_res = sim.run_single(
        _Adapter(),
        bars,
        "EURUSD",
        Timeframe.H1,
        assumptions=BacktestAssumptions(initial_capital_acct=100_000.0),
    )
    assert bt_res.metadata["zero_lookahead_verified"] is True
    assert len(bt_res.equity_curve) == len(bars)
