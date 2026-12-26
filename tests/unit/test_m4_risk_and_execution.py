"""Unit tests for M4: ultron_risk and ultron_execution (including isolated adapters & MT5 bridge)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import ultron_execution
from ultron_common.enums import (
    AdapterStatus,
    DataFeedState,
    OperatingMode,
    OrderSide,
    OrderStatus,
    OrderType,
    Timeframe,
    UserRole,
)
from ultron_common.errors import RiskVetoError, StateTransitionError
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    MarketSnapshot,
    OrderRequest,
    PositionRecord,
)
from ultron_execution import (
    ExecutionEngine,
    OrderStateMachine,
    PaperBroker,
    SimulatedBroker,
)
from ultron_execution.adapters.mt5 import MT5BrokerAdapter
from ultron_execution.adapters.oanda import OandaBrokerAdapter
from ultron_execution.mt5_bridge.bridge_server import MT5BridgeService, create_bridge_app
from ultron_execution.mt5_bridge.protocol import (
    BRIDGE_HEARTBEAT_TTL_SECONDS,
    BridgeAccountResponse,
    BridgeOrderRequest,
    BridgeOrderResponse,
    BridgePositionResponse,
    BridgeSymbolResponse,
    compute_hmac_signature,
    verify_hmac_signature,
)
from ultron_risk import (
    KillSwitchManager,
    OrderModificationRequest,
    RiskConfig,
    RiskEngine,
    RiskLimitMutationAttempt,
    RiskPortfolioState,
    compute_position_size,
)
from ultron_storage.db import StorageEngines
from ultron_universe import UniverseRegistry


def _snap(
    symbol: str = "EURUSD",
    bid: float = 1.0850,
    spread_pips: float = 1.0,
    pip_size: float = 0.0001,
    feed_state: DataFeedState = DataFeedState.PAPER,
    quote_age: float = 1.0,
) -> MarketSnapshot:
    ask = round(bid + spread_pips * pip_size, 5)
    return MarketSnapshot(
        symbol=symbol,
        ts_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        bid=bid,
        ask=ask,
        mid=round((bid + ask) * 0.5, 5),
        spread_pips=spread_pips,
        last_bar_close_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        quote_age_seconds=quote_age,
        bar_age_seconds=quote_age,
        feed_state=feed_state,
    )


def _health(connected: bool = True, recon: bool = False) -> BrokerHealthState:
    return BrokerHealthState(
        adapter_id="paper",
        connected=connected,
        status=AdapterStatus.ONLINE if connected else AdapterStatus.OFFLINE,
        reconciliation_required=recon,
        account_id="acct-1",
    )


def test_tick_value_sizing_across_eurusd_usdjpy_and_xauusd(
    sample_universe: UniverseRegistry, sample_fx_rates
) -> None:
    # EURUSD: 100k equity, 0.5% risk = $500, 50 pips SL (500 ticks), $1/tick
    res_eur = compute_position_size(
        equity_acct=100_000.0,
        free_margin_acct=100_000.0,
        risk_pct=0.5,
        entry_price=1.08500,
        stop_loss=1.08000,
        side=OrderSide.BUY,
        spec=sample_universe.get("EURUSD"),
        fx_rates=sample_fx_rates,
    )
    assert res_eur.approved_lots > 0
    assert res_eur.estimated_risk_pct <= 0.50 + 1e-6

    # USDJPY: quote=JPY converted via USDJPY=150.00 -> tick_value_acct = 100/150 = $0.6667
    res_jpy = compute_position_size(
        equity_acct=100_000.0,
        free_margin_acct=100_000.0,
        risk_pct=0.5,
        entry_price=150.000,
        stop_loss=149.500,
        side=OrderSide.BUY,
        spec=sample_universe.get("USDJPY"),
        fx_rates=sample_fx_rates,
    )
    assert res_jpy.quote_to_acct_rate == pytest.approx(1.0 / 150.0)
    assert res_jpy.estimated_risk_pct <= 0.50 + 1e-6

    # XAUUSD: contract=100 oz, tick=0.01 ($1/tick)
    res_xau = compute_position_size(
        equity_acct=100_000.0,
        free_margin_acct=100_000.0,
        risk_pct=0.5,
        entry_price=2640.00,
        stop_loss=2630.00,
        side=OrderSide.BUY,
        spec=sample_universe.get("XAUUSD"),
        fx_rates=sample_fx_rates,
    )
    assert res_xau.stop_distance_ticks == pytest.approx(1000.0)
    assert res_xau.estimated_risk_pct <= 0.50 + 1e-6


def test_risk_engine_vetoes_trade_portfolio_cluster_and_prohibited_practices(
    isolated_storage: StorageEngines,
) -> None:
    cfg = RiskConfig()
    ks = KillSwitchManager(storage=isolated_storage)
    risk = RiskEngine(cfg, storage=isolated_storage, kill_switch=ks)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    base_port = RiskPortfolioState(
        equity_acct=100_000.0,
        free_margin_acct=100_000.0,
        operating_mode=OperatingMode.PAPER,
    )
    eur_req = OrderRequest(
        client_order_id="ord-1",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        stop_loss=1.0800,
        created_at_utc=now,
    )

    # 1. Valid order passes
    ok_dec = risk.evaluate_order(
        eur_req, portfolio=base_port, market_snapshot=_snap(), broker_health=_health()
    )
    assert ok_dec.approved is True
    assert ok_dec.approved_lots > 0

    # 2. Spread too wide veto
    wide_dec = risk.evaluate_order(
        eur_req.model_copy(update={"client_order_id": "ord-wide"}),
        portfolio=base_port,
        market_snapshot=_snap(spread_pips=9.0),
        broker_health=_health(),
    )
    assert not wide_dec.approved
    assert any("SPREAD_TOO_WIDE" in r for r in wide_dec.veto_reasons)

    # 3. Joint USD+XAU correlated cluster risk cap (max_correlated_cluster_risk_pct = 1.50%)
    existing_xau = PositionRecord(
        position_id="p-xau",
        account_id="paper_default",
        strategy_id="gold_macro_trend",
        symbol="XAUUSD",
        side=OrderSide.BUY,
        lots=1.0,
        entry_price=2640.0,
        current_price=2640.0,
        stop_loss=2628.0,
        risk_amount_acct=1200.0,  # 1.2% short USD / long XAU cluster risk
        opened_at_utc=now - timedelta(hours=1),
    )
    cluster_port = base_port.model_copy(update={"open_positions": [existing_xau]})
    cluster_dec = risk.evaluate_order(
        eur_req.model_copy(update={"client_order_id": "ord-cluster", "risk_pct": 0.45}),
        portfolio=cluster_port,
        market_snapshot=_snap(),
        broker_health=_health(),
    )
    assert not cluster_dec.approved
    assert any("CORRELATED_CLUSTER_RISK_EXCEEDED" in r for r in cluster_dec.veto_reasons)

    # 4. Daily loss limit & consecutive loss circuit breaker
    loss_port = base_port.model_copy(
        update={"daily_realized_pnl_acct": -2500.0, "consecutive_losses": 4}
    )
    loss_dec = risk.evaluate_order(
        eur_req.model_copy(update={"client_order_id": "ord-loss"}),
        portfolio=loss_port,
        market_snapshot=_snap(),
        broker_health=_health(),
    )
    assert not loss_dec.approved
    assert any("DAILY_LOSS_LIMIT_REACHED" in r for r in loss_dec.veto_reasons)
    assert any("CONSECUTIVE_LOSS_CIRCUIT_BREAKER" in r for r in loss_dec.veto_reasons)

    # 5. Prohibited Martingale & Averaging Down
    martingale_port = base_port.model_copy(
        update={
            "recent_closed_pnls_acct": [-200.0],
            "last_trade_lots": 0.10,
            "last_trade_risk_pct": 0.25,
            "open_positions": [
                PositionRecord(
                    position_id="p-eur-losing",
                    account_id="paper_default",
                    strategy_id="ts_momentum",
                    symbol="EURUSD",
                    side=OrderSide.BUY,
                    lots=0.10,
                    entry_price=1.0900,
                    current_price=1.0850,
                    unrealized_pnl_acct=-500.0,
                    risk_amount_acct=250.0,
                    opened_at_utc=now - timedelta(hours=2),
                )
            ],
        }
    )
    mart_dec = risk.evaluate_order(
        eur_req.model_copy(
            update={"client_order_id": "ord-mart", "requested_lots": 0.20, "risk_pct": 0.50}
        ),
        portfolio=martingale_port,
        market_snapshot=_snap(),
        broker_health=_health(),
    )
    assert not mart_dec.approved
    assert any("PROHIBITED_MARTINGALE" in r for r in mart_dec.veto_reasons)
    assert any("PROHIBITED_AVERAGING_DOWN" in r for r in mart_dec.veto_reasons)

    # 6. Prohibited SL removal / widening & autonomous limit edit
    sl_rem = risk.validate_order_modification(
        OrderModificationRequest(
            position_id="p1",
            symbol="EURUSD",
            side=OrderSide.BUY,
            entry_price=1.0850,
            current_stop_loss=1.0820,
            proposed_stop_loss=None,
        )
    )
    assert not sl_rem.approved
    assert any("PROHIBITED_SL_REMOVAL" in r for r in sl_rem.veto_reasons)

    sl_wide = risk.validate_order_modification(
        OrderModificationRequest(
            position_id="p1",
            symbol="EURUSD",
            side=OrderSide.BUY,
            entry_price=1.0850,
            current_stop_loss=1.0820,
            proposed_stop_loss=1.0790,
        )
    )
    assert not sl_wide.approved
    assert any("PROHIBITED_SL_WIDENING" in r for r in sl_wide.veto_reasons)

    mut_dec = risk.reject_limit_mutation(
        RiskLimitMutationAttempt(
            actor="agent", source="ai_agent", field="max_risk_per_trade_pct", proposed_value=5.0
        )
    )
    assert not mut_dec.approved

    # 7. Persistent KillSwitchManager across instances
    ks.trigger("Emergency test", actor="operator", role="OPERATOR")
    ks_reloaded = KillSwitchManager(storage=isolated_storage)
    assert ks_reloaded.is_active() is True
    ks_dec = risk.evaluate_order(
        eur_req.model_copy(update={"client_order_id": "ord-ks"}),
        portfolio=base_port,
        market_snapshot=_snap(),
        broker_health=_health(),
    )
    assert not ks_dec.approved
    assert any("KILL_SWITCH_ACTIVE" in r for r in ks_dec.veto_reasons)

    with pytest.raises(RiskVetoError):
        ks_reloaded.reset(actor="operator", role="OPERATOR", has_open_positions=True)
    ks_reloaded.reset(actor="operator", role="OPERATOR", has_open_positions=False)
    assert ks_reloaded.is_active() is False


def test_order_state_machine_and_execution_engine_idempotency(
    isolated_storage: StorageEngines,
) -> None:
    assert "OandaBrokerAdapter" not in ultron_execution.__all__
    assert "MT5BrokerAdapter" not in ultron_execution.__all__

    # State machine guard: exiting RECONCILIATION_REQUIRED requires ReconcileService + privilege/match
    with pytest.raises(StateTransitionError):
        OrderStateMachine.validate_transition(
            OrderStatus.RECONCILIATION_REQUIRED, OrderStatus.FILLED, via_reconcile=False
        )
    with pytest.raises(StateTransitionError):
        OrderStateMachine.validate_transition(
            OrderStatus.RECONCILIATION_REQUIRED,
            OrderStatus.CANCELLED,
            via_reconcile=True,
            actor_role=UserRole.VIEWER,
            has_matched_broker_record=False,
        )

    broker = SimulatedBroker(partial_fill_ratio=0.5, slippage_pips=0.2)
    snap = _snap(feed_state=DataFeedState.REPLAY)
    broker.update_quote(snap)
    risk = RiskEngine(RiskConfig(), storage=isolated_storage)
    engine = ExecutionEngine(broker=broker, risk_engine=risk, storage=isolated_storage)

    req = OrderRequest(
        client_order_id="idem-key-1",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        requested_lots=0.20,
        stop_loss=1.0800,
        take_profit=1.0950,
        created_at_utc=snap.ts_utc,
    )
    res1 = engine.submit_order(req, market_snapshot=snap)
    assert res1.idempotent_replay is False
    assert res1.order.status == OrderStatus.PARTIALLY_FILLED
    assert res1.order.filled_lots == pytest.approx(0.10)

    # Identical client_order_id replays persisted record without duplicate fill
    res2 = engine.submit_order(req, market_snapshot=snap)
    assert res2.idempotent_replay is True
    assert res2.order.order_id == res1.order.order_id
    assert len(broker.get_positions()) == 1

    # SimulatedBroker Wednesday triple swap & SL-first bar processing
    wed_rollover = datetime(2026, 12, 16, 22, 0, tzinfo=UTC)
    swap_delta = broker.apply_rollover_swap(wed_rollover)
    assert swap_delta != 0.0

    # Bar hits both SL and TP -> SL_FIRST closes at SL
    bar_both = Bar(
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        open_time_utc=datetime(2026, 12, 18, 13, 0, tzinfo=UTC),
        close_time_utc=datetime(2026, 12, 18, 14, 0, tzinfo=UTC),
        open=1.0850,
        high=1.0960,
        low=1.0790,
        close=1.0920,
        volume=500.0,
        spread_pips=1.0,
        feed_state=DataFeedState.REPLAY,
        is_closed=True,
    )
    closed_ids = broker.process_bar(bar_both)
    assert len(closed_ids) == 1
    assert broker.get_account().balance < 100_000.0


def test_paper_broker_survives_restart_persistence(isolated_storage: StorageEngines) -> None:
    pb1 = PaperBroker(storage=isolated_storage, account_id="paper-persist", initial_balance=50_000.0)
    snap = _snap(feed_state=DataFeedState.PAPER)
    pb1.update_quote(snap)
    req = OrderRequest(
        client_order_id="paper-ord-1",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        requested_lots=0.10,
        stop_loss=1.0800,
        created_at_utc=snap.ts_utc,
    )
    resp = pb1.submit_order(req, "paper-ord-1")
    assert resp.status == OrderStatus.FILLED

    # Re-instantiate PaperBroker against same DB (simulating process restart)
    pb2 = PaperBroker(storage=isolated_storage, account_id="paper-persist")
    assert len(pb2.get_positions()) == 1
    assert pb2.get_order_by_client_id("paper-ord-1") is not None
    pnl = pb2.close_position(pb2.get_positions()[0].position_id, 1.0900)
    assert pnl > 0.0
    assert pb2.get_account().balance > 50_000.0

    # Resting LIMIT & STOP orders acknowledge first, then trigger via update_quote / process_bar
    lim_req = OrderRequest(
        client_order_id="paper-lim-1",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        requested_lots=0.10,
        entry_price=1.0820,
        stop_loss=1.0780,
        created_at_utc=snap.ts_utc,
    )
    lim_resp = pb2.submit_order(lim_req, "paper-lim-1")
    assert lim_resp.status == OrderStatus.ACKNOWLEDGED

    stp_req = OrderRequest(
        client_order_id="paper-stp-1",
        strategy_id="ts_momentum",
        symbol="EURUSD",
        side=OrderSide.SELL,
        order_type=OrderType.STOP,
        requested_lots=0.10,
        entry_price=1.0800,
        stop_loss=1.0840,
        created_at_utc=snap.ts_utc,
    )
    stp_resp = pb2.submit_order(stp_req, "paper-stp-1")
    assert stp_resp.status == OrderStatus.ACKNOWLEDGED

    # Quote drop to bid=1.0815 triggers BUY LIMIT (ask=1.0816 <= 1.0820), not SELL STOP
    pb2.update_quote(_snap(bid=1.0815, spread_pips=1.0, feed_state=DataFeedState.PAPER))
    lim_after = pb2.get_order_by_client_id("paper-lim-1")
    stp_after_q = pb2.get_order_by_client_id("paper-stp-1")
    assert lim_after is not None and lim_after.status == OrderStatus.FILLED
    assert stp_after_q is not None and stp_after_q.status == OrderStatus.ACKNOWLEDGED

    # Bar low=1.0795 triggers SELL STOP (low - half_spread <= 1.0800)
    pb2.process_bar(
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=snap.ts_utc,
            close_time_utc=snap.ts_utc + timedelta(hours=1),
            open=1.0815,
            high=1.0825,
            low=1.0795,
            close=1.0798,
            volume=100.0,
            spread_pips=1.0,
            feed_state=DataFeedState.PAPER,
            is_closed=True,
        )
    )
    stp_after_bar = pb2.get_order_by_client_id("paper-stp-1")
    assert stp_after_bar is not None and stp_after_bar.status == OrderStatus.FILLED
    assert len(pb2.get_positions()) == 2


def test_isolated_oanda_mt5_adapters_and_windows_mt5_bridge_hmac_ttl() -> None:
    # Unconfigured OANDA & MT5 fail closed
    oanda_off = OandaBrokerAdapter(api_token="", account_id="")
    assert oanda_off.capabilities().status == AdapterStatus.OFFLINE
    assert oanda_off.health_check().status == AdapterStatus.BLOCKED
    assert (
        oanda_off.submit_order(
            OrderRequest(
                client_order_id="o1",
                strategy_id="s",
                symbol="EURUSD",
                side=OrderSide.BUY,
                stop_loss=1.08,
                created_at_utc=datetime(2026, 12, 18, tzinfo=UTC),
            ),
            "o1",
        ).status
        == OrderStatus.BROKER_REJECTED
    )

    mt5_off = MT5BrokerAdapter(bridge_url="", bridge_token="", bridge_hmac_secret="", direct_enabled=False)
    assert mt5_off.capabilities().status == AdapterStatus.BLOCKED

    # OANDA with mock HTTP transport
    def _mock_oanda(method: str, url: str, headers: dict[str, str], payload):
        if method == "POST":
            return {
                "orderFillTransaction": {
                    "id": "tx-99",
                    "orderID": "ord-99",
                    "units": "10000",
                    "price": "1.08520",
                    "commission": "-0.35",
                }
            }
        return {"account": {"balance": "100000", "NAV": "100000", "marginAvailable": "99000"}}

    oanda_on = OandaBrokerAdapter(
        api_token="tok", account_id="acct", environment="practice", http_transport=_mock_oanda
    )
    fill = oanda_on.submit_order(
        OrderRequest(
            client_order_id="o2",
            strategy_id="s",
            symbol="EURUSD",
            side=OrderSide.BUY,
            requested_lots=0.10,
            stop_loss=1.08,
            created_at_utc=datetime(2026, 12, 18, tzinfo=UTC),
        ),
        "o2",
    )
    assert fill.status == OrderStatus.FILLED
    assert fill.filled_lots == pytest.approx(0.10)

    # HMAC verification & 15s TTL on MT5BridgeService + FastAPI app
    secret = "bridge_hmac_secret_32_bytes_long!"
    token = "bridge_tok"
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    body = b'{"client_id":"ultron_core"}'
    sig = compute_hmac_signature(
        secret=secret,
        method="POST",
        path="/bridge/v1/heartbeat",
        timestamp_iso=now.isoformat(),
        body_bytes=body,
    )
    ok, _ = verify_hmac_signature(
        secret=secret,
        method="POST",
        path="/bridge/v1/heartbeat",
        timestamp_iso=now.isoformat(),
        signature=sig,
        body_bytes=body,
        now=now + timedelta(seconds=5),
    )
    assert ok is True

    skew_ok, reason = verify_hmac_signature(
        secret=secret,
        method="POST",
        path="/bridge/v1/heartbeat",
        timestamp_iso=now.isoformat(),
        signature=sig,
        body_bytes=body,
        now=now + timedelta(seconds=45),
    )
    assert skew_ok is False
    assert "skew" in reason.lower()

    class _FakeMT5Backend:
        def is_connected(self) -> bool:
            return True

        def account_info(self) -> BridgeAccountResponse:
            return BridgeAccountResponse(account_id="12345", balance=50000.0, equity=50000.0)

        def symbol_info(self, symbol: str) -> BridgeSymbolResponse:
            return BridgeSymbolResponse(
                symbol=symbol,
                bid=1.085,
                ask=1.0851,
                digits=5,
                point=0.00001,
                volume_min=0.01,
                volume_max=100.0,
                volume_step=0.01,
                contract_size=100000.0,
                quote_time_utc=now_utc_fn(),
            )

        def get_bars(self, symbol: str, timeframe: Timeframe, count: int):
            return []

        def submit_order(self, req: BridgeOrderRequest) -> BridgeOrderResponse:
            return BridgeOrderResponse(
                client_order_id=req.client_order_id,
                broker_order_id="MT5-1",
                status=OrderStatus.FILLED,
                filled_lots=req.lots,
                avg_fill_price=1.0851,
            )

        def get_order_by_client_id(self, client_order_id: str) -> BridgeOrderResponse | None:
            return None

        def cancel_order(self, order_id: str) -> BridgeOrderResponse:
            return BridgeOrderResponse(
                client_order_id=order_id, broker_order_id=order_id, status=OrderStatus.CANCELLED
            )

        def positions(self) -> list[BridgePositionResponse]:
            return [
                BridgePositionResponse(
                    position_id="MT5-POS-1",
                    account_id="12345",
                    strategy_id="ts_momentum",
                    symbol="EURUSD",
                    side=OrderSide.BUY,
                    lots=0.10,
                    entry_price=1.0850,
                    current_price=1.0860,
                    stop_loss=1.0800,
                    unrealized_pnl_acct=10.0,
                )
            ]

    def now_utc_fn() -> datetime:
        return datetime.now(UTC)

    svc = MT5BridgeService(
        bridge_token=token,
        hmac_secret=secret,
        backend=_FakeMT5Backend(),
        heartbeat_ttl_seconds=BRIDGE_HEARTBEAT_TTL_SECONDS,
    )
    client = TestClient(create_bridge_app(svc))

    def _signed_headers(method: str, path: str, raw: bytes = b"") -> dict[str, str]:
        ts_iso = datetime.now(UTC).isoformat()
        headers = {
            "X-Bridge-Token": token,
            "X-Bridge-Timestamp": ts_iso,
            "X-Bridge-Signature": compute_hmac_signature(
                secret=secret, method=method, path=path, timestamp_iso=ts_iso, body_bytes=raw
            ),
        }
        if raw:
            headers["Content-Type"] = "application/json"
        return headers

    # Order rejected before heartbeat (503)
    ord_payload = {
        "client_order_id": "b-ord-1",
        "symbol": "EURUSD",
        "side": "BUY",
        "order_type": "MARKET",
        "lots": 0.1,
        "stop_loss": 1.08,
    }
    ord_bytes = json.dumps(ord_payload).encode("utf-8")
    pre_hb = client.post(
        "/bridge/v1/orders",
        content=ord_bytes,
        headers=_signed_headers("POST", "/bridge/v1/orders", ord_bytes),
    )
    assert pre_hb.status_code == 503

    # Heartbeat then order succeeds, and bad token returns 401
    hb_bytes = json.dumps({"client_id": "ultron_core"}).encode("utf-8")
    hb_res = client.post(
        "/bridge/v1/heartbeat",
        content=hb_bytes,
        headers=_signed_headers("POST", "/bridge/v1/heartbeat", hb_bytes),
    )
    assert hb_res.status_code == 200
    assert hb_res.json()["terminal_connected"] is True

    ord_res = client.post(
        "/bridge/v1/orders",
        content=ord_bytes,
        headers=_signed_headers("POST", "/bridge/v1/orders", ord_bytes),
    )
    assert ord_res.status_code == 200
    assert ord_res.json()["status"] == "FILLED"

    bad_res = client.get("/bridge/v1/account", headers={"X-Bridge-Token": "wrong"})
    assert bad_res.status_code == 401

    pos_res = client.get("/bridge/v1/positions", headers=_signed_headers("GET", "/bridge/v1/positions"))
    assert pos_res.status_code == 200
    assert len(pos_res.json()["positions"]) == 1
    assert pos_res.json()["positions"][0]["position_id"] == "MT5-POS-1"
