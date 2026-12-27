"""Integration tests for /api/v1/broker/*, /api/v1/downloads/android.apk, and ULTRON_AUTH_BYPASS."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ultron_api import create_app
from ultron_api.routes import downloads as downloads_module
from ultron_common.config import UltronSettings
from ultron_lab import LabRunner
from ultron_storage import StorageEngines


def _make_client(storage: StorageEngines, tmp_path: Path) -> TestClient:
    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=storage.core_url,
        lab_database_url=storage.lab_url,
        enable_live_automatic=False,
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
        rate_limit_max_requests=500,
    )
    return TestClient(app)


def test_broker_endpoints_and_ws_broadcast_with_auth_bypass(
    isolated_storage: StorageEngines,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ULTRON_AUTH_BYPASS", "true")
    with _make_client(isolated_storage, tmp_path) as client:
        # Verify auth-bypass works on all 4 WebSocket channels
        for channel in ("market", "signals", "orders", "system"):
            with client.websocket_connect(f"/ws/{channel}") as ws:
                hello = ws.receive_json()
                assert hello["type"] == f"{channel}.connected"
                assert hello["data"]["channel"] == channel

        # Open /ws/system to observe broker.connected and broker.disconnected broadcasts
        with client.websocket_connect("/ws/system") as ws_sys:
            hello = ws_sys.receive_json()
            assert hello["type"] == "system.connected"

            r_status = client.get("/api/v1/broker/status")
            assert r_status.status_code == 200
            assert r_status.json()["active_broker"] == "paper"

            # Test simulated without mutating active broker
            r_test = client.post("/api/v1/broker/test", json={"broker_type": "simulated"})
            assert r_test.status_code == 200
            assert r_test.json()["reachable"] is True
            assert client.get("/api/v1/broker/status").json()["active_broker"] == "paper"

            # Connect to simulated
            r_conn = client.post("/api/v1/broker/connect", json={"broker_type": "simulated"})
            assert r_conn.status_code == 200
            assert r_conn.json()["active_broker"] == "simulated"
            ev_conn = ws_sys.receive_json()
            assert ev_conn["type"] == "broker.connected"
            assert ev_conn["data"]["active_broker"] == "simulated"

            # Connect to OANDA -> token must not leak in response or WS event
            secret_tok = "oanda-secret-tok-xyz"
            r_oanda = client.post(
                "/api/v1/broker/connect",
                json={
                    "broker_type": "oanda",
                    "oanda_api_token": secret_tok,
                    "oanda_account_id": "101-001-0001",
                    "oanda_env": "practice",
                },
            )
            assert r_oanda.status_code == 200
            assert secret_tok not in r_oanda.text
            ev_oanda = ws_sys.receive_json()
            assert ev_oanda["type"] == "broker.connected"
            assert secret_tok not in str(ev_oanda)

            # Disconnect reverts to paper
            r_disc = client.post("/api/v1/broker/disconnect")
            assert r_disc.status_code == 200
            assert r_disc.json()["active_broker"] == "paper"
            ev_disc = ws_sys.receive_json()
            assert ev_disc["type"] == "broker.disconnected"
            assert ev_disc["data"]["active_broker"] == "paper"

        # MT5 discovery endpoints
        r_terms = client.get("/api/v1/broker/mt5/terminals")
        assert r_terms.status_code == 200
        assert r_terms.json()["state"] == "OFFLINE"

        r_mw = client.get("/api/v1/broker/mt5/market-watch")
        assert r_mw.status_code == 200
        assert r_mw.json()["state"] == "OFFLINE"

        r_chart = client.get("/api/v1/broker/mt5/chart?symbol=EURUSD&timeframe=H1&limit=50")
        assert r_chart.status_code == 200
        assert r_chart.json()["symbol"] == "EURUSD"
        assert r_chart.json()["state"] == "OFFLINE"

        r_bad_chart = client.get("/api/v1/broker/mt5/chart?symbol=BTCUSD")
        assert r_bad_chart.status_code == 400
        assert r_bad_chart.json()["error_code"] == "UNIVERSE_VALIDATION_ERROR"


def test_downloads_android_apk_404_and_200(
    isolated_storage: StorageEngines,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing_apk = tmp_path / "missing.apk"
    monkeypatch.setattr(downloads_module, "_APK_PATH", missing_apk)

    with _make_client(isolated_storage, tmp_path) as client:
        r_404 = client.get("/api/v1/downloads/android.apk")
        assert r_404.status_code == 404

        built_apk = tmp_path / "ultron-android.apk"
        built_apk.write_bytes(b"PK\x03\x04dummy-apk-payload")
        monkeypatch.setattr(downloads_module, "_APK_PATH", built_apk)

        r_200 = client.get("/api/v1/downloads/android.apk")
        assert r_200.status_code == 200
        assert r_200.headers["content-type"].startswith("application/vnd.android.package-archive")
        assert "ultron-android.apk" in r_200.headers.get("content-disposition", "")
        assert r_200.content == b"PK\x03\x04dummy-apk-payload"
