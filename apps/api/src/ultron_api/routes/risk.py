"""Independent deterministic Risk Center routes (/api/v1/risk)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_common.errors import RiskVetoError
from ultron_core import LivePreconditionSnapshot
from ultron_risk import compute_portfolio_exposure
from ultron_security import SessionClaims
from ultron_storage import PortfolioSnapshotORM, RiskDecisionORM

router = APIRouter(prefix="/api/v1/risk", tags=["risk"])


class KillSwitchToggleRequest(BaseModel):
    active: bool = True
    reason: str = "Manual operator kill switch trigger"
    require_flat: bool = True


@router.get("/limits")
def get_risk_limits(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    ks = state.core.risk_engine.kill_switch.status()
    return {
        "config": state.core.risk_config.model_dump(mode="json"),
        "kill_switch": ks.model_dump(mode="json"),
        "operating_mode": state.mode_machine.current_mode.value,
    }


@router.get("/exposure")
def get_exposure(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    acct = state.core.broker.get_account()
    open_pos = state.core.broker.get_positions()
    exp = compute_portfolio_exposure(
        open_positions=open_pos,
        equity_acct=max(acct.equity, 1e-6),
        universe=state.universe,
        account_currency=acct.account_currency,
        correlated_clusters=state.core.risk_config.portfolio_limits.correlated_clusters,
    )
    return {
        "account_id": acct.account_id,
        "equity_acct": acct.equity,
        "open_positions_count": len(open_pos),
        "exposure": exp.model_dump(mode="json"),
    }


@router.get("/drawdown")
def get_drawdown(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    acct = state.core.broker.get_account()
    with state.storage.core_session() as session:
        snaps = (
            session.query(PortfolioSnapshotORM)
            .filter(PortfolioSnapshotORM.account_id == acct.account_id)
            .order_by(PortfolioSnapshotORM.ts_utc.desc())
            .limit(50)
            .all()
        )
        peak_equity = max([acct.initial_balance, acct.equity, *(s.equity for s in snaps)])
        dd_pct = max(0.0, ((peak_equity - acct.equity) / peak_equity) * 100.0) if peak_equity > 0 else 0.0
    return {
        "account_id": acct.account_id,
        "balance": acct.balance,
        "equity": acct.equity,
        "peak_equity": round(peak_equity, 4),
        "drawdown_pct": round(dd_pct, 4),
        "max_drawdown_halt_pct": state.core.risk_config.portfolio_limits.max_drawdown_halt_pct,
        "realized_pnl": acct.realized_pnl,
        "unrealized_pnl": acct.unrealized_pnl,
    }


@router.get("/decisions")
def list_risk_decisions(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        rows = (
            session.query(RiskDecisionORM)
            .order_by(RiskDecisionORM.decided_at_utc.desc())
            .limit(limit)
            .all()
        )
        items = [
            {
                "decision_id": r.decision_id,
                "client_order_id": r.client_order_id,
                "symbol": r.symbol,
                "approved": r.approved,
                "approved_lots": r.approved_lots,
                "estimated_risk_acct": r.estimated_risk_acct,
                "estimated_risk_pct": r.estimated_risk_pct,
                "required_margin_acct": r.required_margin_acct,
                "veto_reasons": r.veto_reasons,
                "checks_passed": r.checks_passed,
                "decided_at_utc": r.decided_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"decisions": items, "count": len(items)}


@router.post("/kill-switch/toggle")
async def toggle_kill_switch(
    payload: KillSwitchToggleRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    ks = state.core.risk_engine.kill_switch
    if payload.active:
        status_obj = ks.trigger(
            payload.reason,
            actor=claims.username,
            role=claims.role.value,
        )
        downgrade = state.mode_machine.evaluate_safety_downgrade(
            LivePreconditionSnapshot(
                broker_connected=state.core.broker.health_check().connected,
                kill_switch_active=True,
                reconciliation_required=state.core.broker.get_account().reconciliation_required,
            ),
            actor=claims.username,
        )
        await state.ws_hub.broadcast(
            "system",
            "kill_switch.triggered",
            {"active": True, "reason": status_obj.reason, "auto_downgrade": downgrade is not None},
        )
    else:
        open_pos = state.core.broker.get_positions()
        acct = state.core.broker.get_account()
        try:
            status_obj = ks.reset(
                actor=claims.username,
                role=claims.role.value,
                has_open_positions=len(open_pos) > 0,
                has_unresolved_orders=acct.reconciliation_required,
                require_flat=payload.require_flat,
            )
        except RiskVetoError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await state.ws_hub.broadcast("system", "kill_switch.reset", {"active": False})
    return {"kill_switch": status_obj.model_dump(mode="json"), "operating_mode": state.mode_machine.current_mode.value}


@router.post("/kill-switch/reset")
async def reset_kill_switch(
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
    require_flat: bool = Query(default=True),
) -> dict[str, Any]:
    open_pos = state.core.broker.get_positions()
    acct = state.core.broker.get_account()
    try:
        status_obj = state.core.risk_engine.kill_switch.reset(
            actor=claims.username,
            role=claims.role.value,
            has_open_positions=len(open_pos) > 0,
            has_unresolved_orders=acct.reconciliation_required,
            require_flat=require_flat,
        )
    except RiskVetoError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await state.ws_hub.broadcast("system", "kill_switch.reset", {"active": False})
    return {"kill_switch": status_obj.model_dump(mode="json")}
