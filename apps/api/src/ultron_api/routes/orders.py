"""Order submission, audit events, and reconciliation routes (/api/v1/orders)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import OrderSide, OrderStatus, OrderType, UserRole
from ultron_common.errors import ReconciliationRequiredError, StateTransitionError
from ultron_common.schemas import OrderRecord, OrderRequest
from ultron_common.time_utils import now_utc
from ultron_execution import TERMINAL_ORDER_STATUSES, OrderStateMachine
from ultron_security import SessionClaims
from ultron_storage import AuditLogORM, OrderEventORM, OrderORM

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


class SubmitOrderPayload(BaseModel):
    client_order_id: str | None = None
    strategy_id: str = "manual_operator"
    symbol: str
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    requested_lots: float | None = Field(default=None, gt=0)
    entry_price: float | None = Field(default=None, gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    slippage_pips: float = Field(default=1.0, ge=0.0)
    risk_pct: float | None = Field(default=None, gt=0.0, le=5.0)
    comment: str = ""
    confirmation_token: str | None = None


class ReconcileOrderPayload(BaseModel):
    rationale: str = Field(min_length=1, max_length=512)
    manual_target_status: OrderStatus | None = None
    manual_filled_lots: float | None = Field(default=None, ge=0.0)
    manual_avg_fill_price: float | None = Field(default=None, gt=0.0)


class CancelOrderPayload(BaseModel):
    rationale: str = Field(default="Operator cancel request", max_length=512)


@router.post("")
async def submit_order(
    payload: SubmitOrderPayload,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    req = OrderRequest(
        client_order_id=payload.client_order_id or f"ord-{uuid4().hex[:14]}",
        strategy_id=payload.strategy_id,
        symbol=payload.symbol,
        side=payload.side,
        order_type=payload.order_type,
        requested_lots=payload.requested_lots,
        entry_price=payload.entry_price,
        stop_loss=payload.stop_loss,
        take_profit=payload.take_profit,
        slippage_pips=payload.slippage_pips,
        risk_pct=payload.risk_pct,
        comment=payload.comment,
        created_at_utc=now_utc(),
    )
    res = state.core.submit_manual_order(
        req, confirmation_token=payload.confirmation_token
    )
    out = res.model_dump(mode="json")
    await state.ws_hub.broadcast(
        "orders",
        "order.submitted",
        {
            "order_id": res.order.order_id,
            "symbol": res.order.symbol,
            "status": res.order.status.value,
        },
    )
    return out


@router.get("")
def list_orders(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(OrderORM)
        if symbol:
            q = q.filter(OrderORM.symbol == symbol.strip().upper())
        if status_filter:
            q = q.filter(OrderORM.status == status_filter.strip().upper())
        rows = q.order_by(OrderORM.created_at_utc.desc()).limit(limit).all()
        items = [
            {
                "order_id": r.order_id,
                "client_order_id": r.client_order_id,
                "broker_order_id": r.broker_order_id,
                "account_id": r.account_id,
                "signal_id": r.signal_id,
                "strategy_id": r.strategy_id,
                "symbol": r.symbol,
                "side": r.side,
                "order_type": r.order_type,
                "status": r.status,
                "requested_lots": r.requested_lots,
                "filled_lots": r.filled_lots,
                "requested_price": r.requested_price,
                "avg_fill_price": r.avg_fill_price,
                "stop_loss": r.stop_loss,
                "take_profit": r.take_profit,
                "reason": r.reason,
                "created_at_utc": r.created_at_utc.isoformat(),
                "updated_at_utc": r.updated_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"orders": items, "count": len(items)}


@router.get("/{order_id}/events")
def get_order_events(
    order_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        rows = (
            session.query(OrderEventORM)
            .filter(OrderEventORM.order_id == order_id)
            .order_by(OrderEventORM.created_at_utc.asc(), OrderEventORM.id.asc())
            .all()
        )
        items = [
            {
                "id": r.id,
                "order_id": r.order_id,
                "from_status": r.from_status,
                "to_status": r.to_status,
                "message": r.message,
                "payload": r.payload_json,
                "created_at_utc": r.created_at_utc.isoformat(),
            }
            for r in rows
        ]
    return {"order_id": order_id, "events": items, "count": len(items)}


@router.post("/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
    payload: Annotated[CancelOrderPayload | None, Body()] = None,
) -> dict[str, Any]:
    rationale = (payload.rationale if payload else "Operator cancel request").strip() or "Operator cancel request"
    with state.storage.core_session() as session:
        ord_row = session.get(OrderORM, order_id)
        if ord_row is None:
            ord_row = session.query(OrderORM).filter(OrderORM.client_order_id == order_id).first()
        if ord_row is None:
            raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found")
        current_status = OrderStatus(ord_row.status)
        if current_status in TERMINAL_ORDER_STATUSES or current_status in (
            OrderStatus.RECONCILIATION_REQUIRED,
            OrderStatus.UNKNOWN_OUTCOME,
        ):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot cancel order in status {current_status.value}",
            )
        db_order_id = ord_row.order_id
        broker_lookup_id = ord_row.broker_order_id or ord_row.client_order_id

    broker_resp = None
    if current_status in (
        OrderStatus.SUBMITTED,
        OrderStatus.ACKNOWLEDGED,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.CANCEL_PENDING,
    ):
        broker_resp = state.core.broker.cancel_order(broker_lookup_id)

    ts = now_utc()
    with state.storage.core_session() as session:
        ord_row = session.get(OrderORM, db_order_id)
        if ord_row is None:
            raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found")
        prev_status = OrderStatus(ord_row.status)
        target_status = OrderStatus.CANCELLED
        if broker_resp is not None and broker_resp.status in (
            OrderStatus.FILLED,
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.CANCELLED,
        ):
            target_status = broker_resp.status

        if prev_status != target_status:
            if (
                prev_status
                in (OrderStatus.SUBMITTED, OrderStatus.ACKNOWLEDGED, OrderStatus.PARTIALLY_FILLED)
                and target_status == OrderStatus.CANCELLED
            ):
                OrderStateMachine.validate_transition(prev_status, OrderStatus.CANCEL_PENDING)
                OrderStateMachine.validate_transition(OrderStatus.CANCEL_PENDING, OrderStatus.CANCELLED)
                session.add(
                    OrderEventORM(
                        order_id=db_order_id,
                        from_status=prev_status.value,
                        to_status=OrderStatus.CANCEL_PENDING.value,
                        message="Cancel requested",
                        payload_json={"actor": claims.username},
                        created_at_utc=ts,
                    )
                )
                session.add(
                    OrderEventORM(
                        order_id=db_order_id,
                        from_status=OrderStatus.CANCEL_PENDING.value,
                        to_status=OrderStatus.CANCELLED.value,
                        message=rationale[:512],
                        payload_json={"actor": claims.username},
                        created_at_utc=ts,
                    )
                )
            else:
                OrderStateMachine.validate_transition(prev_status, target_status)
                session.add(
                    OrderEventORM(
                        order_id=db_order_id,
                        from_status=prev_status.value,
                        to_status=target_status.value,
                        message=rationale[:512],
                        payload_json={"actor": claims.username},
                        created_at_utc=ts,
                    )
                )
            ord_row.status = target_status.value
            ord_row.reason = rationale[:512]
            ord_row.updated_at_utc = ts

        session.add(
            AuditLogORM(
                audit_id=str(uuid4()),
                actor=claims.username,
                role=claims.role.value,
                action="ORDER_CANCEL",
                resource=f"order:{db_order_id}",
                outcome=ord_row.status,
                details_json={"rationale": rationale},
                ts_utc=ts,
            )
        )
        session.flush()
        rec = OrderRecord(
            order_id=ord_row.order_id,
            client_order_id=ord_row.client_order_id,
            broker_order_id=ord_row.broker_order_id,
            account_id=ord_row.account_id,
            strategy_id=ord_row.strategy_id,
            symbol=ord_row.symbol,
            side=OrderSide(ord_row.side),
            order_type=OrderType(ord_row.order_type),
            status=OrderStatus(ord_row.status),
            requested_lots=ord_row.requested_lots,
            filled_lots=ord_row.filled_lots,
            requested_price=ord_row.requested_price,
            avg_fill_price=ord_row.avg_fill_price,
            stop_loss=ord_row.stop_loss,
            take_profit=ord_row.take_profit,
            reason=ord_row.reason,
            created_at_utc=ord_row.created_at_utc,
            updated_at_utc=ord_row.updated_at_utc,
        )

    await state.ws_hub.broadcast(
        "orders",
        "order.cancelled",
        {"order_id": rec.order_id, "status": rec.status.value},
    )
    return {"order": rec.model_dump(mode="json")}


@router.post("/{order_id}/reconcile")
async def reconcile_order(
    order_id: str,
    payload: ReconcileOrderPayload,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    try:
        rec = state.core.execution_engine.reconcile_service.reconcile_order(
            order_id,
            actor=claims.username,
            actor_role=claims.role,
            rationale=payload.rationale,
            manual_target_status=payload.manual_target_status,
            manual_filled_lots=payload.manual_filled_lots,
            manual_avg_fill_price=payload.manual_avg_fill_price,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (StateTransitionError, ReconciliationRequiredError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await state.ws_hub.broadcast(
        "orders",
        "order.reconciled",
        {"order_id": rec.order_id, "status": rec.status.value},
    )
    return {"order": rec.model_dump(mode="json")}
