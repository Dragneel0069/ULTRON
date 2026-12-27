"""Tier 1 E2E tests: Features 11-17 (Strategies, Signals, Risk, KillSwitch, Orders, Portfolio, Settings)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from tests.e2e_android.conftest import warm_up_eurusd_replay, ws_receive_connected

from ultron_common.enums import OrderSide, OrderStatus, OrderType
from ultron_storage import OrderORM, StorageEngines

# ---------------------------------------------------------------------------
# Feature 11: 10 Research Strategy Plugins & Manifests
# ---------------------------------------------------------------------------


def test_f11_strategies_lists_all_10_candidate_families(e2e_client: TestClient) -> None:
    """GET /api/v1/strategies returns all 10 clean-room strategy plugins."""
    resp = e2e_client.get("/api/v1/strategies")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] == 10


def test_f11_strategy_manifests_lists_approved_count(e2e_client: TestClient) -> None:
    """GET /api/v1/strategies/manifests inspects manifest_index.json."""
    resp = e2e_client.get("/api/v1/strategies/manifests")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "approved_count" in data
    assert data["approved_count"] == 0


def test_f11_toggle_strategy_shadow_enabled(e2e_client: TestClient) -> None:
    """POST /api/v1/strategies/{id}/toggle enables and disables shadow mode."""
    on = e2e_client.post(
        "/api/v1/strategies/ts_momentum/toggle",
        json={"target": "shadow", "enabled": True},
    )
    assert on.status_code == 200, on.text
    assert on.json()["shadow_enabled"] is True

    off = e2e_client.post(
        "/api/v1/strategies/ts_momentum/toggle",
        json={"target": "shadow", "enabled": False},
    )
    assert off.status_code == 200, off.text
    assert off.json()["shadow_enabled"] is False


def test_f11_toggle_strategy_paper_enabled(e2e_client: TestClient) -> None:
    """POST /api/v1/strategies/{id}/toggle enables and disables paper mode."""
    on = e2e_client.post(
        "/api/v1/strategies/ma_trend_following/toggle",
        json={"target": "paper", "enabled": True},
    )
    assert on.status_code == 200, on.text
    assert on.json()["paper_enabled"] is True


def test_f11_toggle_unknown_strategy_returns_404(e2e_client: TestClient) -> None:
    """Toggling an unknown strategy returns 404."""
    resp = e2e_client.post(
        "/api/v1/strategies/unknown_strat_xyz/toggle",
        json={"target": "paper", "enabled": True},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Feature 12: Signal Evaluation & Arbitration + /ws/signals
# ---------------------------------------------------------------------------


def test_f12_evaluate_signals_produces_strategy_signals(e2e_client: TestClient) -> None:
    """POST /api/v1/signals/evaluate evaluates all strategies for EURUSD."""
    resp = e2e_client.post(
        "/api/v1/signals/evaluate",
        json={"symbols": ["EURUSD"], "timeframe": "1h"},
    )
    assert resp.status_code == 200, resp.text
    listed = e2e_client.get("/api/v1/signals")
    assert listed.status_code == 200
    assert listed.json()["count"] >= 10


def test_f12_signals_list_supports_symbol_filter(e2e_client: TestClient) -> None:
    """GET /api/v1/signals filters persisted signals by symbol."""
    e2e_client.post("/api/v1/signals/evaluate", json={"symbols": ["XAUUSD"], "timeframe": "1h"})
    resp = e2e_client.get("/api/v1/signals?symbol=XAUUSD")
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] >= 1
    assert all(s["symbol"] == "XAUUSD" for s in resp.json()["signals"])


def test_f12_signal_arbitration_returns_cluster_decisions(e2e_client: TestClient) -> None:
    """GET /api/v1/signals/arbitration exposes SignalArbitrator correlation clusters."""
    e2e_client.post("/api/v1/signals/evaluate", json={"symbols": ["EURUSD"], "timeframe": "1h"})
    resp = e2e_client.get("/api/v1/signals/arbitration")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "arbitration" in data
    arb = data["arbitration"]
    assert arb is not None
    assert "outcomes_by_symbol" in arb
    assert "decided_at_utc" in arb


def test_f12_evaluate_signals_rejects_out_of_universe_symbol(e2e_client: TestClient) -> None:
    """POST /api/v1/signals/evaluate rejects prohibited symbols like BTCUSD."""
    resp = e2e_client.post(
        "/api/v1/signals/evaluate",
        json={"symbols": ["BTCUSD"], "timeframe": "1h"},
    )
    assert resp.status_code == 400


def test_f12_ws_signals_connects_and_acks_ping(e2e_client: TestClient) -> None:
    """WebSocket /ws/signals connects, acks ping, and receives signals.evaluated broadcast."""
    hello, ack = ws_receive_connected(e2e_client, "signals")
    assert hello["type"] == "signals.connected"
    assert ack["type"] == "signals.ack"

    with e2e_client.websocket_connect("/ws/signals") as ws:
        assert ws.receive_json()["type"] == "signals.connected"
        ev_resp = e2e_client.post(
            "/api/v1/signals/evaluate",
            json={"symbols": ["EURUSD"], "timeframe": "1h"},
        )
        assert ev_resp.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "signals.evaluated"
        assert msg["data"]["count"] >= 1


# ---------------------------------------------------------------------------
# Feature 13: Fail-Closed Risk Engine & Sizing
# ---------------------------------------------------------------------------


def test_f13_risk_limits_returns_deterministic_config(e2e_client: TestClient) -> None:
    """GET /api/v1/risk/limits returns deterministic risk config and kill-switch state."""
    resp = e2e_client.get("/api/v1/risk/limits")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    cfg = data["config"]
    assert "portfolio_limits" in cfg
    assert "operational_limits" in cfg
    assert data["kill_switch"]["active"] is False


def test_f13_risk_exposure_reports_usd_xau_cluster(e2e_client: TestClient) -> None:
    """GET /api/v1/risk/exposure returns equity, currency exposure, and USD_XAU_CLUSTER."""
    resp = e2e_client.get("/api/v1/risk/exposure")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["equity_acct"] > 0
    exp = data["exposure"]
    assert "currency_risk_pct" in exp
    assert "cluster_risk_pct" in exp


def test_f13_risk_drawdown_reports_peak_and_halt_threshold(e2e_client: TestClient) -> None:
    """GET /api/v1/risk/drawdown returns drawdown_pct and max_drawdown_halt_pct."""
    resp = e2e_client.get("/api/v1/risk/drawdown")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["drawdown_pct"] >= 0.0
    assert data["max_drawdown_halt_pct"] > 0.0


def test_f13_risk_engine_fails_closed_when_volatility_unavailable(e2e_client: TestClient) -> None:
    """Order submission before ATR warmup (1 replay bar) fails closed with VOLATILITY_UNAVAILABLE."""
    e2e_client.post("/api/v1/market/replay/step", json={"symbols": ["EURUSD"], "timeframe": "1h"})
    resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-cold-atr-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": 1.08,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["risk_decision"]["approved"] is False
    assert "VOLATILITY_UNAVAILABLE" in resp.json()["risk_decision"]["veto_reasons"]


def test_f13_risk_decisions_audit_trail_persisted(e2e_client: TestClient) -> None:
    """GET /api/v1/risk/decisions records every risk evaluation."""
    e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-risk-audit-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": 1.05,
        },
    )
    resp = e2e_client.get("/api/v1/risk/decisions")
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] >= 1


# ---------------------------------------------------------------------------
# Feature 14: Persistent Emergency Kill Switch + /ws/system
# ---------------------------------------------------------------------------


def test_f14_kill_switch_toggle_activates_and_auto_downgrades_mode(
    e2e_client: TestClient,
) -> None:
    """Triggering kill switch activates it and auto-downgrades SEMI_AUTOMATIC to SIGNAL_ONLY."""
    tok = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    m = e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok},
    )
    assert m.status_code == 200
    assert m.json()["operating_mode"] == "SEMI_AUTOMATIC"

    ks = e2e_client.post(
        "/api/v1/risk/kill-switch/toggle",
        json={"active": True, "reason": "E2E emergency halt"},
    )
    assert ks.status_code == 200, ks.text
    assert ks.json()["kill_switch"]["active"] is True
    assert ks.json()["operating_mode"] == "SIGNAL_ONLY"


def test_f14_kill_switch_vetoes_new_orders_while_active(e2e_client: TestClient) -> None:
    """When kill switch is active, manual order submission is vetoed."""
    close_p = warm_up_eurusd_replay(e2e_client)
    e2e_client.post(
        "/api/v1/risk/kill-switch/toggle",
        json={"active": True, "reason": "Veto test"},
    )
    ord_resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-ks-veto-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert ord_resp.status_code == 200, ord_resp.text
    assert ord_resp.json()["risk_decision"]["approved"] is False


def test_f14_kill_switch_reset_restores_trading_eligibility(e2e_client: TestClient) -> None:
    """POST /api/v1/risk/kill-switch/reset clears active kill switch when flat."""
    e2e_client.post("/api/v1/risk/kill-switch/toggle", json={"active": True, "reason": "Test"})
    res = e2e_client.post("/api/v1/risk/kill-switch/reset?require_flat=false")
    assert res.status_code == 200, res.text
    assert res.json()["kill_switch"]["active"] is False


def test_f14_kill_switch_reset_blocks_when_open_positions_exist(e2e_client: TestClient) -> None:
    """Resetting kill switch with require_flat=true returns 409 when positions are open."""
    close_p = warm_up_eurusd_replay(e2e_client)
    fill = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-ks-openpos-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert fill.json()["order"]["status"] == "FILLED"
    e2e_client.post("/api/v1/risk/kill-switch/toggle", json={"active": True, "reason": "Open pos"})
    reset_resp = e2e_client.post("/api/v1/risk/kill-switch/reset?require_flat=true")
    assert reset_resp.status_code == 409


def test_f14_ws_system_connects_and_acks_ping(e2e_client: TestClient) -> None:
    """WebSocket /ws/system connects, acks ping, and receives kill_switch.triggered broadcast."""
    hello, ack = ws_receive_connected(e2e_client, "system")
    assert hello["type"] == "system.connected"
    assert ack["type"] == "system.ack"

    with e2e_client.websocket_connect("/ws/system") as ws:
        assert ws.receive_json()["type"] == "system.connected"
        ks = e2e_client.post(
            "/api/v1/risk/kill-switch/toggle",
            json={"active": True, "reason": "WS broadcast check"},
        )
        assert ks.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "kill_switch.triggered"
        assert msg["data"]["active"] is True


# ---------------------------------------------------------------------------
# Feature 15: Durable 14-State Order Execution & Recovery + /ws/orders
# ---------------------------------------------------------------------------


def test_f15_submit_market_order_fills_and_records_events(e2e_client: TestClient) -> None:
    """Market order with valid SL fills and writes >=4 state events."""
    close_p = warm_up_eurusd_replay(e2e_client)
    resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-mkt-fill-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
            "take_profit": round(close_p + 0.0060, 5),
        },
    )
    assert resp.status_code == 200, resp.text
    order = resp.json()["order"]
    assert order["status"] == "FILLED"

    events_resp = e2e_client.get(f"/api/v1/orders/{order['order_id']}/events")
    assert events_resp.status_code == 200
    assert events_resp.json()["count"] >= 4


def test_f15_submit_limit_order_and_cancel(e2e_client: TestClient) -> None:
    """Resting LIMIT order transitions to ACKNOWLEDGED and can be cancelled."""
    close_p = warm_up_eurusd_replay(e2e_client)
    lim = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-lim-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "order_type": "LIMIT",
            "requested_lots": 0.05,
            "entry_price": round(close_p - 0.0200, 5),
            "stop_loss": round(close_p - 0.0250, 5),
        },
    )
    assert lim.status_code == 200, lim.text
    oid = lim.json()["order"]["order_id"]
    assert lim.json()["order"]["status"] == "ACKNOWLEDGED"

    cancel = e2e_client.post(
        f"/api/v1/orders/{oid}/cancel",
        json={"rationale": "E2E cancel"},
    )
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["order"]["status"] == "CANCELLED"


def test_f15_position_open_and_close_lifecycle(e2e_client: TestClient) -> None:
    """Filled order creates an OPEN position that transitions to CLOSED and leaves OPEN list."""
    close_p = warm_up_eurusd_replay(e2e_client)
    e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "e2e-pos-close-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    positions = e2e_client.get("/api/v1/positions?status=OPEN").json()["positions"]
    assert len(positions) >= 1
    pos_id = positions[0]["position_id"]
    close_resp = e2e_client.post(f"/api/v1/positions/{pos_id}/close", json={})
    assert close_resp.status_code == 200, close_resp.text

    open_after = e2e_client.get("/api/v1/positions?status=OPEN").json()["positions"]
    assert all(p["position_id"] != pos_id for p in open_after)
    closed_after = e2e_client.get("/api/v1/positions?status=CLOSED").json()["positions"]
    closed_match = [p for p in closed_after if p["position_id"] == pos_id]
    assert len(closed_match) == 1
    assert closed_match[0]["status"] == "CLOSED"


def test_f15_reconcile_uncertain_order_resolves_freeze(
    e2e_client: TestClient,
    isolated_e2e_storage: StorageEngines,
) -> None:
    """Order in RECONCILIATION_REQUIRED is resolved via /api/v1/orders/{id}/reconcile."""
    ts = datetime(2026, 12, 18, tzinfo=UTC)
    with isolated_e2e_storage.core_session() as s:
        s.add(
            OrderORM(
                order_id="e2e-recon-1",
                client_order_id="cid-e2e-recon-1",
                account_id="paper-usd-001",
                strategy_id="manual",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                status=OrderStatus.RECONCILIATION_REQUIRED.value,
                requested_lots=0.1,
                stop_loss=1.05,
                created_at_utc=ts,
                updated_at_utc=ts,
            )
        )
    rec = e2e_client.post(
        "/api/v1/orders/e2e-recon-1/reconcile",
        json={"rationale": "Confirmed cancelled", "manual_target_status": "CANCELLED"},
    )
    assert rec.status_code == 200, rec.text
    assert rec.json()["order"]["status"] == "CANCELLED"


def test_f15_ws_orders_connects_and_acks_ping(e2e_client: TestClient) -> None:
    """WebSocket /ws/orders connects, acks ping, and receives order.submitted broadcast."""
    hello, ack = ws_receive_connected(e2e_client, "orders")
    assert hello["type"] == "orders.connected"
    assert ack["type"] == "orders.ack"

    close_p = warm_up_eurusd_replay(e2e_client)
    with e2e_client.websocket_connect("/ws/orders") as ws:
        assert ws.receive_json()["type"] == "orders.connected"
        ord_resp = e2e_client.post(
            "/api/v1/orders",
            json={
                "client_order_id": "f15-ws-ord-1",
                "symbol": "EURUSD",
                "side": "BUY",
                "requested_lots": 0.05,
                "stop_loss": round(close_p - 0.0030, 5),
            },
        )
        assert ord_resp.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "order.submitted"
        assert msg["data"]["symbol"] == "EURUSD"


# ---------------------------------------------------------------------------
# Feature 16: Portfolio, Equity Curve & Trade Journal
# ---------------------------------------------------------------------------


def test_f16_portfolio_snapshot_returns_account_metrics(e2e_client: TestClient) -> None:
    """GET /api/v1/portfolio returns account balance, equity, margin, and PnL."""
    resp = e2e_client.get("/api/v1/portfolio")
    assert resp.status_code == 200, resp.text
    acct = resp.json()["account"]
    for key in ("account_id", "balance", "equity", "free_margin", "margin_used"):
        assert key in acct


def test_f16_portfolio_equity_curve_and_exposure(e2e_client: TestClient) -> None:
    """GET /api/v1/portfolio/equity-curve and /exposure return typed points and exposure fields."""
    close_p = warm_up_eurusd_replay(e2e_client)
    e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "f16-eq-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    eq = e2e_client.get("/api/v1/portfolio/equity-curve")
    exp = e2e_client.get("/api/v1/portfolio/exposure")
    assert eq.status_code == 200, eq.text
    eq_data = eq.json()
    assert isinstance(eq_data["points"], list)
    assert len(eq_data["points"]) >= 1
    assert "equity" in eq_data["points"][0]
    assert exp.status_code == 200, exp.text
    exp_data = exp.json()
    assert "currency_risk_pct" in exp_data
    assert "cluster_risk_pct" in exp_data


def test_f16_journal_crud_lifecycle(e2e_client: TestClient) -> None:
    """Create, list, patch, and delete a Trade Journal entry."""
    created = e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "title": "Gold Setup", "body": "Breakout", "tags": ["e2e"]},
    )
    assert created.status_code == 200, created.text
    eid = created.json()["entry_id"]

    listed = e2e_client.get("/api/v1/journal")
    assert listed.status_code == 200 and listed.json()["count"] >= 1

    patched = e2e_client.patch(f"/api/v1/journal/{eid}", json={"title": "Gold Setup Updated"})
    assert patched.status_code == 200 and patched.json()["title"] == "Gold Setup Updated"

    deleted = e2e_client.delete(f"/api/v1/journal/{eid}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True


def test_f16_journal_export_csv_returns_rows(e2e_client: TestClient) -> None:
    """GET /api/v1/journal/export?format=csv exports journal entries as CSV."""
    e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "EURUSD", "title": "CSV Note", "body": "Export check"},
    )
    csv_resp = e2e_client.get("/api/v1/journal/export?format=csv")
    assert csv_resp.status_code == 200, csv_resp.text
    assert "CSV Note" in csv_resp.text


def test_f16_journal_export_json_returns_valid_json(e2e_client: TestClient) -> None:
    """GET /api/v1/journal/export?format=json exports journal entries as JSON."""
    e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "GBPUSD", "title": "JSON Note", "body": "Export check"},
    )
    json_resp = e2e_client.get("/api/v1/journal/export?format=json")
    assert json_resp.status_code == 200, json_resp.text
    assert "JSON Note" in json_resp.text


# ---------------------------------------------------------------------------
# Feature 17: 8-Mode Operating State Machine & Settings
# ---------------------------------------------------------------------------


def test_f17_settings_defaults_to_paper_and_live_automatic_disabled(
    e2e_client: TestClient,
) -> None:
    """Settings view reports PAPER default, enable_live_automatic=False, and mode_audit_history."""
    resp = e2e_client.get("/api/v1/settings")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["operating_mode"] == "PAPER"
    assert data["enable_live_automatic"] is False
    assert isinstance(data["mode_audit_history"], list)


def test_f17_mode_transition_to_semi_automatic_requires_confirm_token(
    e2e_client: TestClient,
) -> None:
    """Transitioning to SEMI_AUTOMATIC requires a valid 30s confirmation token."""
    no_tok = e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC"},
    )
    assert no_tok.status_code in (403, 409)

    tok = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    ok = e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["operating_mode"] == "SEMI_AUTOMATIC"


def test_f17_live_automatic_is_blocked_when_flag_false(e2e_client: TestClient) -> None:
    """LIVE_AUTOMATIC transition is blocked when ULTRON_ENABLE_LIVE_AUTOMATIC=false."""
    tok = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    resp = e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "LIVE_AUTOMATIC", "confirmation_token": tok},
    )
    assert resp.status_code in (403, 409)


def test_f17_timezone_preference_accepts_utc_and_asia_kolkata(e2e_client: TestClient) -> None:
    """PATCH /api/v1/settings/preferences toggles between Asia/Kolkata and UTC."""
    ist = e2e_client.patch("/api/v1/settings/preferences", json={"display_timezone": "Asia/Kolkata"})
    assert ist.status_code == 200 and ist.json()["display_timezone"] == "Asia/Kolkata"

    utc = e2e_client.patch("/api/v1/settings/preferences", json={"display_timezone": "UTC"})
    assert utc.status_code == 200 and utc.json()["display_timezone"] == "UTC"


def test_f17_timezone_preference_rejects_invalid_zone(e2e_client: TestClient) -> None:
    """Invalid IANA timezone returns HTTP 400."""
    resp = e2e_client.patch("/api/v1/settings/preferences", json={"display_timezone": "Mars/Olympus"})
    assert resp.status_code == 400
