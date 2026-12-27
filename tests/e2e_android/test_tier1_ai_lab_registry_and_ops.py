"""Tier 1 E2E tests: Features 18-27 (17-Agent AI, Backtest, Validation, Optuna, Self-Improvement, Shadow, Registry, Reports, Health, APK)."""

from __future__ import annotations

import io
import zipfile

from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Feature 18: 17-Agent Workflow & LLM Gateway
# ---------------------------------------------------------------------------


def test_f18_agents_status_lists_all_17_agents(e2e_client: TestClient) -> None:
    """GET /api/v1/agents/status exposes all 17 agent IDs and gateway status."""
    resp = e2e_client.get("/api/v1/agents/status")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["agent_count"] == 17
    assert len(data["agent_ids"]) == 17
    assert "gateway" in data


def test_f18_run_17_agent_workflow_completes_for_xauusd(e2e_client: TestClient) -> None:
    """POST /api/v1/agents/run executes the 17-agent advisory workflow."""
    resp = e2e_client.post("/api/v1/agents/run", json={"symbol": "XAUUSD", "timeframe": "1h"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["completed"] is True
    assert "run_id" in data


def test_f18_agent_runs_persisted_and_filterable(e2e_client: TestClient) -> None:
    """GET /api/v1/agents/runs lists persisted agent reports filtered by symbol."""
    e2e_client.post("/api/v1/agents/run", json={"symbol": "EURUSD", "timeframe": "1h"})
    resp = e2e_client.get("/api/v1/agents/runs?symbol=EURUSD")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] >= 16
    assert all(r["symbol"] == "EURUSD" for r in data["runs"])


def test_f18_agent_run_evidence_citations_persisted(e2e_client: TestClient) -> None:
    """GET /api/v1/agents/runs/{run_id}/evidence returns grounded evidence items."""
    run_out = e2e_client.post(
        "/api/v1/agents/run",
        json={"symbol": "EURUSD", "timeframe": "1h"},
    ).json()
    ev = e2e_client.get(f"/api/v1/agents/runs/{run_out['run_id']}/evidence")
    assert ev.status_code == 200, ev.text
    assert ev.json()["count"] >= 1


def test_f18_agents_run_rejects_out_of_universe_symbol(e2e_client: TestClient) -> None:
    """POST /api/v1/agents/run rejects prohibited symbols like BTCUSD."""
    resp = e2e_client.post("/api/v1/agents/run", json={"symbol": "BTCUSD", "timeframe": "1h"})
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Feature 19: Vectorized & Event-Driven Backtesting
# ---------------------------------------------------------------------------


def test_f19_create_backtest_runs_and_returns_metrics(e2e_client: TestClient) -> None:
    """POST /api/v1/backtests runs backtest and returns metrics."""
    resp = e2e_client.post(
        "/api/v1/backtests",
        json={
            "strategy_ids": ["ts_momentum"],
            "symbols": ["EURUSD"],
            "timeframe": "1h",
            "bars_limit": 100,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "backtest_id" in data
    metrics = data["metrics"]
    assert "total_trades" in metrics
    assert "net_pnl_acct" in metrics


def test_f19_list_and_get_backtest_by_id(e2e_client: TestClient) -> None:
    """GET /api/v1/backtests and /api/v1/backtests/{id} retrieve persisted backtest."""
    bt_id = e2e_client.post(
        "/api/v1/backtests",
        json={"strategy_ids": ["ma_trend_following"], "symbols": ["XAUUSD"], "bars_limit": 100},
    ).json()["backtest_id"]
    listed = e2e_client.get("/api/v1/backtests")
    assert listed.status_code == 200 and listed.json()["count"] >= 1
    detail = e2e_client.get(f"/api/v1/backtests/{bt_id}")
    assert detail.status_code == 200 and detail.json()["backtest_id"] == bt_id


def test_f19_multi_strategy_backtest_supported(e2e_client: TestClient) -> None:
    """Backtest supports multiple strategies in a single request and returns metrics."""
    resp = e2e_client.post(
        "/api/v1/backtests",
        json={
            "strategy_ids": ["ts_momentum", "ma_trend_following"],
            "symbols": ["EURUSD"],
            "timeframe": "1h",
            "bars_limit": 100,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "backtest_id" in data
    assert "total_trades" in data["metrics"]


def test_f19_get_unknown_backtest_returns_404(e2e_client: TestClient) -> None:
    """GET /api/v1/backtests/{unknown} returns HTTP 404."""
    resp = e2e_client.get("/api/v1/backtests/nonexistent_bt_999")
    assert resp.status_code == 404


def test_f19_create_backtest_rejects_prohibited_symbol(e2e_client: TestClient) -> None:
    """POST /api/v1/backtests rejects non-FX/Gold symbols with HTTP 400."""
    resp = e2e_client.post(
        "/api/v1/backtests",
        json={"strategy_ids": ["ts_momentum"], "symbols": ["AAPL"], "bars_limit": 100},
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Feature 20: Statistical Validation & HoldoutGuard
# ---------------------------------------------------------------------------


def test_f20_validate_endpoint_runs_walk_forward_and_monte_carlo(e2e_client: TestClient) -> None:
    """POST /api/v1/backtests/validate runs Walk-Forward, Monte Carlo, and DSR/PBO."""
    resp = e2e_client.post(
        "/api/v1/backtests/validate",
        json={
            "strategy_id": "ts_momentum",
            "symbol": "EURUSD",
            "timeframe": "1h",
            "bars_limit": 240,
            "wf_splits": 3,
            "n_mc_sims": 50,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "walk_forward" in data
    assert "monte_carlo" in data
    assert "deflated_sharpe_ratio" in data or "dsr" in data or "pbo" in data


def test_f20_holdouts_endpoint_lists_locks(e2e_client: TestClient) -> None:
    """GET /api/v1/backtests/holdouts returns holdout lock inventory."""
    resp = e2e_client.get("/api/v1/backtests/holdouts")
    assert resp.status_code == 200, resp.text
    assert "holdouts" in resp.json()


def test_f20_validate_includes_cost_stress_scenarios(e2e_client: TestClient) -> None:
    """Validation output includes 1.5x/2x/3x cost stress scenarios."""
    resp = e2e_client.post(
        "/api/v1/backtests/validate",
        json={
            "strategy_id": "ma_trend_following",
            "symbol": "XAUUSD",
            "timeframe": "1h",
            "bars_limit": 240,
            "wf_splits": 2,
            "n_mc_sims": 30,
        },
    )
    assert resp.status_code == 200, resp.text
    text = resp.text.lower()
    assert "1.5" in text and "2.0" in text and "3.0" in text


def test_f20_validate_rejects_prohibited_symbol(e2e_client: TestClient) -> None:
    """POST /api/v1/backtests/validate rejects out-of-universe symbols."""
    resp = e2e_client.post(
        "/api/v1/backtests/validate",
        json={"strategy_id": "ts_momentum", "symbol": "BTCUSD", "bars_limit": 120},
    )
    assert resp.status_code == 400


def test_f20_validate_rejects_too_few_bars(e2e_client: TestClient) -> None:
    """Validation payload rejects bars_limit below minimum 60 with 422."""
    resp = e2e_client.post(
        "/api/v1/backtests/validate",
        json={"strategy_id": "ts_momentum", "symbol": "EURUSD", "bars_limit": 10},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Feature 21: Optuna Sweeps & Experiment Tracker
# ---------------------------------------------------------------------------


def test_f21_optuna_sweep_creates_experiment_and_trials(e2e_client: TestClient) -> None:
    """POST /api/v1/experiments/sweep runs Optuna trials and persists them."""
    sw = e2e_client.post(
        "/api/v1/experiments/sweep",
        json={
            "name": "e2e_optuna_sweep",
            "strategy_id": "ma_trend_following",
            "symbol": "EURUSD",
            "sweep_type": "optuna",
            "n_trials": 3,
            "bars_limit": 100,
        },
    )
    assert sw.status_code == 200, sw.text
    exp_id = sw.json()["experiment_id"]

    trials = e2e_client.get(f"/api/v1/experiments/{exp_id}/trials")
    assert trials.status_code == 200, trials.text
    assert trials.json()["count"] == 3


def test_f21_grid_sweep_supported(e2e_client: TestClient) -> None:
    """POST /api/v1/experiments/sweep supports grid sweep_type."""
    sw = e2e_client.post(
        "/api/v1/experiments/sweep",
        json={
            "name": "e2e_grid_sweep",
            "strategy_id": "ma_trend_following",
            "symbol": "XAUUSD",
            "sweep_type": "grid",
            "param_space": {"fast_period": [5, 10], "slow_period": [20, 30]},
            "n_trials": 4,
            "bars_limit": 100,
        },
    )
    assert sw.status_code == 200, sw.text
    exp_id = sw.json()["experiment_id"]
    trials = e2e_client.get(f"/api/v1/experiments/{exp_id}/trials").json()["trials"]
    assert len(trials) == 4


def test_f21_list_experiments_returns_created_sweeps(e2e_client: TestClient) -> None:
    """GET /api/v1/experiments lists experiment runs."""
    e2e_client.post(
        "/api/v1/experiments/sweep",
        json={"name": "e2e_list_check", "n_trials": 2, "bars_limit": 100},
    )
    resp = e2e_client.get("/api/v1/experiments")
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] >= 1


def test_f21_trials_include_status_and_failure_reason_fields(e2e_client: TestClient) -> None:
    """Every trial record exposes status and failure_reason fields."""
    exp_id = e2e_client.post(
        "/api/v1/experiments/sweep",
        json={"name": "e2e_trial_fields", "n_trials": 2, "bars_limit": 100},
    ).json()["experiment_id"]
    trials = e2e_client.get(f"/api/v1/experiments/{exp_id}/trials").json()["trials"]
    for t in trials:
        assert "status" in t
        assert "failure_reason" in t


def test_f21_unknown_experiment_trials_returns_404(e2e_client: TestClient) -> None:
    """GET /api/v1/experiments/{unknown}/trials returns 404."""
    resp = e2e_client.get("/api/v1/experiments/nonexistent_exp_999/trials")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Feature 22: 6-Layer Self-Improvement Engine
# ---------------------------------------------------------------------------


def test_f22_self_improvement_run_persists_cycle(e2e_client: TestClient) -> None:
    """POST /api/v1/experiments/self-improvement/run executes and persists cycle."""
    resp = e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={"strategy_id": "ts_momentum", "symbol": "EURUSD", "bars_limit": 120},
    )
    assert resp.status_code == 200, resp.text
    cycles = e2e_client.get("/api/v1/experiments/self-improvement/cycles")
    assert cycles.status_code == 200 and cycles.json()["count"] >= 1


def test_f22_self_improvement_enforces_n_30_guard(e2e_client: TestClient) -> None:
    """With <30 trades, self-improvement never auto-promotes and returns honest outcome."""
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
    outcome = resp.json().get("outcome") or resp.json().get("status")
    assert outcome != "LIVE_CHAMPION"


def test_f22_self_improvement_never_auto_promotes_to_live_champion(
    e2e_client: TestClient,
) -> None:
    """Even with force_research=True, self-improvement never promotes to LIVE_CHAMPION."""
    resp = e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={
            "strategy_id": "ma_trend_following",
            "symbol": "XAUUSD",
            "bars_limit": 160,
            "force_research": True,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json().get("outcome") != "LIVE_CHAMPION"


def test_f22_self_improvement_cycles_list_includes_metadata(e2e_client: TestClient) -> None:
    """GET /api/v1/experiments/self-improvement/cycles returns cycle records."""
    e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={"strategy_id": "ts_momentum", "symbol": "EURUSD", "bars_limit": 120},
    )
    resp = e2e_client.get("/api/v1/experiments/self-improvement/cycles")
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] >= 1


def test_f22_self_improvement_rejects_prohibited_symbol(e2e_client: TestClient) -> None:
    """Self-improvement rejects non-FX/Gold symbols with HTTP 400."""
    resp = e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={"strategy_id": "ts_momentum", "symbol": "BTCUSD", "bars_limit": 120},
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Feature 23: Shadow Trading Monitor
# ---------------------------------------------------------------------------


def _create_registry_version(e2e_client: TestClient, version: str = "1.0.0-e2e") -> str:
    resp = e2e_client.post(
        "/api/v1/registry/versions",
        json={
            "strategy_id": "ts_momentum",
            "version": version,
            "config_json": {"lookback": 12},
            "dataset_provenance": {"dataset_id": "fixture_EURUSD_1h"},
            "validation_metrics": {"oos_sharpe": 1.2},
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["version"]["version_id"]


def test_f23_shadow_step_evaluates_version(e2e_client: TestClient) -> None:
    """POST /api/v1/shadow/step creates a shadow evaluation for a registered version."""
    vid = _create_registry_version(e2e_client, "1.0.0-sh1")
    step = e2e_client.post(
        "/api/v1/shadow/step",
        json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["EURUSD"], "bars_limit": 100},
    )
    assert step.status_code == 200, step.text
    assert step.json()["evaluation"]["version_id"] == vid


def test_f23_shadow_evaluations_listed_and_filterable(e2e_client: TestClient) -> None:
    """GET /api/v1/shadow/evaluations returns persisted evaluations filtered by version_id."""
    vid = _create_registry_version(e2e_client, "1.0.0-sh2")
    e2e_client.post(
        "/api/v1/shadow/step",
        json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["EURUSD"], "bars_limit": 100},
    )
    ev = e2e_client.get(f"/api/v1/shadow/evaluations?version_id={vid}")
    assert ev.status_code == 200 and ev.json()["count"] >= 1


def test_f23_shadow_positions_endpoint_returns_list(e2e_client: TestClient) -> None:
    """GET /api/v1/shadow/positions returns structured shadow positions list."""
    resp = e2e_client.get("/api/v1/shadow/positions")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data["positions"], list)
    assert data["count"] == len(data["positions"])


def test_f23_shadow_step_multi_symbol_xauusd_and_eurusd(e2e_client: TestClient) -> None:
    """Shadow step supports multiple FX & Gold symbols simultaneously."""
    vid = _create_registry_version(e2e_client, "1.0.0-sh3")
    step = e2e_client.post(
        "/api/v1/shadow/step",
        json={
            "strategy_id": "ts_momentum",
            "version_id": vid,
            "symbols": ["EURUSD", "XAUUSD"],
            "bars_limit": 100,
        },
    )
    assert step.status_code == 200, step.text
    ev = step.json()["evaluation"]
    assert ev["version_id"] == vid
    assert "evaluated_at_utc" in ev or "signals_count" in ev or "strategy_id" in ev


def test_f23_shadow_step_rejects_prohibited_symbol(e2e_client: TestClient) -> None:
    """Shadow step rejects prohibited symbols like BTCUSD."""
    vid = _create_registry_version(e2e_client, "1.0.0-sh4")
    step = e2e_client.post(
        "/api/v1/shadow/step",
        json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["BTCUSD"], "bars_limit": 100},
    )
    assert step.status_code == 400


# ---------------------------------------------------------------------------
# Feature 24: 12-State Strategy Registry & Rollback
# ---------------------------------------------------------------------------


def test_f24_registry_creates_version_with_sha256_integrity(e2e_client: TestClient) -> None:
    """POST /api/v1/registry/versions creates version with SHA-256 hash."""
    vid = _create_registry_version(e2e_client, "1.0.0-reg1")
    versions = e2e_client.get("/api/v1/registry/versions").json()["versions"]
    match = [v for v in versions if v["version_id"] == vid]
    assert len(match) == 1
    assert any(k.endswith("sha256") and len(str(v)) == 64 for k, v in match[0].items())


def test_f24_registry_blocks_approval_without_validation_evidence(e2e_client: TestClient) -> None:
    """Transitioning empty-metrics version to APPROVED fails evidence gate with 409."""
    vid = e2e_client.post(
        "/api/v1/registry/versions",
        json={"strategy_id": "ts_momentum", "version": "0.0.1-noev", "config_json": {"lookback": 9}},
    ).json()["version"]["version_id"]
    for nxt in ("RESEARCH_ONLY", "BACKTESTED", "VALIDATED", "PAPER_CANDIDATE", "SHADOW_ACTIVE", "PENDING_APPROVAL"):
        assert e2e_client.post(
            f"/api/v1/registry/versions/{vid}/transition",
            json={"target_state": nxt},
        ).status_code == 200
    assert e2e_client.post(
        f"/api/v1/registry/versions/{vid}/transition",
        json={"target_state": "APPROVED"},
    ).status_code == 409


def test_f24_registry_full_promotion_to_live_champion_and_rollback(e2e_client: TestClient) -> None:
    """Validated version promotes through PENDING_APPROVAL -> APPROVED -> LIVE_CHAMPION and rolls back."""
    vid = _create_registry_version(e2e_client, "1.0.0-reg2")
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
        resp = e2e_client.post(
            f"/api/v1/registry/versions/{vid}/transition",
            json={"target_state": nxt},
        )
        assert resp.status_code == 200, f"Transition to {nxt} failed: {resp.text}"

    rb = e2e_client.post(
        f"/api/v1/registry/versions/{vid}/rollback",
        json={"rationale": "E2E rollback verification"},
    )
    assert rb.status_code == 200, rb.text
    assert rb.json()["version"]["state"] == "APPROVED"


def test_f24_registry_approvals_audit_trail_recorded(e2e_client: TestClient) -> None:
    """GET /api/v1/registry/versions/{id}/approvals lists every state transition."""
    vid = _create_registry_version(e2e_client, "1.0.0-reg3")
    e2e_client.post(f"/api/v1/registry/versions/{vid}/transition", json={"target_state": "RESEARCH_ONLY"})
    approvals = e2e_client.get(f"/api/v1/registry/versions/{vid}/approvals")
    assert approvals.status_code == 200 and approvals.json()["count"] >= 1


def test_f24_registry_strategies_summary_endpoint(e2e_client: TestClient) -> None:
    """GET /api/v1/registry/strategies returns registered strategies and candidate_ids."""
    resp = e2e_client.get("/api/v1/registry/strategies")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data["registered"], list)
    assert len(data["candidate_ids"]) == 10


# ---------------------------------------------------------------------------
# Feature 25: Research & Validation Reports Export
# ---------------------------------------------------------------------------


def test_f25_generate_report_returns_full_payload(e2e_client: TestClient) -> None:
    """POST /api/v1/reports/generate returns structured report JSON."""
    resp = e2e_client.post("/api/v1/reports/generate", json={"title": "E2E Report"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["title"] == "E2E Report"
    assert "account" in data


def test_f25_export_report_json(e2e_client: TestClient) -> None:
    """GET /api/v1/reports/export?format=json returns valid JSON attachment."""
    resp = e2e_client.get("/api/v1/reports/export?format=json")
    assert resp.status_code == 200
    assert resp.json()["operating_mode"] == "PAPER"


def test_f25_export_report_csv(e2e_client: TestClient) -> None:
    """GET /api/v1/reports/export?format=csv returns CSV rows."""
    resp = e2e_client.get("/api/v1/reports/export?format=csv")
    assert resp.status_code == 200
    assert "section,key,value" in resp.text


def test_f25_export_report_html(e2e_client: TestClient) -> None:
    """GET /api/v1/reports/export?format=html returns valid HTML document."""
    resp = e2e_client.get("/api/v1/reports/export?format=html")
    assert resp.status_code == 200
    assert "<html" in resp.text.lower()


def test_f25_export_report_pdf_1_4(e2e_client: TestClient) -> None:
    """GET /api/v1/reports/export?format=pdf returns valid PDF 1.4 binary."""
    resp = e2e_client.get("/api/v1/reports/export?format=pdf")
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF-1.4")
    assert resp.content.rstrip().endswith(b"%%EOF")


# ---------------------------------------------------------------------------
# Feature 26: System Health, Prometheus & Audit Logs
# ---------------------------------------------------------------------------


def test_f26_root_and_liveness_probes(e2e_client: TestClient) -> None:
    """Root / and /api/v1/health/live return HTTP 200 with service and status."""
    assert e2e_client.get("/").status_code == 200
    live = e2e_client.get("/api/v1/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "ultron-api"


def test_f26_readiness_probe_returns_ready(e2e_client: TestClient) -> None:
    """GET /api/v1/health/ready returns status=ready."""
    resp = e2e_client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


def test_f26_health_summary_exposes_mode_and_live_guard(e2e_client: TestClient) -> None:
    """GET /api/v1/health exposes operating_mode, enable_live_automatic, data_adapters, ws_subscribers."""
    resp = e2e_client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["operating_mode"] == "PAPER"
    assert data["enable_live_automatic"] is False
    assert isinstance(data["data_adapters"], list) and len(data["data_adapters"]) >= 5
    assert isinstance(data["ws_subscribers"], dict)


def test_f26_prometheus_metrics_endpoint_exposes_ultron_gauges(e2e_client: TestClient) -> None:
    """GET /metrics returns Prometheus text with ultron_ metrics."""
    resp = e2e_client.get("/metrics")
    assert resp.status_code == 200
    assert "ultron_" in resp.text


def test_f26_health_probes_accessible_even_when_auth_bypass_disabled(
    strict_auth_client: TestClient,
) -> None:
    """Liveness, readiness, and /metrics remain accessible without auth."""
    assert strict_auth_client.get("/api/v1/health/live").status_code == 200
    assert strict_auth_client.get("/api/v1/health/ready").status_code == 200
    assert strict_auth_client.get("/metrics").status_code == 200


# ---------------------------------------------------------------------------
# Feature 27: Downloadable Android APK (/api/v1/downloads/android.apk)
# ---------------------------------------------------------------------------


def test_f27_android_apk_download_returns_200_and_mime_type(e2e_client: TestClient) -> None:
    """GET /api/v1/downloads/android.apk serves the APK with Android package MIME type."""
    resp = e2e_client.get("/api/v1/downloads/android.apk")
    assert resp.status_code == 200, resp.text
    assert "application/vnd.android.package-archive" in resp.headers.get("content-type", "")


def test_f27_android_apk_download_includes_attachment_filename(e2e_client: TestClient) -> None:
    """APK download response sets Content-Disposition attachment filename."""
    resp = e2e_client.get("/api/v1/downloads/android.apk")
    assert resp.status_code == 200, resp.text
    disp = resp.headers.get("content-disposition", "")
    assert "attachment" in disp.lower()
    assert ".apk" in disp.lower()


def test_f27_android_apk_download_is_valid_non_empty_zip(e2e_client: TestClient) -> None:
    """Downloaded APK bytes form a valid ZIP archive."""
    resp = e2e_client.get("/api/v1/downloads/android.apk")
    assert resp.status_code == 200, resp.text
    assert len(resp.content) > 100_000
    assert resp.content[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert zf.testzip() is None


def test_f27_android_apk_contains_manifest_and_dex(e2e_client: TestClient) -> None:
    """Downloaded APK contains AndroidManifest.xml and classes.dex."""
    resp = e2e_client.get("/api/v1/downloads/android.apk")
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = set(zf.namelist())
        assert "AndroidManifest.xml" in names
        assert any(n.endswith(".dex") for n in names)


def test_f27_android_apk_download_accessible_without_login_even_in_strict_mode(
    strict_auth_client: TestClient,
) -> None:
    """APK download is publicly accessible so users can download the mobile app before any auth."""
    resp = strict_auth_client.get("/api/v1/downloads/android.apk")
    assert resp.status_code == 200, resp.text
