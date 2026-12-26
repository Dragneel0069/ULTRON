"""ULTRON LabRunner: isolated research, backtesting, validation, self-improvement & registry."""

from __future__ import annotations

import itertools
import multiprocessing
import os
import queue
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from ultron_backtest import (
    BacktestResult,
    EventDrivenSimulator,
    HoldoutGuard,
    MetricValue,
    VectorizedScreener,
    analyze_parameter_sensitivity,
    analyze_parameter_stability,
    analyze_regime_breakdown,
    chronological_split,
    compute_deflated_sharpe_ratio,
    compute_pbo_cscv,
    run_block_bootstrap,
    run_cost_stress_test,
    run_cross_instrument_robustness,
    run_monte_carlo_permutation,
    run_purged_cv,
    run_walk_forward,
)
from ultron_backtest.metrics import extract_daily_equity_and_returns
from ultron_common.config import UltronSettings, get_settings
from ultron_common.enums import DataFeedState, RegistryState, Timeframe, UserRole
from ultron_common.schemas import BacktestAssumptions, Bar, Signal
from ultron_common.time_utils import now_utc
from ultron_intelligence import (
    RegimeClassifier,
    analyze_market_structure,
    compute_indicator_snapshot,
)
from ultron_lab_engine import (
    ApprovalAuditRecord,
    ExperimentRunner,
    ExperimentSummary,
    SelfImprovementEngine,
    SelfImprovementReport,
    ShadowEvaluationDTO,
    ShadowEvaluator,
    ShadowPositionDTO,
    StrategyRegistry,
    StrategyVersionRecord,
    SubprocessRunnerConfig,
    ValidationGateConfig,
)
from ultron_market_data import (
    CSVMarketDataAdapter,
    LocalCalendarAndMacroAdapter,
    ParquetMarketDataAdapter,
)
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_storage import (
    BacktestRunORM,
    LabBase,
    SelfImprovementCycleORM,
    StorageEngines,
    build_storage_engines,
)
from ultron_strategies import (
    StrategyMarketContext,
    StrategyPlugin,
    build_candidate_strategy_registry,
)
from ultron_universe import UniverseRegistry, default_universe


class PluginEvaluatorAdapter:
    """Adapts a StrategyPlugin to the StrategyEvaluator protocol for EventDrivenSimulator."""

    def __init__(
        self,
        plugin: StrategyPlugin,
        *,
        params: Mapping[str, Any] | None = None,
        universe: UniverseRegistry | None = None,
        macro_series: Sequence[Any] = (),
        calendar_events: Sequence[Any] = (),
        cross_bars: Mapping[str, Sequence[Bar]] | None = None,
    ) -> None:
        self.plugin = plugin
        self.strategy_id = plugin.strategy_id
        self.params = dict(params or {})
        self._universe = universe or default_universe()
        self._macro_series = list(macro_series)
        self._calendar_events = list(calendar_events)
        self._cross_bars = dict(cross_bars or {})
        self._classifier = RegimeClassifier()

    def evaluate(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars_history: Sequence[Bar],
        context: dict[str, Any] | None = None,
    ) -> Signal | None:
        if not bars_history:
            return None
        last_bar = bars_history[-1]
        spec = self._universe.get(symbol)
        regime = None
        if len(bars_history) >= 10:
            regime = self._classifier.classify(bars_history[-60:])
        indicators = (
            compute_indicator_snapshot(bars_history[-120:]).model_dump(mode="json")
            if len(bars_history) >= 30
            else {}
        )
        structure = (
            analyze_market_structure(bars_history[-120:]).model_dump(mode="json")
            if len(bars_history) >= 20
            else {}
        )
        cross_sliced: dict[str, Sequence[Bar]] = {}
        for k, seq in self._cross_bars.items():
            cross_sliced[k] = [b for b in seq if b.close_time_utc <= last_bar.close_time_utc]

        ctx = StrategyMarketContext(
            symbol=symbol,
            timeframe=timeframe,
            as_of_utc=last_bar.close_time_utc,
            bars=bars_history,
            regime=regime,
            indicators=indicators,
            market_structure=structure,
            macro_series=self._macro_series,
            calendar_events=self._calendar_events,
            cross_bars=cross_sliced,
            instrument_pip_size=spec.pip_size,
            instrument_tick_size=spec.tick_size,
            params=self.params,
        )
        return self.plugin.evaluate(ctx)


class _RunnerStrategyFactory:
    """Picklable top-level strategy factory for isolated subprocess sweeps/cycles."""

    def __init__(
        self,
        plugin: StrategyPlugin,
        *,
        universe: UniverseRegistry,
        macro_series: Sequence[Any] = (),
        calendar_events: Sequence[Any] = (),
        cross_bars: Mapping[str, Sequence[Bar]] | None = None,
    ) -> None:
        self._plugin = plugin
        self._universe = universe
        self._macro_series = list(macro_series)
        self._calendar_events = list(calendar_events)
        self._cross_bars = dict(cross_bars or {})

    def __call__(self, params: Mapping[str, Any]) -> PluginEvaluatorAdapter:
        return PluginEvaluatorAdapter(
            self._plugin,
            params=params,
            universe=self._universe,
            macro_series=self._macro_series,
            calendar_events=self._calendar_events,
            cross_bars=self._cross_bars,
        )


def _isolated_lab_worker(
    task_name: str,
    payload: dict[str, Any],
    core_url: str,
    lab_url: str,
    max_memory_mb: int,
    out_q: Any,
) -> None:
    """Picklable top-level child-process entrypoint for isolated Lab execution."""
    try:
        try:
            import psutil

            rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
            if rss_mb > max_memory_mb:
                out_q.put(("ERROR", f"Lab worker RSS {rss_mb:.1f}MB exceeded cap {max_memory_mb}MB"))
                return
        except ImportError:
            pass

        storage = StorageEngines(core_url=core_url, lab_url=lab_url)
        try:
            runner = LabRunner(storage=storage)
            if task_name == "backtest":
                res = runner.run_backtest(**payload)
                out_q.put(("OK", res.model_dump(mode="json")))
            elif task_name == "sweep":
                exp = runner.run_experiment_sweep(**payload)
                out_q.put(("OK", exp.model_dump(mode="json")))
            elif task_name == "self_improvement":
                rep = runner.run_self_improvement_cycle(**payload)
                out_q.put(("OK", rep.model_dump(mode="json")))
            elif task_name == "validate":
                val = runner.run_validation_suite(**payload)
                out_q.put(("OK", val))
            else:
                out_q.put(("ERROR", f"Unknown Lab worker task: {task_name}"))
        finally:
            storage.dispose()
    except Exception as exc:
        out_q.put(("ERROR", f"{type(exc).__name__}: {exc}"))


class LabRunner:
    """Isolated quantitative research runner with zero live broker credentials or authority."""

    def __init__(
        self,
        *,
        settings: UltronSettings | None = None,
        storage: StorageEngines | None = None,
        universe: UniverseRegistry | None = None,
        registry_index_path: str | Path = "data/registry/manifest_index.json",
        fixtures_dir: str | Path = "data/fixtures",
        replay_dir: str | Path = "data/replay",
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.storage = storage or build_storage_engines(self.settings)
        create_lab_fn = getattr(self.storage, "create_lab_tables", None)
        if callable(create_lab_fn):
            create_lab_fn()
        else:
            LabBase.metadata.create_all(bind=self.storage.lab_engine)
        self.universe = universe or default_universe()
        self.audit = audit_logger or AuditLogger()
        self.metrics = metrics or DEFAULT_METRICS

        self.csv_adapter = CSVMarketDataAdapter(fixtures_dir=fixtures_dir, replay_dir=replay_dir)
        self.parquet_adapter = ParquetMarketDataAdapter(fixtures_dir=fixtures_dir, replay_dir=replay_dir)
        self.calendar_adapter = LocalCalendarAndMacroAdapter(
            calendar_csv_path=Path(fixtures_dir) / "economic_calendar.csv",
            macro_csv_path=Path(fixtures_dir) / "macro_series.csv",
        )
        self.simulator = EventDrivenSimulator(universe_registry=self.universe)
        self.screener = VectorizedScreener(universe_registry=self.universe)
        self.holdout_guard = HoldoutGuard(self.storage)
        self.experiments = ExperimentRunner(self.storage)
        self.registry = StrategyRegistry(
            self.storage,
            manifest_index_path=registry_index_path,
            audit_logger=self.audit,
        )
        self.shadow_evaluator = ShadowEvaluator(self.storage)
        self.self_improvement = SelfImprovementEngine(
            self.storage,
            experiment_runner=self.experiments,
            registry=self.registry,
            simulator=self.simulator,
        )
        self.candidate_strategies = build_candidate_strategy_registry()

    def load_bars(
        self,
        symbol: str,
        timeframe: Timeframe = Timeframe.H1,
        *,
        limit: int | None = None,
        feed_state: DataFeedState = DataFeedState.FIXTURE,
    ) -> list[Bar]:
        canonical = self.universe.get(symbol).canonical_symbol
        for adapter in (self.parquet_adapter, self.csv_adapter):
            try:
                bars = adapter.fetch_bars(canonical, timeframe, requested_feed_state=feed_state)
                if bars:
                    return bars[-limit:] if limit is not None else bars
            except Exception:
                continue
        return []

    def build_strategy_adapter(
        self,
        strategy_id: str,
        *,
        params: Mapping[str, Any] | None = None,
        cross_bars: Mapping[str, Sequence[Bar]] | None = None,
        as_of_utc: datetime | None = None,
    ) -> PluginEvaluatorAdapter:
        if strategy_id not in self.candidate_strategies:
            raise KeyError(f"Unknown candidate strategy_id: '{strategy_id}'")
        plugin = self.candidate_strategies[strategy_id]
        cutoff = as_of_utc or now_utc()
        try:
            macro = self.calendar_adapter.fetch_macro_series(as_of_utc=cutoff)
            events = self.calendar_adapter.fetch_calendar_events(as_of_utc=cutoff)
        except Exception:
            macro = []
            events = []
        return PluginEvaluatorAdapter(
            plugin,
            params=params,
            universe=self.universe,
            macro_series=macro,
            calendar_events=events,
            cross_bars=cross_bars,
        )

    def run_isolated(
        self,
        task_name: Literal["backtest", "sweep", "self_improvement", "validate"],
        payload: dict[str, Any],
        *,
        runner_config: SubprocessRunnerConfig | None = None,
    ) -> dict[str, Any]:
        """Dispatch heavy Lab compute in an isolated subprocess with timeout & memory limits."""
        cfg = runner_config or SubprocessRunnerConfig(
            timeout_seconds=300,
            max_memory_mb=2048,
            use_subprocess=True,
        )
        if not cfg.use_subprocess or ":memory:" in self.storage.lab_url:
            if task_name == "backtest":
                return self.run_backtest(**payload).model_dump(mode="json")
            if task_name == "sweep":
                return self.run_experiment_sweep(**payload).model_dump(mode="json")
            if task_name == "self_improvement":
                return self.run_self_improvement_cycle(**payload).model_dump(mode="json")
            if task_name == "validate":
                return self.run_validation_suite(**payload)
            raise ValueError(f"Unknown Lab task: {task_name}")

        ctx = multiprocessing.get_context("spawn")
        out_q = ctx.Queue()
        proc = ctx.Process(
            target=_isolated_lab_worker,
            args=(
                task_name,
                payload,
                self.storage.core_url,
                self.storage.lab_url,
                cfg.max_memory_mb,
                out_q,
            ),
        )
        blas_vars = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
        prev_env = {k: os.environ.get(k) for k in blas_vars}
        try:
            for k in blas_vars:
                os.environ.setdefault(k, "1")
            proc.start()
        finally:
            for k, old_v in prev_env.items():
                if old_v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = old_v

        deadline = time.monotonic() + cfg.timeout_seconds
        item: tuple[str, Any] | None = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=5)
                raise TimeoutError(
                    f"Isolated Lab worker '{task_name}' timed out after {cfg.timeout_seconds}s"
                )
            try:
                item = out_q.get(timeout=min(0.25, remaining))
                break
            except queue.Empty:
                if not proc.is_alive():
                    try:
                        item = out_q.get_nowait()
                        break
                    except queue.Empty as exc:
                        raise RuntimeError(
                            f"Isolated Lab worker '{task_name}' exited with code {proc.exitcode} without result"
                        ) from exc

        proc.join(timeout=5)
        tag, result_payload = item

        if tag == "ERROR":
            raise RuntimeError(str(result_payload))
        return dict(result_payload)

    def run_backtest(
        self,
        *,
        strategy_ids: Sequence[str],
        symbols: Sequence[str],
        timeframe: Timeframe | str = Timeframe.H1,
        params: Mapping[str, Any] | None = None,
        assumptions: BacktestAssumptions | Mapping[str, Any] | None = None,
        bars_limit: int = 300,
        version_id: str | None = None,
        persist: bool = True,
    ) -> BacktestResult:
        """Execute single-strategy, multi-strategy, or multi-instrument portfolio backtest."""
        tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
        cfg = (
            assumptions
            if isinstance(assumptions, BacktestAssumptions)
            else BacktestAssumptions.model_validate(assumptions or {})
        )
        bars_by_symbol: dict[str, list[Bar]] = {}
        for sym in symbols:
            loaded = self.load_bars(sym, tf, limit=bars_limit)
            if loaded:
                bars_by_symbol[sym.strip().upper()] = loaded
        if not bars_by_symbol:
            raise ValueError(f"No historical fixture bars found for {symbols} {tf.value}")

        end_ts = max(b[-1].close_time_utc for b in bars_by_symbol.values())
        adapters = [
            self.build_strategy_adapter(
                sid, params=params, cross_bars=bars_by_symbol, as_of_utc=end_ts
            )
            for sid in strategy_ids
        ]
        result = self.simulator.run_portfolio(
            strategies=adapters,
            bars_by_symbol=bars_by_symbol,
            timeframe=tf,
            assumptions=cfg,
        )
        if persist:
            with self.storage.lab_session() as session:
                session.merge(
                    BacktestRunORM(
                        backtest_id=result.backtest_id,
                        strategy_id=",".join(strategy_ids),
                        version_id=version_id,
                        engine_type=result.engine_name,
                        symbols_json=sorted(bars_by_symbol.keys()),
                        timeframe=tf.value,
                        start_utc=result.start_utc,
                        end_utc=result.end_utc,
                        assumptions_json=result.assumptions.model_dump(mode="json"),
                        metrics_json=result.metrics.model_dump(mode="json"),
                        status="COMPLETED",
                    )
                )
        self.metrics.inc("lab_backtests_total", labels={"timeframe": tf.value})
        return result

    def run_validation_suite(
        self,
        *,
        strategy_id: str,
        symbol: str,
        timeframe: Timeframe | str = Timeframe.H1,
        base_params: Mapping[str, Any] | None = None,
        param_grid: Mapping[str, Sequence[Any]] | None = None,
        bars_limit: int = 360,
        wf_splits: int = 3,
        n_mc_sims: int = 200,
    ) -> dict[str, Any]:
        """Run WF, Purged CV, Monte Carlo, Bootstrap, Sensitivity, Cost Stress, DSR, and Cross-Instrument."""
        tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
        bars = self.load_bars(symbol, tf, limit=bars_limit)
        if len(bars) < 60:
            raise ValueError(f"Insufficient bars ({len(bars)}) for validation suite on {symbol}")

        train_bars, val_bars, holdout_bars = chronological_split(bars)
        dev_bars = train_bars + val_bars
        eff_params = dict(base_params or {})
        eff_grid: dict[str, list[Any]] = (
            {k: list(v) for k, v in param_grid.items()}
            if param_grid
            else {k: [v] for k, v in eff_params.items()}
        )

        def _factory(p: Mapping[str, Any]) -> PluginEvaluatorAdapter:
            return self.build_strategy_adapter(strategy_id, params=p)

        base_adapter = _factory(eff_params)
        cfg = BacktestAssumptions()
        base_res = self.simulator.run_single(base_adapter, dev_bars, symbol, tf, assumptions=cfg)

        wf_res = run_walk_forward(
            strategy_factory=_factory,
            param_grid=eff_grid,
            bars=dev_bars,
            symbol=symbol,
            timeframe=tf,
            n_splits=wf_splits,
            assumptions=cfg,
            simulator=self.simulator,
        )
        pcv_res = run_purged_cv(
            base_adapter,
            dev_bars,
            symbol,
            tf,
            n_folds=4,
            purge_bars=2,
            embargo_bars=4,
            assumptions=cfg,
            simulator=self.simulator,
        )
        stress_res = run_cost_stress_test(
            base_adapter,
            dev_bars,
            symbol,
            tf,
            base_assumptions=cfg,
            simulator=self.simulator,
        )
        _, d_rets = extract_daily_equity_and_returns(
            base_res.equity_curve, cfg.initial_capital_acct
        )
        dsr = compute_deflated_sharpe_ratio(
            d_rets,
            num_trials=max(1, len(list(eff_grid.values())[0]) if eff_grid else 1),
            trades_count=base_res.metrics.total_trades,
            min_trades=cfg.min_trades_for_overfitting,
        )

        mc_dict: dict[str, Any] | None = None
        if base_res.trades:
            mc_dict = run_monte_carlo_permutation(
                base_res.trades,
                initial_capital=cfg.initial_capital_acct,
                n_sims=n_mc_sims,
            ).model_dump(mode="json")

        boot_dict: dict[str, Any] | None = None
        if len(d_rets) >= 2:
            boot_dict = run_block_bootstrap(
                d_rets, n_sims=n_mc_sims, horizon_days=min(30, len(d_rets))
            ).model_dump(mode="json")

        sens_dict: dict[str, Any] | None = None
        if eff_params:
            sens_dict = analyze_parameter_sensitivity(
                _factory, eff_params, dev_bars, symbol, tf, assumptions=cfg, simulator=self.simulator
            ).model_dump(mode="json")

        stab_dict: dict[str, Any] | None = None
        if eff_grid and eff_params:
            grid_scores: list[tuple[Mapping[str, Any], float]] = []
            for k, vals in eff_grid.items():
                for v in vals:
                    cand = dict(eff_params, **{k: v})
                    r = self.simulator.run_single(
                        _factory(cand), dev_bars, symbol, tf, assumptions=cfg
                    )
                    sr = r.metrics.sharpe_ratio
                    obj = float(sr.value) if (sr.status == "OK" and sr.value is not None) else r.metrics.net_pnl_acct
                    grid_scores.append((cand, obj))
            if grid_scores:
                stab_dict = analyze_parameter_stability(grid_scores, eff_params).model_dump(mode="json")

        cross_bars_map: dict[str, list[Bar]] = {}
        for alt in ("EURUSD", "GBPUSD", "XAUUSD"):
            alt_bars = self.load_bars(alt, tf, limit=len(dev_bars))
            if alt_bars:
                cross_bars_map[alt] = alt_bars
        cross_res = (
            run_cross_instrument_robustness(
                base_adapter, cross_bars_map, tf, assumptions=cfg, simulator=self.simulator
            ).model_dump(mode="json")
            if cross_bars_map
            else None
        )
        regime_breakdown = [r.model_dump(mode="json") for r in analyze_regime_breakdown(base_res.trades)]

        # Compute PBO from actual distinct param_grid configurations (N >= 2)
        distinct_combos: list[dict[str, Any]] = []
        seen_combo_keys: set[tuple[tuple[str, str], ...]] = set()
        if eff_grid:
            grid_keys = list(eff_grid.keys())
            for combo_vals in itertools.product(*eff_grid.values()):
                cand = dict(eff_params, **dict(zip(grid_keys, combo_vals, strict=True)))
                sig_key = tuple(sorted((ck, repr(cv)) for ck, cv in cand.items()))
                if sig_key not in seen_combo_keys:
                    seen_combo_keys.add(sig_key)
                    distinct_combos.append(cand)

        if len(distinct_combos) < 2:
            pbo_mv = MetricValue(
                value=None,
                status="NOT_APPLICABLE",
                reason="PBO requires >= 2 distinct param_grid configurations",
            )
        else:
            trial_daily_returns: list[np.ndarray] = []
            for cand in distinct_combos:
                cand_res = self.simulator.run_single(
                    _factory(cand), dev_bars, symbol, tf, assumptions=cfg
                )
                _, cand_d_rets = extract_daily_equity_and_returns(
                    cand_res.equity_curve, cfg.initial_capital_acct
                )
                if len(cand_d_rets) > 0:
                    trial_daily_returns.append(cand_d_rets)
            pbo_matrix: np.ndarray | None = None
            if len(trial_daily_returns) >= 2:
                min_len = min(len(arr) for arr in trial_daily_returns)
                if min_len >= 8:
                    pbo_matrix = np.column_stack(
                        [arr[:min_len] for arr in trial_daily_returns]
                    )
            pbo_mv = compute_pbo_cscv(
                pbo_matrix,
                trades_count=base_res.metrics.total_trades,
                min_trades=cfg.min_trades_for_overfitting,
            )

        return {
            "strategy_id": strategy_id,
            "symbol": symbol.upper(),
            "timeframe": tf.value,
            "split_counts": {
                "train": len(train_bars),
                "validation": len(val_bars),
                "holdout": len(holdout_bars),
            },
            "base_metrics": base_res.metrics.model_dump(mode="json"),
            "walk_forward": wf_res.model_dump(mode="json"),
            "purged_cv": pcv_res.model_dump(mode="json"),
            "cost_stress": stress_res.model_dump(mode="json"),
            "monte_carlo": mc_dict,
            "block_bootstrap": boot_dict,
            "parameter_sensitivity": sens_dict,
            "parameter_stability": stab_dict,
            "regime_breakdown": regime_breakdown,
            "cross_instrument": cross_res,
            "dsr": dsr.model_dump(mode="json"),
            "pbo": pbo_mv.model_dump(mode="json"),
        }

    def run_experiment_sweep(
        self,
        *,
        name: str,
        strategy_id: str,
        symbol: str,
        timeframe: Timeframe | str = Timeframe.H1,
        param_space: Mapping[str, Any] | None = None,
        sweep_type: Literal["grid", "optuna"] = "optuna",
        n_trials: int = 8,
        bars_limit: int = 240,
        runner_config: SubprocessRunnerConfig | None = None,
    ) -> ExperimentSummary:
        """Execute Optuna or grid parameter sweep, recording all trials including failures."""
        tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
        bars = self.load_bars(symbol, tf, limit=bars_limit)
        if not bars:
            raise ValueError(f"No bars available for {symbol} {tf.value}")
        cfg = BacktestAssumptions()
        rcfg = runner_config or SubprocessRunnerConfig(use_subprocess=False)

        def _eval(params: dict[str, Any]) -> tuple[float, dict[str, Any]]:
            adapter = self.build_strategy_adapter(strategy_id, params=params)
            res = self.simulator.run_single(adapter, bars, symbol, tf, assumptions=cfg)
            sr = res.metrics.sharpe_ratio
            obj = (
                float(sr.value)
                if (sr.status == "OK" and sr.value is not None)
                else float(res.metrics.net_pnl_acct) * 1e-4
            )
            return obj, {
                "net_pnl_acct": res.metrics.net_pnl_acct,
                "total_trades": res.metrics.total_trades,
                "sharpe": sr.value,
            }

        space = dict(param_space or {"fast_period": [5, 10, 15], "slow_period": [20, 30, 50]})
        if sweep_type == "grid":
            grid = {
                k: (v if isinstance(v, Sequence) and not isinstance(v, (str, bytes)) else [v])
                for k, v in space.items()
            }
            return self.experiments.run_grid_sweep(
                name=name,
                strategy_id=strategy_id,
                objective_metric="sharpe_or_scaled_pnl",
                param_grid=grid,
                eval_fn=_eval,
                runner_config=rcfg,
            )
        return self.experiments.run_optuna_study(
            name=name,
            strategy_id=strategy_id,
            objective_metric="sharpe_or_scaled_pnl",
            param_space=space,
            eval_fn=_eval,
            n_trials=n_trials,
            runner_config=rcfg,
        )

    def run_self_improvement_cycle(
        self,
        *,
        strategy_id: str,
        symbol: str,
        timeframe: Timeframe | str = Timeframe.H1,
        base_params: Mapping[str, Any] | None = None,
        param_space: Mapping[str, Sequence[Any]] | None = None,
        bars_limit: int = 360,
        min_trades_for_diagnosis: int = 30,
        force_research: bool = False,
        runner_config: SubprocessRunnerConfig | None = None,
    ) -> SelfImprovementReport:
        """Execute 6-layer controlled SelfImprovementEngine cycle."""
        tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
        bars = self.load_bars(symbol, tf, limit=bars_limit)
        if not bars:
            raise ValueError(f"No bars available for {symbol} {tf.value}")
        eff_base = dict(base_params or {})
        eff_space = dict(param_space or {"fast_period": [8, 12], "slow_period": [24, 36]})
        gates = ValidationGateConfig(min_trades_for_diagnosis=min_trades_for_diagnosis)
        if strategy_id not in self.candidate_strategies:
            raise KeyError(f"Unknown candidate strategy_id: '{strategy_id}'")
        plugin = self.candidate_strategies[strategy_id]
        cutoff = bars[-1].close_time_utc
        macro: Sequence[Any]
        events: Sequence[Any]
        try:
            macro = self.calendar_adapter.fetch_macro_series(as_of_utc=cutoff)
            events = self.calendar_adapter.fetch_calendar_events(as_of_utc=cutoff)
        except Exception:
            macro = []
            events = []
        factory = _RunnerStrategyFactory(
            plugin,
            universe=self.universe,
            macro_series=macro,
            calendar_events=events,
        )

        return self.self_improvement.run_cycle(
            strategy_id=strategy_id,
            trades=None,
            strategy_factory=factory,
            bars=bars,
            symbol=symbol,
            timeframe=tf,
            base_params=eff_base,
            param_space=eff_space,
            dataset_id=f"fixture_{symbol.upper()}_{tf.value}",
            gate_config=gates,
            runner_config=runner_config or SubprocessRunnerConfig(use_subprocess=False),
            force_research=force_research,
        )

    def step_shadow(
        self,
        *,
        strategy_id: str,
        version_id: str,
        symbols: Sequence[str] = ("EURUSD", "XAUUSD"),
        timeframe: Timeframe | str = Timeframe.H1,
        bars_limit: int = 120,
    ) -> ShadowEvaluationDTO:
        tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
        bars_by_symbol: dict[str, list[Bar]] = {}
        for sym in symbols:
            loaded = self.load_bars(sym, tf, limit=bars_limit)
            if loaded:
                bars_by_symbol[sym.upper()] = loaded
        if not bars_by_symbol:
            raise ValueError("No fixture bars available for shadow evaluation")
        adapter = self.build_strategy_adapter(strategy_id, cross_bars=bars_by_symbol)
        return self.shadow_evaluator.step_bars(
            strategy_id=strategy_id,
            version_id=version_id,
            strategy=adapter,
            bars_by_symbol=bars_by_symbol,
            timeframe=tf,
        )

    def list_shadow_positions(self, version_id: str | None = None) -> list[ShadowPositionDTO]:
        return self.shadow_evaluator.list_positions(version_id=version_id)

    def list_shadow_evaluations(self, version_id: str | None = None) -> list[ShadowEvaluationDTO]:
        return self.shadow_evaluator.list_evaluations(version_id=version_id)

    def create_registry_version(
        self,
        *,
        strategy_id: str,
        version: str,
        config_json: Mapping[str, Any],
        dataset_provenance: Mapping[str, Any] | None = None,
        validation_metrics: Mapping[str, Any] | None = None,
    ) -> StrategyVersionRecord:
        return self.registry.create_version(
            strategy_id=strategy_id,
            version=version,
            config_json=config_json,
            dataset_provenance=dataset_provenance,
            validation_metrics=validation_metrics,
        )

    def transition_registry_version(
        self,
        version_id: str,
        target_state: RegistryState,
        *,
        actor: str,
        actor_role: UserRole,
        rationale: str = "",
    ) -> StrategyVersionRecord:
        return self.registry.transition_state(
            version_id,
            target_state,
            actor=actor,
            actor_role=actor_role,
            rationale=rationale,
        )

    def rollback_registry_version(
        self,
        version_id: str,
        *,
        actor: str,
        actor_role: UserRole,
        rationale: str = "Rollback via LabRunner",
    ) -> StrategyVersionRecord:
        return self.registry.rollback_to_prior_approved(
            version_id,
            actor=actor,
            actor_role=actor_role,
            rationale=rationale,
        )

    def list_registry_versions(self, strategy_id: str | None = None) -> list[StrategyVersionRecord]:
        return self.registry.list_versions(strategy_id=strategy_id)

    def list_registry_approvals(self, version_id: str) -> list[ApprovalAuditRecord]:
        return self.registry.list_approvals(version_id=version_id)

    def list_backtests(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.storage.lab_session() as session:
            rows = (
                session.query(BacktestRunORM)
                .order_by(BacktestRunORM.created_at_utc.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "backtest_id": r.backtest_id,
                    "strategy_id": r.strategy_id,
                    "version_id": r.version_id,
                    "engine_type": r.engine_type,
                    "symbols": r.symbols_json,
                    "timeframe": r.timeframe,
                    "start_utc": r.start_utc.isoformat(),
                    "end_utc": r.end_utc.isoformat(),
                    "assumptions": r.assumptions_json,
                    "metrics": r.metrics_json,
                    "status": r.status,
                    "created_at_utc": r.created_at_utc.isoformat(),
                }
                for r in rows
            ]

    def get_backtest(self, backtest_id: str) -> dict[str, Any]:
        with self.storage.lab_session() as session:
            r = session.get(BacktestRunORM, backtest_id)
            if r is None:
                raise KeyError(f"Backtest '{backtest_id}' not found")
            return {
                "backtest_id": r.backtest_id,
                "strategy_id": r.strategy_id,
                "version_id": r.version_id,
                "engine_type": r.engine_type,
                "symbols": r.symbols_json,
                "timeframe": r.timeframe,
                "start_utc": r.start_utc.isoformat(),
                "end_utc": r.end_utc.isoformat(),
                "assumptions": r.assumptions_json,
                "metrics": r.metrics_json,
                "status": r.status,
                "created_at_utc": r.created_at_utc.isoformat(),
            }

    def list_self_improvement_cycles(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.storage.lab_session() as session:
            rows = (
                session.query(SelfImprovementCycleORM)
                .order_by(SelfImprovementCycleORM.created_at_utc.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "cycle_id": r.cycle_id,
                    "strategy_id": r.strategy_id,
                    "diagnosis_sample_size": r.diagnosis_sample_size,
                    "outcome": r.outcome,
                    "hypothesis": r.hypothesis_json,
                    "validation_summary": r.validation_summary,
                    "recommended_version_id": r.recommended_version_id,
                    "created_at_utc": r.created_at_utc.isoformat(),
                }
                for r in rows
            ]
