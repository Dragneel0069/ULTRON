"""Unit tests for M5: ultron_backtest and ultron_lab_engine."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from ultron_backtest import (
    BacktestTrade,
    EquityPoint,
    EventDrivenSimulator,
    HoldoutGuard,
    VectorizedScreener,
    analyze_parameter_sensitivity,
    analyze_parameter_stability,
    chronological_split,
    compute_deflated_sharpe_ratio,
    compute_pbo_cscv,
    compute_performance_metrics,
    purged_embargoed_cv_splits,
    run_block_bootstrap,
    run_cost_stress_test,
    run_cross_instrument_robustness,
    run_monte_carlo_permutation,
    run_purged_cv,
    run_walk_forward,
)
from ultron_common.enums import (
    DataFeedState,
    MarketRegime,
    OrderSide,
    RegistryState,
    SignalAction,
    SignalStatus,
    Timeframe,
    UserRole,
)
from ultron_common.errors import AuthorizationError, HoldoutContaminationError
from ultron_common.schemas import BacktestAssumptions, Bar, Signal
from ultron_lab_engine import (
    ExperimentRunner,
    SelfImprovementEngine,
    ShadowEvaluator,
    StrategyRegistry,
    ValidationGateConfig,
)
from ultron_storage.db import StorageEngines


def _make_trend_bars(
    symbol: str = "EURUSD",
    count: int = 120,
    start_price: float = 1.0800,
    step: float = 0.0004,
    start_dt: datetime | None = None,
    timeframe: Timeframe = Timeframe.H1,
) -> list[Bar]:
    t0 = start_dt or datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
    bars: list[Bar] = []
    px = start_price
    for i in range(count):
        open_dt = t0 + timedelta(hours=i)
        close_dt = open_dt + timedelta(hours=1)
        wave = step if (i % 7 != 0) else -step * 0.6
        nxt = round(px + wave, 5)
        bars.append(
            Bar(
                symbol=symbol,
                timeframe=timeframe,
                open_time_utc=open_dt,
                close_time_utc=close_dt,
                open=px,
                high=round(max(px, nxt) + 0.0003, 5),
                low=round(min(px, nxt) - 0.0002, 5),
                close=nxt,
                volume=1000.0,
                spread_pips=0.9,
                feed_state=DataFeedState.REPLAY,
                is_closed=True,
            )
        )
        px = nxt
    return bars


def _synthetic_trades_and_equity(n_trades: int = 25) -> tuple[list[BacktestTrade], list[EquityPoint]]:
    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
    trades: list[BacktestTrade] = []
    eq_curve: list[EquityPoint] = []
    eq = 100_000.0
    peak = eq
    for i in range(n_trades):
        pnl = 320.0 if (i % 3 != 0) else -140.0
        entry_dt = t0 + timedelta(days=i)
        exit_dt = entry_dt + timedelta(hours=8)
        trades.append(
            BacktestTrade(
                trade_id=f"tr-{i}",
                strategy_id="test_strat",
                symbol="EURUSD",
                side=OrderSide.BUY,
                lots=0.1,
                entry_time_utc=entry_dt,
                exit_time_utc=exit_dt,
                entry_price=1.0800,
                exit_price=1.0832 if pnl > 0 else 1.0786,
                stop_loss=1.0780,
                take_profit=1.0850,
                gross_pnl_acct=pnl + 3.5,
                net_pnl_acct=pnl,
                commission_acct=3.5,
                r_multiple=round(pnl / 200.0, 3),
                exit_reason="TP" if pnl > 0 else "SL",
                notional_acct=10_800.0,
            )
        )
        eq += pnl
        peak = max(peak, eq)
        dd = ((peak - eq) / peak) * 100.0 if peak > 0 else 0.0
        eq_curve.append(
            EquityPoint(ts_utc=exit_dt, balance_acct=eq, equity_acct=eq, drawdown_pct=dd, open_positions=1)
        )
    return trades, eq_curve


def test_performance_metrics_guards_dsr_and_pbo_never_emit_nan() -> None:
    # Insufficient trades -> INSUFFICIENT_DATA, no NaN/Inf
    few_trades, few_eq = _synthetic_trades_and_equity(n_trades=4)
    few_m = compute_performance_metrics(few_trades, few_eq)
    assert few_m.sharpe_ratio.status == "INSUFFICIENT_DATA"
    assert few_m.sharpe_ratio.value is None
    assert few_m.deflated_sharpe_ratio.status == "INSUFFICIENT_DATA"

    # Zero-variance returns & zero gross loss -> NOT_APPLICABLE
    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
    flat_eq = [
        EquityPoint(ts_utc=t0 + timedelta(days=i), balance_acct=100_000.0, equity_acct=100_000.0, drawdown_pct=0.0)
        for i in range(15)
    ]
    all_win_trades = [
        BacktestTrade(
            trade_id=f"w-{i}",
            strategy_id="s",
            symbol="EURUSD",
            side=OrderSide.BUY,
            lots=0.1,
            entry_time_utc=t0 + timedelta(days=i),
            exit_time_utc=t0 + timedelta(days=i, hours=2),
            entry_price=1.08,
            exit_price=1.081,
            gross_pnl_acct=100.0,
            net_pnl_acct=100.0,
            exit_reason="TP",
        )
        for i in range(12)
    ]
    na_m = compute_performance_metrics(all_win_trades, flat_eq)
    assert na_m.sharpe_ratio.status == "NOT_APPLICABLE"
    assert na_m.profit_factor.status == "NOT_APPLICABLE"
    assert na_m.calmar_ratio.status == "NOT_APPLICABLE"

    # Valid N>=20 metrics + DSR + PBO
    trades, eq = _synthetic_trades_and_equity(n_trades=30)
    rng = np.random.default_rng(7)
    trial_mat = rng.normal(0.0005, 0.005, size=(30, 4))
    full_m = compute_performance_metrics(trades, eq, num_trials=4, trial_returns_matrix=trial_mat)
    assert full_m.sharpe_ratio.status == "OK" and math.isfinite(full_m.sharpe_ratio.value or 0.0)
    assert full_m.deflated_sharpe_ratio.status == "OK"
    assert 0.0 <= (full_m.deflated_sharpe_ratio.value or 0.0) <= 1.0
    assert full_m.probability_of_backtest_overfitting.status == "OK"
    assert 0.0 <= (full_m.probability_of_backtest_overfitting.value or 0.0) <= 1.0

    # Direct DSR / PBO sanity
    assert compute_deflated_sharpe_ratio(np.array([0.01, 0.02]), trades_count=25).status == "INSUFFICIENT_DATA"
    assert compute_pbo_cscv(None, trades_count=25).status == "NOT_APPLICABLE"


def test_event_driven_simulator_sl_first_gap_open_next_bar_and_triple_swap() -> None:
    # Build bars crossing Wednesday 22:00 UTC rollover, then hitting both SL and TP
    bars = [
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=datetime(2026, 12, 16, 20, 0, tzinfo=UTC),
            close_time_utc=datetime(2026, 12, 16, 21, 0, tzinfo=UTC),
            open=1.0850,
            high=1.0855,
            low=1.0845,
            close=1.0852,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        ),
        # Entry fills at open of bar 1 (21:00 UTC), before Wed 22:00 rollover
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=datetime(2026, 12, 16, 21, 0, tzinfo=UTC),
            close_time_utc=datetime(2026, 12, 16, 22, 0, tzinfo=UTC),
            open=1.0853,
            high=1.0858,
            low=1.0850,
            close=1.0855,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        ),
        # Bar 2 spans Wed 22:00..23:00 rollover -> triggers Wed triple swap
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=datetime(2026, 12, 16, 22, 0, tzinfo=UTC),
            close_time_utc=datetime(2026, 12, 16, 23, 0, tzinfo=UTC),
            open=1.0855,
            high=1.0857,
            low=1.0851,
            close=1.0854,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        ),
        # Bar 3 hits BOTH SL (1.0830) and TP (1.0900) -> SL_FIRST must win!
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=datetime(2026, 12, 16, 23, 0, tzinfo=UTC),
            close_time_utc=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
            open=1.0854,
            high=1.0910,
            low=1.0820,
            close=1.0905,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        ),
    ]

    def _entry_once(sym: str, tf: Timeframe, hist, _ctx):
        if len(hist) == 1:
            return Signal(
                signal_id=str(uuid4()),
                strategy_id="sl_first_test",
                strategy_version="1.0",
                symbol=sym,
                timeframe=tf,
                ts_utc=hist[-1].close_time_utc,
                action=SignalAction.BUY,
                status=SignalStatus.ACTIVE,
                entry_price=hist[-1].close,
                stop_loss=1.0830,
                take_profit=1.0900,
                regime=MarketRegime.STRONG_BULL_TREND,
            )
        return None

    sim = EventDrivenSimulator()
    res = sim.run_single(
        _entry_once,
        bars,
        "EURUSD",
        Timeframe.H1,
        assumptions=BacktestAssumptions(execution_delay_bars=1, model_overnight_swap=True),
        default_lots=0.10,
    )
    assert len(res.trades) == 1
    tr = res.trades[0]
    assert tr.entry_time_utc == bars[1].open_time_utc  # next-bar open t+1
    assert tr.exit_reason == "SL"  # SL_FIRST even though bar.high >= TP
    assert tr.swap_acct != 0.0  # Wednesday rollover swap applied

    # Gap-through-open SL fill test
    gap_bars = [
        bars[0],
        bars[1],
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=datetime(2026, 12, 16, 22, 0, tzinfo=UTC),
            close_time_utc=datetime(2026, 12, 16, 23, 0, tzinfo=UTC),
            open=1.0800,  # gapped below SL 1.0830!
            high=1.0820,
            low=1.0790,
            close=1.0810,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.REPLAY,
            is_closed=True,
        ),
    ]
    gap_res = sim.run_single(_entry_once, gap_bars, "EURUSD", Timeframe.H1, default_lots=0.10)
    assert gap_res.trades[0].exit_reason == "SL"
    assert gap_res.trades[0].net_pnl_acct < -40.0  # gapped worse than 1.0830 SL


def test_vectorized_screener_and_statistical_validation_suite(
    isolated_storage: StorageEngines,
) -> None:
    bars = _make_trend_bars(count=150, step=0.0004)
    screener = VectorizedScreener()
    scr_res = screener.screen(
        bars,
        "EURUSD",
        Timeframe.H1,
        param_grid={"fast_period": [5, 10], "slow_period": [20, 30]},
    )
    assert scr_res.causal_alignment_enforced is True
    assert len(scr_res.candidates) == 4
    assert scr_res.best_params is not None

    # HoldoutGuard blocks tuning and blocks second evaluation
    train_b, val_b, hold_b = chronological_split(bars)
    assert train_b[-1].close_time_utc <= val_b[0].open_time_utc
    assert val_b[-1].close_time_utc <= hold_b[0].open_time_utc

    hg = HoldoutGuard(isolated_storage)
    with pytest.raises(HoldoutContaminationError):
        hg.evaluate_once(
            dataset_id="ds1",
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            holdout_bars=hold_b,
            evaluator=lambda b: len(b),
            is_tuning=True,
        )
    assert (
        hg.evaluate_once(
            dataset_id="ds1",
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            holdout_bars=hold_b,
            evaluator=lambda b: len(b),
        )
        == len(hold_b)
    )
    with pytest.raises(HoldoutContaminationError):
        hg.evaluate_once(
            dataset_id="ds1",
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            holdout_bars=hold_b,
            evaluator=lambda b: len(b),
        )

    def _factory(params):
        fast_p = int(params.get("fast", 5))

        def _eval(sym: str, tf: Timeframe, hist, _ctx):
            if len(hist) < fast_p + 2:
                return None
            action = SignalAction.BUY if hist[-1].close > hist[-1 - fast_p].close else SignalAction.SELL
            return Signal(
                signal_id=str(uuid4()),
                strategy_id=f"ma_{fast_p}",
                strategy_version="1.0",
                symbol=sym,
                timeframe=tf,
                ts_utc=hist[-1].close_time_utc,
                action=action,
                status=SignalStatus.ACTIVE,
                entry_price=hist[-1].close,
                stop_loss=hist[-1].close - 0.0020 if action == SignalAction.BUY else hist[-1].close + 0.0020,
                regime=MarketRegime.STRONG_BULL_TREND,
            )

        return _eval

    wf_anch = run_walk_forward(
        _factory, {"fast": [4, 8]}, bars, "EURUSD", Timeframe.H1, n_splits=3, window_type="anchored"
    )
    assert wf_anch.total_folds == 3
    wf_roll = run_walk_forward(
        _factory, {"fast": [4, 8]}, bars, "EURUSD", Timeframe.H1, n_splits=3, window_type="rolling"
    )
    assert wf_roll.total_folds == 3

    splits = purged_embargoed_cv_splits(100, n_folds=4, purge_bars=3, embargo_bars=5)
    assert all(p == 3 or k == 0 for k, (_, _, p, _) in enumerate(splits))
    pcv = run_purged_cv(_factory({"fast": 5}), bars, "EURUSD", Timeframe.H1, n_folds=4, purge_bars=2, embargo_bars=4)
    assert len(pcv.folds) == 4

    trades, _ = _synthetic_trades_and_equity(20)
    mc = run_monte_carlo_permutation(trades, n_sims=100, seed=42)
    assert mc.return_p05_pct <= mc.return_p50_pct <= mc.return_p95_pct

    boot = run_block_bootstrap([0.001, -0.0005, 0.002, 0.0015, -0.001, 0.0008], n_sims=100, block_size=2, horizon_days=10)
    assert boot.return_p05_pct <= boot.return_p50_pct <= boot.return_p95_pct

    stab = analyze_parameter_stability(
        [({"fast": 4}, 0.9), ({"fast": 6}, 1.0), ({"fast": 8}, 0.85)], {"fast": 6}
    )
    assert stab.is_stable is True

    sens = analyze_parameter_sensitivity(_factory, {"fast": 6}, bars, "EURUSD", Timeframe.H1)
    assert len(sens.items) == 4

    stress = run_cost_stress_test(_factory({"fast": 5}), bars, "EURUSD", Timeframe.H1)
    assert len(stress.levels) == 4

    cross = run_cross_instrument_robustness(
        _factory({"fast": 5}),
        {"EURUSD": bars, "GBPUSD": _make_trend_bars("GBPUSD", count=150, start_price=1.2600)},
        Timeframe.H1,
    )
    assert cross.total_instruments == 2


def test_lab_engine_experiments_self_improvement_registry_rollback_and_shadow(
    isolated_storage: StorageEngines, tmp_path: Path
) -> None:
    # 1. ExperimentRunner records ALL trials including failures
    runner = ExperimentRunner(isolated_storage, artifact_dir=tmp_path / "exp")

    def _eval_with_failure(params: dict):
        if params["x"] == 0:
            raise ValueError("Simulated invalid param failure")
        return float(params["x"]) * 1.5, {"sharpe": float(params["x"]) * 0.5}

    grid_summary = runner.run_grid_sweep(
        name="grid_fail_test",
        strategy_id="ts_momentum",
        objective_metric="score",
        param_grid={"x": [0, 1, 2]},
        eval_fn=_eval_with_failure,
    )
    assert grid_summary.status == "PARTIAL"
    assert grid_summary.completed_trials == 2
    assert grid_summary.failed_trials == 1
    assert Path(grid_summary.artifact_path).is_file()

    opt_summary = runner.run_optuna_study(
        name="optuna_test",
        strategy_id="ts_momentum",
        objective_metric="score",
        param_space={"x": ("int", 1, 5)},
        eval_fn=lambda p: float(p["x"]),
        n_trials=4,
    )
    assert opt_summary.completed_trials == 4

    # 2. 6-Layer SelfImprovementEngine: N < 30 -> INSUFFICIENT_SAMPLE, N >= 30 with decay -> CHALLENGER_PENDING_APPROVAL (never LIVE_CHAMPION)
    manifest_idx = tmp_path / "manifest_index.json"
    registry = StrategyRegistry(isolated_storage, manifest_index_path=manifest_idx)
    sie = SelfImprovementEngine(isolated_storage, experiment_runner=runner, registry=registry)
    bars = _make_trend_bars(count=180, step=0.0005)

    def _winning_factory(params):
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
                    stop_loss=hist[-1].close - 0.0100,
                    regime=MarketRegime.STRONG_BULL_TREND,
                )
            return None

        return _eval

    small_trades, _ = _synthetic_trades_and_equity(10)
    insuff_rep = sie.run_cycle(
        strategy_id="ts_momentum",
        trades=small_trades,
        strategy_factory=_winning_factory,
        bars=bars,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        base_params={"lookback": 5},
        param_space={"lookback": [4, 5]},
    )
    assert insuff_rep.outcome == "INSUFFICIENT_SAMPLE"

    # N >= 30 losing trades triggers decay diagnosis and promotes challenger ONLY to PENDING_APPROVAL
    losing_trades = [
        t.model_copy(update={"net_pnl_acct": -100.0, "gross_pnl_acct": -96.5})
        for t in _synthetic_trades_and_equity(32)[0]
    ]
    challenger_rep = sie.run_cycle(
        strategy_id="ts_momentum",
        trades=losing_trades,
        strategy_factory=_winning_factory,
        bars=bars,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        base_params={"lookback": 5},
        param_space={"lookback": [4, 5]},
        gate_config=ValidationGateConfig(
            min_trades_for_diagnosis=30,
            min_oos_sharpe=-10.0,
            min_wf_positive_fold_ratio=0.5,
            require_cost_stress_2x=True,
            require_holdout_pass=True,
        ),
    )
    assert challenger_rep.outcome == "CHALLENGER_PENDING_APPROVAL"
    assert challenger_rep.recommended_version_id is not None
    ver = registry.get_version(challenger_rep.recommended_version_id)
    assert ver.state == RegistryState.PENDING_APPROVAL

    # Forbidden risk param in hypothesis space rejected
    with pytest.raises(ValueError, match="Prohibited parameter"):
        sie.layer3_generate_hypotheses(
            challenger_rep.diagnosis,
            {"max_risk_per_trade": 1.0},
            {"max_risk_per_trade": [1.0, 2.0]},
        )

    # 3. 12-State StrategyRegistry RBAC & Rollback
    with pytest.raises(AuthorizationError):
        registry.transition_state(
            ver.version_id, RegistryState.APPROVED, actor="res", actor_role=UserRole.RESEARCHER
        )
    approved_v1 = registry.transition_state(
        ver.version_id, RegistryState.APPROVED, actor="op", actor_role=UserRole.OPERATOR
    )
    with pytest.raises(AuthorizationError):
        registry.transition_state(
            approved_v1.version_id, RegistryState.LIVE_CHAMPION, actor="op", actor_role=UserRole.OPERATOR
        )
    champ_v1 = registry.transition_state(
        approved_v1.version_id, RegistryState.LIVE_CHAMPION, actor="adm", actor_role=UserRole.ADMIN
    )
    assert champ_v1.state == RegistryState.LIVE_CHAMPION
    ok_int, _ = registry.verify_manifest_integrity(champ_v1.version_id, manifest_path=manifest_idx)
    assert ok_int is True

    # Rollback by ADMIN restores APPROVED state
    with pytest.raises(AuthorizationError):
        registry.rollback_to_prior_approved(
            champ_v1.version_id, actor="op", actor_role=UserRole.OPERATOR
        )
    rolled = registry.rollback_to_prior_approved(
        champ_v1.version_id, actor="adm", actor_role=UserRole.ADMIN
    )
    assert rolled.state == RegistryState.APPROVED

    # 4. ShadowEvaluator updates shadow_positions & shadow_evaluations
    shadow = ShadowEvaluator(isolated_storage)
    eval_dto = shadow.step_bars(
        strategy_id="ts_momentum",
        version_id=ver.version_id,
        strategy=_winning_factory({"lookback": 5}),
        bars_by_symbol={"EURUSD": bars[:40]},
        timeframe=Timeframe.H1,
        min_trades_ready=1,
    )
    assert eval_dto.trades_count >= 1
    assert len(shadow.list_positions(ver.version_id)) >= 1
    assert len(shadow.list_evaluations(ver.version_id)) == 1

def test_conversion_quotes_use_synced_open_and_reject_missing_bar():
    instrument = _make_trend_bars(symbol="EURJPY", count=15, start_price=150, step=0.1)
    quotes = _make_trend_bars(symbol="USDJPY", count=15, start_price=140, step=0.2)
    observed = []

    def observe(symbol, timeframe, history, context):
        observed.append(context["fx_rates"]["USDJPY"])
        return None

    EventDrivenSimulator().run_single(
        observe, instrument, "EURJPY", Timeframe.H1, conversion_bars={"USDJPY": quotes}
    )
    assert observed == [bar.open for bar in quotes]
    with pytest.raises(ValueError, match="Missing synchronized conversion"):
        EventDrivenSimulator().run_single(
            observe, instrument, "EURJPY", Timeframe.H1, conversion_bars={"USDJPY": quotes[1:]}
        )
