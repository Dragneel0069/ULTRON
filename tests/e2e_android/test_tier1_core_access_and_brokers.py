"""Tier 1 E2E tests: Features 1-4 (No-login entry, Separate Broker Login, Paper/Simulated, MT5 Discovery)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tests.e2e_android.conftest import warm_up_eurusd_replay, ws_receive_connected

# ---------------------------------------------------------------------------
# Feature 1: Guest / Operator-Ready No-Login Entry
# ---------------------------------------------------------------------------


def test_f01_no_login_entry_grants_rest_access_without_auth_header(
    e2e_client: TestClient,
) -> None:
    """Operator/Mobile client can access protected REST endpoints without login when bypass is enabled."""
    for path in (
        "/api/v1/market/instruments",
        "/api/v1/portfolio",
        "/api/v1/strategies",
        "/api/v1/settings",
        "/api/v1/risk/limits",
    ):
        resp = e2e_client.get(path)
        assert resp.status_code == 200, f"{path} failed: {resp.status_code} {resp.text}"


def test_f01_no_login_entry_allows_admin_and_operator_mutations(
    e2e_client: TestClient,
) -> None:
    """Bypass mode grants ADMIN-equivalent workspace capabilities (e.g. backtest, journal, settings)."""
    j_resp = e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "XAUUSD", "title": "No-Login Note", "body": "Direct entry"},
    )
    assert j_resp.status_code == 200, j_resp.text
    assert j_resp.json()["symbol"] == "XAUUSD"

    tok_resp = e2e_client.post("/api/v1/settings/mode/confirm-token")
    assert tok_resp.status_code == 200, tok_resp.text
    assert "token" in tok_resp.json()


def test_f01_no_login_entry_allows_all_four_websockets_without_token(
    e2e_client: TestClient,
) -> None:
    """All 4 WebSocket channels connect and respond to ping without auth tokens in bypass mode."""
    for channel in ("market", "signals", "orders", "system"):
        hello, ack = ws_receive_connected(e2e_client, channel)
        assert hello["data"]["channel"] == channel
        assert ack["type"] == f"{channel}.ack"


def test_f01_strict_auth_enforces_401_when_bypass_disabled(
    strict_auth_client: TestClient,
) -> None:
    """When ULTRON_AUTH_BYPASS=false, unauthenticated requests are rejected with 401."""
    for path in (
        "/api/v1/market/instruments",
        "/api/v1/portfolio",
        "/api/v1/settings",
        "/api/v1/broker/status",
    ):
        resp = strict_auth_client.get(path)
        assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"


def test_f01_strict_auth_rejects_unauthenticated_websocket(
    strict_auth_client: TestClient,
) -> None:
    """When ULTRON_AUTH_BYPASS=false, unauthenticated WebSocket fails with close code 1008."""
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        strict_auth_client.websocket_connect("/ws/market"),
    ):
        pass
    assert exc_info.value.code == 1008


# ---------------------------------------------------------------------------
# Feature 2: Separate Broker Login Page (/api/v1/broker/*)
# ---------------------------------------------------------------------------


def test_f02_broker_status_returns_structured_contract(e2e_client: TestClient) -> None:
    """GET /api/v1/broker/status returns active_broker, state, account_id, reconciliation_required."""
    resp = e2e_client.get("/api/v1/broker/status")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["active_broker"] in ("paper", "simulated", "oanda", "mt5")
    assert data["state"] in ("ONLINE", "OFFLINE", "BLOCKED")
    assert "account_id" in data
    assert isinstance(data["reconciliation_required"], bool)


def test_f02_broker_test_oanda_does_not_mutate_active_broker(e2e_client: TestClient) -> None:
    """POST /api/v1/broker/test probes OANDA connectivity without mutating active broker."""
    before = e2e_client.get("/api/v1/broker/status")
    assert before.status_code == 200, before.text
    initial_broker = before.json()["active_broker"]

    test_resp = e2e_client.post(
        "/api/v1/broker/test",
        json={
            "broker_type": "oanda",
            "oanda_api_token": "oanda-secret-token-xyz",
            "oanda_account_id": "101-001-9999999-001",
            "oanda_env": "practice",
        },
    )
    assert test_resp.status_code == 200, test_resp.text
    body = test_resp.json()
    assert isinstance(body["reachable"], bool)
    assert body["state"] in ("ONLINE", "OFFLINE", "BLOCKED")
    assert "oanda-secret-token-xyz" not in test_resp.text

    after = e2e_client.get("/api/v1/broker/status")
    assert after.status_code == 200
    assert after.json()["active_broker"] == initial_broker


def test_f02_broker_connect_mt5_redacts_secrets(e2e_client: TestClient) -> None:
    """POST /api/v1/broker/connect with MT5 credentials never echoes bridge token or HMAC secret."""
    mt5_resp = e2e_client.post(
        "/api/v1/broker/connect",
        json={
            "broker_type": "mt5",
            "mt5_bridge_url": "http://127.0.0.1:59999",
            "mt5_bridge_token": "super-secret-mt5-token",
            "mt5_bridge_hmac_secret": "super-secret-hmac-key",
            "mt5_login": "5012345",
            "mt5_server": "MetaQuotes-Demo",
        },
    )
    assert mt5_resp.status_code in (200, 400, 502, 503), mt5_resp.text
    assert "super-secret-mt5-token" not in mt5_resp.text
    assert "super-secret-hmac-key" not in mt5_resp.text

    oanda_resp = e2e_client.post(
        "/api/v1/broker/connect",
        json={
            "broker_type": "oanda",
            "oanda_api_token": "oanda-connect-secret-999",
            "oanda_account_id": "101-001-9999999-001",
            "oanda_env": "practice",
        },
    )
    assert oanda_resp.status_code in (200, 400, 502, 503), oanda_resp.text
    assert "oanda-connect-secret-999" not in oanda_resp.text

    status_after = e2e_client.get("/api/v1/broker/status")
    assert status_after.status_code == 200
    assert "super-secret-mt5-token" not in status_after.text
    assert "super-secret-hmac-key" not in status_after.text
    assert "oanda-connect-secret-999" not in status_after.text


def test_f02_broker_disconnect_reverts_safely_to_paper(e2e_client: TestClient) -> None:
    """POST /api/v1/broker/disconnect safely reverts active broker to paper."""
    sim_resp = e2e_client.post("/api/v1/broker/connect", json={"broker_type": "simulated"})
    assert sim_resp.status_code == 200, sim_resp.text

    disc_resp = e2e_client.post("/api/v1/broker/disconnect")
    assert disc_resp.status_code == 200, disc_resp.text
    data = disc_resp.json()
    assert data["active_broker"] == "paper"
    assert data["state"] == "ONLINE"


def test_f02_broker_connect_rejects_unknown_broker_type(e2e_client: TestClient) -> None:
    """POST /api/v1/broker/connect rejects unsupported broker types with 422."""
    resp = e2e_client.post("/api/v1/broker/connect", json={"broker_type": "unknown_broker"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Feature 3: Paper & Simulated Brokers
# ---------------------------------------------------------------------------


def test_f03_paper_broker_is_default_and_online(e2e_client: TestClient) -> None:
    """Default broker on startup is paper and ONLINE."""
    resp = e2e_client.get("/api/v1/broker/status")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["active_broker"] == "paper"
    assert data["state"] == "ONLINE"


def test_f03_connect_simulated_broker_succeeds(e2e_client: TestClient) -> None:
    """Switching to simulated broker via /api/v1/broker/connect succeeds and reports ONLINE."""
    resp = e2e_client.post("/api/v1/broker/connect", json={"broker_type": "simulated"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["active_broker"] == "simulated"
    assert data["state"] == "ONLINE"


def test_f03_test_paper_and_simulated_return_reachable_snapshot(e2e_client: TestClient) -> None:
    """Testing paper and simulated brokers reports reachable=True with account snapshot."""
    for broker_type in ("paper", "simulated"):
        resp = e2e_client.post("/api/v1/broker/test", json={"broker_type": broker_type})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["reachable"] is True
        assert body["state"] == "ONLINE"
        assert "account_snapshot" in body and body["account_snapshot"] is not None


def test_f03_portfolio_reflects_paper_broker_account_balance(e2e_client: TestClient) -> None:
    """Portfolio endpoint returns valid balance and equity from the active paper broker."""
    resp = e2e_client.get("/api/v1/portfolio")
    assert resp.status_code == 200, resp.text
    acct = resp.json()["account"]
    assert acct["balance"] > 0
    assert acct["equity"] > 0
    assert acct["account_currency"] == "USD"


def test_f03_switch_between_simulated_and_paper_preserves_stability(
    e2e_client: TestClient,
) -> None:
    """Simulated broker connects ONLINE with portfolio snapshot; Paper broker fills orders and updates margin."""
    conn = e2e_client.post("/api/v1/broker/connect", json={"broker_type": "simulated"})
    assert conn.status_code == 200, conn.text
    assert conn.json()["active_broker"] == "simulated"
    assert conn.json()["state"] == "ONLINE"
    assert e2e_client.get("/api/v1/portfolio").json()["account"]["equity"] > 0

    assert e2e_client.post("/api/v1/broker/connect", json={"broker_type": "paper"}).status_code == 200
    assert e2e_client.get("/api/v1/broker/status").json()["active_broker"] == "paper"
    close_p = warm_up_eurusd_replay(e2e_client)

    ord_resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "f03-paper-fill-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert ord_resp.status_code == 200, ord_resp.text
    assert ord_resp.json()["order"]["status"] == "FILLED"
    pos = e2e_client.get("/api/v1/positions?status=OPEN").json()["positions"]
    assert len(pos) >= 1
    assert e2e_client.get("/api/v1/portfolio").json()["account"]["margin_used"] > 0


# ---------------------------------------------------------------------------
# Feature 4: MT5 Demo Read-Only Discovery
# ---------------------------------------------------------------------------


def test_f04_mt5_terminals_endpoint_exists_and_returns_structured_payload(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/broker/mt5/terminals returns explicit status/offline state and terminal list."""
    resp = e2e_client.get("/api/v1/broker/mt5/terminals")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data["terminals"], list)
    assert data.get("state") in ("ONLINE", "OFFLINE", "BLOCKED") or "available" in data


def test_f04_mt5_market_watch_endpoint_returns_fx_gold_intersection(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/broker/mt5/market-watch returns structured symbol list and explicit state."""
    resp = e2e_client.get("/api/v1/broker/mt5/market-watch")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data["symbols"], list)
    assert data.get("state") in ("ONLINE", "OFFLINE", "BLOCKED") or "available" in data


def test_f04_mt5_chart_endpoint_accepts_fx_gold_symbol_and_timeframe(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/broker/mt5/chart returns structured OHLCV bars and explicit feed/offline state."""
    resp = e2e_client.get("/api/v1/broker/mt5/chart?symbol=XAUUSD&timeframe=1h&limit=50")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["symbol"] == "XAUUSD"
    assert isinstance(data["bars"], list)
    assert data.get("feed_state") in ("LIVE", "DELAYED", "REPLAY", "PAPER", "FIXTURE", "OFFLINE") or data.get("state") in ("ONLINE", "OFFLINE", "BLOCKED")


def test_f04_mt5_chart_rejects_out_of_universe_symbol(e2e_client: TestClient) -> None:
    """GET /api/v1/broker/mt5/chart rejects prohibited symbols like BTCUSD with 400."""
    resp = e2e_client.get("/api/v1/broker/mt5/chart?symbol=BTCUSD&timeframe=1h")
    assert resp.status_code == 400


def test_f04_mt5_discovery_never_submits_orders(e2e_client: TestClient) -> None:
    """Calling MT5 discovery endpoints is strictly read-only and creates zero orders."""
    before = e2e_client.get("/api/v1/orders").json()["count"]
    e2e_client.get("/api/v1/broker/mt5/terminals")
    e2e_client.get("/api/v1/broker/mt5/market-watch")
    e2e_client.get("/api/v1/broker/mt5/chart?symbol=EURUSD&timeframe=1h")
    after = e2e_client.get("/api/v1/orders").json()["count"]
    assert after == before
