"""6-Layer Controlled Self-Improvement Engine (zero auto-promotion, zero code rewrite, N >= 30 guard)."""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

import numpy as np

from ultron_backtest.metrics import (
    compute_deflated_sharpe_ratio,
    compute_pbo_cscv,
    extract_daily_equity_and_returns,
)
from ultron_backtest.models import BacktestTrade, StrategyEvaluator
from ultron_backtest.simulator import EventDrivenSimulator, StrategyCallable
from ultron_backtest.validation import (
    HoldoutGuard,
    chronological_split,
    run_cost_stress_test,
    run_purged_cv,
    run_walk_forward,
)
from ultron_common.enums import OrderSide, RegistryState, Timeframe
from ultron_common.schemas import BacktestAssumptions, Bar, Signal
from ultron_lab_engine.experiments import ExperimentRunner
from ultron_lab_engine.models import (
    DiagnosisReport,
    ExperimentSummary,
    Hypothesis,
    SelfImprovementReport,
    SubprocessRunnerConfig,
    TradeAttribution,
    ValidationGateConfig,
)
from ultron_lab_engine.registry import StrategyRegistry
from ultron_storage.db import StorageEngines
from ultron_storage.models import SelfImprovementCycleORM, ShadowPositionORM

StrategyFactory = Callable[[Mapping[str, Any]], StrategyEvaluator | StrategyCallable]


class _RegimeFilteredStrategy:
    """Picklable strategy wrapper honoring Hypothesis.regime_filter exclusions."""

    def __init__(
        self,
        inner: StrategyEvaluator | StrategyCallable,
        excluded_regimes: Sequence[str],
    ) -> None:
        self._inner = inner
        self._excluded = frozenset(excluded_regimes)
        sid = getattr(inner, "strategy_id", None)
        self.strategy_id: str = sid if isinstance(sid, str) and sid else "filtered_strategy"

    def evaluate(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars_history: Sequence[Bar],
        context: dict[str, Any] | None = None,
    ) -> Signal | None:
        if hasattr(self._inner, "evaluate") and callable(self._inner.evaluate):
            sig = self._inner.evaluate(symbol, timeframe, bars_history, context)
        else:
            sig = self._inner(symbol, timeframe, bars_history, context)  # type: ignore[operator]
        if sig is not None and sig.regime.value in self._excluded:
            return None
        return sig


@dataclass(frozen=True)
class _CycleTrialEvaluator:
    """Top-level picklable evaluator for ExperimentRunner subprocess & in-process sweeps."""

    strategy_factory: StrategyFactory
    dev_bars: tuple[Bar, ...]
    symbol: str
    timeframe: Timeframe
    assumptions: BacktestAssumptions

    def __call__(self, params: dict[str, Any]) -> tuple[float, dict[str, Any]]:
        clean_params = dict(params)
        regime_filter = list(clean_params.pop("__regime_filter__", []) or [])
        strat = self.strategy_factory(clean_params)
        if regime_filter:
            strat = _RegimeFilteredStrategy(strat, regime_filter)
        res = EventDrivenSimulator().run_single(
            strat, self.dev_bars, self.symbol, self.timeframe, assumptions=self.assumptions
        )
        _, d_rets = extract_daily_equity_and_returns(
            res.equity_curve, self.assumptions.initial_capital_acct
        )
        sr = res.metrics.sharpe_ratio
        obj = (
            float(sr.value)
            if (sr.status == "OK" and sr.value is not None)
            else float(res.metrics.net_pnl_acct) * 1e-4
        )
        return obj, {
            "net_pnl_acct": res.metrics.net_pnl_acct,
            "trades": res.metrics.total_trades,
            "sharpe": sr.value,
            "daily_returns": [float(x) for x in d_rets],
            "regime_filter": regime_filter,
        }

FORBIDDEN_PARAM_KEYS: frozenset[str] = frozenset(
    {
        "max_risk_per_trade",
        "risk_per_trade_pct",
        "max_leverage",
        "max_drawdown_halt_pct",
        "daily_loss_limit_pct",
        "disable_stop_loss",
        "kill_switch",
        "ai_permissions",
        "auto_promote_live",
        "auto_rewrite_code",
    }
)


class SelfImprovementEngine:
    """6-Layer controlled research & challenger recommendation engine."""

    def __init__(
        self,
        storage: StorageEngines,
        *,
        experiment_runner: ExperimentRunner | None = None,
        registry: StrategyRegistry | None = None,
        simulator: EventDrivenSimulator | None = None,
    ) -> None:
        self._storage = storage
        self._experiments = experiment_runner or ExperimentRunner(storage)
        self._registry = registry or StrategyRegistry(storage)
        self._simulator = simulator or EventDrivenSimulator()
        self._holdout_guard = HoldoutGuard(storage)

    # ------------------------------------------------------------------
    # Layer 1: Trade Memory & Attribution
    # ------------------------------------------------------------------
    def load_trade_memory(
        self,
        strategy_id: str,
        trade_records: Sequence[BacktestTrade] | None = None,
    ) -> list[BacktestTrade]:
        """Read pre-loaded trade snapshots and Lab ShadowPositionORM trades (zero Core DB access)."""
        records: list[BacktestTrade] = list(trade_records) if trade_records is not None else []

        with self._storage.lab_session() as lab_sess:
            shadow_rows = (
                lab_sess.query(ShadowPositionORM)
                .filter(
                    ShadowPositionORM.strategy_id == strategy_id,
                    ShadowPositionORM.status == "CLOSED",
                )
                .order_by(ShadowPositionORM.closed_at_utc.asc())
                .all()
            )
            for sr in shadow_rows:
                records.append(
                    BacktestTrade(
                        trade_id=sr.shadow_position_id,
                        strategy_id=sr.strategy_id,
                        symbol=sr.symbol,
                        side=OrderSide(sr.side),
                        lots=sr.lots,
                        entry_time_utc=sr.opened_at_utc,
                        exit_time_utc=sr.closed_at_utc or sr.opened_at_utc,
                        entry_price=sr.entry_price,
                        exit_price=sr.exit_price or sr.entry_price,
                        stop_loss=sr.stop_loss,
                        take_profit=sr.take_profit,
                        gross_pnl_acct=sr.pnl_acct,
                        net_pnl_acct=sr.pnl_acct,
                        exit_reason="SIGNAL",
                    )
                )

        return records

    @staticmethod
    def layer1_trade_memory_attribution(trades: Sequence[BacktestTrade]) -> TradeAttribution:
        n = len(trades)
        if n == 0:
            return TradeAttribution(sample_size=0)

        wins = [t.net_pnl_acct for t in trades if t.net_pnl_acct > 0.0]
        losses = [t.net_pnl_acct for t in trades if t.net_pnl_acct < 0.0]
        net = float(sum(t.net_pnl_acct for t in trades))
        gross_win = float(sum(wins))
        gross_loss = float(abs(sum(losses)))
        pf = round(gross_win / gross_loss, 6) if gross_loss > 1e-12 else None
        cost_drag = float(
            sum(t.commission_acct + t.spread_drag_acct + t.slippage_drag_acct - t.swap_acct for t in trades)
        )

        by_symbol: dict[str, float] = defaultdict(float)
        by_regime: dict[str, float] = defaultdict(float)
        by_exit: dict[str, int] = defaultdict(int)
        for t in trades:
            by_symbol[t.symbol] += t.net_pnl_acct
            by_regime[t.regime.value] += t.net_pnl_acct
            by_exit[t.exit_reason] += 1

        return TradeAttribution(
            sample_size=n,
            net_pnl_acct=round(net, 6),
            win_rate_pct=round((len(wins) / n) * 100.0, 4),
            expectancy_acct=round(net / n, 6),
            profit_factor=pf,
            total_cost_drag_acct=round(cost_drag, 6),
            by_symbol={k: round(v, 6) for k, v in by_symbol.items()},
            by_regime={k: round(v, 6) for k, v in by_regime.items()},
            by_exit_reason=dict(by_exit),
        )

    # ------------------------------------------------------------------
    # Layer 2: Performance Diagnosis (Strict N >= 30 Sample Size Gate)
    # ------------------------------------------------------------------
    @staticmethod
    def layer2_diagnose_performance(
        strategy_id: str,
        attribution: TradeAttribution,
        *,
        min_trades: int = 30,
        force_research: bool = False,
    ) -> DiagnosisReport:
        if attribution.sample_size < min_trades:
            return DiagnosisReport(
                strategy_id=strategy_id,
                sample_size=attribution.sample_size,
                min_sample_required=min_trades,
                status="INSUFFICIENT_SAMPLE",
                reasons=[
                    f"Sample size {attribution.sample_size} < minimum required {min_trades} trades"
                ],
                attribution=attribution,
            )

        reasons: list[str] = []
        if attribution.expectancy_acct <= 0.0:
            reasons.append(f"Negative/zero expectancy: {attribution.expectancy_acct:.4f}")
        if attribution.profit_factor is not None and attribution.profit_factor < 1.05:
            reasons.append(f"Low profit factor: {attribution.profit_factor:.3f}")
        if attribution.win_rate_pct < 35.0 and (
            attribution.profit_factor is None or attribution.profit_factor < 1.2
        ):
            reasons.append(f"Low win rate ({attribution.win_rate_pct:.1f}%) without payoff offset")
        if force_research and not reasons:
            reasons.append("Scheduled periodic research hypothesis evaluation requested")

        status: Literal["INSUFFICIENT_SAMPLE", "HEALTHY", "DECAY_DETECTED"] = (
            "DECAY_DETECTED" if reasons else "HEALTHY"
        )
        return DiagnosisReport(
            strategy_id=strategy_id,
            sample_size=attribution.sample_size,
            min_sample_required=min_trades,
            status=status,
            reasons=reasons,
            attribution=attribution,
        )

    # ------------------------------------------------------------------
    # Layer 3: Constrained Research Hypotheses
    # ------------------------------------------------------------------
    @staticmethod
    def layer3_generate_hypotheses(
        diagnosis: DiagnosisReport,
        base_params: Mapping[str, Any],
        param_space: Mapping[str, Sequence[Any]],
        *,
        max_hypotheses: int = 12,
    ) -> list[Hypothesis]:
        for key in set(base_params.keys()) | set(param_space.keys()):
            if key.lower() in FORBIDDEN_PARAM_KEYS:
                raise ValueError(
                    f"Prohibited parameter '{key}' in self-improvement hypothesis space: "
                    "risk limits, SL removal, code rewrites, and AI permissions are immutable"
                )

        # Identify underperforming regimes to suggest optional regime exclusions
        weak_regimes = [
            reg for reg, pnl in diagnosis.attribution.by_regime.items() if pnl < 0.0 and reg != "NO_TRADE"
        ]

        keys = list(param_space.keys())
        combos = (
            [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*param_space.values())]
            if keys
            else [dict(base_params)]
        )

        hypotheses: list[Hypothesis] = []
        for idx, params in enumerate(combos[:max_hypotheses]):
            hypotheses.append(
                Hypothesis(
                    hypothesis_id=f"hyp_{idx + 1}",
                    rationale=(
                        "Bounded parameter refinement within validated research bounds"
                        + (f"; weak regimes observed: {weak_regimes}" if weak_regimes else "")
                    ),
                    proposed_params=dict(params),
                    regime_filter=weak_regimes if idx % 2 == 1 and weak_regimes else [],
                    modifies_risk_limits=False,
                    modifies_code=False,
                    modifies_ai_permissions=False,
                )
            )
        return hypotheses

    # ------------------------------------------------------------------
    # Layers 4, 5, 6 Unified Cycle
    # ------------------------------------------------------------------
    def run_cycle(
        self,
        *,
        strategy_id: str,
        trades: Sequence[BacktestTrade] | None,
        strategy_factory: StrategyFactory,
        bars: Sequence[Bar],
        symbol: str,
        timeframe: Timeframe,
        base_params: Mapping[str, Any],
        param_space: Mapping[str, Sequence[Any]],
        dataset_id: str = "local_dataset",
        assumptions: BacktestAssumptions | None = None,
        gate_config: ValidationGateConfig | None = None,
        runner_config: SubprocessRunnerConfig | None = None,
        force_research: bool = False,
        base_version_id: str | None = None,
        code_commit: str = "workspace",
        max_hypotheses: int = 12,
    ) -> SelfImprovementReport:
        """Execute all 6 controlled self-improvement layers and persist cycle record."""
        cycle_id = str(uuid4())
        gates = gate_config or ValidationGateConfig()
        cfg = assumptions or BacktestAssumptions()
        rcfg = runner_config or SubprocessRunnerConfig()

        # Layer 1
        trade_list = list(trades) if trades is not None else self.load_trade_memory(strategy_id)
        attribution = self.layer1_trade_memory_attribution(trade_list)

        # Layer 2
        diagnosis = self.layer2_diagnose_performance(
            strategy_id,
            attribution,
            min_trades=gates.min_trades_for_diagnosis,
            force_research=force_research,
        )
        if diagnosis.status == "INSUFFICIENT_SAMPLE":
            return self._persist_cycle(
                SelfImprovementReport(
                    cycle_id=cycle_id,
                    strategy_id=strategy_id,
                    diagnosis_sample_size=diagnosis.sample_size,
                    outcome="INSUFFICIENT_SAMPLE",
                    diagnosis=diagnosis,
                    reasons=diagnosis.reasons,
                )
            )

        if diagnosis.status == "HEALTHY":
            return self._persist_cycle(
                SelfImprovementReport(
                    cycle_id=cycle_id,
                    strategy_id=strategy_id,
                    diagnosis_sample_size=diagnosis.sample_size,
                    outcome="NO_ACTION_HEALTHY",
                    diagnosis=diagnosis,
                    reasons=["Strategy performance within healthy thresholds; no adaptation required"],
                )
            )

        # Split bars strictly chronologically: train/val for Layer 4-5, locked holdout for final gate
        train_bars, val_bars, holdout_bars = chronological_split(
            bars, train_ratio=0.60, val_ratio=0.20, test_ratio=0.20
        )
        dev_bars = train_bars + val_bars

        # Layer 3: Constrained Hypotheses
        hypotheses = self.layer3_generate_hypotheses(
            diagnosis, base_params, param_space, max_hypotheses=max_hypotheses
        )

        # Layer 4: Isolated Lab Experimentation (recording ALL trials including failures)
        trial_evaluator = _CycleTrialEvaluator(
            strategy_factory=strategy_factory,
            dev_bars=tuple(dev_bars),
            symbol=symbol,
            timeframe=timeframe,
            assumptions=cfg,
        )
        hypothesis_param_list: list[dict[str, Any]] = []
        for hyp in hypotheses:
            entry = dict(hyp.proposed_params)
            if hyp.regime_filter:
                entry["__regime_filter__"] = list(hyp.regime_filter)
            hypothesis_param_list.append(entry)

        exp_summary: ExperimentSummary = self._experiments.run_param_list(
            name=f"self_improve_{strategy_id}_{cycle_id[:8]}",
            strategy_id=strategy_id,
            objective_metric="sharpe_or_scaled_pnl",
            param_list=hypothesis_param_list,
            eval_fn=trial_evaluator,
            runner_config=rcfg,
            experiment_config={
                "type": "self_improvement_hypotheses",
                "param_grid": {k: list(v) for k, v in param_space.items()},
                "hypotheses_count": len(hypotheses),
            },
        )

        if exp_summary.best_trial is None:
            return self._persist_cycle(
                SelfImprovementReport(
                    cycle_id=cycle_id,
                    strategy_id=strategy_id,
                    diagnosis_sample_size=diagnosis.sample_size,
                    outcome="NO_IMPROVEMENT_JUSTIFIED",
                    diagnosis=diagnosis,
                    hypotheses_tested=hypotheses,
                    experiment_summary=exp_summary,
                    reasons=["All experimental trials failed or returned invalid metrics"],
                )
            )

        best_raw_params = dict(exp_summary.best_trial.params)
        best_regime_filter = list(best_raw_params.pop("__regime_filter__", []) or [])
        best_params = best_raw_params

        # Layer 5: Independent Validation (WF + Purged CV + Cost Stress + DSR + PBO + Locked Holdout)
        best_strat: StrategyEvaluator | StrategyCallable = strategy_factory(best_params)
        if best_regime_filter:
            best_strat = _RegimeFilteredStrategy(best_strat, best_regime_filter)

        wf_res = run_walk_forward(
            strategy_factory=strategy_factory,
            param_grid={k: [v] for k, v in best_params.items()},
            bars=dev_bars,
            symbol=symbol,
            timeframe=timeframe,
            n_splits=3,
            train_ratio=0.50,
            window_type="anchored",
            assumptions=cfg,
            simulator=self._simulator,
        )
        pcv_res = run_purged_cv(
            best_strat,
            dev_bars,
            symbol,
            timeframe,
            n_folds=4,
            purge_bars=2,
            embargo_bars=4,
            assumptions=cfg,
            simulator=self._simulator,
        )
        stress_res = run_cost_stress_test(
            best_strat,
            dev_bars,
            symbol,
            timeframe,
            multipliers=(1.0, 1.5, 2.0, 3.0),
            base_assumptions=cfg,
            simulator=self._simulator,
        )

        dev_res = self._simulator.run_single(best_strat, dev_bars, symbol, timeframe, assumptions=cfg)
        _, best_d_rets = extract_daily_equity_and_returns(
            dev_res.equity_curve, cfg.initial_capital_acct
        )
        dsr_mv = compute_deflated_sharpe_ratio(
            best_d_rets,
            num_trials=max(1, exp_summary.completed_trials),
            trades_count=dev_res.metrics.total_trades,
            min_trades=cfg.min_trades_for_overfitting,
        )

        trial_daily_returns: list[np.ndarray] = []
        for trial in exp_summary.trials:
            if trial.status == "COMPLETED":
                raw_rets = trial.metrics.get("daily_returns")
                if isinstance(raw_rets, list) and len(raw_rets) > 0:
                    trial_daily_returns.append(np.asarray(raw_rets, dtype=np.float64))

        pbo_matrix: np.ndarray | None = None
        if len(trial_daily_returns) >= 2:
            min_len = min(len(arr) for arr in trial_daily_returns)
            if min_len >= 8:
                pbo_matrix = np.column_stack([arr[:min_len] for arr in trial_daily_returns])
        pbo_mv = compute_pbo_cscv(
            pbo_matrix,
            trades_count=dev_res.metrics.total_trades,
            min_trades=cfg.min_trades_for_overfitting,
        )

        # Locked Final Holdout evaluation (executed strictly once)
        holdout_net_pnl: float | None = None
        holdout_sharpe: float | None = None
        holdout_error: str | None = None
        try:
            holdout_res = self._holdout_guard.evaluate_once(
                dataset_id=dataset_id,
                symbol=symbol,
                timeframe=timeframe,
                holdout_bars=holdout_bars,
                evaluator=lambda hb: self._simulator.run_single(
                    best_strat, hb, symbol, timeframe, assumptions=cfg
                ),
                is_tuning=False,
            )
            holdout_net_pnl = holdout_res.metrics.net_pnl_acct
            holdout_sharpe = (
                holdout_res.metrics.sharpe_ratio.value
                if holdout_res.metrics.sharpe_ratio.status == "OK"
                else None
            )
        except Exception as exc:
            holdout_error = str(exc)

        wf_ratio = (
            wf_res.positive_folds / wf_res.total_folds if wf_res.total_folds > 0 else 0.0
        )
        oos_sharpe_val = (
            wf_res.stitched_oos_metrics.sharpe_ratio.value
            if wf_res.stitched_oos_metrics.sharpe_ratio.status == "OK"
            else None
        )

        validation_summary: dict[str, Any] = {
            "best_params": best_params,
            "wf_positive_folds": wf_res.positive_folds,
            "wf_total_folds": wf_res.total_folds,
            "wf_positive_ratio": round(wf_ratio, 4),
            "wf_oos_net_pnl": wf_res.stitched_oos_metrics.net_pnl_acct,
            "wf_oos_sharpe": oos_sharpe_val,
            "purged_cv_mean_return_pct": pcv_res.mean_oos_return_pct,
            "cost_stress_survives_2x": stress_res.survives_2x,
            "cost_stress_survives_3x": stress_res.survives_3x,
            "dsr": dsr_mv.model_dump(mode="json"),
            "pbo": pbo_mv.model_dump(mode="json"),
            "holdout_net_pnl": holdout_net_pnl,
            "holdout_sharpe": holdout_sharpe,
            "holdout_error": holdout_error,
        }

        # Layer 6: Controlled Adaptation Gate Checks
        failures: list[str] = []
        if wf_ratio < gates.min_wf_positive_fold_ratio:
            failures.append(
                f"Walk-forward positive fold ratio {wf_ratio:.2f} < {gates.min_wf_positive_fold_ratio:.2f}"
            )
        if wf_res.stitched_oos_metrics.net_pnl_acct <= 0.0:
            failures.append(
                f"Walk-forward stitched OOS net PnL <= 0 ({wf_res.stitched_oos_metrics.net_pnl_acct})"
            )
        if oos_sharpe_val is not None and oos_sharpe_val < gates.min_oos_sharpe:
            failures.append(f"OOS Sharpe {oos_sharpe_val:.3f} < {gates.min_oos_sharpe:.3f}")
        if gates.require_cost_stress_2x and not stress_res.survives_2x:
            failures.append("Failed 2.0x transaction cost stress test")
        if dsr_mv.status == "OK" and dsr_mv.value is not None and dsr_mv.value < gates.min_dsr:
            failures.append(f"DSR {dsr_mv.value:.3f} < {gates.min_dsr:.3f}")
        if pbo_mv.status == "OK" and pbo_mv.value is not None and pbo_mv.value > gates.max_pbo:
            failures.append(f"PBO {pbo_mv.value:.3f} > {gates.max_pbo:.3f}")
        if gates.require_holdout_pass:
            if holdout_error is not None:
                failures.append(f"Holdout check failed: {holdout_error}")
            elif holdout_net_pnl is None or holdout_net_pnl <= 0.0:
                failures.append(f"Locked holdout net PnL not positive ({holdout_net_pnl})")

        if failures:
            return self._persist_cycle(
                SelfImprovementReport(
                    cycle_id=cycle_id,
                    strategy_id=strategy_id,
                    diagnosis_sample_size=diagnosis.sample_size,
                    outcome="NO_IMPROVEMENT_JUSTIFIED",
                    diagnosis=diagnosis,
                    hypotheses_tested=hypotheses,
                    experiment_summary=exp_summary,
                    validation_summary=validation_summary,
                    recommended_version_id=None,
                    reasons=failures,
                )
            )

        # Challenger passed ALL independent gates -> register and advance ONLY to PENDING_APPROVAL
        version_tag = f"challenger-{cycle_id[:8]}"
        ver = self._registry.create_version(
            strategy_id=strategy_id,
            version=version_tag,
            config_json=best_params,
            code_commit=code_commit,
            dataset_provenance={
                "dataset_id": dataset_id,
                "symbol": symbol,
                "timeframe": timeframe.value,
                "experiment_id": exp_summary.experiment_id,
            },
            validation_metrics=validation_summary,
            rollback_parent_version_id=base_version_id,
            initial_state=RegistryState.DRAFT,
        )
        for next_state in (
            RegistryState.RESEARCH_ONLY,
            RegistryState.BACKTESTED,
            RegistryState.VALIDATED,
            RegistryState.PAPER_CANDIDATE,
            RegistryState.SHADOW_ACTIVE,
            RegistryState.PENDING_APPROVAL,
        ):
            ver = self._registry.transition_state(
                ver.version_id,
                next_state,
                actor="SYSTEM_LAB",
                actor_role="SYSTEM_LAB",
                rationale=f"6-layer self-improvement cycle {cycle_id} passed validation gates",
            )

        return self._persist_cycle(
            SelfImprovementReport(
                cycle_id=cycle_id,
                strategy_id=strategy_id,
                diagnosis_sample_size=diagnosis.sample_size,
                outcome="CHALLENGER_PENDING_APPROVAL",
                diagnosis=diagnosis,
                hypotheses_tested=hypotheses,
                experiment_summary=exp_summary,
                validation_summary=validation_summary,
                recommended_version_id=ver.version_id,
                reasons=["Challenger passed all validation gates; awaiting human sign-off"],
            )
        )

    def _persist_cycle(self, report: SelfImprovementReport) -> SelfImprovementReport:
        with self._storage.lab_session() as session:
            session.add(
                SelfImprovementCycleORM(
                    cycle_id=report.cycle_id,
                    strategy_id=report.strategy_id,
                    diagnosis_sample_size=report.diagnosis_sample_size,
                    outcome=report.outcome,
                    hypothesis_json={
                        "hypotheses": [h.model_dump(mode="json") for h in report.hypotheses_tested],
                        "reasons": report.reasons,
                    },
                    validation_summary=report.validation_summary,
                    recommended_version_id=report.recommended_version_id,
                )
            )
        return report
