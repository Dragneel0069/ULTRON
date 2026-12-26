"""12-State Champion-Challenger Strategy Registry routes (/api/v1/registry)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import RegistryState, UserRole
from ultron_common.errors import AuthorizationError, StateTransitionError
from ultron_security import SessionClaims
from ultron_storage import StrategyORM

router = APIRouter(prefix="/api/v1/registry", tags=["registry"])


class CreateVersionRequest(BaseModel):
    strategy_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    config_json: dict[str, Any] = Field(default_factory=dict)
    dataset_provenance: dict[str, Any] = Field(default_factory=dict)
    validation_metrics: dict[str, Any] = Field(default_factory=dict)


class TransitionVersionRequest(BaseModel):
    target_state: RegistryState
    rationale: str = ""


class RollbackVersionRequest(BaseModel):
    rationale: str = "Safe rollback to prior APPROVED version"


@router.get("/strategies")
def list_registry_strategies(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.lab_session() as session:
        rows = session.query(StrategyORM).order_by(StrategyORM.strategy_id.asc()).all()
        db_items = [
            {
                "strategy_id": r.strategy_id,
                "name": r.name,
                "family": r.family,
                "description": r.description,
                "is_hypothesis": r.is_hypothesis,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {
        "registered": db_items,
        "candidate_ids": list(state.lab.candidate_strategies.keys()),
    }


@router.get("/versions")
def list_versions(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    strategy_id: str | None = Query(default=None),
) -> dict[str, Any]:
    versions = [
        v.model_dump(mode="json")
        for v in state.lab.list_registry_versions(strategy_id=strategy_id)
    ]
    return {"versions": versions, "count": len(versions)}


@router.post("/versions")
def create_version(
    payload: CreateVersionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    rec = state.lab.create_registry_version(
        strategy_id=payload.strategy_id,
        version=payload.version,
        config_json=payload.config_json,
        dataset_provenance=payload.dataset_provenance,
        validation_metrics=payload.validation_metrics,
    )
    return {"version": rec.model_dump(mode="json")}


@router.post("/versions/{version_id}/transition")
def transition_version(
    version_id: str,
    payload: TransitionVersionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    try:
        rec = state.lab.transition_registry_version(
            version_id,
            payload.target_state,
            actor=claims.username,
            actor_role=claims.role,
            rationale=payload.rationale,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"version": rec.model_dump(mode="json")}


@router.post("/versions/{version_id}/rollback")
def rollback_version(
    version_id: str,
    payload: RollbackVersionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.ADMIN))],
) -> dict[str, Any]:
    try:
        rec = state.lab.rollback_registry_version(
            version_id,
            actor=claims.username,
            actor_role=claims.role,
            rationale=payload.rationale,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"version": rec.model_dump(mode="json")}


@router.get("/versions/{version_id}/approvals")
def list_approvals(
    version_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    items = [a.model_dump(mode="json") for a in state.lab.list_registry_approvals(version_id)]
    return {"version_id": version_id, "approvals": items, "count": len(items)}
