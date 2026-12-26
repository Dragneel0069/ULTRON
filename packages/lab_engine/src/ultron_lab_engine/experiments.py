"""Optuna & grid sweep experiment runner persisting ALL trials (including failures) and artifacts."""

from __future__ import annotations

import itertools
import json
import math
import multiprocessing
import os
import queue
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import optuna

from ultron_common.time_utils import now_utc
from ultron_lab_engine.models import ExperimentSummary, SubprocessRunnerConfig, TrialRecord
from ultron_storage.db import StorageEngines
from ultron_storage.models import ExperimentORM, ExperimentTrialORM

optuna.logging.set_verbosity(optuna.logging.WARNING)

TrialEvalFn = Callable[[dict[str, Any]], float | tuple[float, dict[str, Any]]]


def _subprocess_worker(
    fn: TrialEvalFn,
    params: dict[str, Any],
    max_memory_mb: int,
    out_q: Any,
) -> None:
    try:
        try:
            import psutil

            rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
            if rss_mb > max_memory_mb:
                out_q.put(("ERROR", f"Worker RSS {rss_mb:.1f} MB exceeded cap {max_memory_mb} MB"))
                return
        except ImportError:
            pass

        result = fn(params)
        if isinstance(result, tuple):
            obj, metrics = float(result[0]), dict(result[1])
        else:
            obj, metrics = float(result), {}

        try:
            import psutil

            rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
            if rss_mb > max_memory_mb:
                out_q.put(("ERROR", f"Worker RSS {rss_mb:.1f} MB exceeded cap {max_memory_mb} MB"))
                return
        except ImportError:
            pass

        out_q.put(("OK", (obj, metrics)))
    except Exception as exc:
        out_q.put(("ERROR", f"{type(exc).__name__}: {exc}"))


class ExperimentRunner:
    """Runs Optuna & grid sweeps, persists every trial (including failures) to Lab DB & artifacts."""

    def __init__(
        self,
        storage: StorageEngines,
        *,
        artifact_dir: str | Path = "data/experiments",
        mlflow_tracking_uri: str | None = None,
    ) -> None:
        self._storage = storage
        self._artifact_dir = Path(artifact_dir)
        self._mlflow_tracking_uri = mlflow_tracking_uri

    def run_grid_sweep(
        self,
        *,
        name: str,
        strategy_id: str,
        objective_metric: str,
        param_grid: Mapping[str, Sequence[Any]],
        eval_fn: TrialEvalFn,
        direction: Literal["maximize", "minimize"] = "maximize",
        runner_config: SubprocessRunnerConfig | None = None,
    ) -> ExperimentSummary:
        keys = list(param_grid.keys())
        combos = (
            [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*param_grid.values())]
            if keys
            else [{}]
        )
        return self._run_trial_sequence(
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            param_list=combos,
            eval_fn=eval_fn,
            direction=direction,
            runner_config=runner_config or SubprocessRunnerConfig(),
            experiment_config={"type": "grid", "param_grid": {k: list(v) for k, v in param_grid.items()}},
        )

    def run_param_list(
        self,
        *,
        name: str,
        strategy_id: str,
        objective_metric: str,
        param_list: Sequence[dict[str, Any]],
        eval_fn: TrialEvalFn,
        direction: Literal["maximize", "minimize"] = "maximize",
        runner_config: SubprocessRunnerConfig | None = None,
        experiment_config: dict[str, Any] | None = None,
    ) -> ExperimentSummary:
        return self._run_trial_sequence(
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            param_list=param_list,
            eval_fn=eval_fn,
            direction=direction,
            runner_config=runner_config or SubprocessRunnerConfig(),
            experiment_config=experiment_config
            or {"type": "param_list", "count": len(param_list)},
        )

    def run_optuna_study(
        self,
        *,
        name: str,
        strategy_id: str,
        objective_metric: str,
        param_space: Mapping[str, Any],
        eval_fn: TrialEvalFn,
        n_trials: int = 20,
        seed: int = 42,
        direction: Literal["maximize", "minimize"] = "maximize",
        runner_config: SubprocessRunnerConfig | None = None,
    ) -> ExperimentSummary:
        cfg = runner_config or SubprocessRunnerConfig()
        experiment_id = str(uuid4())
        self._create_experiment_row(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            config_json={
                "type": "optuna",
                "n_trials": n_trials,
                "seed": seed,
                "direction": direction,
                "runner_config": cfg.model_dump(mode="json"),
            },
        )

        sampler = optuna.samplers.TPESampler(seed=seed)
        study = optuna.create_study(direction=direction, sampler=sampler)
        trials_recorded: list[TrialRecord] = []

        for t_idx in range(n_trials):
            trial = study.ask()
            params = self._suggest_params(trial, param_space)
            rec = self._execute_and_record_trial(
                experiment_id=experiment_id,
                trial_number=t_idx,
                params=params,
                objective_metric=objective_metric,
                eval_fn=eval_fn,
                runner_config=cfg,
            )
            trials_recorded.append(rec)
            if rec.status == "COMPLETED" and rec.objective_value is not None:
                study.tell(trial, rec.objective_value)
            else:
                study.tell(trial, state=optuna.trial.TrialState.FAIL)

        return self._finalize_experiment(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            trials=trials_recorded,
            direction=direction,
        )

    def _run_trial_sequence(
        self,
        *,
        name: str,
        strategy_id: str,
        objective_metric: str,
        param_list: Sequence[dict[str, Any]],
        eval_fn: TrialEvalFn,
        direction: Literal["maximize", "minimize"],
        runner_config: SubprocessRunnerConfig,
        experiment_config: dict[str, Any],
    ) -> ExperimentSummary:
        experiment_id = str(uuid4())
        self._create_experiment_row(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            config_json=experiment_config | {"runner_config": runner_config.model_dump(mode="json")},
        )

        trials_recorded: list[TrialRecord] = []
        for idx, params in enumerate(param_list):
            rec = self._execute_and_record_trial(
                experiment_id=experiment_id,
                trial_number=idx,
                params=params,
                objective_metric=objective_metric,
                eval_fn=eval_fn,
                runner_config=runner_config,
            )
            trials_recorded.append(rec)

        return self._finalize_experiment(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            trials=trials_recorded,
            direction=direction,
        )

    def _create_experiment_row(
        self,
        *,
        experiment_id: str,
        name: str,
        strategy_id: str,
        objective_metric: str,
        config_json: dict[str, Any],
    ) -> None:
        with self._storage.lab_session() as session:
            session.add(
                ExperimentORM(
                    experiment_id=experiment_id,
                    name=name,
                    strategy_id=strategy_id,
                    objective_metric=objective_metric,
                    status="RUNNING",
                    config_json=config_json,
                )
            )

    @staticmethod
    def _suggest_params(trial: optuna.Trial, param_space: Mapping[str, Any]) -> dict[str, Any]:
        params: dict[str, Any] = {}
        for key, spec in param_space.items():
            if isinstance(spec, (list, tuple)) and len(spec) >= 2 and isinstance(spec[0], str):
                kind = spec[0].lower()
                if kind == "int":
                    step = int(spec[3]) if len(spec) > 3 else 1
                    params[key] = trial.suggest_int(key, int(spec[1]), int(spec[2]), step=step)
                elif kind == "float":
                    step_f = float(spec[3]) if len(spec) > 3 else None
                    params[key] = trial.suggest_float(key, float(spec[1]), float(spec[2]), step=step_f)
                elif kind == "categorical":
                    params[key] = trial.suggest_categorical(key, list(spec[1]))
                else:
                    params[key] = trial.suggest_categorical(key, list(spec))
            elif isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
                params[key] = trial.suggest_categorical(key, list(spec))
            else:
                params[key] = spec
        return params

    def _execute_trial(
        self, eval_fn: TrialEvalFn, params: dict[str, Any], cfg: SubprocessRunnerConfig
    ) -> tuple[float, dict[str, Any]]:
        if not cfg.use_subprocess:
            result = eval_fn(params)
            if isinstance(result, tuple):
                obj, metrics = float(result[0]), dict(result[1])
            else:
                obj, metrics = float(result), {}
            if not math.isfinite(obj):
                raise ValueError(f"Non-finite objective value: {obj}")
            return obj, metrics

        ctx = multiprocessing.get_context("spawn")
        out_q = ctx.Queue()
        proc = ctx.Process(
            target=_subprocess_worker,
            args=(eval_fn, params, cfg.max_memory_mb, out_q),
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
        proc.join(timeout=cfg.timeout_seconds)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5)
            raise TimeoutError(f"Trial timed out after {cfg.timeout_seconds}s")

        try:
            tag, payload = out_q.get_nowait()
        except queue.Empty as exc:
            raise RuntimeError(f"Subprocess exited with code {proc.exitcode} without result") from exc

        if tag == "ERROR":
            raise RuntimeError(str(payload))
        obj, metrics = float(payload[0]), dict(payload[1])
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite objective value: {obj}")
        return obj, metrics

    def _execute_and_record_trial(
        self,
        *,
        experiment_id: str,
        trial_number: int,
        params: dict[str, Any],
        objective_metric: str,
        eval_fn: TrialEvalFn,
        runner_config: SubprocessRunnerConfig,
    ) -> TrialRecord:
        trial_id = str(uuid4())
        ts = now_utc()
        status: Literal["COMPLETED", "FAILED", "TIMEOUT"] = "COMPLETED"
        failure_reason = ""
        obj_val: float | None = None
        metrics_json: dict[str, Any] = {}

        try:
            obj, extra_metrics = self._execute_trial(eval_fn, params, runner_config)
            obj_val = round(float(obj), 6)
            metrics_json = dict(extra_metrics)
            metrics_json[objective_metric] = obj_val
        except TimeoutError as exc:
            status = "TIMEOUT"
            failure_reason = str(exc)[:500]
        except Exception as exc:
            status = "FAILED"
            failure_reason = f"{type(exc).__name__}: {exc}"[:500]

        with self._storage.lab_session() as session:
            session.add(
                ExperimentTrialORM(
                    trial_id=trial_id,
                    experiment_id=experiment_id,
                    trial_number=trial_number,
                    params_json=dict(params),
                    metrics_json=metrics_json,
                    status=status,
                    failure_reason=failure_reason,
                    created_at_utc=ts,
                )
            )

        return TrialRecord(
            trial_id=trial_id,
            experiment_id=experiment_id,
            trial_number=trial_number,
            params=dict(params),
            metrics=metrics_json,
            objective_value=obj_val,
            status=status,
            failure_reason=failure_reason,
            created_at_utc=ts,
        )

    def _finalize_experiment(
        self,
        *,
        experiment_id: str,
        name: str,
        strategy_id: str,
        objective_metric: str,
        trials: list[TrialRecord],
        direction: Literal["maximize", "minimize"],
    ) -> ExperimentSummary:
        completed = [t for t in trials if t.status == "COMPLETED" and t.objective_value is not None]
        failed = [t for t in trials if t.status != "COMPLETED"]

        best_trial: TrialRecord | None = None
        if completed:
            best_trial = (
                max(completed, key=lambda t: float(t.objective_value or 0.0))
                if direction == "maximize"
                else min(completed, key=lambda t: float(t.objective_value or 0.0))
            )

        exp_status: Literal["COMPLETED", "FAILED", "PARTIAL"]
        if not completed:
            exp_status = "FAILED"
        elif failed:
            exp_status = "PARTIAL"
        else:
            exp_status = "COMPLETED"

        with self._storage.lab_session() as session:
            row = (
                session.query(ExperimentORM)
                .filter(ExperimentORM.experiment_id == experiment_id)
                .first()
            )
            if row is not None:
                row.status = exp_status

        exp_dir = self._artifact_dir / experiment_id
        exp_dir.mkdir(parents=True, exist_ok=True)
        artifact_file = exp_dir / "experiment.json"
        mlflow_run_id = self._try_log_mlflow(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            best_trial=best_trial,
            completed_count=len(completed),
            failed_count=len(failed),
        )

        summary = ExperimentSummary(
            experiment_id=experiment_id,
            name=name,
            strategy_id=strategy_id,
            objective_metric=objective_metric,
            status=exp_status,
            total_trials=len(trials),
            completed_trials=len(completed),
            failed_trials=len(failed),
            best_trial=best_trial,
            trials=trials,
            artifact_path=str(artifact_file),
            mlflow_run_id=mlflow_run_id,
        )
        artifact_file.write_text(
            json.dumps(summary.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        return summary

    def _try_log_mlflow(
        self,
        *,
        experiment_id: str,
        name: str,
        strategy_id: str,
        objective_metric: str,
        best_trial: TrialRecord | None,
        completed_count: int,
        failed_count: int,
    ) -> str | None:
        if not self._mlflow_tracking_uri:
            return None
        try:
            import mlflow

            mlflow.set_tracking_uri(self._mlflow_tracking_uri)
            mlflow.set_experiment(f"ultron_{strategy_id}")
            with mlflow.start_run(run_name=f"{name}_{experiment_id[:8]}") as run:
                mlflow.log_param("strategy_id", strategy_id)
                mlflow.log_param("objective_metric", objective_metric)
                mlflow.log_metric("completed_trials", float(completed_count))
                mlflow.log_metric("failed_trials", float(failed_count))
                if best_trial is not None and best_trial.objective_value is not None:
                    mlflow.log_metric(objective_metric, float(best_trial.objective_value))
                return str(run.info.run_id)
        except Exception:
            return None
