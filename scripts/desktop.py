"""Browser-only local desktop entry point for the built ULTRON workspace."""

from pathlib import Path

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from scripts.launch_desktop import INSTALLATION_ID
from ultron_api.main import app
from ultron_common.enums import Timeframe
from ultron_common.schemas import Bar
from ultron_execution.mt5_bridge.demo_market import chart_history, market_watch
from ultron_execution.mt5_bridge.demo_terminal import terminal_choices
from ultron_intelligence import analyze_market_structure

DIST = Path(__file__).resolve().parents[1] / "apps" / "command-center" / "dist"
app.state.ultron.local_desktop_access = True


class LocalDesktopOnly:
    """Limit credential-free desktop access to local, same-origin clients."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            headers = Headers(scope=scope)
            client = scope.get("client")
            origin = headers.get("origin")
            expected_origin = f"http://{headers.get('host', '')}"
            # A normal browser link may navigate to the workspace from elsewhere.
            # Cross-site API requests and WebSocket connections remain blocked.
            root = scope.get("path", "").strip("/").split("/", 1)[0]
            workspace_navigation = (
                scope["type"] == "http"
                and scope.get("method") == "GET"
                and headers.get("sec-fetch-mode") == "navigate"
                and root not in {"api", "ws", "docs", "redoc", "metrics", "openapi.json"}
            )
            if (
                not client
                or client[0] not in {"127.0.0.1", "::1"}
                or (origin is not None and origin != expected_origin)
                or (headers.get("sec-fetch-site") == "cross-site" and not workspace_navigation)
            ):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    response = JSONResponse({"detail": "Local desktop access only"}, status_code=403)
                    await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(LocalDesktopOnly)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="desktop_assets")


@app.get("/desktop-ready", include_in_schema=False)
def desktop_ready() -> dict[str, str]:
    return {"service": "ultron-desktop", "installation_id": INSTALLATION_ID}


@app.get("/api/v1/desktop/mt5/market-watch", include_in_schema=False)
def desktop_market_watch(terminal_id: str | None = None) -> dict:
    return market_watch(terminal_id)


@app.get("/api/v1/desktop/mt5/terminals", include_in_schema=False)
def desktop_terminals() -> dict:
    return {"terminals": terminal_choices()}


@app.get("/api/v1/desktop/mt5/chart", include_in_schema=False)
def desktop_mt5_chart(
    symbol: str,
    timeframe: Timeframe = Timeframe.H1,
    count: int = Query(default=300, ge=20, le=1000),
    terminal_id: str | None = None,
    broker_symbol: str | None = None,
    connection_id: str | None = None,
) -> dict:
    data = chart_history(symbol, timeframe, count, terminal_id, broker_symbol, connection_id)
    bars = [Bar.model_validate(row) for row in data["bars"]]
    try:
        data["market_structure"] = analyze_market_structure(bars).model_dump(mode="json")
    except (ValueError, HTTPException):
        data["market_structure"] = None
    return data


@app.get("/", include_in_schema=False, response_model=None)
@app.get("/{path:path}", include_in_schema=False, response_model=None)
def frontend(request: Request) -> HTMLResponse | JSONResponse:
    root = request.url.path.strip("/").split("/", 1)[0]
    if root in {"api", "ws", "assets", "docs", "redoc", "metrics", "openapi.json"}:
        return JSONResponse({"detail": "Not found"}, status_code=404)
    html = (DIST / "index.html").read_text(encoding="utf-8")
    html = html.replace("</head>", '<meta name="ultron-local-desktop" content="true"></head>')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


# The API's standalone root remains available when launched without this module.
app.router.routes.insert(0, app.router.routes.pop())

