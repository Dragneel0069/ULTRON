"""Unit tests for M6: ultron_core, ultron_lab, and scripts/ultron_cli.py."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from scripts import ultron_cli
from ultron_common.config import UltronSettings
from ultron_common.enums import (
    DataFeedState,
    OperatingMode,
    OrderSide,
    OrderStatus,
    OrderType,
    RegistryState,
    Timeframe,
    UserRole,
)
from ultron_common.errors import AuthorizationError, StateTransitionError
from ultron_common.schemas import OrderRequest
from ultron_core import (
    CoreRuntime,
    LivePreconditionSnapshot,
    OperatingModeStateMachine,
)
from ultron_lab import LabRunner
from ultron_lab_engine import SubprocessRunnerConfig
from ultron_storage import OrderORM, StorageEngines
from ultron_strategies import ManifestIndexReport, StrategyManifest


def _champion_manifest_report() -> ManifestIndexReport:
    m = StrategyManifest(
        version_id="v-champ-1",
        strategy_id="ts_momentum",
        version="1.0.0",
        state=RegistryState.LIVE_CHAMPION,
        symbols=["EURUSD"],
        timeframes=[Timeframe.H1],
        params={"lookback": 20},
        config_sha256="",
        approved_by="admin",
        approved_at_utc=datetime(2026, 12, 18, tzinfo=UTC),
    )
    m = m.model_copy(update={"config_sha256": m.compute_config_sha256()})
    return ManifestIndexReport(
        index_path="memory",
        index_exists=True,
        live_champion_version_id=m.version_id,
        approved_manifests=[m],
        approved_count=1,
        has_live_champion=True,
    )


def test_operating_mode_state_machine_all_8_modes_tokens_and_downgrade(
    isolated_storage: StorageEngines, fake_utc_clock
) -> None:
    # Cannot boot in Lab-owned modes or LIVE_AUTOMATIC when disabled
    with pytest.raises(StateTransitionError):
        OperatingModeStateMachine(initial_mode=OperatingMode.RESEARCH)
    with pytest.raises(StateTransitionError):
        OperatingModeStateMachine(initial_mode=OperatingMode.BACKTEST)
    with pytest.raises(StateTransitionError):
        OperatingModeStateMachine(
            initial_mode=OperatingMode.LIVE_AUTOMATIC, enable_live_automatic=False
        )

    sm = OperatingModeStateMachine(
        storage=isolated_storage,
        initial_mode=OperatingMode.PAPER,
        enable_live_automatic=False,
        clock=fake_utc_clock,
    )
    assert sm.current_mode == OperatingMode.PAPER
    assert sm.enable_live_automatic is False

    # Core cannot enter Lab modes
    with pytest.raises(StateTransitionError):
        sm.transition_to(OperatingMode.RESEARCH, actor="adm", actor_role=UserRole.ADMIN)
    with pytest.raises(StateTransitionError):
        sm.transition_to(OperatingMode.BACKTEST, actor="adm", actor_role=UserRole.ADMIN)

    # RBAC blocks RESEARCHER from Core execution modes
    with pytest.raises(AuthorizationError):
        sm.transition_to(
            OperatingMode.HISTORICAL_REPLAY, actor="res", actor_role=UserRole.RESEARCHER
        )

    # Safe Core modes
    sm.transition_to(OperatingMode.HISTORICAL_REPLAY, actor="op", actor_role=UserRole.OPERATOR)
    sm.transition_to(OperatingMode.SHADOW, actor="op", actor_role=UserRole.OPERATOR)
    sm.transition_to(OperatingMode.SIGNAL_ONLY, actor="op", actor_role=UserRole.OPERATOR)
    assert sm.current_mode == OperatingMode.SIGNAL_ONLY

    # SEMI_AUTOMATIC requires connected broker + unused 30s token
    tok_rec = sm.issue_confirmation_token(actor="op", purpose="SEMI_AUTOMATIC")
    with pytest.raises(StateTransitionError, match="broker connection"):
        sm.transition_to(
            OperatingMode.SEMI_AUTOMATIC,
            actor="op",
            actor_role=UserRole.OPERATOR,
            confirmation_token=tok_rec.token,
            preconditions=LivePreconditionSnapshot(broker_connected=False),
        )

    # Expired token rejected
    fake_utc_clock.advance(seconds=31)
    with pytest.raises(StateTransitionError, match="confirmation token"):
        sm.transition_to(
            OperatingMode.SEMI_AUTOMATIC,
            actor="op",
            actor_role=UserRole.OPERATOR,
            confirmation_token=tok_rec.token,
            preconditions=LivePreconditionSnapshot(broker_connected=True),
        )

    # Valid single-use token succeeds once, reuse fails
    tok2 = sm.issue_confirmation_token(actor="op", purpose="SEMI_AUTOMATIC")
    sm.transition_to(
        OperatingMode.SEMI_AUTOMATIC,
        actor="op",
        actor_role=UserRole.OPERATOR,
        confirmation_token=tok2.token,
        preconditions=LivePreconditionSnapshot(broker_connected=True),
    )
    assert sm.current_mode == OperatingMode.SEMI_AUTOMATIC

    # Auto-downgrade SEMI_AUTOMATIC -> SIGNAL_ONLY on kill switch or stale data
    down_ev = sm.evaluate_safety_downgrade(
        LivePreconditionSnapshot(broker_connected=True, kill_switch_active=True)
    )
    assert down_ev is not None
    assert down_ev.auto_downgrade is True
    assert sm.current_mode == OperatingMode.SIGNAL_ONLY

    # Re-enter SEMI_AUTOMATIC cannot reuse tok2
    with pytest.raises(StateTransitionError, match="confirmation token"):
        sm.transition_to(
            OperatingMode.SEMI_AUTOMATIC,
            actor="op",
            actor_role=UserRole.OPERATOR,
            confirmation_token=tok2.token,
            preconditions=LivePreconditionSnapshot(broker_connected=True),
        )

    # LIVE_AUTOMATIC multi-gate preconditions
    sm_live = OperatingModeStateMachine(
        storage=isolated_storage,
        initial_mode=OperatingMode.PAPER,
        enable_live_automatic=True,
        clock=fake_utc_clock,
    )
    with pytest.raises(AuthorizationError):
        sm_live.transition_to(
            OperatingMode.LIVE_AUTOMATIC, actor="op", actor_role=UserRole.OPERATOR
        )
    with pytest.raises(StateTransitionError, match="LIVE_CHAMPION"):
        sm_live.transition_to(
            OperatingMode.LIVE_AUTOMATIC,
            actor="adm",
            actor_role=UserRole.ADMIN,
            preconditions=LivePreconditionSnapshot(
                broker_connected=True, feed_state=DataFeedState.LIVE
            ),
        )
    sm_live.transition_to(
        OperatingMode.LIVE_AUTOMATIC,
        actor="adm",
        actor_role=UserRole.ADMIN,
        preconditions=LivePreconditionSnapshot(
            broker_connected=True, feed_state=DataFeedState.LIVE, risk_engine_active=True
        ),
        manifest_report=_champion_manifest_report(),
    )
    assert sm_live.current_mode == OperatingMode.LIVE_AUTOMATIC

    # Disconnect auto-downgrades LIVE_AUTOMATIC -> SIGNAL_ONLY
    down_live = sm_live.evaluate_safety_downgrade(
        LivePreconditionSnapshot(broker_connected=False, feed_state=DataFeedState.LIVE)
    )
    assert down_live is not None and sm_live.current_mode == OperatingMode.SIGNAL_ONLY
    assert len(sm_live.recent_audit_rows()) >= 2


def test_core_runtime_replay_paper_ai_resilience_and_graceful_shutdown(
    isolated_storage: StorageEngines,
) -> None:
    runtime = CoreRuntime(
        storage=isolated_storage,
        initial_mode=OperatingMode.HISTORICAL_REPLAY,
        account_id="core-replay-test",
    )
    recovery = runtime.startup()
    assert recovery.freeze_active is False
    assert runtime.is_running is True

    # Step replay to accumulate bars and execute full pipeline
    runtime.ensure_replay_engine(symbols=["EURUSD", "XAUUSD"], timeframes=[Timeframe.H1])
    for _ in range(45):
        res = runtime.step_replay(symbols=["EURUSD", "XAUUSD"], timeframe=Timeframe.H1)
        assert res is not None
    last_res = runtime.step_replay(
        symbols=["EURUSD", "XAUUSD"], timeframe=Timeframe.H1, run_ai=True
    )
    assert last_res is not None
    assert last_res.ai_reports_count == 16  # 17 agents minus Lab-only ResearchHypothesisSynthesizer
    assert set(last_res.regimes.keys()) == {"EURUSD", "XAUUSD"}
    assert len(last_res.signals) >= 10

    # AI failure does NOT disable RiskEngine
    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated AI failure")

    runtime.run_ai_analysis = _boom  # type: ignore[method-assign]
    bars = runtime.load_bars("EURUSD", Timeframe.H1, limit=80)
    res_ai_fail = runtime.process_bars(
        {"EURUSD": bars}, timeframe=Timeframe.H1, feed_state=DataFeedState.REPLAY, run_ai=True
    )
    assert res_ai_fail.ai_error is not None
    bad_order = runtime.submit_manual_order(
        OrderRequest(
            client_order_id="core-bad-sl",
            strategy_id="manual",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=99.0,  # invalid BUY SL above market -> RiskEngine vetoes
            created_at_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        )
    )
    assert bad_order.order.status == OrderStatus.RISK_REJECTED

    # Seed an unsent PERSISTED_INTENT and UNKNOWN_OUTCOME to verify graceful shutdown handling
    ts = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    with isolated_storage.core_session() as s:
        s.add(
            OrderORM(
                order_id="shut-unsent",
                client_order_id="cid-shut-unsent",
                account_id="core-replay-test",
                strategy_id="manual",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                status=OrderStatus.PERSISTED_INTENT.value,
                requested_lots=0.1,
                stop_loss=1.08,
                created_at_utc=ts,
                updated_at_utc=ts,
            )
        )
        s.add(
            OrderORM(
                order_id="shut-unknown",
                client_order_id="cid-shut-unknown",
                account_id="core-replay-test",
                strategy_id="manual",
                symbol="EURUSD",
                side=OrderSide.BUY.value,
                order_type=OrderType.MARKET.value,
                status=OrderStatus.UNKNOWN_OUTCOME.value,
                requested_lots=0.1,
                stop_loss=1.08,
                created_at_utc=ts,
                updated_at_utc=ts,
            )
        )

    summary = runtime.shutdown(reason="unit_test_shutdown")
    assert "shut-unsent" in summary.cancelled_unsent_orders
    assert "shut-unknown" in summary.unreconciled_in_flight_orders
    assert summary.snapshot_saved is True
    assert runtime.is_running is False


def test_lab_runner_in_process_and_isolated_subprocess(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    manifest_idx = tmp_path / "manifest_index.json"
    lab = LabRunner(storage=isolated_storage, registry_index_path=manifest_idx)

    # 1. Isolated subprocess execution (real child process via spawn)
    sub_bt = lab.run_isolated(
        "backtest",
        {
            "strategy_ids": ["ts_momentum"],
            "symbols": ["EURUSD"],
            "timeframe": "1h",
            "bars_limit": 120,
            "persist": True,
        },
        runner_config=SubprocessRunnerConfig(
            timeout_seconds=60, max_memory_mb=2048, use_subprocess=True
        ),
    )
    assert sub_bt["backtest_id"]
    assert sub_bt["symbols"] == ["EURUSD"]
    assert len(lab.list_backtests()) >= 1

    # 2. In-process sweep, self-improvement, shadow, and 12-state registry
    sweep = lab.run_experiment_sweep(
        name="lab_runner_sweep",
        strategy_id="ma_trend_following",
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        sweep_type="optuna",
        param_space={"fast_period": ("int", 5, 10), "slow_period": ("int", 20, 30)},
        n_trials=3,
        bars_limit=120,
    )
    assert sweep.completed_trials == 3

    sie_rep = lab.run_self_improvement_cycle(
        strategy_id="ts_momentum",
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        bars_limit=140,
        min_trades_for_diagnosis=30,
    )
    assert sie_rep.outcome == "INSUFFICIENT_SAMPLE"

    # Unvalidated version without provenance/metrics or shadow/backtest fails evidence gate at APPROVED
    empty_ver = lab.create_registry_version(
        strategy_id="ts_momentum",
        version=f"v-empty-{uuid4().hex[:6]}",
        config_json={"lookback": 10},
    )
    for st_next in (
        RegistryState.RESEARCH_ONLY,
        RegistryState.BACKTESTED,
        RegistryState.VALIDATED,
        RegistryState.PAPER_CANDIDATE,
        RegistryState.SHADOW_ACTIVE,
        RegistryState.PENDING_APPROVAL,
    ):
        empty_ver = lab.transition_registry_version(
            empty_ver.version_id, st_next, actor="res", actor_role=UserRole.RESEARCHER
        )
    with pytest.raises(StateTransitionError, match="Evidence gate failed"):
        lab.transition_registry_version(
            empty_ver.version_id,
            RegistryState.APPROVED,
            actor="op",
            actor_role=UserRole.OPERATOR,
        )

    ver = lab.create_registry_version(
        strategy_id="ts_momentum",
        version=f"v-{uuid4().hex[:6]}",
        config_json={"lookback": 15},
        dataset_provenance={"dataset_id": "fixture_EURUSD_1h"},
        validation_metrics={"oos_sharpe": 1.1},
    )
    shadow_eval = lab.step_shadow(
        strategy_id="ts_momentum",
        version_id=ver.version_id,
        symbols=["EURUSD"],
        timeframe=Timeframe.H1,
        bars_limit=100,
    )
    assert shadow_eval.version_id == ver.version_id

    for st_next in (
        RegistryState.RESEARCH_ONLY,
        RegistryState.BACKTESTED,
        RegistryState.VALIDATED,
        RegistryState.PAPER_CANDIDATE,
        RegistryState.SHADOW_ACTIVE,
        RegistryState.PENDING_APPROVAL,
    ):
        ver = lab.transition_registry_version(
            ver.version_id, st_next, actor="res", actor_role=UserRole.RESEARCHER
        )
    ver = lab.transition_registry_version(
        ver.version_id, RegistryState.APPROVED, actor="op", actor_role=UserRole.OPERATOR
    )
    ver = lab.transition_registry_version(
        ver.version_id, RegistryState.LIVE_CHAMPION, actor="adm", actor_role=UserRole.ADMIN
    )
    rolled = lab.rollback_registry_version(
        ver.version_id, actor="adm", actor_role=UserRole.ADMIN
    )
    assert rolled.state == RegistryState.APPROVED


def test_ultron_cli_commands_replay_paper_lab_backup_restore_and_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    core_db = tmp_path / "cli_core.db"
    lab_db = tmp_path / "cli_lab.db"
    test_settings = UltronSettings(
        _env_file=None,
        core_database_url=f"sqlite:///{core_db.as_posix()}",
        lab_database_url=f"sqlite:///{lab_db.as_posix()}",
    )
    monkeypatch.setattr(ultron_cli, "get_settings", lambda: test_settings)
    monkeypatch.setattr("ultron_common.config.get_settings", lambda: test_settings)

    # replay, paper, lab
    assert ultron_cli.main(["replay", "--steps", "3", "--symbols", "EURUSD"]) == 0
    rep_out = json.loads(capsys.readouterr().out)
    assert rep_out["command"] == "replay"
    assert rep_out["steps_executed"] == 3

    assert ultron_cli.main(["paper", "--cycles", "1", "--symbols", "EURUSD"]) == 0
    pap_out = json.loads(capsys.readouterr().out)
    assert pap_out["command"] == "paper"
    assert pap_out["live_automatic_enabled"] is False

    assert ultron_cli.main(["lab", "--task", "backtest", "--symbol", "EURUSD", "--bars-limit", "100"]) == 0
    lab_out = json.loads(capsys.readouterr().out)
    assert lab_out["command"] == "lab"
    assert lab_out["task"] == "backtest"

    # backup & restore roundtrip (redirect registry_dir to tmp_path so workspace isn't touched)
    reg_dir = tmp_path / "registry"
    reg_dir.mkdir(parents=True)
    (reg_dir / "manifest_index.json").write_text('{"approved_manifests": []}', encoding="utf-8")
    monkeypatch.setattr(ultron_cli, "REPO_ROOT", tmp_path)

    bkp_dir = tmp_path / "backups"
    assert ultron_cli.main(["backup", "--output-dir", str(bkp_dir), "--name", "cli_snap"]) == 0
    bkp_out = json.loads(capsys.readouterr().out)
    assert Path(bkp_out["archive_path"]).is_file()

    assert ultron_cli.main(["restore", bkp_out["archive_path"], "--sha256", bkp_out["archive_sha256"]]) == 0
    rst_out = json.loads(capsys.readouterr().out)
    assert rst_out["command"] == "restore"

    # lint & typecheck command dispatch verification
    dispatched: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        dispatched.append(list(cmd))
        return 0

    monkeypatch.setattr(ultron_cli, "_run_cmd", _fake_run)
    assert ultron_cli.main(["lint"]) == 0
    assert ultron_cli.main(["typecheck"]) == 0
    assert any("ruff" in c for c in dispatched[0])
    assert any("mypy" in c for c in dispatched[1])
