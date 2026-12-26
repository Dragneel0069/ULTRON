"""Signals, arbitration logs, and live/replay strategy evaluation routes (/api/v1/signals)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import DataFeedState, Timeframe, UserRole
from ultron_common.errors import UniverseValidationError
from ultron_security import SessionClaims
from ultron_storage import SignalORM

router = APIRouter(prefix="/api/v1/signals", tags=["signals"])


class EvaluateSignalsRequest(BaseModel):
    symbols: list[str] = ["XAUUSD", "EURUSD"]
    timeframe: Timeframe = Timeframe.H1
    run_ai: bool = False


@router.get("")
def list_signals(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str | None = Query(default=None),
    strategy_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(SignalORM)
        if symbol:
            q = q.filter(SignalORM.symbol == symbol.strip().upper())
        if strategy_id:
            q = q.filter(SignalORM.strategy_id == strategy_id.strip())
        if status:
            q = q.filter(SignalORM.status == status.strip().upper())
        rows = q.order_by(SignalORM.ts_utc.desc()).limit(limit).all()
        items = [
            {
                "signal_id": r.signal_id,
                "strategy_id": r.strategy_id,
                "strategy_version": r.strategy_version,
                "symbol": r.symbol,
                "timeframe": r.timeframe,
                "ts_utc": r.ts_utc.isoformat(),
                "action": r.action,
                "status": r.status,
                "entry_price": r.entry_price,
                "stop_loss": r.stop_loss,
                "take_profit": r.take_profit,
                "confidence": r.confidence,
                "regime": r.regime,
                "reason": r.reason,
                "signal_fingerprint": r.signal_fingerprint,
                "metadata": r.metadata_json,
            }
            for r in rows
        ]
    return {"signals": items, "count": len(items)}


@router.post("/evaluate")
async def evaluate_signals(
    payload: EvaluateSignalsRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[Any, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    bars_by_symbol = {}
    for raw_sym in payload.symbols:
        try:
            canon = state.universe.get(raw_sym).canonical_symbol
        except UniverseValidationError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        loaded = state.core.load_bars(canon, payload.timeframe, limit=250)
        if loaded:
            bars_by_symbol[canon] = loaded
    if not bars_by_symbol:
        raise HTTPException(status_code=404, detail="No closed bars available to evaluate")

    step_res = state.core.process_bars(
        bars_by_symbol,
        timeframe=payload.timeframe,
        feed_state=DataFeedState.PAPER,
        run_ai=payload.run_ai,
    )
    out = step_res.model_dump(mode="json")
    await state.ws_hub.broadcast(
        "signals",
        "signals.evaluated",
        {"cycle_id": out["cycle_id"], "count": len(out["signals"])},
    )
    if out["executions"]:
        await state.ws_hub.broadcast(
            "orders",
            "orders.created",
            {"cycle_id": out["cycle_id"], "count": len(out["executions"])},
        )
    return out


@router.get("/arbitration")
def get_arbitration(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    arb = state.core._last_arbitration
    if arb is None:
        return {"arbitration": None, "note": "No arbitration batch evaluated yet"}
    return {"arbitration": arb.model_dump(mode="json")}
