"""Health probes, adapter status, and Prometheus /metrics exposition."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text

from ultron_api.dependencies import AppState, get_app_state
from ultron_common.time_utils import now_utc
from ultron_market_data import (
    CentralBankRateAdapter,
    DukascopyAdapter,
    EconomicCalendarAdapter,
    FredMacroAdapter,
    MT5DataAdapter,
    OandaDataAdapter,
)

router = APIRouter(prefix="/api/v1/health", tags=["health"])
metrics_router = APIRouter(tags=["observability"])


@router.get("/live")
def liveness() -> dict[str, Any]:
    return {"status": "alive", "service": "ultron-api", "ts_utc": now_utc().isoformat()}


@router.get("/ready")
def readiness(state: Annotated[AppState, Depends(get_app_state)]) -> dict[str, Any]:
    core_ok = False
    lab_ok = False
    with state.storage.core_session() as session:
        session.execute(text("SELECT 1"))
        core_ok = True
    with state.storage.lab_session() as session:
        session.execute(text("SELECT 1"))
        lab_ok = True
    ready = core_ok and lab_ok
    return {
        "status": "ready" if ready else "degraded",
        "core_db": core_ok,
        "lab_db": lab_ok,
        "ts_utc": now_utc().isoformat(),
    }


@router.get("")
def system_health(state: Annotated[AppState, Depends(get_app_state)]) -> dict[str, Any]:
    broker_health = state.core.broker.health_check()
    ext_adapters = [
        adapter.capabilities().model_dump(mode="json")
        for adapter in (
            state.core.csv_adapter,
            state.core.parquet_adapter,
            state.core.calendar_adapter,
            MT5DataAdapter(),
            OandaDataAdapter(),
            DukascopyAdapter(),
            FredMacroAdapter(),
            CentralBankRateAdapter(),
            EconomicCalendarAdapter(),
        )
    ]
    manifest_report = state.core.manifest_loader.load()
    return {
        "status": "ok" if broker_health.connected else "degraded",
        "operating_mode": state.mode_machine.current_mode.value,
        "enable_live_automatic": state.mode_machine.enable_live_automatic,
        "display_timezone": state.display_timezone,
        "kill_switch_active": state.core.risk_engine.kill_switch.is_active(),
        "broker": broker_health.model_dump(mode="json"),
        "cache_backend": state.settings.cache_backend,
        "llm_gateway": state.core.llm_gateway.status_summary(),
        "approved_manifests": {
            "approved_count": manifest_report.approved_count,
            "has_live_champion": manifest_report.has_live_champion,
            "notes": manifest_report.notes,
        },
        "data_adapters": ext_adapters,
        "ws_subscribers": state.ws_hub.subscriber_counts(),
        "ts_utc": now_utc().isoformat(),
    }


@metrics_router.get("/metrics")
def prometheus_metrics(state: Annotated[AppState, Depends(get_app_state)]) -> Response:
    state.metrics.set_gauge(
        "kill_switch_active",
        1.0 if state.core.risk_engine.kill_switch.is_active() else 0.0,
        help_text="Emergency kill switch active flag",
    )
    payload = state.metrics.render_prometheus_text()
    return Response(content=payload, media_type="text/plain; version=0.0.4; charset=utf-8")
