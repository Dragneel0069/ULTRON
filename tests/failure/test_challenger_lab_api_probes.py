"""Adversarial Gate 2 Challenger Shard 2 probes & regression tests for Backtest, Lab, Registry & API."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from ultron_backtest import (
    BacktestTrade,
    EquityPoint,
    EventDrivenSimulator,
    compute_pbo_cscv,
    compute_performance_metrics,
    run_cost_stress_test,
)
from ultron_common.config import UltronSettings
from ultron_common.enums import (
    DataFeedState,
    MarketRegime,
    OperatingMode,
    OrderSide,
    RegistryState,
    SignalAction,
    SignalStatus,
    Timeframe,
    UserRole,
)
from ultron_common.errors import (
    HoldoutContaminationError,
    StateTransitionError,
    UniverseValidationError,
)
from ultron_common.pdf_export import build_pdf_report
from ultron_common.schemas import BacktestAssumptions, Bar, Signal
from ultron_lab import LabRunner
from ultron_lab_engine import (
    SelfImprovementEngine,
    StrategyRegistry,
    SubprocessRunnerConfig,
    ValidationGateConfig,
)
from ultron_storage import StorageEngines, verify_and_restore_snapshot
from ultron_strategies import ApprovedManifestLoader, StrategyManifest


def _bar(
    sym: str,
    open_dt: datetime,
    o: float,
    h: float,
    lo: float,
    c: float,
    *,
    vol: float = 1000.0,
    spread_pips: float = 1.0,
) -> Bar:
    return Bar(
        symbol=sym,
        timeframe=Timeframe.H1,
        open_time_utc=open_dt,
        close_time_utc=open_dt + timedelta(hours=1),
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=vol,
        spread_pips=spread_pips,
        feed_state=DataFeedState.REPLAY,
        is_closed=True,
    )


def _api_client(
    storage: StorageEngines,
    tmp_path: Path,
    *,
    enable_live: bool = False,
    rate_limit: int = 500,
) -> TestClient:
    from ultron_api import create_app

    settings = UltronSettings(
        _env_file=None,
        ultron_env="test",
        enable_live_automatic=enable_live,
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
        rate_limit_max_requests=rate_limit,
    )
    return TestClient(app, raise_server_exceptions=False)


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Passing Adversarial Probes (Boundary, RBAC, Isolation, PDF, Backup)
# ---------------------------------------------------------------------------


def test_challenger_cost_stress_monotonic_and_tamper_detection(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    bars = [
        _bar("EURUSD", t0 + timedelta(hours=i), 1.080 + i * 0.0002, 1.081 + i * 0.0002, 1.079 + i * 0.0002, 1.0801 + i * 0.0002)
        for i in range(40)
    ]

    def _toggle_strat(sym: str, tf: Timeframe, hist, _ctx):
        if len(hist) in (2, 10, 20, 30):
            act = SignalAction.BUY if len(hist) in (2, 20) else SignalAction.SELL
            return Signal(
                signal_id=str(uuid4()),
                strategy_id="cost_probe",
                strategy_version="1.0",
                symbol=sym,
                timeframe=tf,
                ts_utc=hist[-1].close_time_utc,
                action=act,
                status=SignalStatus.ACTIVE,
                entry_price=hist[-1].close,
                stop_loss=hist[-1].close - 0.01 if act == SignalAction.BUY else hist[-1].close + 0.01,
                regime=MarketRegime.STRONG_BULL_TREND,
            )
        return None

    stress = run_cost_stress_test(
        _toggle_strat, bars, "EURUSD", Timeframe.H1, multipliers=(1.0, 1.5, 2.0, 3.0)
    )
    assert [lvl.multiplier for lvl in stress.levels] == [1.0, 1.5, 2.0, 3.0]
    pnls = [lvl.net_pnl_acct for lvl in stress.levels]
    assert pnls[0] >= pnls[1] >= pnls[2] >= pnls[3]

    # StrategyRegistry DB config tamper detection
    reg = StrategyRegistry(isolated_storage, manifest_index_path=tmp_path / "idx.json")
    ver = reg.create_version(
        strategy_id="ts_momentum", version="1.0.0-tamper", config_json={"lookback": 10}
    )
    from ultron_storage.models import StrategyVersionORM

    with isolated_storage.lab_session() as s:
        row = s.get(StrategyVersionORM, ver.version_id)
        assert row is not None
        row.config_json = {"lookback": 999}
    ok, _ = reg.verify_manifest_integrity(ver.version_id)
    assert ok is False
    with pytest.raises(StateTransitionError, match="SHA-256"):
        reg.transition_state(
            ver.version_id, RegistryState.RESEARCH_ONLY, actor="res", actor_role=UserRole.RESEARCHER
        )


def test_challenger_api_rbac_matrix_pdf_xref_zipslip_and_db_isolation(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    # 1. Core vs Lab DB table isolation
    with sqlite3.connect(isolated_storage.core_url.replace("sqlite:///", "")) as cc:
        core_tables = {r[0] for r in cc.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    with sqlite3.connect(isolated_storage.lab_url.replace("sqlite:///", "")) as lc:
        lab_tables = {r[0] for r in lc.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert core_tables and lab_tables
    assert (core_tables & lab_tables) == set()

    # 2. PDF 1.4 xref offset integrity with special characters
    pdf_bytes = build_pdf_report(
        title="ULTRON (Adversarial) \\ Report — Test",
        metadata={"Account": "paper-usd-001"},
        sections=[("Summary", ["Line (1) with \\backslash"])],
        tables=[("Metrics", ["Metric", "Value"], [["Sharpe", "1.42"]])],
    )
    assert pdf_bytes.startswith(b"%PDF-1.4")
    startxref_idx = pdf_bytes.rfind(b"startxref\n")
    eof_idx = pdf_bytes.rfind(b"%%EOF")
    xref_off = int(pdf_bytes[startxref_idx + len(b"startxref\n") : eof_idx].strip())
    assert pdf_bytes[xref_off : xref_off + 4] == b"xref"

    # 3. Backup ZipSlip path traversal protection
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"entries": {}}))
        zf.writestr("../escaped.txt", "pwned")
    with pytest.raises(ValueError, match="Unsafe snapshot archive member path"):
        verify_and_restore_snapshot(
            archive_path=evil_zip,
            core_db_target=tmp_path / "rc.db",
            lab_db_target=tmp_path / "rl.db",
            registry_dir_target=tmp_path / "rreg",
        )
    assert not (tmp_path / "escaped.txt").exists()

    # 4. API RBAC barrier matrix across OPERATOR/ADMIN endpoints
    with _api_client(isolated_storage, tmp_path) as client:
        viewer_h = _login(client, "viewer", "ultron-viewer-dev")
        res_h = _login(client, "researcher", "ultron-researcher-dev")
        op_h = _login(client, "operator", "ultron-operator-dev")

        operator_endpoints = [
            ("POST", "/api/v1/market/replay/step", {"symbols": ["EURUSD"]}),
            ("POST", "/api/v1/market/replay/control", {"action": "pause"}),
            ("POST", "/api/v1/strategies/ts_momentum/toggle", {"target": "paper", "enabled": False}),
            ("POST", "/api/v1/signals/evaluate", {"symbols": ["EURUSD"]}),
            ("POST", "/api/v1/orders", {"symbol": "EURUSD", "side": "BUY", "stop_loss": 1.05}),
            ("POST", "/api/v1/orders/fake-id/reconcile", {"rationale": "test"}),
            ("POST", "/api/v1/positions/fake-id/close", {}),
            ("POST", "/api/v1/risk/kill-switch/toggle", {"active": True}),
            ("POST", "/api/v1/risk/kill-switch/reset", {}),
            ("POST", "/api/v1/journal", {"symbol": "EURUSD", "title": "t", "body": "b"}),
            ("PATCH", "/api/v1/journal/fake-id", {"title": "t2"}),
            ("DELETE", "/api/v1/journal/fake-id", None),
            ("POST", "/api/v1/settings/mode/confirm-token", None),
            ("POST", "/api/v1/settings/mode", {"target_mode": "PAPER"}),
            ("PATCH", "/api/v1/settings/preferences", {"display_timezone": "UTC"}),
            ("POST", "/api/v1/registry/versions/fake-id/rollback", {"rationale": "test"}),
        ]
        for method, path, body in operator_endpoints:
            assert client.request(method, path, json=body, headers=viewer_h).status_code == 403
            assert client.request(method, path, json=body, headers=res_h).status_code == 403

        assert (
            client.post(
                "/api/v1/settings/mode", json={"target_mode": "LIVE_AUTOMATIC"}, headers=op_h
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/registry/versions/fake-id/rollback",
                json={"rationale": "test"},
                headers=op_h,
            ).status_code
            == 403
        )


def test_challenger_lab_subprocess_timeout_enforcement(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    lab = LabRunner(storage=isolated_storage, registry_index_path=tmp_path / "reg.json")
    with pytest.raises(TimeoutError):
        lab.run_isolated(
            "sweep",
            {
                "name": "timeout_probe",
                "strategy_id": "ma_trend_following",
                "symbol": "EURUSD",
                "n_trials": 50,
                "bars_limit": 240,
            },
            runner_config=SubprocessRunnerConfig(timeout_seconds=1, use_subprocess=True),
        )


# ---------------------------------------------------------------------------
# Regression Tests for Confirmed Gate 2 Bugs
# ---------------------------------------------------------------------------


def test_regression_registry_live_champion_loads_via_approved_manifest_loader(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    """Promoting a LIVE_CHAMPION in StrategyRegistry must be readable & valid in ApprovedManifestLoader."""
    idx_path = tmp_path / "manifest_index.json"
    reg = StrategyRegistry(isolated_storage, manifest_index_path=idx_path)
    ver = reg.create_version(
        strategy_id="ts_momentum",
        version="1.0.0",
        config_json={"lookback": 12},
        dataset_provenance={"dataset_id": "fixture_EURUSD_1h"},
        validation_metrics={"oos_sharpe": 1.25},
    )
    for nxt in (
        RegistryState.RESEARCH_ONLY,
        RegistryState.BACKTESTED,
        RegistryState.VALIDATED,
        RegistryState.PAPER_CANDIDATE,
        RegistryState.SHADOW_ACTIVE,
        RegistryState.PENDING_APPROVAL,
    ):
        ver = reg.transition_state(ver.version_id, nxt, actor="res", actor_role=UserRole.RESEARCHER)
    ver = reg.transition_state(
        ver.version_id, RegistryState.APPROVED, actor="op", actor_role=UserRole.OPERATOR
    )
    ver = reg.transition_state(
        ver.version_id, RegistryState.LIVE_CHAMPION, actor="adm", actor_role=UserRole.ADMIN
    )

    report = ApprovedManifestLoader(idx_path).load()
    assert report.integrity_errors == []
    assert report.approved_count >= 1
    assert report.has_live_champion is True
    assert report.live_champion_version_id == ver.version_id


def test_regression_self_improvement_enforces_holdout_guard_across_cycles(
    isolated_storage: StorageEngines,
) -> None:
    """Repeated SelfImprovementEngine.run_cycle on the same dataset_id must trigger HoldoutGuard."""
    sie = SelfImprovementEngine(isolated_storage)
    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
    bars = [
        _bar(
            "EURUSD",
            t0 + timedelta(hours=i),
            1.08 + i * 0.0005,
            1.081 + i * 0.0005,
            1.0795 + i * 0.0005,
            1.0804 + i * 0.0005,
        )
        for i in range(180)
    ]
    losing_trades = [
        BacktestTrade(
            trade_id=f"lt-{i}",
            strategy_id="ts_momentum",
            symbol="EURUSD",
            side=OrderSide.BUY,
            lots=0.1,
            entry_time_utc=t0 + timedelta(days=i),
            exit_time_utc=t0 + timedelta(days=i, hours=2),
            entry_price=1.08,
            exit_price=1.079,
            gross_pnl_acct=-100.0,
            net_pnl_acct=-100.0,
            exit_reason="SL",
        )
        for i in range(32)
    ]

    def _factory(params):
        lb = int(params.get("lookback", 5))

        def _eval(sym: str, tf: Timeframe, hist, _ctx):
            if len(hist) == lb + 1:
                return Signal(
                    signal_id=str(uuid4()),
                    strategy_id="ts_momentum",
                    strategy_version="0.1",
                    symbol=sym,
                    timeframe=tf,
                    ts_utc=hist[-1].close_time_utc,
                    action=SignalAction.BUY,
                    status=SignalStatus.ACTIVE,
                    entry_price=hist[-1].close,
                    stop_loss=hist[-1].close - 0.01,
                    regime=MarketRegime.STRONG_BULL_TREND,
                )
            return None

        return _eval

    gates = ValidationGateConfig(
        min_trades_for_diagnosis=30,
        min_oos_sharpe=-10.0,
        min_wf_positive_fold_ratio=0.5,
        require_cost_stress_2x=True,
        require_holdout_pass=True,
    )
    r1 = sie.run_cycle(
        strategy_id="ts_momentum",
        trades=losing_trades,
        strategy_factory=_factory,
        bars=bars,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        base_params={"lookback": 5},
        param_space={"lookback": [4, 5]},
        dataset_id="locked_eurusd_h1",
        gate_config=gates,
    )
    assert r1.outcome == "CHALLENGER_PENDING_APPROVAL"

    try:
        r2 = sie.run_cycle(
            strategy_id="ts_momentum",
            trades=losing_trades,
            strategy_factory=_factory,
            bars=bars,
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            base_params={"lookback": 5},
            param_space={"lookback": [4, 6]},
            dataset_id="locked_eurusd_h1",
            gate_config=gates,
        )
    except HoldoutContaminationError:
        return

    assert r2.outcome == "NO_IMPROVEMENT_JUSTIFIED"
    assert r2.recommended_version_id is None
    assert "holdout" in (r2.validation_summary.get("holdout_error") or "").lower()


def test_regression_simulator_weekend_rollover_excludes_closed_sat_sun() -> None:
    """Weekend hold (Fri 21:00 -> Mon 01:00) must not charge rollover swap on closed Sat/Sun."""
    bars = [
        _bar("EURUSD", datetime(2026, 12, 18, 20, 0, tzinfo=UTC), 1.085, 1.086, 1.084, 1.085),
        _bar("EURUSD", datetime(2026, 12, 18, 21, 0, tzinfo=UTC), 1.085, 1.086, 1.084, 1.085),
        _bar("EURUSD", datetime(2026, 12, 21, 0, 0, tzinfo=UTC), 1.085, 1.086, 1.084, 1.085),
        _bar("EURUSD", datetime(2026, 12, 21, 1, 0, tzinfo=UTC), 1.085, 1.086, 1.084, 1.085),
    ]

    def _entry_once(sym: str, tf: Timeframe, hist, _ctx):
        if len(hist) == 1:
            return Signal(
                signal_id=str(uuid4()),
                strategy_id="weekend_swap",
                strategy_version="1.0",
                symbol=sym,
                timeframe=tf,
                ts_utc=hist[-1].close_time_utc,
                action=SignalAction.BUY,
                status=SignalStatus.ACTIVE,
                entry_price=1.085,
                stop_loss=1.080,
                regime=MarketRegime.STRONG_BULL_TREND,
            )
        return None

    res = EventDrivenSimulator().run_single(
        _entry_once,
        bars,
        "EURUSD",
        Timeframe.H1,
        assumptions=BacktestAssumptions(model_overnight_swap=True),
        default_lots=1.0,
    )
    assert len(res.trades) == 1
    # Only Friday 22:00 UTC rollover (-6.4 USD for 1.0 lot EURUSD); Sat/Sun closed (covered by Wed 3x)
    assert res.trades[0].swap_acct == pytest.approx(-6.4, abs=1e-6)


def test_regression_simulator_cross_currency_without_fx_rate_fails_closed() -> None:
    """Backtesting EURJPY on a USD account without USDJPY rate must fail closed, not assume 1:1."""
    t0 = datetime(2026, 12, 16, 0, 0, tzinfo=UTC)
    bars = [
        _bar(
            "EURJPY",
            t0 + timedelta(hours=i),
            160.0 + i * 0.1,
            160.2 + i * 0.1,
            159.9 + i * 0.1,
            160.1 + i * 0.1,
        )
        for i in range(5)
    ]

    def _entry_once(sym: str, tf: Timeframe, hist, _ctx):
        if len(hist) == 1:
            return Signal(
                signal_id=str(uuid4()),
                strategy_id="cross_fx",
                strategy_version="1.0",
                symbol=sym,
                timeframe=tf,
                ts_utc=hist[-1].close_time_utc,
                action=SignalAction.BUY,
                status=SignalStatus.ACTIVE,
                entry_price=hist[-1].close,
                stop_loss=150.0,
                regime=MarketRegime.STRONG_BULL_TREND,
            )
        return None

    with pytest.raises(UniverseValidationError):
        EventDrivenSimulator().run_single(
            _entry_once, bars, "EURJPY", Timeframe.H1, default_lots=0.1
        )


def test_regression_metrics_cagr_high_return_and_pbo_nan_guarded() -> None:
    """Extreme short-horizon return must not raise OverflowError; NaN in PBO matrix must return NOT_APPLICABLE."""
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    trades = [
        BacktestTrade(
            trade_id=f"t-{i}",
            strategy_id="s",
            symbol="EURUSD",
            side=OrderSide.BUY,
            lots=1.0,
            entry_time_utc=t0 + timedelta(days=i % 2),
            exit_time_utc=t0 + timedelta(days=i % 2, hours=1),
            entry_price=1.08,
            exit_price=1.09,
            gross_pnl_acct=10_000_000.0,
            net_pnl_acct=10_000_000.0,
            exit_reason="TP",
        )
        for i in range(12)
    ]
    eq = [
        EquityPoint(ts_utc=t0, balance_acct=100_000.0, equity_acct=100_000.0, drawdown_pct=0.0),
        EquityPoint(
            ts_utc=t0 + timedelta(days=1),
            balance_acct=50_000_000.0,
            equity_acct=50_000_000.0,
            drawdown_pct=0.0,
        ),
        EquityPoint(
            ts_utc=t0 + timedelta(days=2),
            balance_acct=120_100_000.0,
            equity_acct=120_100_000.0,
            drawdown_pct=0.0,
        ),
    ]
    m = compute_performance_metrics(trades, eq)
    assert m.cagr_pct.status == "NOT_APPLICABLE"
    assert m.cagr_pct.value is None

    nan_mat = np.ones((16, 3))
    nan_mat[0, 0] = np.nan
    pbo_mv = compute_pbo_cscv(nan_mat, trades_count=25)
    assert pbo_mv.status == "NOT_APPLICABLE"
    assert pbo_mv.value is None


def test_regression_api_live_automatic_blocks_paper_broker_and_client_feed_spoof(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    """POST /api/v1/settings/mode must not allow LIVE_AUTOMATIC on PaperBroker via spoofed feed_state."""
    m = StrategyManifest(
        version_id="v-champ-spoof",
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
    man_file = tmp_path / "valid_manifest_index.json"
    man_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "live_champion_version_id": m.version_id,
                "approved_manifests": [m.model_dump(mode="json")],
            }
        ),
        encoding="utf-8",
    )

    with _api_client(isolated_storage, tmp_path, enable_live=True) as client:
        client.app.state.ultron.core.manifest_loader = ApprovedManifestLoader(man_file)
        client.app.state.ultron.mode_machine._manifest_loader = ApprovedManifestLoader(man_file)
        adm_h = _login(client, "admin", "ultron-admin-dev")

        resp = client.post(
            "/api/v1/settings/mode",
            json={"target_mode": "LIVE_AUTOMATIC", "feed_state": "LIVE"},
            headers=adm_h,
        )
        assert resp.status_code == 409
        assert client.app.state.ultron.mode_machine.current_mode != OperatingMode.LIVE_AUTOMATIC


def test_regression_api_nan_json_returns_422_not_500(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    """Non-finite JSON floats (NaN/Inf) must return 422 validation error, not 500 JSON encoding crash."""
    with _api_client(isolated_storage, tmp_path) as client:
        op_h = _login(client, "operator", "ultron-operator-dev")
        resp = client.post(
            "/api/v1/orders",
            content=b'{"symbol": "EURUSD", "side": "BUY", "stop_loss": NaN}',
            headers={**op_h, "Content-Type": "application/json"},
        )
        assert resp.status_code in (400, 422)
