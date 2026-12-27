"""Broker connection and read-only MT5 demo discovery routes (/api/v1/broker)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_common.redaction import redact_mapping
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/broker", tags=["broker"])


class BrokerConnectionRequest(BaseModel):
    broker_type: Literal["paper", "simulated", "oanda", "mt5"]
    account_id: str | None = None
    oanda_api_token: str | None = None
    oanda_account_id: str | None = None
    oanda_env: Literal["practice", "live"] | None = None
    mt5_bridge_url: str | None = None
    mt5_bridge_token: str | None = None
    mt5_bridge_hmac_secret: str | None = None
    mt5_login: str | None = None
    mt5_server: str | None = None


@router.get("/status")
def get_broker_status(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    return state.core.broker_connection_service.get_status()


@router.post("/connect")
async def connect_broker(
    payload: BrokerConnectionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    status_payload = state.core.broker_connection_service.connect(payload.model_dump())
    safe_status: dict[str, Any] = redact_mapping(status_payload)
    await state.ws_hub.broadcast("system", "broker.connected", safe_status)
    return safe_status


@router.post("/test")
def test_broker_connection(
    payload: BrokerConnectionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    return state.core.broker_connection_service.test_connection(payload.model_dump())


@router.post("/disconnect")
async def disconnect_broker(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    status_payload = state.core.broker_connection_service.disconnect()
    safe_status: dict[str, Any] = redact_mapping(status_payload)
    await state.ws_hub.broadcast("system", "broker.disconnected", safe_status)
    return safe_status


@router.get("/mt5/terminals")
def list_mt5_terminals(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    return state.core.broker_connection_service.list_mt5_terminals()


@router.get("/mt5/market-watch")
def get_mt5_market_watch(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    return state.core.broker_connection_service.get_mt5_market_watch()


@router.get("/mt5/chart")
def get_mt5_chart(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(..., min_length=1),
    timeframe: str = Query(default="H1"),
    limit: int = Query(default=100, ge=1, le=5000),
) -> dict[str, Any]:
    return state.core.broker_connection_service.get_mt5_chart(
        symbol=symbol,
        timeframe=timeframe,
        limit=limit,
    )
