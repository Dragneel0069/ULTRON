from datetime import UTC, datetime, timedelta

from ultron_common.enums import OperatingMode, OrderSide, RegistryState, Timeframe
from ultron_common.schemas import OrderRequest
from ultron_core.history import risk_history
from ultron_core.runtime import CoreRuntime
from ultron_storage import PortfolioSnapshotORM, PositionORM
from ultron_strategies.manifest import ManifestIndexReport, StrategyManifest

NOW = datetime(2026, 1, 6, 12, tzinfo=UTC)


def test_history_survives_restart_without_future_data(isolated_storage):
    core = CoreRuntime(storage=isolated_storage)
    core.startup()
    account = core.broker.get_account()
    with isolated_storage.core_session() as session:
        for hours, value in [(-48, 110000), (-18, 105000), (1, 180000)]:
            session.add(
                PortfolioSnapshotORM(
                    account_id=account.account_id,
                    ts_utc=NOW + timedelta(hours=hours),
                    equity=value,
                    balance=value,
                    margin_used=0,
                    free_margin=value,
                )
            )
        for hours, pnl in [(-48, 500), (-18, -400), (-2, -300), (1, 2000)]:
            session.add(
                PositionORM(
                    position_id=str(hours),
                    account_id=account.account_id,
                    strategy_id="ts_momentum",
                    symbol="EURUSD",
                    side="BUY",
                    status="CLOSED",
                    lots=0.1,
                    entry_price=1,
                    current_price=1,
                    realized_pnl_acct=pnl,
                    opened_at_utc=NOW + timedelta(hours=hours - 1),
                    closed_at_utc=NOW + timedelta(hours=hours),
                )
            )
    with isolated_storage.core_session() as session:
        state = risk_history(session, account, NOW)
    assert state["reference_equity_day_acct"] == 105000
    assert state["reference_equity_week_acct"] == state["peak_equity_acct"] == 110000
    assert state["daily_realized_pnl_acct"] == -300
    assert state["weekly_realized_pnl_acct"] == -700
    assert state["consecutive_losses"] == 2
    assert state["recent_closed_pnls_acct"] == [-400, -300]


def test_deployment_scope_and_champion(isolated_storage, monkeypatch):
    core = CoreRuntime(storage=isolated_storage)
    manifests = []
    for sid in ["ts_momentum", "ma_trend_following"]:
        manifest = StrategyManifest(
            strategy_id=sid,
            version_id=sid,
            version=core.candidate_strategies[sid].version,
            state=RegistryState.LIVE_CHAMPION if not manifests else RegistryState.APPROVED,
            deployment_verified=True,
            approved_by="reviewer",
            approved_at_utc=NOW,
            symbols=["EURUSD"],
            timeframes=[Timeframe.H1],
            params=dict(
                symbols=["EURUSD"],
                timeframes=["1h"],
                params={} if manifests else {"short_lookback": 20},
            ),
            config_sha256="",
        )
        manifest.config_sha256 = manifest.compute_config_sha256()
        manifest.deployment_digest = manifest.compute_deployment_digest()
        manifests.append(manifest)
    report = ManifestIndexReport(
        index_path="memory",
        index_exists=True,
        approved_manifests=manifests,
        approved_count=2,
        has_live_champion=True,
        live_champion_version_id="ts_momentum",
    )
    monkeypatch.setattr(core.manifest_loader, "load", lambda: report)
    selected = core._deployment(OperatingMode.LIVE_AUTOMATIC)
    assert list(selected) == ["ts_momentum"]
    assert selected["ts_momentum"].params == {"short_lookback": 20}
    manifests[0].version = "unknown"
    manifests[0].config_sha256 = manifests[0].compute_config_sha256()
    manifests[0].deployment_digest = manifests[0].compute_deployment_digest()
    assert core._deployment(OperatingMode.LIVE_AUTOMATIC) == {}


def test_calendar_outage_blocks_orders(isolated_storage, monkeypatch):
    core = CoreRuntime(storage=isolated_storage)
    core.startup()

    def outage(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(core.calendar_adapter, "blackout_windows", outage)
    bars = core.load_bars("EURUSD", Timeframe.H1, limit=60)
    result = core.process_bars({"EURUSD": bars}, as_of_utc=bars[-1].close_time_utc)
    assert result.calendar_unavailable == ["EURUSD"]
    assert not result.executions
    manual = core.submit_manual_order(
        OrderRequest(
            client_order_id="missing-calendar",
            strategy_id="manual",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=1,
            created_at_utc=NOW,
        )
    )
    assert manual.risk_decision.veto_reasons == ["CALENDAR_UNAVAILABLE"]


def test_fixture_shadow_cannot_pass_forward_gate(isolated_storage):
    from ultron_lab_engine.registry import StrategyRegistry, deployment_evidence
    from ultron_storage.models import ShadowEvaluationORM, StrategyVersionORM

    registry = StrategyRegistry(isolated_storage)
    record = registry.create_version(
        strategy_id="ts_momentum",
        version="0.1.0",
        config_json={"symbols": ["EURUSD"], "timeframes": ["1h"]},
        dataset_provenance={
            "dataset_id": "example",
            "source": "historical",
            "dataset_sha256": "a" * 64,
        },
        validation_metrics={
            "wf_positive_ratio": 0.8,
            "wf_oos_net_pnl": 1,
            "holdout_net_pnl": 1,
            "wf_oos_sharpe": 1,
            "cost_stress_survives_2x": True,
            "pbo": {"status": "OK", "value": 0.2},
            "dsr": {"status": "OK", "value": 0.9},
        },
    )
    with isolated_storage.lab_session() as session:
        row = session.get(StrategyVersionORM, record.version_id)
        observation = ShadowEvaluationORM(
            evaluation_id="example",
            version_id=record.version_id,
            trades_count=40,
            recommendation="READY_FOR_APPROVAL",
        )
        session.add(observation)
        session.flush()
        assert not deployment_evidence(session, row)
        observation.forward_config_sha256 = "b" * 64
        assert not deployment_evidence(session, row)
        observation.forward_config_sha256 = row.config_sha256
        assert deployment_evidence(session, row)
        row.validation_metrics = dict(row.validation_metrics, holdout_net_pnl=-1)
        assert not deployment_evidence(session, row)


def test_manual_path_vetoes_realized_losses_and_drawdown(isolated_storage, monkeypatch):
    from ultron_common.time_utils import now_utc

    core = CoreRuntime(storage=isolated_storage)
    core.startup()
    acct = core.broker.get_account()
    bars = core.load_bars("EURUSD", Timeframe.H1, limit=60)
    now = max(now_utc(), bars[-1].close_time_utc) + timedelta(days=1)
    now = now.replace(hour=12)
    monkeypatch.setattr("ultron_core.runtime.now_utc", lambda: now)
    with isolated_storage.core_session() as session:
        session.add(
            PortfolioSnapshotORM(
                account_id=acct.account_id,
                ts_utc=now - timedelta(hours=1),
                balance=acct.equity * 2,
                equity=acct.equity * 2,
                margin_used=0,
                free_margin=acct.equity,
            )
        )
        for i in range(4):
            session.add(
                PositionORM(
                    position_id=str(i),
                    account_id=acct.account_id,
                    strategy_id="manual",
                    symbol="EURUSD",
                    side="BUY",
                    status="CLOSED",
                    lots=0.1,
                    entry_price=1,
                    current_price=1,
                    realized_pnl_acct=-acct.equity * 0.02,
                    opened_at_utc=now - timedelta(hours=2),
                    closed_at_utc=now - timedelta(minutes=i + 1),
                )
            )
    response = core.submit_manual_order(
        OrderRequest(
            client_order_id="loss-test",
            strategy_id="manual",
            symbol="EURUSD",
            side=OrderSide.BUY,
            stop_loss=bars[-1].close - 0.003,
            created_at_utc=now,
        )
    )
    reasons = {reason.split(":")[0] for reason in response.risk_decision.veto_reasons}
    assert {
        "DAILY_LOSS_LIMIT_REACHED",
        "WEEKLY_LOSS_LIMIT_REACHED",
        "MAX_DRAWDOWN_HALT",
        "CONSECUTIVE_LOSS_CIRCUIT_BREAKER",
    } <= reasons
    assert not core.broker.get_positions()
