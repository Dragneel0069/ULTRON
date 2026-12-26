"""Portfolio account summary, equity curve, and currency exposure routes (/api/v1/portfolio)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_risk import compute_portfolio_exposure
from ultron_security import SessionClaims
from ultron_storage import PortfolioSnapshotORM

router = APIRouter(prefix="/api/v1/portfolio", tags=["portfolio"])


@router.get("")
def get_portfolio(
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
        "account": acct.model_dump(mode="json"),
        "open_positions_count": len(open_pos),
        "exposure": exp.model_dump(mode="json"),
    }


@router.get("/equity-curve")
def get_equity_curve(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    limit: int = Query(default=200, ge=1, le=2000),
) -> dict[str, Any]:
    acct = state.core.broker.get_account()
    with state.storage.core_session() as session:
        rows = (
            session.query(PortfolioSnapshotORM)
            .filter(PortfolioSnapshotORM.account_id == acct.account_id)
            .order_by(PortfolioSnapshotORM.ts_utc.asc())
            .limit(limit)
            .all()
        )
        points = [
            {
                "ts_utc": r.ts_utc.isoformat(),
                "balance": r.balance,
                "equity": r.equity,
                "margin_used": r.margin_used,
                "free_margin": r.free_margin,
                "open_risk_pct": r.open_risk_pct,
                "drawdown_pct": r.drawdown_pct,
            }
            for r in rows
        ]
    return {"account_id": acct.account_id, "points": points, "count": len(points)}


@router.get("/exposure")
def get_portfolio_exposure(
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
    return exp.model_dump(mode="json")
