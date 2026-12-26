"""Operating mode transitions, timezone preferences, and non-secret system settings (/api/v1/settings)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import AdapterStatus, DataFeedState, OperatingMode, UserRole
from ultron_common.errors import AuthorizationError, StateTransitionError
from ultron_common.time_utils import now_utc, resolve_zone
from ultron_core import LivePreconditionSnapshot
from ultron_market_data import MT5DataAdapter, OandaDataAdapter
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


class ModeTransitionRequest(BaseModel):
    target_mode: OperatingMode
    reason: str = ""
    confirmation_token: str | None = None
    feed_state: DataFeedState | None = None


class PreferencesPatchRequest(BaseModel):
    display_timezone: str


@router.get("")
def get_settings_view(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    broker_health = state.core.broker.health_check()
    return {
        "operating_mode": state.mode_machine.current_mode.value,
        "enable_live_automatic": state.mode_machine.enable_live_automatic,
        "display_timezone": state.display_timezone,
        "account_currency": state.settings.account_currency,
        "environment": state.settings.ultron_env,
        "broker": {
            "adapter_id": broker_health.adapter_id,
            "connected": broker_health.connected,
            "status": broker_health.status.value,
            "account_id": broker_health.account_id,
        },
        "llm_gateway": state.core.llm_gateway.status_summary(),
        "mode_audit_history": state.mode_machine.recent_audit_rows(limit=25),
    }


@router.post("/mode/confirm-token")
def issue_mode_confirm_token(
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    rec = state.mode_machine.issue_confirmation_token(
        actor=claims.username, purpose="SEMI_AUTOMATIC"
    )
    return rec.model_dump(mode="json")


def _compute_stale_data(state: AppState, eff_feed: DataFeedState) -> bool:
    op_limits = state.core.risk_config.operational_limits
    now = now_utc()
    quotes = getattr(state.core.broker, "_quotes", None)
    if isinstance(quotes, dict) and quotes:
        for snap in quotes.values():
            if snap.quote_age_seconds > op_limits.max_quote_age_sec:
                return True
            if snap.bar_age_seconds > op_limits.max_bar_age_sec:
                return True
    if eff_feed == DataFeedState.LIVE:
        bars_cache = state.core._last_bars_cache
        if not bars_cache and not (isinstance(quotes, dict) and quotes):
            return True
        for bar_seq in bars_cache.values():
            if not bar_seq:
                continue
            age = max(0.0, (now - bar_seq[-1].close_time_utc).total_seconds())
            if age > op_limits.max_bar_age_sec:
                return True
    return False


@router.post("/mode")
async def transition_operating_mode(
    payload: ModeTransitionRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    broker_health = state.core.broker.health_check()
    broker_caps = state.core.broker.capabilities()
    live_feed_online = any(
        cap.supports_live and cap.status == AdapterStatus.ONLINE
        for cap in (MT5DataAdapter().capabilities(), OandaDataAdapter().capabilities())
    )
    if broker_caps.is_live and live_feed_online:
        eff_feed = payload.feed_state or DataFeedState.LIVE
    else:
        default_non_live = (
            DataFeedState.REPLAY
            if (
                payload.target_mode == OperatingMode.HISTORICAL_REPLAY
                or state.core.broker.adapter_id == "simulated"
            )
            else DataFeedState.PAPER
        )
        if payload.feed_state is not None and payload.feed_state != DataFeedState.LIVE:
            eff_feed = payload.feed_state
        else:
            eff_feed = default_non_live

    stale_data = _compute_stale_data(state, eff_feed)
    snap = LivePreconditionSnapshot(
        broker_connected=broker_health.connected,
        feed_state=eff_feed,
        stale_data=stale_data,
        kill_switch_active=state.core.risk_engine.kill_switch.is_active(),
        reconciliation_required=broker_health.reconciliation_required,
        risk_engine_active=True,
    )
    try:
        ev = state.mode_machine.transition_to(
            payload.target_mode,
            actor=claims.username,
            actor_role=claims.role,
            reason=payload.reason,
            confirmation_token=payload.confirmation_token,
            preconditions=snap,
        )
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    await state.ws_hub.broadcast(
        "system",
        "mode.transitioned",
        {
            "from_mode": ev.from_mode.value,
            "to_mode": ev.to_mode.value,
            "actor": ev.actor,
        },
    )
    return {"transition": ev.model_dump(mode="json"), "operating_mode": ev.to_mode.value}


@router.patch("/preferences")
def update_preferences(
    payload: PreferencesPatchRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    try:
        resolve_zone(payload.display_timezone)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid timezone: {exc}") from exc
    state.display_timezone = payload.display_timezone
    return {"display_timezone": state.display_timezone}
