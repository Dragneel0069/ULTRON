"""Strategy library, approved manifests, and paper/shadow toggle routes (/api/v1/strategies)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/strategies", tags=["strategies"])


class StrategyToggleRequest(BaseModel):
    target: Literal["paper", "shadow", "disabled"]
    enabled: bool


@router.get("")
def list_strategies(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    manifest_report = state.core.manifest_loader.load()
    approved_ids = {m.strategy_id for m in manifest_report.approved_manifests}
    items = []
    for sid, plug in state.core.candidate_strategies.items():
        items.append(
            {
                "strategy_id": sid,
                "version": plug.version,
                "hypothesis_type": plug.hypothesis_type,
                "research_only": plug.research_only,
                "required_data": list(plug.required_data),
                "default_params": dict(plug.default_params),
                "approved_manifest_present": sid in approved_ids,
                "paper_enabled": sid in state.core.paper_enabled_strategies,
                "shadow_enabled": sid in state.core.shadow_enabled_strategies,
                "disabled": sid in state.core.disabled_strategies,
            }
        )
    return {"strategies": items, "count": len(items)}


@router.get("/manifests")
def get_manifests(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    report = state.core.manifest_loader.load()
    return report.model_dump(mode="json")


@router.post("/{strategy_id}/toggle")
def toggle_strategy(
    strategy_id: str,
    payload: StrategyToggleRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    if strategy_id not in state.core.candidate_strategies:
        raise HTTPException(status_code=404, detail=f"Unknown strategy '{strategy_id}'")

    if payload.target == "paper":
        if payload.enabled:
            state.core.paper_enabled_strategies.add(strategy_id)
            state.core.disabled_strategies.discard(strategy_id)
        else:
            state.core.paper_enabled_strategies.discard(strategy_id)
    elif payload.target == "shadow":
        if payload.enabled:
            state.core.shadow_enabled_strategies.add(strategy_id)
        else:
            state.core.shadow_enabled_strategies.discard(strategy_id)
    elif payload.target == "disabled":
        if payload.enabled:
            state.core.disabled_strategies.add(strategy_id)
        else:
            state.core.disabled_strategies.discard(strategy_id)

    state.audit.record(
        actor=claims.username,
        role=claims.role.value,
        action="STRATEGY_TOGGLE",
        resource=f"strategy:{strategy_id}",
        outcome="OK",
        details={"target": payload.target, "enabled": payload.enabled},
    )
    return {
        "strategy_id": strategy_id,
        "paper_enabled": strategy_id in state.core.paper_enabled_strategies,
        "shadow_enabled": strategy_id in state.core.shadow_enabled_strategies,
        "disabled": strategy_id in state.core.disabled_strategies,
    }
