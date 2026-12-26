"""Point-in-time economic calendar events, blackout windows, and macro series routes (/api/v1/calendar)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_common.errors import FeedDegradedError
from ultron_common.time_utils import ensure_utc, format_display_tz, now_utc
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/calendar", tags=["calendar"])


def _parse_as_of(as_of_utc: str | None) -> datetime:
    if not as_of_utc:
        return now_utc()
    try:
        return ensure_utc(as_of_utc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid as_of_utc timestamp: {exc}") from exc


@router.get("/events")
def list_calendar_events(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    as_of_utc: str | None = Query(default=None),
    currency: str | None = Query(default=None),
) -> dict[str, Any]:
    cutoff = _parse_as_of(as_of_utc)
    try:
        events = state.core.calendar_adapter.fetch_calendar_events(
            as_of_utc=cutoff, currency=currency
        )
    except FeedDegradedError as exc:
        return {"events": [], "count": 0, "reason": exc.message}
    tz = state.display_timezone
    items = [
        {
            **e.model_dump(mode="json"),
            "display_release_time": format_display_tz(e.release_time_utc, tz),
        }
        for e in events
    ]
    return {"as_of_utc": cutoff.isoformat(), "display_timezone": tz, "events": items, "count": len(items)}


@router.get("/blackouts")
def list_blackouts(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    as_of_utc: str | None = Query(default=None),
    currency: str | None = Query(default=None),
) -> dict[str, Any]:
    cutoff = _parse_as_of(as_of_utc)
    try:
        windows = state.core.calendar_adapter.blackout_windows(
            cutoff,
            currency=currency,
            pre_minutes=state.core.risk_config.operational_limits.calendar_blackout_pre_minutes,
            post_minutes=state.core.risk_config.operational_limits.calendar_blackout_post_minutes,
        )
    except FeedDegradedError as exc:
        return {"blackouts": [], "count": 0, "reason": exc.message}
    return {
        "as_of_utc": cutoff.isoformat(),
        "blackouts": [w.model_dump(mode="json") for w in windows],
        "count": len(windows),
    }


@router.get("/macro")
def list_macro_series(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    as_of_utc: str | None = Query(default=None),
    series_id: str | None = Query(default=None),
    currency: str | None = Query(default=None),
) -> dict[str, Any]:
    cutoff = _parse_as_of(as_of_utc)
    try:
        points = state.core.calendar_adapter.fetch_macro_series(
            as_of_utc=cutoff, series_id=series_id, currency=currency
        )
    except FeedDegradedError as exc:
        return {"macro_series": [], "count": 0, "reason": exc.message}
    return {
        "as_of_utc": cutoff.isoformat(),
        "macro_series": [p.model_dump(mode="json") for p in points],
        "count": len(points),
    }
