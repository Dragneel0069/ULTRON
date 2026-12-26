"""ULTRON Lab Optuna sweeps, trial logs, and 6-layer self-improvement routes (/api/v1/experiments)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import Timeframe, UserRole
from ultron_lab_engine import SubprocessRunnerConfig
from ultron_security import SessionClaims
from ultron_storage import ExperimentORM, ExperimentTrialORM

router = APIRouter(prefix="/api/v1/experiments", tags=["experiments"])


class SweepRequest(BaseModel):
    name: str = Field(default="ultron_param_sweep", min_length=1, max_length=128)
    strategy_id: str = "ma_trend_following"
    symbol: str = "XAUUSD"
    timeframe: Timeframe = Timeframe.H1
    sweep_type: Literal["grid", "optuna"] = "optuna"
    param_space: dict[str, Any] = Field(
        default_factory=lambda: {"fast_period": [5, 10, 15], "slow_period": [20, 30, 50]}
    )
    n_trials: int = Field(default=6, ge=1, le=200)
    bars_limit: int = Field(default=240, ge=40, le=2000)
    use_subprocess: bool | None = None


class SelfImprovementRequest(BaseModel):
    strategy_id: str = "ma_trend_following"
    symbol: str = "XAUUSD"
    timeframe: Timeframe = Timeframe.H1
    base_params: dict[str, Any] = Field(default_factory=dict)
    param_space: dict[str, list[Any]] = Field(
        default_factory=lambda: {"fast_period": [8, 12], "slow_period": [24, 36]}
    )
    bars_limit: int = Field(default=360, ge=60, le=2000)
    min_trades_for_diagnosis: int = Field(default=30, ge=1, le=500)
    force_research: bool = False
    use_subprocess: bool | None = None


@router.post("/sweep")
def run_sweep(
    payload: SweepRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    use_sub = state.lab_use_subprocess if payload.use_subprocess is None else payload.use_subprocess
    cfg = SubprocessRunnerConfig(
        timeout_seconds=300,
        max_memory_mb=2048,
        use_subprocess=use_sub,
    )
    try:
        return state.lab.run_isolated(
            "sweep",
            {
                "name": payload.name,
                "strategy_id": payload.strategy_id,
                "symbol": payload.symbol,
                "timeframe": payload.timeframe.value,
                "param_space": dict(payload.param_space),
                "sweep_type": payload.sweep_type,
                "n_trials": payload.n_trials,
                "bars_limit": payload.bars_limit,
            },
            runner_config=cfg,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_experiments(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    with state.storage.lab_session() as session:
        rows = (
            session.query(ExperimentORM)
            .order_by(ExperimentORM.created_at_utc.desc())
            .limit(limit)
            .all()
        )
        items = [
            {
                "experiment_id": r.experiment_id,
                "name": r.name,
                "strategy_id": r.strategy_id,
                "objective_metric": r.objective_metric,
                "status": r.status,
                "config": r.config_json,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"experiments": items, "count": len(items)}


@router.get("/{experiment_id}/trials")
def list_experiment_trials(
    experiment_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.lab_session() as session:
        exp = session.get(ExperimentORM, experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found")
        rows = (
            session.query(ExperimentTrialORM)
            .filter(ExperimentTrialORM.experiment_id == experiment_id)
            .order_by(ExperimentTrialORM.trial_number.asc())
            .all()
        )
        trials = [
            {
                "trial_id": r.trial_id,
                "experiment_id": r.experiment_id,
                "trial_number": r.trial_number,
                "params": r.params_json,
                "metrics": r.metrics_json,
                "status": r.status,
                "failure_reason": r.failure_reason,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"experiment_id": experiment_id, "trials": trials, "count": len(trials)}


@router.post("/self-improvement/run")
def run_self_improvement(
    payload: SelfImprovementRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    use_sub = state.lab_use_subprocess if payload.use_subprocess is None else payload.use_subprocess
    cfg = SubprocessRunnerConfig(
        timeout_seconds=300,
        max_memory_mb=2048,
        use_subprocess=use_sub,
    )
    try:
        return state.lab.run_isolated(
            "self_improvement",
            {
                "strategy_id": payload.strategy_id,
                "symbol": payload.symbol,
                "timeframe": payload.timeframe.value,
                "base_params": dict(payload.base_params),
                "param_space": dict(payload.param_space),
                "bars_limit": payload.bars_limit,
                "min_trades_for_diagnosis": payload.min_trades_for_diagnosis,
                "force_research": payload.force_research,
            },
            runner_config=cfg,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/self-improvement/cycles")
def list_self_improvement_cycles(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    items = state.lab.list_self_improvement_cycles(limit=limit)
    return {"cycles": items, "count": len(items)}
