"""Open & closed positions routes (/api/v1/positions)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_execution import PaperBroker, SimulatedBroker
from ultron_security import SessionClaims
from ultron_storage import PositionORM

router = APIRouter(prefix="/api/v1/positions", tags=["positions"])


class ClosePositionPayload(BaseModel):
    exit_price: float | None = Field(default=None, gt=0)


@router.get("")
def list_positions(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    status_filter: str | None = Query(default=None, alias="status"),
    symbol: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(PositionORM)
        if status_filter:
            q = q.filter(PositionORM.status == status_filter.strip().upper())
        if symbol:
            q = q.filter(PositionORM.symbol == symbol.strip().upper())
        rows = q.order_by(PositionORM.opened_at_utc.desc()).limit(limit).all()
        items = [
            {
                "position_id": r.position_id,
                "account_id": r.account_id,
                "strategy_id": r.strategy_id,
                "symbol": r.symbol,
                "side": r.side,
                "status": r.status,
                "lots": r.lots,
                "entry_price": r.entry_price,
                "current_price": r.current_price,
                "exit_price": r.exit_price,
                "stop_loss": r.stop_loss,
                "take_profit": r.take_profit,
                "unrealized_pnl_acct": r.unrealized_pnl_acct,
                "realized_pnl_acct": r.realized_pnl_acct,
                "swap_acct": r.swap_acct,
                "commission_acct": r.commission_acct,
                "risk_amount_acct": r.risk_amount_acct,
                "opened_at_utc": r.opened_at_utc.isoformat(),
                "closed_at_utc": r.closed_at_utc.isoformat() if r.closed_at_utc else None,
            }
            for r in rows
        ]
    return {"positions": items, "count": len(items)}


@router.post("/{position_id}/close")
async def close_position(
    position_id: str,
    payload: ClosePositionPayload,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    broker = state.core.broker
    if not isinstance(broker, (PaperBroker, SimulatedBroker)):
        raise HTTPException(status_code=400, detail="Close endpoint supports local paper/sim brokers only")

    with state.storage.core_session() as session:
        pos_row = session.get(PositionORM, position_id)
        if pos_row is None or pos_row.status != "OPEN":
            raise HTTPException(status_code=404, detail=f"Open position '{position_id}' not found")
        exit_px = payload.exit_price or pos_row.current_price

    try:
        res = broker.close_position(position_id, exit_px)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    state.core.record_portfolio_snapshot()
    state.audit.record(
        actor=claims.username,
        role=claims.role.value,
        action="POSITION_CLOSE",
        resource=f"position:{position_id}",
        outcome="CLOSED",
        details={"exit_price": exit_px},
    )
    await state.ws_hub.broadcast("orders", "position.closed", {"position_id": position_id, "exit_price": exit_px})
    return {
        "position_id": position_id,
        "exit_price": exit_px,
        "result": res if isinstance(res, float) else res.model_dump(mode="json"),
    }
