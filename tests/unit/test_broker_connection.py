"""Unit tests for CoreRuntime.set_broker and BrokerConnectionService."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ultron_common.config import UltronSettings
from ultron_common.enums import OperatingMode, OrderSide, OrderStatus, OrderType, Timeframe
from ultron_common.errors import ConfigurationError, UniverseValidationError
from ultron_core import CoreRuntime
from ultron_observability import AuditEvent, AuditLogger
from ultron_storage import BrokerAccountORM, OrderORM, StorageEngines


def _make_core(
    storage: StorageEngines,
    tmp_path: Path,
    *,
    audit_sink: list[AuditEvent] | None = None,
) -> CoreRuntime:
    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=storage.core_url,
        lab_database_url=storage.lab_url,
        enable_live_automatic=False,
    )
    audit = AuditLogger(sink=audit_sink.append) if audit_sink is not None else None
    core = CoreRuntime(
        settings=settings,
        storage=storage,
        audit_logger=audit,
        account_id="paper-test-001",
    )
    core.startup(install_signals=False)
    return core


def test_connect_and_disconnect_all_broker_types_and_secret_redaction(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    recorded_audits: list[AuditEvent] = []
    core = _make_core(isolated_storage, tmp_path, audit_sink=recorded_audits)
    svc = core.broker_connection_service

    initial = svc.get_status()
    assert initial["active_broker"] == "paper"
    assert initial["state"] == "ONLINE"
    assert initial["reconciliation_required"] is False

    # Connect to simulated
    sim_status = svc.connect({"broker_type": "simulated", "account_id": "sim-test-001"})
    assert sim_status["active_broker"] == "simulated"
    assert sim_status["state"] == "ONLINE"
    assert core.broker.adapter_id == "simulated"
    assert core.execution_engine.broker is core.broker
    assert core.execution_engine.reconcile_service.broker is core.broker
    assert core.mode_machine.current_mode != OperatingMode.LIVE_AUTOMATIC

    with isolated_storage.core_session() as session:
        row = session.get(BrokerAccountORM, "sim-test-001")
        assert row is not None
        assert row.adapter_name == "simulated"

    # Connect to OANDA with secret token -> token must be redacted in audit and never echoed
    secret_token = "oanda-super-secret-token-999"
    oanda_status = svc.connect(
        {
            "broker_type": "oanda",
            "oanda_api_token": secret_token,
            "oanda_account_id": "101-001-9999",
            "oanda_env": "practice",
        }
    )
    assert oanda_status["active_broker"] == "oanda"
    assert oanda_status["environment"] == "practice"
    assert secret_token not in str(oanda_status)
    assert core.mode_machine.current_mode != OperatingMode.LIVE_AUTOMATIC

    # Connect to MT5 with secrets -> secrets must be redacted in audit and never echoed
    bridge_tok = "mt5-bridge-secret-token-123"
    hmac_sec = "mt5-hmac-secret-456"
    mt5_status = svc.connect(
        {
            "broker_type": "mt5",
            "mt5_bridge_url": "http://127.0.0.1:19999",
            "mt5_bridge_token": bridge_tok,
            "mt5_bridge_hmac_secret": hmac_sec,
        }
    )
    assert mt5_status["active_broker"] == "mt5"
    assert bridge_tok not in str(mt5_status)
    assert hmac_sec not in str(mt5_status)
    assert core.mode_machine.current_mode != OperatingMode.LIVE_AUTOMATIC

    # Verify audit records contain [REDACTED] and zero raw secrets
    assert any(ev.action == "BROKER_CONNECTED" for ev in recorded_audits)
    joined_audits = str([ev.model_dump() for ev in recorded_audits])
    assert secret_token not in joined_audits
    assert bridge_tok not in joined_audits
    assert hmac_sec not in joined_audits

    # Disconnect reverts to PaperBroker
    reverted = svc.disconnect()
    assert reverted["active_broker"] == "paper"
    assert reverted["state"] == "ONLINE"
    assert core.broker.adapter_id == "paper"
    assert core.execution_engine.broker.adapter_id == "paper"
    assert core.execution_engine.reconcile_service.broker.adapter_id == "paper"


def test_test_connection_does_not_mutate_active_broker(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    core = _make_core(isolated_storage, tmp_path)
    svc = core.broker_connection_service

    original_broker = core.broker
    res_sim = svc.test_connection({"broker_type": "simulated", "account_id": "sim-probe"})
    assert res_sim["reachable"] is True
    assert res_sim["state"] == "ONLINE"
    assert res_sim["account_snapshot"] is not None
    assert core.broker is original_broker

    # Unconfigured OANDA -> BLOCKED, non-mutating
    res_oanda = svc.test_connection({"broker_type": "oanda", "oanda_api_token": "", "oanda_account_id": ""})
    assert res_oanda["reachable"] is False
    assert res_oanda["state"] == "BLOCKED"
    assert core.broker is original_broker

    with pytest.raises(ConfigurationError):
        svc.test_connection({"broker_type": "invalid_broker"})


def test_reconciliation_required_flag_detected(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    core = _make_core(isolated_storage, tmp_path)
    assert core.broker_connection_service.get_status()["reconciliation_required"] is False

    now = datetime.now(UTC)
    with isolated_storage.core_session() as session:
        session.add(
            OrderORM(
                order_id="recon-order-id-1",
                client_order_id="recon-order-1",
                account_id="paper-test-001",
                strategy_id="test_strat",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                requested_lots=0.1,
                status=OrderStatus.RECONCILIATION_REQUIRED.value,
                created_at_utc=now,
                updated_at_utc=now,
            )
        )

    assert core.broker_connection_service.get_status()["reconciliation_required"] is True


def test_mt5_discovery_offline_and_universe_validation(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    core = _make_core(isolated_storage, tmp_path)
    svc = core.broker_connection_service

    terms = svc.list_mt5_terminals()
    assert terms["state"] == "OFFLINE"
    assert terms["terminals"] == []

    mw = svc.get_mt5_market_watch()
    assert mw["state"] == "OFFLINE"
    assert mw["symbols"] == []

    chart = svc.get_mt5_chart("XAUUSD", timeframe="H1", limit=50)
    assert chart["symbol"] == "XAUUSD"
    assert chart["timeframe"] == Timeframe.H1.value
    assert chart["state"] == "OFFLINE"
    assert chart["bars"] == []

    for bad_sym in ("BTCUSD", "AAPL", "XAGUSD"):
        with pytest.raises(UniverseValidationError):
            svc.get_mt5_chart(bad_sym)
