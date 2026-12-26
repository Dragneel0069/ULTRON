"""ULTRON Lab backtesting & statistical validation routes (/api/v1/backtests)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import Timeframe, UserRole
from ultron_lab_engine import SubprocessRunnerConfig
from ultron_security import SessionClaims
from ultron_storage import HoldoutLockORM

router = APIRouter(prefix="/api/v1/backtests", tags=["backtests"])


class CreateBacktestRequest(BaseModel):
    strategy_ids: list[str] = Field(default_factory=lambda: ["ts_momentum"], min_length=1)
    symbols: list[str] = Field(default_factory=lambda: ["XAUUSD"], min_length=1)
    timeframe: Timeframe = Timeframe.H1
    params: dict[str, Any] = Field(default_factory=dict)
    assumptions: dict[str, Any] = Field(default_factory=dict)
    bars_limit: int = Field(default=300, ge=30, le=2000)
    version_id: str | None = None
    use_subprocess: bool | None = None


class ValidateBacktestRequest(BaseModel):
    strategy_id: str = "ts_momentum"
    symbol: str = "XAUUSD"
    timeframe: Timeframe = Timeframe.H1
    base_params: dict[str, Any] = Field(default_factory=dict)
    param_grid: dict[str, list[Any]] = Field(default_factory=dict)
    bars_limit: int = Field(default=360, ge=60, le=2000)
    wf_splits: int = Field(default=3, ge=2, le=10)
    n_mc_sims: int = Field(default=200, ge=20, le=2000)
    use_subprocess: bool | None = None


@router.post("")
def create_backtest(
    payload: CreateBacktestRequest,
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
            "backtest",
            {
                "strategy_ids": list(payload.strategy_ids),
                "symbols": list(payload.symbols),
                "timeframe": payload.timeframe.value,
                "params": dict(payload.params),
                "assumptions": dict(payload.assumptions),
                "bars_limit": payload.bars_limit,
                "version_id": payload.version_id,
                "persist": True,
            },
            runner_config=cfg,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_backtests(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    items = state.lab.list_backtests(limit=limit)
    return {"backtests": items, "count": len(items)}


@router.get("/holdouts")
def list_holdouts(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.lab_session() as session:
        rows = (
            session.query(HoldoutLockORM)
            .order_by(HoldoutLockORM.created_at_utc.desc())
            .limit(limit)
            .all()
        )
        items = [
            {
                "lock_id": r.lock_id,
                "dataset_id": r.dataset_id,
                "symbol": r.symbol,
                "timeframe": r.timeframe,
                "holdout_start_utc": r.holdout_start_utc.isoformat(),
                "holdout_end_utc": r.holdout_end_utc.isoformat(),
                "slice_sha256": r.slice_sha256,
                "access_count": r.access_count,
                "locked": r.locked,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"holdouts": items, "count": len(items)}


@router.get("/{backtest_id}")
def get_backtest(
    backtest_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    try:
        return state.lab.get_backtest(backtest_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/validate")
def validate_strategy(
    payload: ValidateBacktestRequest,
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
            "validate",
            {
                "strategy_id": payload.strategy_id,
                "symbol": payload.symbol,
                "timeframe": payload.timeframe.value,
                "base_params": dict(payload.base_params),
                "param_grid": dict(payload.param_grid),
                "bars_limit": payload.bars_limit,
                "wf_splits": payload.wf_splits,
                "n_mc_sims": payload.n_mc_sims,
            },
            runner_config=cfg,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
