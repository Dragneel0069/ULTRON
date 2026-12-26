"""Integration tests for M6: FastAPI REST (/api/v1/*), RBAC, rate limiting, and WebSockets (/ws/*)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ultron_api import create_app
from ultron_common.config import UltronSettings
from ultron_common.enums import OrderSide, OrderStatus, OrderType
from ultron_lab import LabRunner
from ultron_storage import DatasetORM, OrderORM, StorageEngines


def _make_client(
    storage: StorageEngines,
    tmp_path: Path,
    *,
    rate_limit_max_requests: int = 500,
) -> TestClient:
    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=storage.core_url,
        lab_database_url=storage.lab_url,
    )
    lab = LabRunner(
        settings=settings,
        storage=storage,
        registry_index_path=tmp_path / "manifest_index.json",
    )
    app = create_app(
        settings=settings,
        storage=storage,
        lab=lab,
        lab_use_subprocess=False,
        rate_limit_max_requests=rate_limit_max_requests,
    )
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_api_auth_rbac_and_all_rest_endpoints(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    # Seed a dataset row so /datasets/{id}/quality works cleanly
    with isolated_storage.core_session() as s:
        s.add(
            DatasetORM(
                dataset_id="fixture_EURUSD_1h",
                symbol="EURUSD",
                timeframe="1h",
                version="1.0.0",
                sha256="a" * 64,
                storage_path="data/fixtures/EURUSD_1h.parquet",
                file_format="parquet",
                row_count=720,
                start_utc=datetime(2026, 11, 1, tzinfo=UTC),
                end_utc=datetime(2026, 12, 18, tzinfo=UTC),
                source_adapter="fixture_generator",
                quality_passed=True,
                quality_report={"passed": True},
            )
        )

    with _make_client(isolated_storage, tmp_path) as client:
        # 1. Health & Metrics (unauthenticated allowed)
        assert client.get("/").status_code == 200
        assert client.get("/api/v1/health/live").status_code == 200
        assert client.get("/api/v1/health/ready").json()["status"] == "ready"
        health = client.get("/api/v1/health").json()
        assert health["operating_mode"] == "PAPER"
        assert health["enable_live_automatic"] is False
        assert "ultron_" in client.get("/metrics").text

        # 2. Auth & RBAC enforcement (protected GETs & POST /reports/generate require VIEWER -> 401 anon)
        assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.get("/api/v1/market/instruments").status_code == 401
        assert client.get("/api/v1/portfolio").status_code == 401
        assert client.post("/api/v1/reports/generate", json={"title": "Anon"}).status_code == 401

        viewer_h = _login(client, "viewer", "ultron-viewer-dev")
        researcher_h = _login(client, "researcher", "ultron-researcher-dev")
        operator_h = _login(client, "operator", "ultron-operator-dev")
        admin_h = _login(client, "admin", "ultron-admin-dev")

        assert client.get("/api/v1/auth/me", headers=viewer_h).json()["role"] == "VIEWER"
        assert client.get("/api/v1/auth/sessions", headers=admin_h).json()["count"] >= 4

        # Role barriers (403)
        assert client.post("/api/v1/backtests", json={}, headers=viewer_h).status_code == 403
        assert (
            client.post(
                "/api/v1/orders",
                json={"symbol": "EURUSD", "side": "BUY", "stop_loss": 1.05},
                headers=researcher_h,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/settings/mode",
                json={"target_mode": "LIVE_AUTOMATIC"},
                headers=operator_h,
            ).status_code
            == 403
        )

        # Logout revokes session immediately, then re-login viewer for read assertions
        assert client.post("/api/v1/auth/logout", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/auth/me", headers=viewer_h).status_code == 401
        viewer_h = _login(client, "viewer", "ultron-viewer-dev")

        # 3. Market & Intelligence
        assert client.get("/api/v1/market/instruments", headers=viewer_h).json()["count"] == 12
        bars_resp = client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=50", headers=viewer_h)
        assert bars_resp.status_code == 200 and bars_resp.json()["count"] == 50
        assert client.get("/api/v1/market/bars?symbol=EURUSD&feed_state=LIVE", headers=viewer_h).status_code == 503
        assert client.get("/api/v1/market/ticks?symbol=XAUUSD&limit=10", headers=viewer_h).json()["count"] == 10
        assert client.get("/api/v1/market/feed-status", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/market/datasets", headers=viewer_h).json()["count"] == 1
        assert client.get("/api/v1/market/datasets/fixture_EURUSD_1h/quality", headers=viewer_h).json()["quality_report"]["passed"] is True

        assert client.post(
            "/api/v1/market/replay/step",
            json={"symbols": ["EURUSD"], "timeframe": "1h"},
            headers=operator_h,
        ).status_code == 200
        assert (
            client.post(
                "/api/v1/market/replay/control",
                json={"action": "pause"},
                headers=operator_h,
            ).json()["paused"]
            is True
        )

        assert client.get("/api/v1/intelligence/indicators?symbol=EURUSD", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/intelligence/structure?symbol=EURUSD", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/intelligence/forex", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/intelligence/gold", headers=viewer_h).status_code == 200
        assert len(client.get("/api/v1/intelligence/regime?symbol=XAUUSD", headers=viewer_h).json()["regime_probabilities"]) == 10

        # 4. Agents, Strategies, Signals
        assert client.get("/api/v1/agents/status", headers=viewer_h).json()["agent_count"] == 17
        run_out = client.post(
            "/api/v1/agents/run",
            json={"symbol": "EURUSD", "timeframe": "1h"},
            headers=researcher_h,
        ).json()
        assert run_out["completed"] is True
        assert client.get("/api/v1/agents/runs", headers=viewer_h).json()["count"] >= 16
        assert client.get(f"/api/v1/agents/runs/{run_out['run_id']}/evidence", headers=viewer_h).json()["count"] >= 1

        assert client.get("/api/v1/strategies", headers=viewer_h).json()["count"] == 10
        assert client.get("/api/v1/strategies/manifests", headers=viewer_h).json()["approved_count"] == 0
        assert (
            client.post(
                "/api/v1/strategies/ts_momentum/toggle",
                json={"target": "shadow", "enabled": True},
                headers=operator_h,
            ).json()["shadow_enabled"]
            is True
        )

        eval_sig = client.post(
            "/api/v1/signals/evaluate",
            json={"symbols": ["EURUSD"], "timeframe": "1h"},
            headers=operator_h,
        )
        assert eval_sig.status_code == 200
        assert client.get("/api/v1/signals", headers=viewer_h).json()["count"] >= 10
        assert client.get("/api/v1/signals/arbitration", headers=viewer_h).status_code == 200

        # 5. Risk, Orders, Positions, Portfolio, Journal
        assert client.get("/api/v1/risk/limits", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/risk/exposure", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/risk/drawdown", headers=viewer_h).status_code == 200

        # One replay candle cannot establish ATR. Verify rejection before warming up.
        cold = client.post(
            "/api/v1/orders",
            json={"client_order_id": "cold", "symbol": "EURUSD", "side": "BUY",
                  "requested_lots": 0.05, "stop_loss": 1.0},
            headers=operator_h,
        )
        assert cold.json()["risk_decision"]["veto_reasons"] == ["VOLATILITY_UNAVAILABLE"]
        assert client.post(
            "/api/v1/market/replay/control",
            json={"action": "seek", "target_utc": "2026-12-18T20:00:00Z"},
            headers=operator_h,
        ).status_code == 200
        eur_bars_resp = client.get("/api/v1/market/bars?symbol=EURUSD&limit=1", headers=viewer_h)
        assert eur_bars_resp.status_code == 200
        eur_close = float(eur_bars_resp.json()["bars"][-1]["close"])

        ord_resp = client.post(
            "/api/v1/orders",
            json={
                "client_order_id": "api-ord-1",
                "symbol": "EURUSD",
                "side": "BUY",
                "requested_lots": 0.05,
                "stop_loss": round(eur_close - 0.0030, 5),
                "take_profit": round(eur_close + 0.0060, 5),
            },
            headers=operator_h,
        )
        assert ord_resp.status_code == 200
        ord_data = ord_resp.json()["order"]
        assert ord_data["status"] == "FILLED"
        # Cancelling a terminal FILLED order returns 409
        assert client.post(f"/api/v1/orders/{ord_data['order_id']}/cancel", headers=operator_h).status_code == 409

        assert client.get("/api/v1/orders", headers=viewer_h).json()["count"] >= 1
        assert client.get(f"/api/v1/orders/{ord_data['order_id']}/events", headers=viewer_h).json()["count"] >= 4
        assert client.get("/api/v1/risk/decisions", headers=viewer_h).json()["count"] >= 1

        positions = client.get("/api/v1/positions?status=OPEN", headers=viewer_h).json()["positions"]
        assert len(positions) >= 1
        pos_id = positions[0]["position_id"]
        assert client.post(f"/api/v1/positions/{pos_id}/close", json={}, headers=operator_h).status_code == 200

        # Submit resting LIMIT order (now flat on EURUSD) and cancel via POST /api/v1/orders/{order_id}/cancel
        lim_resp = client.post(
            "/api/v1/orders",
            json={
                "client_order_id": "api-lim-cancel-1",
                "symbol": "EURUSD",
                "side": "BUY",
                "order_type": "LIMIT",
                "requested_lots": 0.05,
                "entry_price": round(eur_close - 0.0200, 5),
                "stop_loss": round(eur_close - 0.0250, 5),
            },
            headers=operator_h,
        )
        assert lim_resp.status_code == 200
        lim_data = lim_resp.json()["order"]
        assert lim_data["status"] == "ACKNOWLEDGED"
        assert client.post(f"/api/v1/orders/{lim_data['order_id']}/cancel", headers=viewer_h).status_code == 403
        cancel_resp = client.post(
            f"/api/v1/orders/{lim_data['order_id']}/cancel",
            json={"rationale": "Operator cancel resting limit"},
            headers=operator_h,
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["order"]["status"] == "CANCELLED"
        assert client.get("/api/v1/orders", headers=viewer_h).json()["count"] >= 2

        # Seed an order in RECONCILIATION_REQUIRED and reconcile via API
        ts = datetime(2026, 12, 18, tzinfo=UTC)
        with isolated_storage.core_session() as s:
            s.add(
                OrderORM(
                    order_id="api-recon-1",
                    client_order_id="cid-api-recon-1",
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
        rec_resp = client.post(
            "/api/v1/orders/api-recon-1/reconcile",
            json={"rationale": "Confirmed cancelled", "manual_target_status": "CANCELLED"},
            headers=operator_h,
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["order"]["status"] == "CANCELLED"

        # Kill switch toggle & reset
        assert (
            client.post(
                "/api/v1/risk/kill-switch/toggle",
                json={"active": True, "reason": "API test"},
                headers=operator_h,
            ).json()["kill_switch"]["active"]
            is True
        )
        assert (
            client.post(
                "/api/v1/risk/kill-switch/reset?require_flat=false",
                headers=operator_h,
            ).json()["kill_switch"]["active"]
            is False
        )

        assert client.get("/api/v1/portfolio", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/portfolio/equity-curve", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/portfolio/exposure", headers=viewer_h).status_code == 200

        # Journal CRUD & export
        j_create = client.post(
            "/api/v1/journal",
            json={"symbol": "EURUSD", "title": "API Trade Note", "body": "Clean setup", "tags": ["test"]},
            headers=operator_h,
        )
        assert j_create.status_code == 200
        j_id = j_create.json()["entry_id"]
        assert client.get("/api/v1/journal", headers=viewer_h).json()["count"] >= 1
        assert client.patch(f"/api/v1/journal/{j_id}", json={"title": "Updated"}, headers=operator_h).json()["title"] == "Updated"
        j_csv = client.get("/api/v1/journal/export?format=csv", headers=viewer_h).text
        assert "API" in j_csv or "Updated" in j_csv
        assert client.get("/api/v1/journal/export?format=json", headers=viewer_h).status_code == 200
        assert client.delete(f"/api/v1/journal/{j_id}", headers=operator_h).json()["deleted"] is True

        # 6. Backtests, Holdouts, Experiments, Shadow, Registry
        bt = client.post(
            "/api/v1/backtests",
            json={"strategy_ids": ["ts_momentum"], "symbols": ["EURUSD"], "timeframe": "1h", "bars_limit": 100},
            headers=researcher_h,
        )
        assert bt.status_code == 200
        bt_id = bt.json()["backtest_id"]
        assert client.get("/api/v1/backtests", headers=viewer_h).json()["count"] >= 1
        assert client.get(f"/api/v1/backtests/{bt_id}", headers=viewer_h).status_code == 200

        sw = client.post(
            "/api/v1/experiments/sweep",
            json={"name": "api_sweep", "strategy_id": "ma_trend_following", "symbol": "EURUSD", "n_trials": 2, "bars_limit": 100},
            headers=researcher_h,
        )
        assert sw.status_code == 200
        exp_id = sw.json()["experiment_id"]
        assert client.get("/api/v1/experiments", headers=viewer_h).json()["count"] >= 1
        assert client.get(f"/api/v1/experiments/{exp_id}/trials", headers=viewer_h).json()["count"] == 2

        sie = client.post(
            "/api/v1/experiments/self-improvement/run",
            json={"strategy_id": "ts_momentum", "symbol": "EURUSD", "bars_limit": 120},
            headers=researcher_h,
        )
        assert sie.status_code == 200
        assert client.get("/api/v1/experiments/self-improvement/cycles", headers=viewer_h).json()["count"] >= 1
        holdouts_resp = client.get("/api/v1/backtests/holdouts", headers=viewer_h)
        assert holdouts_resp.status_code == 200
        assert "holdouts" in holdouts_resp.json()

        # Unvalidated empty-metrics version fails evidence gate (409) at APPROVED
        no_ev_vid = client.post(
            "/api/v1/registry/versions",
            json={"strategy_id": "ts_momentum", "version": "0.0.1-noev", "config_json": {"lookback": 9}},
            headers=researcher_h,
        ).json()["version"]["version_id"]
        for nxt in ("RESEARCH_ONLY", "BACKTESTED", "VALIDATED", "PAPER_CANDIDATE", "SHADOW_ACTIVE", "PENDING_APPROVAL"):
            assert (
                client.post(
                    f"/api/v1/registry/versions/{no_ev_vid}/transition",
                    json={"target_state": nxt},
                    headers=researcher_h,
                ).status_code
                == 200
            )
        assert (
            client.post(
                f"/api/v1/registry/versions/{no_ev_vid}/transition",
                json={"target_state": "APPROVED"},
                headers=operator_h,
            ).status_code
            == 409
        )

        ver_resp = client.post(
            "/api/v1/registry/versions",
            json={
                "strategy_id": "ts_momentum",
                "version": "1.0.0-api",
                "config_json": {"lookback": 12},
                "dataset_provenance": {"dataset_id": "fixture_EURUSD_1h"},
                "validation_metrics": {"oos_sharpe": 1.15},
            },
            headers=researcher_h,
        )
        assert ver_resp.status_code == 200
        vid = ver_resp.json()["version"]["version_id"]
        assert client.get("/api/v1/registry/strategies", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/registry/versions", headers=viewer_h).json()["count"] >= 2

        sh_step = client.post(
            "/api/v1/shadow/step",
            json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["EURUSD"], "bars_limit": 100},
            headers=researcher_h,
        )
        assert sh_step.status_code == 200
        assert client.get("/api/v1/shadow/evaluations", headers=viewer_h).json()["count"] >= 1
        assert client.get("/api/v1/shadow/positions", headers=viewer_h).status_code == 200

        for nxt in ("RESEARCH_ONLY", "BACKTESTED", "VALIDATED", "PAPER_CANDIDATE", "SHADOW_ACTIVE", "PENDING_APPROVAL"):
            assert (
                client.post(
                    f"/api/v1/registry/versions/{vid}/transition",
                    json={"target_state": nxt},
                    headers=researcher_h,
                ).status_code
                == 200
            )
        # RESEARCHER blocked from APPROVED (403); OPERATOR approves; ADMIN promotes & rolls back
        assert (
            client.post(
                f"/api/v1/registry/versions/{vid}/transition",
                json={"target_state": "APPROVED"},
                headers=researcher_h,
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/registry/versions/{vid}/transition",
                json={"target_state": "APPROVED"},
                headers=operator_h,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/registry/versions/{vid}/transition",
                json={"target_state": "LIVE_CHAMPION"},
                headers=admin_h,
            ).status_code
            == 200
        )
        assert client.get(f"/api/v1/registry/versions/{vid}/approvals", headers=viewer_h).json()["count"] >= 8
        assert (
            client.post(
                f"/api/v1/registry/versions/{vid}/rollback",
                json={"rationale": "API rollback test"},
                headers=admin_h,
            ).json()["version"]["state"]
            == "APPROVED"
        )

        # 7. Calendar, Reports (CSV/JSON/HTML/PDF), Settings
        assert client.get("/api/v1/calendar/events?as_of_utc=2026-12-18T12:00:00Z", headers=viewer_h).json()["count"] >= 1
        assert client.get("/api/v1/calendar/blackouts?as_of_utc=2026-12-18T12:00:00Z", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/calendar/macro?as_of_utc=2026-12-18T12:00:00Z", headers=viewer_h).json()["count"] >= 1

        assert client.post("/api/v1/reports/generate", json={"title": "Test"}, headers=viewer_h).status_code == 200
        assert client.get("/api/v1/reports/export?format=csv", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/reports/export?format=json", headers=viewer_h).status_code == 200
        assert "<html" in client.get("/api/v1/reports/export?format=html", headers=viewer_h).text.lower()
        pdf_resp = client.get("/api/v1/reports/export?format=pdf", headers=viewer_h)
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF-1.4")
        assert pdf_resp.content.rstrip().endswith(b"%%EOF")

        assert client.get("/api/v1/settings", headers=viewer_h).status_code == 200
        tok = client.post("/api/v1/settings/mode/confirm-token", headers=operator_h).json()["token"]
        assert (
            client.post(
                "/api/v1/settings/mode",
                json={"target_mode": "SEMI_AUTOMATIC", "confirmation_token": tok},
                headers=operator_h,
            ).json()["operating_mode"]
            == "SEMI_AUTOMATIC"
        )
        assert (
            client.patch(
                "/api/v1/settings/preferences",
                json={"display_timezone": "Asia/Kolkata"},
                headers=operator_h,
            ).json()["display_timezone"]
            == "Asia/Kolkata"
        )
        assert (
            client.patch(
                "/api/v1/settings/preferences",
                json={"display_timezone": "Invalid/Zone"},
                headers=operator_h,
            ).status_code
            == 400
        )


def test_api_websockets_rate_limiter_and_error_redaction(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    with _make_client(isolated_storage, tmp_path, rate_limit_max_requests=5) as client:
        # Unauthenticated WebSocket connections must be rejected (close code 1008)
        with pytest.raises(WebSocketDisconnect) as exc_info, client.websocket_connect("/ws/market"):
            pass
        assert exc_info.value.code == 1008

        viewer_h = _login(client, "viewer", "ultron-viewer-dev")
        token = viewer_h["Authorization"].split(" ", 1)[1]

        # Authenticated WebSocket typed envelopes across all 4 channels (query token & Bearer header)
        for idx, ch in enumerate(("market", "signals", "orders", "system")):
            ws_kwargs = {"headers": viewer_h} if idx == 0 else {}
            ws_url = f"/ws/{ch}" if idx == 0 else f"/ws/{ch}?token={token}"
            with client.websocket_connect(ws_url, **ws_kwargs) as ws:
                hello = ws.receive_json()
                assert hello["type"] == f"{ch}.connected"
                assert hello["seq"] >= 1
                assert "ts_utc" in hello
                assert hello["data"]["channel"] == ch

                ws.send_text("ping")
                ack = ws.receive_json()
                assert ack["type"] == f"{ch}.ack"
                assert ack["seq"] > hello["seq"]

        # Browser clients authenticate without placing the secret in the URL.
        with client.websocket_connect("/ws/system", subprotocols=["ultron-auth", token]) as ws:
            assert ws.accepted_subprotocol == "ultron-auth"
            assert ws.receive_json()["type"] == "system.connected"

        # Secret redaction on HTTPException
        @client.app.get("/_test_secret_err")  # type: ignore[union-attr]
        def _secret_err() -> None:
            raise HTTPException(status_code=500, detail="failed with key=sk-SecretKey1234567890")

        err_resp = client.get("/_test_secret_err")
        assert err_resp.status_code == 500
        assert "sk-SecretKey1234567890" not in err_resp.text

        # Sliding-window rate limit triggers 429 after 5 non-exempt calls (1 login + 1 err + 3 GETs)
        assert client.get("/api/v1/market/instruments", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/market/instruments", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/market/instruments", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/market/instruments", headers=viewer_h).status_code == 429
        # Health probes remain exempt
        assert client.get("/api/v1/health/live").status_code == 200
