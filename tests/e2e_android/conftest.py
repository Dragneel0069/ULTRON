"""Shared opaque-box E2E test harness for ULTRON Android & Backend (Tiers 1-4)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ultron_api import create_app
from ultron_common.config import UltronSettings
from ultron_lab import LabRunner
from ultron_storage import DatasetORM, StorageEngines


def _seed_default_dataset(storage: StorageEngines) -> None:
    """Seed a deterministic fixture dataset row for quality & provenance E2E checks."""
    with storage.core_session() as session:
        if session.get(DatasetORM, "fixture_EURUSD_1h") is None:
            session.add(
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
                    quality_report={"passed": True, "missing_bars": 0},
                )
            )


@pytest.fixture()
def isolated_e2e_storage(tmp_path: Path) -> Iterator[StorageEngines]:
    """Provide isolated Core & Lab SQLite databases with all tables created."""
    core_db = tmp_path / "ultron_core_e2e.db"
    lab_db = tmp_path / "ultron_lab_e2e.db"
    engines = StorageEngines(
        core_url=f"sqlite:///{core_db.as_posix()}",
        lab_url=f"sqlite:///{lab_db.as_posix()}",
    )
    engines.create_all_tables()
    _seed_default_dataset(engines)
    try:
        yield engines
    finally:
        engines.dispose()


@pytest.fixture()
def e2e_client(
    isolated_e2e_storage: StorageEngines,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    """FastAPI TestClient in test mode with ULTRON_AUTH_BYPASS=true (no-login operator access)."""
    monkeypatch.setenv("ULTRON_AUTH_BYPASS", "true")
    monkeypatch.setenv("ULTRON_ENABLE_LIVE_AUTOMATIC", "false")
    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=isolated_e2e_storage.core_url,
        lab_database_url=isolated_e2e_storage.lab_url,
    )
    lab = LabRunner(
        settings=settings,
        storage=isolated_e2e_storage,
        registry_index_path=tmp_path / "manifest_index.json",
    )
    app = create_app(
        settings=settings,
        storage=isolated_e2e_storage,
        lab=lab,
        lab_use_subprocess=False,
        rate_limit_max_requests=2000,
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def strict_auth_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    """FastAPI TestClient with ULTRON_AUTH_BYPASS=false to verify strict 401 enforcement."""
    monkeypatch.setenv("ULTRON_AUTH_BYPASS", "false")
    monkeypatch.setenv("ULTRON_ENABLE_LIVE_AUTOMATIC", "false")
    core_db = tmp_path / "ultron_core_strict.db"
    lab_db = tmp_path / "ultron_lab_strict.db"
    engines = StorageEngines(
        core_url=f"sqlite:///{core_db.as_posix()}",
        lab_url=f"sqlite:///{lab_db.as_posix()}",
    )
    engines.create_all_tables()
    _seed_default_dataset(engines)
    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=engines.core_url,
        lab_database_url=engines.lab_url,
    )
    lab = LabRunner(
        settings=settings,
        storage=engines,
        registry_index_path=tmp_path / "manifest_index_strict.json",
    )
    app = create_app(
        settings=settings,
        storage=engines,
        lab=lab,
        lab_use_subprocess=False,
        rate_limit_max_requests=2000,
    )
    try:
        with TestClient(app) as client:
            yield client
    finally:
        engines.dispose()


def ws_receive_connected(
    client: TestClient,
    channel: str,
    **connect_kwargs: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Connect to /ws/{channel}, verify connected envelope, send ping, verify ack envelope."""
    with client.websocket_connect(f"/ws/{channel}", **connect_kwargs) as ws:
        hello = ws.receive_json()
        assert hello["type"] == f"{channel}.connected"
        assert hello["seq"] >= 1
        assert "ts_utc" in hello
        assert hello["data"]["channel"] == channel

        ws.send_text("ping")
        ack = ws.receive_json()
        assert ack["type"] == f"{channel}.ack"
        assert ack["seq"] > hello["seq"]
        return hello, ack


def warm_up_eurusd_replay(client: TestClient) -> float:
    """Seek replay cursor so ATR is warmed up and return latest EURUSD close price."""
    seek_resp = client.post(
        "/api/v1/market/replay/control",
        json={"action": "seek", "target_utc": "2026-12-18T20:00:00Z"},
    )
    assert seek_resp.status_code == 200, seek_resp.text
    bars_resp = client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=1")
    assert bars_resp.status_code == 200, bars_resp.text
    bars = bars_resp.json()["bars"]
    assert len(bars) == 1
    return float(bars[-1]["close"])
