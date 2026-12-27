"""Tier 3 E2E tests: Pairwise cross-feature workflows."""

from __future__ import annotations

import csv
import io
import json

from fastapi.testclient import TestClient
from tests.e2e_android.conftest import warm_up_eurusd_replay


def test_t3_no_login_plus_broker_connect_and_disconnect(e2e_client: TestClient) -> None:
    """No-login entry -> connect simulated broker -> check portfolio -> disconnect -> paper."""
    assert e2e_client.get("/api/v1/broker/status").json()["active_broker"] == "paper"

    conn = e2e_client.post("/api/v1/broker/connect", json={"broker_type": "simulated"})
    assert conn.status_code == 200, conn.text
    assert conn.json()["active_broker"] == "simulated"

    port = e2e_client.get("/api/v1/portfolio")
    assert port.status_code == 200 and port.json()["account"]["equity"] > 0

    disc = e2e_client.post("/api/v1/broker/disconnect")
    assert disc.status_code == 200 and disc.json()["active_broker"] == "paper"


def test_t3_replay_step_plus_signal_evaluate_plus_risk_and_order(e2e_client: TestClient) -> None:
    """Replay seek + step -> signal evaluation -> risk-approved order fill -> risk decision audit."""
    close_p = warm_up_eurusd_replay(e2e_client)
    step = e2e_client.post(
        "/api/v1/market/replay/step",
        json={"symbols": ["EURUSD"], "timeframe": "1h"},
    )
    assert step.status_code == 200

    sig = e2e_client.post(
        "/api/v1/signals/evaluate",
        json={"symbols": ["EURUSD"], "timeframe": "1h"},
    )
    assert sig.status_code == 200
    assert len(sig.json()["signals"]) >= 1

    ord_resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t3-replay-sig-ord-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
            "take_profit": round(close_p + 0.0060, 5),
        },
    )
    assert ord_resp.status_code == 200, ord_resp.text
    assert ord_resp.json()["risk_decision"]["approved"] is True
    order_id = ord_resp.json()["order"]["order_id"]
    assert ord_resp.json()["order"]["status"] == "FILLED"
    assert e2e_client.get(f"/api/v1/orders/{order_id}/events").json()["count"] >= 4
    assert e2e_client.get("/api/v1/risk/decisions").json()["count"] >= 1
    assert e2e_client.get("/api/v1/risk/exposure").json()["open_positions_count"] >= 1


def test_t3_backtest_plus_registry_version_plus_shadow_step(e2e_client: TestClient) -> None:
    """Backtest -> create registry version with metrics -> shadow step -> promote & rollback."""
    bt = e2e_client.post(
        "/api/v1/backtests",
        json={"strategy_ids": ["ts_momentum"], "symbols": ["EURUSD"], "bars_limit": 100},
    )
    assert bt.status_code == 200, bt.text
    metrics = bt.json()["metrics"]

    ver = e2e_client.post(
        "/api/v1/registry/versions",
        json={
            "strategy_id": "ts_momentum",
            "version": "1.0.0-t3",
            "config_json": {"lookback": 12},
            "dataset_provenance": {"dataset_id": "fixture_EURUSD_1h"},
            "validation_metrics": metrics or {"oos_sharpe": 1.0},
        },
    )
    assert ver.status_code == 200, ver.text
    vid = ver.json()["version"]["version_id"]

    sh = e2e_client.post(
        "/api/v1/shadow/step",
        json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["EURUSD"], "bars_limit": 100},
    )
    assert sh.status_code == 200, sh.text
    assert e2e_client.get(f"/api/v1/shadow/evaluations?version_id={vid}").json()["count"] >= 1

    for nxt in (
        "RESEARCH_ONLY",
        "BACKTESTED",
        "VALIDATED",
        "PAPER_CANDIDATE",
        "SHADOW_ACTIVE",
        "PENDING_APPROVAL",
        "APPROVED",
        "LIVE_CHAMPION",
    ):
        tr = e2e_client.post(
            f"/api/v1/registry/versions/{vid}/transition",
            json={"target_state": nxt},
        )
        assert tr.status_code == 200, f"Transition to {nxt} failed: {tr.text}"
        assert tr.json()["version"]["state"] == nxt

    rb = e2e_client.post(
        f"/api/v1/registry/versions/{vid}/rollback",
        json={"rationale": "T3 rollback"},
    )
    assert rb.status_code == 200 and rb.json()["version"]["state"] == "APPROVED"


def test_t3_feed_state_and_timezone_toggle_across_bars_calendar_and_reports(
    e2e_client: TestClient,
) -> None:
    """Timezone toggle (UTC <-> Asia/Kolkata) propagates consistently to bars, calendar, and reports."""
    assert e2e_client.patch(
        "/api/v1/settings/preferences", json={"display_timezone": "Asia/Kolkata"}
    ).status_code == 200

    bars = e2e_client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=2").json()
    assert bars["feed_state"] != "LIVE"
    assert "IST" in bars["bars"][0]["display_time"]

    cal = e2e_client.get("/api/v1/calendar/events?as_of_utc=2026-12-18T12:00:00Z").json()
    assert cal["display_timezone"] == "Asia/Kolkata"
    assert "IST" in cal["events"][0]["display_release_time"]

    rep = e2e_client.post("/api/v1/reports/generate", json={"title": "IST Report"}).json()
    assert rep["display_timezone"] == "Asia/Kolkata"
    assert "IST" in rep["display_time"]

    assert e2e_client.patch(
        "/api/v1/settings/preferences", json={"display_timezone": "UTC"}
    ).status_code == 200
    bars_utc = e2e_client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=2").json()
    assert bars_utc["display_timezone"] == "UTC"
    assert "UTC" in bars_utc["bars"][0]["display_time"]


def test_t3_position_close_plus_journal_crud_and_export(e2e_client: TestClient) -> None:
    """Open & close position -> verify CLOSED & PnL -> Journal CRUD -> parse CSV & JSON exports."""
    close_p = warm_up_eurusd_replay(e2e_client)
    e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t3-pos-jrn-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    pos_id = e2e_client.get("/api/v1/positions?status=OPEN").json()["positions"][0]["position_id"]
    assert e2e_client.post(f"/api/v1/positions/{pos_id}/close", json={}).status_code == 200

    closed = e2e_client.get("/api/v1/positions?status=CLOSED").json()["positions"]
    match = [p for p in closed if p["position_id"] == pos_id]
    assert len(match) == 1 and match[0]["status"] == "CLOSED"
    assert match[0]["realized_pnl_acct"] is not None

    j = e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "EURUSD", "title": "Closed Position T3", "body": f"Closed {pos_id}"},
    )
    assert j.status_code == 200
    eid = j.json()["entry_id"]
    assert e2e_client.patch(
        f"/api/v1/journal/{eid}", json={"title": "Closed Position T3 Patched"}
    ).json()["title"] == "Closed Position T3 Patched"

    csv_out = e2e_client.get("/api/v1/journal/export?format=csv").text
    rows = list(csv.reader(io.StringIO(csv_out)))
    assert len(rows) >= 2 and any("Closed Position T3 Patched" in ",".join(r) for r in rows)

    json_out = json.loads(e2e_client.get("/api/v1/journal/export?format=json").text)
    assert isinstance(json_out, (list, dict))
    assert "Closed Position T3 Patched" in json.dumps(json_out)

    assert e2e_client.delete(f"/api/v1/journal/{eid}").json()["deleted"] is True


def test_t3_kill_switch_and_mode_transition_recovery(e2e_client: TestClient) -> None:
    """SEMI_AUTOMATIC -> kill switch -> SIGNAL_ONLY -> blocks SEMI_AUTOMATIC (409) -> reset -> PAPER."""
    tok1 = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok1},
    ).json()["operating_mode"] == "SEMI_AUTOMATIC"

    ks = e2e_client.post(
        "/api/v1/risk/kill-switch/toggle",
        json={"active": True, "reason": "T3 safety drill"},
    )
    assert ks.json()["operating_mode"] == "SIGNAL_ONLY"

    tok2 = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok2},
    ).status_code == 409

    assert e2e_client.post("/api/v1/risk/kill-switch/reset?require_flat=false").status_code == 200
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "PAPER"},
    ).json()["operating_mode"] == "PAPER"


def test_t3_17_agent_ai_is_advisory_only_never_submits_orders(e2e_client: TestClient) -> None:
    """Running 17-agent AI workflow generates reports & evidence but creates zero orders."""
    before_orders = e2e_client.get("/api/v1/orders").json()["count"]
    ai = e2e_client.post("/api/v1/agents/run", json={"symbol": "XAUUSD", "timeframe": "1h"})
    assert ai.status_code == 200 and ai.json()["completed"] is True
    after_orders = e2e_client.get("/api/v1/orders").json()["count"]
    assert after_orders == before_orders


def test_t3_strategy_toggle_disabled_plus_signal_evaluate(e2e_client: TestClient) -> None:
    """Disabling a strategy in paper mode updates its flag and signal evaluation stays healthy."""
    tog = e2e_client.post(
        "/api/v1/strategies/ts_momentum/toggle",
        json={"target": "paper", "enabled": False},
    )
    assert tog.status_code == 200 and tog.json()["paper_enabled"] is False
    ev = e2e_client.post("/api/v1/signals/evaluate", json={"symbols": ["EURUSD"], "timeframe": "1h"})
    assert ev.status_code == 200
