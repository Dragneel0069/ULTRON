"""Deterministic offline end-to-end platform test for ULTRON Core + Lab + API."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from ultron_api import create_app
from ultron_common.config import UltronSettings
from ultron_common.enums import DataFeedState, OperatingMode, OrderSide, RegistryState, Timeframe
from ultron_common.schemas import OrderRequest
from ultron_core import CoreRuntime
from ultron_lab import LabRunner
from ultron_storage import JournalEntryORM, OrderORM, PortfolioSnapshotORM, StorageEngines


def test_end_to_end_platform_lifecycle_and_restart_persistence(tmp_path: Path) -> None:
    core_db = tmp_path / "e2e_core.db"
    lab_db = tmp_path / "e2e_lab.db"
    reg_index = tmp_path / "manifest_index.json"

    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        core_database_url=f"sqlite:///{core_db.as_posix()}",
        lab_database_url=f"sqlite:///{lab_db.as_posix()}",
    )
    assert settings.ultron_mode == OperatingMode.PAPER
    assert settings.enable_live_automatic is False

    # 1. Core Boot #1: Replay warmup + Paper execution + Journal & Portfolio persistence
    storage1 = StorageEngines(settings.core_database_url, settings.lab_database_url)
    storage1.create_all_tables()
    core1 = CoreRuntime(settings=settings, storage=storage1, initial_mode=OperatingMode.PAPER)
    core1.startup()
    assert core1.mode_machine.enable_live_automatic is False

    bars_eur = core1.load_bars("EURUSD", Timeframe.H1, limit=120)
    bars_xau = core1.load_bars("XAUUSD", Timeframe.H1, limit=120)

    entry_ref = bars_eur[-1].close
    manual_res = core1.submit_manual_order(
        OrderRequest(
            client_order_id="e2e-paper-ord-1",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            requested_lots=0.05,
            stop_loss=round(entry_ref - 0.0030, 5),
            take_profit=round(entry_ref + 0.0060, 5),
            created_at_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        )
    )
    assert manual_res.order.status.value == "FILLED"

    step = core1.process_bars(
        {"EURUSD": bars_eur, "XAUUSD": bars_xau},
        timeframe=Timeframe.H1,
        feed_state=DataFeedState.PAPER,
        run_ai=True,
    )
    assert step.ai_reports_count == 16
    assert len(step.signals) >= 10
    bal_before_restart = core1.broker.get_account().balance
    core1.shutdown(reason="e2e_simulated_restart")
    storage1.dispose()

    # 2. Simulated Restart (Core Boot #2 + API + Lab): verify persistence, Lab research, RBAC, and exports
    storage2 = StorageEngines(settings.core_database_url, settings.lab_database_url)
    try:
        lab = LabRunner(
            settings=settings,
            storage=storage2,
            registry_index_path=reg_index,
        )
        app = create_app(
            settings=settings,
            storage=storage2,
            lab=lab,
            lab_use_subprocess=False,
        )
        with TestClient(app) as client:
            # Verify persistence across restart
            with storage2.core_session() as s:
                assert s.query(OrderORM).filter_by(client_order_id="e2e-paper-ord-1").first() is not None
                assert s.query(JournalEntryORM).count() >= 1
                assert s.query(PortfolioSnapshotORM).count() >= 1

            # Login as viewer, researcher, operator, admin
            vw_tok = client.post(
                "/api/v1/auth/login",
                json={"username": "viewer", "password": "ultron-viewer-dev"},
            ).json()["access_token"]
            res_tok = client.post(
                "/api/v1/auth/login",
                json={"username": "researcher", "password": "ultron-researcher-dev"},
            ).json()["access_token"]
            op_tok = client.post(
                "/api/v1/auth/login",
                json={"username": "operator", "password": "ultron-operator-dev"},
            ).json()["access_token"]
            adm_tok = client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "ultron-admin-dev"},
            ).json()["access_token"]

            vw_h = {"Authorization": f"Bearer {vw_tok}"}
            res_h = {"Authorization": f"Bearer {res_tok}"}
            op_h = {"Authorization": f"Bearer {op_tok}"}
            adm_h = {"Authorization": f"Bearer {adm_tok}"}

            port = client.get("/api/v1/portfolio", headers=vw_h).json()
            assert port["account"]["balance"] == bal_before_restart
            assert port["open_positions_count"] >= 1

            # Lab backtest, Optuna sweep, Challenger version & Shadow evaluation
            bt = client.post(
                "/api/v1/backtests",
                json={"strategy_ids": ["ts_momentum"], "symbols": ["XAUUSD"], "bars_limit": 120},
                headers=res_h,
            )
            assert bt.status_code == 200
            exp = client.post(
                "/api/v1/experiments/sweep",
                json={"name": "e2e_sweep", "strategy_id": "ma_trend_following", "symbol": "EURUSD", "n_trials": 2, "bars_limit": 100},
                headers=res_h,
            )
            assert exp.status_code == 200

            ver_id = client.post(
                "/api/v1/registry/versions",
                json={
                    "strategy_id": "ts_momentum",
                    "version": "1.0.0-e2e",
                    "config_json": {"lookback": 20},
                    "dataset_provenance": {"dataset_id": "fixture_EURUSD_1h"},
                    "validation_metrics": {"oos_sharpe": 1.15},
                },
                headers=res_h,
            ).json()["version"]["version_id"]

            sh_eval = client.post(
                "/api/v1/shadow/step",
                json={"strategy_id": "ts_momentum", "version_id": ver_id, "symbols": ["EURUSD"], "bars_limit": 100},
                headers=res_h,
            )
            assert sh_eval.status_code == 200

            for st_name in (
                RegistryState.RESEARCH_ONLY.value,
                RegistryState.BACKTESTED.value,
                RegistryState.VALIDATED.value,
                RegistryState.PAPER_CANDIDATE.value,
                RegistryState.SHADOW_ACTIVE.value,
                RegistryState.PENDING_APPROVAL.value,
            ):
                assert (
                    client.post(
                        f"/api/v1/registry/versions/{ver_id}/transition",
                        json={"target_state": st_name},
                        headers=res_h,
                    ).status_code
                    == 200
                )

            # RBAC approval -> champion -> rollback
            assert (
                client.post(
                    f"/api/v1/registry/versions/{ver_id}/transition",
                    json={"target_state": "APPROVED"},
                    headers=op_h,
                ).status_code
                == 200
            )
            assert (
                client.post(
                    f"/api/v1/registry/versions/{ver_id}/transition",
                    json={"target_state": "LIVE_CHAMPION"},
                    headers=adm_h,
                ).status_code
                == 200
            )
            rb = client.post(
                f"/api/v1/registry/versions/{ver_id}/rollback",
                json={"rationale": "E2E safe rollback"},
                headers=adm_h,
            )
            assert rb.status_code == 200
            assert rb.json()["version"]["state"] == "APPROVED"

            # Report exports (PDF + CSV) and verify LIVE_AUTOMATIC remains disabled by default
            csv_rep = client.get("/api/v1/reports/export?format=csv", headers=vw_h)
            assert csv_rep.status_code == 200 and "operating_mode" in csv_rep.text
            pdf_rep = client.get("/api/v1/reports/export?format=pdf", headers=vw_h)
            assert pdf_rep.status_code == 200 and pdf_rep.content.startswith(b"%PDF-1.4")

            health = client.get("/api/v1/health").json()
            assert health["enable_live_automatic"] is False
            assert health["operating_mode"] == "PAPER"
    finally:
        storage2.dispose()
