"""17-Agent AI analysis, evidence citations, and LLM gateway routes (/api/v1/agents)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_ai import AGENT_IDS
from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import Timeframe, UserRole
from ultron_common.errors import UniverseValidationError
from ultron_security import SessionClaims
from ultron_storage import AiEvidenceORM, AiRunORM

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


class AgentRunRequest(BaseModel):
    symbol: str = "XAUUSD"
    timeframe: Timeframe = Timeframe.H1
    news_items: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/run")
def run_agents(
    payload: AgentRunRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[Any, Depends(require_min_role(UserRole.RESEARCHER))],
) -> dict[str, Any]:
    try:
        return state.core.run_ai_analysis(
            payload.symbol,
            timeframe=payload.timeframe,
            news_items=payload.news_items,
        )
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.get("/runs")
def list_ai_runs(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(AiRunORM)
        if symbol:
            q = q.filter(AiRunORM.symbol == symbol.strip().upper())
        rows = q.order_by(AiRunORM.created_at_utc.desc()).limit(limit).all()
        items = [
            {
                "run_id": r.run_id,
                "agent_id": r.agent_id,
                "symbol": r.symbol,
                "prompt_version": r.prompt_version,
                "provider_mode": r.provider_mode,
                "uncertainty": r.uncertainty,
                "uncertainty_reasons": r.uncertainty_reasons,
                "evidence_ids": r.evidence_ids,
                "summary": r.summary,
                "structured_findings": r.structured_findings,
                "token_usage": r.token_usage,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"runs": items, "count": len(items)}


@router.get("/runs/{run_id}/evidence")
def get_run_evidence(
    run_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        rows = (
            session.query(AiEvidenceORM)
            .filter(AiEvidenceORM.run_id.like(f"{run_id}%"))
            .order_by(AiEvidenceORM.created_at_utc.asc())
            .all()
        )
        items = [
            {
                "evidence_id": r.evidence_id,
                "run_id": r.run_id,
                "source_type": r.source_type,
                "content_sha256": r.content_sha256,
                "excerpt": r.excerpt,
                "metadata": r.metadata_json,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"run_id": run_id, "evidence": items, "count": len(items)}


@router.get("/status")
def gateway_status(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    return {
        "agent_ids": list(AGENT_IDS),
        "agent_count": len(AGENT_IDS),
        "gateway": state.core.llm_gateway.status_summary(),
    }
