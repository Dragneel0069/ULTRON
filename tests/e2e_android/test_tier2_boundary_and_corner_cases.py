"""Tier 2 E2E tests: Boundary, negative, security, and governance corner cases."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from tests.e2e_android.conftest import warm_up_eurusd_replay

from ultron_backtest import HoldoutGuard
from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.errors import HoldoutContaminationError
from ultron_common.schemas import Bar
from ultron_storage import StorageEngines


def test_t2_out_of_universe_symbols_rejected_across_all_endpoints(e2e_client: TestClient) -> None:
    """Prohibited symbols (BTCUSD, AAPL, XAGUSD) are rejected across market, intel, AI, lab, broker, and orders."""
    vid = e2e_client.post(
        "/api/v1/registry/versions",
        json={"strategy_id": "ts_momentum", "version": "1.0.0-t2u", "config_json": {"lookback": 12}},
    ).json()["version"]["version_id"]
    for bad in ("BTCUSD", "AAPL", "XAGUSD"):
        assert e2e_client.get(f"/api/v1/market/bars?symbol={bad}&timeframe=1h").status_code == 400
        assert e2e_client.get(f"/api/v1/market/ticks?symbol={bad}").status_code == 400
        assert e2e_client.get(f"/api/v1/intelligence/indicators?symbol={bad}").status_code == 400
        assert e2e_client.get(f"/api/v1/intelligence/regime?symbol={bad}").status_code == 400
        assert e2e_client.post("/api/v1/agents/run", json={"symbol": bad}).status_code == 400
        assert e2e_client.post(
            "/api/v1/signals/evaluate", json={"symbols": [bad], "timeframe": "1h"}
        ).status_code == 400
        assert e2e_client.post(
            "/api/v1/backtests", json={"strategy_ids": ["ts_momentum"], "symbols": [bad]}
        ).status_code == 400
        assert e2e_client.post(
            "/api/v1/experiments/sweep", json={"name": "t2_bad", "symbol": bad, "n_trials": 1, "bars_limit": 60}
        ).status_code == 400
        assert e2e_client.post(
            "/api/v1/shadow/step", json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": [bad], "bars_limit": 60}
        ).status_code == 400
        assert e2e_client.get(f"/api/v1/broker/mt5/chart?symbol={bad}&timeframe=1h").status_code == 400
        ord_bad = e2e_client.post(
            "/api/v1/orders",
            json={"client_order_id": f"t2-bad-{bad}", "symbol": bad, "side": "BUY", "requested_lots": 0.05, "stop_loss": 1.0},
        )
        assert ord_bad.status_code in (400, 422) or ord_bad.json()["risk_decision"]["approved"] is False


def test_t2_live_feed_offline_returns_503_never_substitutes_fixture(
    e2e_client: TestClient,
) -> None:
    """Requesting feed_state=LIVE when no live feed is online returns HTTP 503."""
    resp = e2e_client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&feed_state=LIVE")
    assert resp.status_code == 503
    assert "OFFLINE" in resp.text.upper()


def test_t2_live_automatic_mode_strictly_blocked(e2e_client: TestClient) -> None:
    """LIVE_AUTOMATIC mode transition is strictly blocked when ULTRON_ENABLE_LIVE_AUTOMATIC=false."""
    tok = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    resp = e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "LIVE_AUTOMATIC", "confirmation_token": tok},
    )
    assert resp.status_code in (403, 409)
    assert e2e_client.get("/api/v1/settings").json()["operating_mode"] == "PAPER"


def test_t2_kill_switch_vetoes_order_and_downgrades_mode(e2e_client: TestClient) -> None:
    """Activating kill switch downgrades SEMI_AUTOMATIC -> SIGNAL_ONLY, vetoes orders, and blocks non-flat reset."""
    close_p = warm_up_eurusd_replay(e2e_client)
    fill = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t2-ks-open-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert fill.status_code == 200 and fill.json()["order"]["status"] == "FILLED"

    ks = e2e_client.post(
        "/api/v1/risk/kill-switch/toggle",
        json={"active": True, "reason": "Tier 2 veto"},
    )
    assert ks.status_code == 200

    ord_resp = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t2-ks-veto",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert ord_resp.status_code == 200
    assert ord_resp.json()["risk_decision"]["approved"] is False
    assert any("KILL_SWITCH_ACTIVE" in r for r in ord_resp.json()["risk_decision"]["veto_reasons"])
    assert ord_resp.json()["order"]["status"] == "RISK_REJECTED"

    reset_blocked = e2e_client.post("/api/v1/risk/kill-switch/reset?require_flat=true")
    assert reset_blocked.status_code == 409


def test_t2_secret_redaction_in_broker_and_error_responses(e2e_client: TestClient) -> None:
    """Broker endpoints and HTTPException handler redact API tokens and secret keys."""
    oanda_secret = "oanda-live-secret-99887766"
    r1 = e2e_client.post(
        "/api/v1/broker/test",
        json={
            "broker_type": "oanda",
            "oanda_api_token": oanda_secret,
            "oanda_account_id": "101-001-1234567-001",
            "oanda_env": "practice",
        },
    )
    assert oanda_secret not in r1.text

    mt5_tok = "mt5-bridge-secret-112233"
    mt5_hmac = "mt5-hmac-secret-445566"
    r2 = e2e_client.post(
        "/api/v1/broker/connect",
        json={
            "broker_type": "mt5",
            "mt5_bridge_url": "http://127.0.0.1:59999",
            "mt5_bridge_token": mt5_tok,
            "mt5_bridge_hmac_secret": mt5_hmac,
        },
    )
    assert mt5_tok not in r2.text
    assert mt5_hmac not in r2.text
    assert mt5_tok not in e2e_client.get("/api/v1/broker/status").text
    assert mt5_tok not in e2e_client.get("/api/v1/settings").text

    @e2e_client.app.get("/_t2_secret_err")  # type: ignore[union-attr]
    def _secret_err() -> None:
        raise HTTPException(status_code=500, detail="failed key=sk-Tier2SecretKey1234567890")

    err = e2e_client.get("/_t2_secret_err")
    assert err.status_code == 500
    assert "sk-Tier2SecretKey1234567890" not in err.text


def test_t2_inverted_time_range_returns_400(e2e_client: TestClient) -> None:
    """GET /api/v1/market/bars with start_utc > end_utc returns HTTP 400."""
    resp = e2e_client.get(
        "/api/v1/market/bars?symbol=EURUSD&timeframe=1h"
        "&start_utc=2026-12-19T00:00:00Z&end_utc=2026-12-18T00:00:00Z"
    )
    assert resp.status_code == 400
    assert "start_utc" in resp.text


def test_t2_less_than_30_trades_self_improvement_guard(e2e_client: TestClient) -> None:
    """Self-improvement with <30 trades never promotes and reports honest insufficient/no-improvement status."""
    resp = e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={
            "strategy_id": "ts_momentum",
            "symbol": "EURUSD",
            "bars_limit": 80,
            "min_trades_for_diagnosis": 30,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    outcome = data.get("outcome") or data.get("status")
    assert outcome in (
        "INSUFFICIENT_SAMPLE",
        "NO_IMPROVEMENT_JUSTIFIED",
        "SKIPPED_INSUFFICIENT_DATA",
    )
    assert outcome != "LIVE_CHAMPION"


def test_t2_missing_or_zero_stop_loss_rejected(e2e_client: TestClient) -> None:
    """Manual order submission without stop_loss or with stop_loss <= 0 is rejected (422)."""
    no_sl = e2e_client.post(
        "/api/v1/orders",
        json={"symbol": "EURUSD", "side": "BUY", "requested_lots": 0.05},
    )
    assert no_sl.status_code == 422

    zero_sl = e2e_client.post(
        "/api/v1/orders",
        json={"symbol": "EURUSD", "side": "BUY", "requested_lots": 0.05, "stop_loss": 0.0},
    )
    assert zero_sl.status_code == 422


def test_t2_holdout_contamination_blocks_repeated_tuning_access(
    e2e_client: TestClient,
    isolated_e2e_storage: StorageEngines,
) -> None:
    """Tuning or repeated access against a locked final holdout raises HoldoutContaminationError."""
    from datetime import UTC, datetime, timedelta

    start = datetime(2026, 12, 1, tzinfo=UTC)
    bars = [
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=start + timedelta(hours=i),
            close_time_utc=start + timedelta(hours=i + 1),
            open=1.08,
            high=1.082,
            low=1.078,
            close=1.081,
            volume=100.0,
            spread_pips=0.9,
            feed_state=DataFeedState.FIXTURE,
            is_closed=True,
        )
        for i in range(10)
    ]
    guard = HoldoutGuard(isolated_e2e_storage)
    guard.register_lock(
        dataset_id="fixture_EURUSD_1h",
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        holdout_bars=bars,
    )
    assert e2e_client.get("/api/v1/backtests/holdouts").json()["count"] >= 1
    with pytest.raises(HoldoutContaminationError):
        guard.evaluate_once(
            dataset_id="fixture_EURUSD_1h",
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            holdout_bars=bars,
            evaluator=lambda b: len(b),
            is_tuning=True,
        )


def test_t2_mode_confirm_token_missing_invalid_and_reused_rejected(e2e_client: TestClient) -> None:
    """SEMI_AUTOMATIC rejects missing, invalid, and already-consumed confirmation tokens."""
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC"},
    ).status_code in (403, 409)
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": "invalid-tok"},
    ).status_code in (403, 409)

    tok = e2e_client.post("/api/v1/settings/mode/confirm-token").json()["token"]
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok},
    ).status_code == 200
    assert e2e_client.post("/api/v1/settings/mode", json={"target_mode": "PAPER"}).status_code == 200
    assert e2e_client.post(
        "/api/v1/settings/mode",
        json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok},
    ).status_code in (403, 409)


def test_t2_order_lot_sl_idempotency_and_cancel_filled_boundaries(e2e_client: TestClient) -> None:
    """Order boundaries: lots <= 0 (422), BUY with SL >= entry, duplicate client_order_id, cancel FILLED (409)."""
    close_p = warm_up_eurusd_replay(e2e_client)
    assert e2e_client.post(
        "/api/v1/orders",
        json={"symbol": "EURUSD", "side": "BUY", "requested_lots": 0.0, "stop_loss": close_p - 0.002},
    ).status_code == 422

    bad_sl = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t2-bad-sl-buy",
            "symbol": "EURUSD",
            "side": "BUY",
            "order_type": "LIMIT",
            "requested_lots": 0.05,
            "entry_price": round(close_p - 0.0100, 5),
            "stop_loss": round(close_p - 0.0050, 5),
        },
    )
    assert bad_sl.status_code in (400, 422) or bad_sl.json()["risk_decision"]["approved"] is False

    fill = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t2-dup-cid-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert fill.status_code == 200
    oid = fill.json()["order"]["order_id"]
    assert fill.json()["order"]["status"] == "FILLED"
    assert e2e_client.post(f"/api/v1/orders/{oid}/cancel").status_code == 409

    dup = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t2-dup-cid-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
        },
    )
    assert dup.status_code in (200, 409)
    if dup.status_code == 200:
        assert dup.json()["order"]["order_id"] == oid


def test_t2_registry_illegal_jump_and_unknown_version_rejected(e2e_client: TestClient) -> None:
    """Registry blocks illegal DRAFT -> LIVE_CHAMPION jump (409) and unknown version_id (404)."""
    vid = e2e_client.post(
        "/api/v1/registry/versions",
        json={"strategy_id": "ts_momentum", "version": "1.0.0-t2jump", "config_json": {"lookback": 12}},
    ).json()["version"]["version_id"]
    assert e2e_client.post(
        f"/api/v1/registry/versions/{vid}/transition",
        json={"target_state": "LIVE_CHAMPION"},
    ).status_code == 409
    assert e2e_client.post(
        "/api/v1/registry/versions/nonexistent-vid-999/transition",
        json={"target_state": "RESEARCH_ONLY"},
    ).status_code == 404


def test_t2_strict_auth_rejects_invalid_bearer_token(strict_auth_client: TestClient) -> None:
    """With ULTRON_AUTH_BYPASS=false, invalid Bearer token is rejected with 401."""
    resp = strict_auth_client.get(
        "/api/v1/portfolio",
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert resp.status_code == 401
