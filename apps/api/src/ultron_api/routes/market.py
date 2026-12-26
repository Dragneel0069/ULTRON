"""Market data, instruments, replay controls, datasets, and data quality routes (/api/v1/market)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import DataFeedState, Timeframe, UserRole
from ultron_common.errors import FeedDegradedError, UniverseValidationError
from ultron_common.time_utils import ensure_utc, format_display_tz, now_utc
from ultron_market_data import (
    CentralBankRateAdapter,
    DukascopyAdapter,
    EconomicCalendarAdapter,
    FredMacroAdapter,
    MT5DataAdapter,
    OandaDataAdapter,
)
from ultron_security import SessionClaims
from ultron_storage import DatasetORM

router = APIRouter(prefix="/api/v1/market", tags=["market"])


class ReplayStepRequest(BaseModel):
    symbols: list[str] | None = None
    timeframe: Timeframe = Timeframe.H1
    run_ai: bool = False


class ReplayControlRequest(BaseModel):
    action: Literal["pause", "resume", "reset", "speed", "seek"]
    speed: float | None = Field(default=None, gt=0)
    target_utc: str | None = None


@router.get("/instruments")
def list_instruments(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    specs = [spec.model_dump(mode="json") for spec in state.universe.all_specs()]
    return {"instruments": specs, "count": len(specs)}


@router.get("/bars")
def get_bars(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(default="XAUUSD"),
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=200, ge=1, le=2000),
    feed_state: Annotated[DataFeedState | None, Query()] = None,
    start_utc: str | None = Query(default=None),
    end_utc: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        canonical = state.universe.get(symbol).canonical_symbol
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc

    start_dt = None
    end_dt = None
    if start_utc:
        try:
            start_dt = ensure_utc(start_utc)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid start_utc timestamp: {exc}") from exc
    if end_utc:
        try:
            end_dt = ensure_utc(end_utc)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid end_utc timestamp: {exc}") from exc
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        raise HTTPException(status_code=400, detail="start_utc must be <= end_utc")

    if feed_state == DataFeedState.LIVE:
        raise HTTPException(
            status_code=503,
            detail="LIVE market data feed is OFFLINE; never silently substituting FIXTURE/REPLAY data",
        )

    fetch_limit = 2000 if (start_dt is not None or end_dt is not None) else limit
    if feed_state == DataFeedState.REPLAY or (
        state.core.replay_engine is not None and state.core.replay_engine.cursor_utc is not None
    ):
        engine = state.core.ensure_replay_engine(timeframes=[timeframe])
        if engine.cursor_utc is None:
            bars = state.core.csv_adapter.fetch_bars(
                canonical, timeframe, limit=fetch_limit, requested_feed_state=DataFeedState.REPLAY
            )
        else:
            bars = engine.visible_bars(canonical, timeframe, limit=fetch_limit)
    else:
        bars = state.core.load_bars(canonical, timeframe, limit=fetch_limit)

    if start_dt is not None:
        bars = [b for b in bars if b.open_time_utc >= start_dt]
    if end_dt is not None:
        bars = [b for b in bars if b.open_time_utc <= end_dt]
    bars = bars[-limit:]

    tz = state.display_timezone
    items = [
        {
            **b.model_dump(mode="json"),
            "display_time": format_display_tz(b.open_time_utc, tz),
        }
        for b in bars
    ]
    eff_feed = bars[-1].feed_state.value if bars else DataFeedState.OFFLINE.value
    return {
        "symbol": canonical,
        "timeframe": timeframe.value,
        "feed_state": eff_feed,
        "display_timezone": tz,
        "bars": items,
        "count": len(items),
    }


@router.get("/ticks")
def get_ticks(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(default="XAUUSD"),
    limit: int = Query(default=100, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        canonical = state.universe.get(symbol).canonical_symbol
        ticks = state.core.parquet_adapter.fetch_ticks(
            canonical, limit=limit, requested_feed_state=DataFeedState.FIXTURE
        )
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except FeedDegradedError as exc:
        return {
            "symbol": symbol.upper(),
            "feed_state": DataFeedState.OFFLINE.value,
            "ticks": [],
            "count": 0,
            "reason": exc.message,
        }
    return {
        "symbol": canonical,
        "feed_state": ticks[-1].feed_state.value if ticks else DataFeedState.OFFLINE.value,
        "ticks": [t.model_dump(mode="json") for t in ticks],
        "count": len(ticks),
    }


@router.get("/feed-status")
def feed_status(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    replay = state.core.replay_engine
    adapters = [
        a.capabilities().model_dump(mode="json")
        for a in (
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
    return {
        "operating_mode": state.mode_machine.current_mode.value,
        "replay": {
            "initialized": replay is not None,
            "cursor_index": replay.cursor_index if replay else -1,
            "total_steps": replay.total_steps if replay else 0,
            "cursor_utc": replay.cursor_utc.isoformat() if (replay and replay.cursor_utc) else None,
            "paused": replay.paused if replay else False,
            "speed": replay.speed if replay else 1.0,
        },
        "adapters": adapters,
        "ts_utc": now_utc().isoformat(),
    }


@router.post("/replay/step")
async def replay_step(
    payload: ReplayStepRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[Any, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    res = state.core.step_replay(
        symbols=payload.symbols,
        timeframe=payload.timeframe,
        run_ai=payload.run_ai,
    )
    if res is None:
        return {"status": "finished", "step": None}
    out = res.model_dump(mode="json")
    await state.ws_hub.broadcast("market", "replay.step", {"as_of_utc": out["as_of_utc"], "symbols": out["symbols_processed"]})
    if out["arbitrated_signals"]:
        await state.ws_hub.broadcast("signals", "signals.updated", {"count": len(out["arbitrated_signals"])})
    if out["executions"]:
        await state.ws_hub.broadcast("orders", "orders.updated", {"count": len(out["executions"])})
    return {"status": "stepped", "step": out}


@router.post("/replay/control")
def replay_control(
    payload: ReplayControlRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[Any, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    engine = state.core.ensure_replay_engine()
    if payload.action == "pause":
        engine.pause()
    elif payload.action == "resume":
        engine.resume()
    elif payload.action == "reset":
        engine.reset()
    elif payload.action == "speed":
        if payload.speed is None:
            raise HTTPException(status_code=400, detail="speed is required for speed action")
        engine.set_speed(payload.speed)
    elif payload.action == "seek":
        if not payload.target_utc:
            raise HTTPException(status_code=400, detail="target_utc is required for seek action")
        engine.seek(payload.target_utc)
    return {
        "action": payload.action,
        "cursor_index": engine.cursor_index,
        "cursor_utc": engine.cursor_utc.isoformat() if engine.cursor_utc else None,
        "paused": engine.paused,
        "speed": engine.speed,
    }


@router.get("/datasets")
def list_datasets(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        rows = session.query(DatasetORM).order_by(DatasetORM.dataset_id.asc()).all()
        items = [
            {
                "dataset_id": r.dataset_id,
                "symbol": r.symbol,
                "timeframe": r.timeframe,
                "version": r.version,
                "sha256": r.sha256,
                "storage_path": r.storage_path,
                "file_format": r.file_format,
                "row_count": r.row_count,
                "start_utc": r.start_utc.isoformat(),
                "end_utc": r.end_utc.isoformat(),
                "source_adapter": r.source_adapter,
                "quality_passed": r.quality_passed,
            }
            for r in rows
        ]
    return {"datasets": items, "count": len(items)}


@router.get("/datasets/{dataset_id}/quality")
def get_dataset_quality(
    dataset_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        row = session.get(DatasetORM, dataset_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found")
        sym = row.symbol
        tf = Timeframe(row.timeframe)
        cached_report = dict(row.quality_report or {})
        meta = {
            "dataset_id": row.dataset_id,
            "symbol": sym,
            "timeframe": tf.value,
            "version": row.version,
            "sha256": row.sha256,
            "row_count": row.row_count,
            "quality_passed": row.quality_passed,
        }

    if tf != Timeframe.TICK:
        bars = state.core.load_bars(sym, tf, limit=2000)
        if bars:
            audit = state.core.quality_auditor.audit_bars(
                bars, symbol=sym, timeframe=tf, dataset_id=dataset_id, max_stale_seconds=None
            )
            cached_report = audit.model_dump(mode="json")

    return {"dataset": meta, "quality_report": cached_report}
