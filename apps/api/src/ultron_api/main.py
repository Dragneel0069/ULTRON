"""FastAPI application factory, CORS, rate-limiting, redaction, routers & WebSockets."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ultron_api.dependencies import AppState
from ultron_api.routes import ALL_API_ROUTERS
from ultron_api.ws import ws_router
from ultron_common import UltronError, UltronSettings, get_settings, redact_text
from ultron_core import CoreRuntime
from ultron_lab import LabRunner
from ultron_security import SlidingWindowRateLimiter, build_cors_config
from ultron_storage import StorageEngines


def create_app(
    *,
    settings: UltronSettings | None = None,
    storage: StorageEngines | None = None,
    core: CoreRuntime | None = None,
    lab: LabRunner | None = None,
    lab_use_subprocess: bool = True,
    rate_limit_max_requests: int = 180,
) -> FastAPI:
    """Construct the ULTRON FastAPI + WebSocket application."""
    cfg = settings or get_settings()
    owns_storage = storage is None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        st: AppState = application.state.ultron
        st.core.startup(install_signals=False)
        try:
            yield
        finally:
            st.core.shutdown(reason="api_lifespan_shutdown")
            if owns_storage:
                st.storage.dispose()

    application = FastAPI(
        title="ULTRON Quantitative Trading & Research API",
        version="0.1.0",
        description=(
            "Exclusive Forex & Gold dual-app API for ULTRON Core execution and ULTRON Lab research."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    state = AppState(
        settings=cfg,
        storage=storage,
        core=core,
        lab=lab,
        lab_use_subprocess=lab_use_subprocess,
    )
    if rate_limit_max_requests != 180:
        state.rate_limiter = SlidingWindowRateLimiter(
            max_requests=rate_limit_max_requests, window_seconds=60.0
        )
    application.state.ultron = state

    application.add_middleware(
        CORSMiddleware,
        **build_cors_config(cfg.parsed_cors_origins()),
    )

    @application.middleware("http")
    async def rate_limit_and_metrics_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        if path not in ("/api/v1/health/live", "/api/v1/health/ready", "/metrics"):
            client_ip = request.client.host if request.client else "unknown"
            if not state.rate_limiter.allow(client_ip):
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded; retry shortly"},
                )
        state.metrics.inc("api_requests_total", labels={"method": request.method, "path": path})
        return await call_next(request)

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        def _sanitize(obj: Any) -> Any:
            if isinstance(obj, float):
                return str(obj) if not math.isfinite(obj) else obj
            if isinstance(obj, dict):
                return {k: _sanitize(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [_sanitize(item) for item in obj]
            return obj

        sanitized_errors = _sanitize(exc.errors())
        encoded = jsonable_encoder(
            sanitized_errors,
            custom_encoder={float: lambda v: str(v) if not math.isfinite(v) else v},
        )
        return JSONResponse(status_code=422, content={"detail": _sanitize(encoded)})

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        safe_detail = redact_text(str(exc.detail)) if exc.detail is not None else "HTTP error"
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": safe_detail},
            headers=exc.headers,
        )

    @application.exception_handler(UltronError)
    async def ultron_error_handler(_request: Request, exc: UltronError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={
                "error_code": exc.code,
                "detail": redact_text(exc.message),
            },
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        state.metrics.inc("api_unhandled_errors_total")
        return JSONResponse(
            status_code=500,
            content={"detail": redact_text(f"Internal server error: {type(exc).__name__}")},
        )

    for router in ALL_API_ROUTERS:
        application.include_router(router)
    application.include_router(ws_router)

    @application.get("/", tags=["health"])
    def root_info() -> dict[str, str]:
        return {
            "service": "ultron-api",
            "version": "0.1.0",
            "operating_mode": state.mode_machine.current_mode.value,
            "docs_url": "/docs",
        }

    return application


app = create_app()
