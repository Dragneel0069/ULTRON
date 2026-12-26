"""Quantitative intelligence & 10-regime routes (/api/v1/intelligence)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import Timeframe, UserRole
from ultron_common.errors import UniverseValidationError
from ultron_intelligence import (
    MarketStructureConfig,
    analyze_market_structure,
    compute_forex_intelligence,
    compute_gold_intelligence,
    compute_indicator_snapshot,
)
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


@router.get("/indicators")
def get_indicators(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(default="XAUUSD"),
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=200, ge=20, le=1000),
) -> dict[str, Any]:
    try:
        canonical = state.universe.get(symbol).canonical_symbol
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    bars = state.core.load_bars(canonical, timeframe, limit=limit)
    if not bars:
        raise HTTPException(status_code=404, detail=f"No bars available for {canonical} {timeframe.value}")
    snap = compute_indicator_snapshot(bars)
    return snap.model_dump(mode="json")


@router.get("/structure")
def get_structure(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(default="XAUUSD"),
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=200, ge=20, le=1000),
    swing_radius: int = Query(default=2, ge=1, le=10),
    equal_hl_tolerance_atr: float = Query(default=0.25, gt=0.0, le=2.0),
    min_fvg_atr: float = Query(default=0.15, ge=0.0, le=2.0),
) -> dict[str, Any]:
    try:
        canonical = state.universe.get(symbol).canonical_symbol
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    bars = state.core.load_bars(canonical, timeframe, limit=limit)
    if not bars:
        raise HTTPException(status_code=404, detail=f"No bars available for {canonical} {timeframe.value}")
    cfg = MarketStructureConfig(
        swing_radius=swing_radius,
        equal_hl_tolerance_atr=equal_hl_tolerance_atr,
        min_fvg_atr=min_fvg_atr,
    )
    snap = analyze_market_structure(bars, config=cfg)
    return snap.model_dump(mode="json")


@router.get("/forex")
def get_forex_intel(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=120, ge=20, le=500),
) -> dict[str, Any]:
    bars_map = {}
    for sym in ("EURUSD", "GBPUSD", "USDJPY", "EURJPY", "AUDUSD"):
        loaded = state.core.load_bars(sym, timeframe, limit=limit)
        if loaded:
            bars_map[sym] = loaded
    if not bars_map:
        raise HTTPException(status_code=404, detail="No FX fixture bars available")
    as_of = max(b[-1].close_time_utc for b in bars_map.values())
    try:
        macro = state.core.calendar_adapter.fetch_macro_series(as_of_utc=as_of)
    except Exception:
        macro = []
    snap = compute_forex_intelligence(bars_map, as_of_utc=as_of, macro_points=macro)
    return snap.model_dump(mode="json")


@router.get("/gold")
def get_gold_intel(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=120, ge=20, le=500),
) -> dict[str, Any]:
    xau = state.core.load_bars("XAUUSD", timeframe, limit=limit)
    if not xau:
        raise HTTPException(status_code=404, detail="No XAUUSD bars available")
    fx_map = {}
    for sym in ("EURUSD", "GBPUSD", "USDJPY"):
        loaded = state.core.load_bars(sym, timeframe, limit=limit)
        if loaded:
            fx_map[sym] = loaded
    as_of = xau[-1].close_time_utc
    try:
        macro = state.core.calendar_adapter.fetch_macro_series(as_of_utc=as_of)
    except Exception:
        macro = []
    snap = compute_gold_intelligence(xau, fx_map, as_of_utc=as_of, macro_points=macro)
    return snap.model_dump(mode="json")


@router.get("/regime")
def get_regime(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str = Query(default="XAUUSD"),
    timeframe: Annotated[Timeframe, Query()] = Timeframe.H1,
    limit: int = Query(default=120, ge=10, le=500),
) -> dict[str, Any]:
    try:
        canonical = state.universe.get(symbol).canonical_symbol
    except UniverseValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    bars = state.core.load_bars(canonical, timeframe, limit=limit)
    if not bars:
        raise HTTPException(status_code=404, detail=f"No bars available for {canonical} {timeframe.value}")
    reg = state.core.regime_classifier.classify(bars)
    return reg.model_dump(mode="json")
