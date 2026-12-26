"""WebSocket connection hub for /ws/market, /ws/signals, /ws/orders, and /ws/system."""

from __future__ import annotations

import os
from collections import defaultdict
from threading import Lock
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ultron_common.enums import UserRole
from ultron_common.errors import AuthorizationError
from ultron_common.time_utils import now_utc
from ultron_security import has_role, verify_session_token
from ultron_storage import UserRoleORM, UserSessionORM

WS_CHANNELS: tuple[str, ...] = ("market", "signals", "orders", "system")

ws_router = APIRouter()


class WebSocketHub:
    """Manages channel-scoped WebSocket subscribers and monotonic `{type, seq, ts_utc, data}` envelopes."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._seq: dict[str, int] = defaultdict(int)
        self._lock = Lock()

    def build_envelope(
        self,
        channel: str,
        event_type: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            self._seq[channel] += 1
            seq = self._seq[channel]
        return {
            "type": event_type,
            "seq": seq,
            "ts_utc": now_utc().isoformat(),
            "data": data,
        }

    async def connect(self, channel: str, websocket: WebSocket) -> None:
        protocols = websocket.scope.get("subprotocols", [])
        await websocket.accept(subprotocol="ultron-auth" if "ultron-auth" in protocols else None)
        with self._lock:
            self._connections[channel].add(websocket)
        hello = self.build_envelope(
            channel,
            f"{channel}.connected",
            {"channel": channel, "status": "connected"},
        )
        await websocket.send_json(hello)

    def disconnect(self, channel: str, websocket: WebSocket) -> None:
        with self._lock:
            self._connections[channel].discard(websocket)

    async def broadcast(
        self,
        channel: str,
        event_type: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        envelope = self.build_envelope(channel, event_type, data)
        with self._lock:
            targets = list(self._connections.get(channel, ()))
        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(envelope)
            except Exception:
                stale.append(ws)
        if stale:
            with self._lock:
                for ws in stale:
                    self._connections[channel].discard(ws)
        return envelope

    def subscriber_counts(self) -> dict[str, int]:
        with self._lock:
            return {ch: len(self._connections.get(ch, ())) for ch in WS_CHANNELS}


def _extract_ws_token(websocket: WebSocket) -> str | None:
    auth_header = websocket.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok
    protocols = websocket.scope.get("subprotocols", [])
    if len(protocols) == 2 and protocols[0] == "ultron-auth":
        return str(protocols[1])
    cookie_tok = websocket.cookies.get("ultron_session")
    if cookie_tok:
        return cookie_tok.strip()
    query_tok = websocket.query_params.get("token")
    if query_tok:
        return query_tok.strip()
    return None


def _authenticate_ws(websocket: WebSocket) -> bool:
    state = websocket.app.state.ultron
    if state.local_desktop_access:
        return True
    token = _extract_ws_token(websocket)
    if not token:
        return (
            os.getenv("ULTRON_AUTH_BYPASS", "false").lower() == "true"
            and state.settings.ultron_env.lower() in ("development", "dev", "test")
        )
    try:
        claims = verify_session_token(token, secret_key=state.settings.jwt_secret)
    except AuthorizationError:
        return False
    if not has_role(claims.role, UserRole.VIEWER):
        return False
    with state.storage.core_session() as session:
        sess_row = session.get(UserSessionORM, claims.jti)
        if sess_row is None or sess_row.revoked or sess_row.expires_at_utc.replace(
            tzinfo=now_utc().tzinfo
        ) < now_utc():
            return False
        user_row = session.get(UserRoleORM, claims.sub)
        if user_row is None or not user_row.is_active:
            return False
    return True


async def _channel_loop(channel: str, websocket: WebSocket) -> None:
    if not _authenticate_ws(websocket):
        await websocket.close(code=1008)
        return
    hub: WebSocketHub = websocket.app.state.ultron.ws_hub
    await hub.connect(channel, websocket)
    try:
        while True:
            msg = await websocket.receive_text()
            ack = hub.build_envelope(
                channel,
                f"{channel}.ack",
                {"received": msg[:256]},
            )
            await websocket.send_json(ack)
    except WebSocketDisconnect:
        hub.disconnect(channel, websocket)
    except Exception:
        hub.disconnect(channel, websocket)


@ws_router.websocket("/ws/market")
async def ws_market(websocket: WebSocket) -> None:
    await _channel_loop("market", websocket)


@ws_router.websocket("/ws/signals")
async def ws_signals(websocket: WebSocket) -> None:
    await _channel_loop("signals", websocket)


@ws_router.websocket("/ws/orders")
async def ws_orders(websocket: WebSocket) -> None:
    await _channel_loop("orders", websocket)


@ws_router.websocket("/ws/system")
async def ws_system(websocket: WebSocket) -> None:
    await _channel_loop("system", websocket)
