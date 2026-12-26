"""ULTRON Lab shadow evaluation routes (/api/v1/shadow)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import Timeframe, UserRole
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/shadow", tags=["shadow"])


class ShadowStepRequest(BaseModel):
    strategy_id: str = "ts_momentum"
    version_id: str
    symbols: list[str] = Field(default_factory=lambda: ["EURUSD", "XAUUSD"], min_length=1)
    timeframe: Timeframe = Timeframe.H1
    bars_limit: int = Field(default=120, ge=30, le=1000)


@router.get("/positions")
def list_shadow_positions(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    version_id: str | None = Query(default=None),
) -> dict[str, Any]:
    items = [p.model_dump(mode="json") for p in state.lab.list_shadow_positions(version_id=version_id)]
    return {"positions": items, "count": len(items)}


@router.get("/evaluations")
def list_shadow_evaluations(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    version_id: str | None = Query(default=None),
) -> dict[str, Any]:
    items = [
        e.model_dump(mode="json") for e in state.lab.list_shadow_evaluations(version_id=version_id)
    ]
    return {"evaluations": items, "count": len(items)}


@router.post("/step")
def step_shadow(
    payload: ShadowStepRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    try:
        ev = state.lab.step_shadow(
            strategy_id=payload.strategy_id,
            version_id=payload.version_id,
            symbols=payload.symbols,
            timeframe=payload.timeframe,
            bars_limit=payload.bars_limit,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"evaluation": ev.model_dump(mode="json")}
