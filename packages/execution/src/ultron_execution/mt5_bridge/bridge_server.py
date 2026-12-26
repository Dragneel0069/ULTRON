"""Windows FastAPI MT5 Bridge server with token + HMAC auth, 15s heartbeat TTL, and idempotency."""

import hmac
import os
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Any, Protocol
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request, status

from ultron_common.enums import AdapterStatus, OrderSide, OrderStatus, Timeframe
from ultron_common.time_utils import now_utc
from ultron_execution.mt5_bridge.protocol import (
    BRIDGE_HEARTBEAT_TTL_SECONDS,
    BridgeAccountResponse,
    BridgeBarsResponse,
    BridgeHeartbeatRequest,
    BridgeHeartbeatResponse,
    BridgeOrderRequest,
    BridgeOrderResponse,
    BridgePositionResponse,
    BridgePositionsResponse,
    BridgeSymbolResponse,
    verify_hmac_signature,
)


class MT5Backend(Protocol):
    """Protocol implemented by local Windows MetaTrader5 wrapper or test double."""

    def is_connected(self) -> bool: ...
    def account_info(self) -> BridgeAccountResponse: ...
    def symbol_info(self, symbol: str) -> BridgeSymbolResponse: ...
    def get_bars(self, symbol: str, timeframe: Timeframe, count: int) -> list[dict[str, Any]]: ...
    def submit_order(self, req: BridgeOrderRequest) -> BridgeOrderResponse: ...
    def get_order_by_client_id(self, client_order_id: str) -> BridgeOrderResponse | None: ...
    def cancel_order(self, order_id: str) -> BridgeOrderResponse: ...
    def positions(self) -> list[BridgePositionResponse]: ...


class UnconfiguredMT5Backend:
    """Fail-closed placeholder backend when Windows MetaTrader5 is disabled or unavailable."""

    def is_connected(self) -> bool:
        return False

    def account_info(self) -> BridgeAccountResponse:
        raise RuntimeError("MT5 backend not configured or terminal disconnected")

    def symbol_info(self, symbol: str) -> BridgeSymbolResponse:
        raise RuntimeError(f"MT5 backend offline; cannot read {symbol}")

    def get_bars(self, symbol: str, timeframe: Timeframe, count: int) -> list[dict[str, Any]]:
        raise RuntimeError(f"MT5 backend offline; cannot fetch bars for {symbol}")

    def submit_order(self, req: BridgeOrderRequest) -> BridgeOrderResponse:
        return BridgeOrderResponse(
            client_order_id=req.client_order_id,
            status=OrderStatus.BROKER_REJECTED,
            message="MT5 backend offline/unconfigured",
        )

    def get_order_by_client_id(self, client_order_id: str) -> BridgeOrderResponse | None:
        return None

    def cancel_order(self, order_id: str) -> BridgeOrderResponse:
        return BridgeOrderResponse(
            client_order_id=order_id,
            broker_order_id=order_id,
            status=OrderStatus.BROKER_REJECTED,
            message="MT5 backend offline/unconfigured",
        )

    def positions(self) -> list[BridgePositionResponse]:
        raise RuntimeError("MT5 backend offline; cannot query positions")


class LocalWindowsMT5Backend:
    """Thin wrapper around the Windows-only MetaTrader5 Python package."""

    def __init__(self) -> None:
        self._mt5: Any | None = None

    def _client(self) -> Any:
        if self._mt5 is not None:
            return self._mt5
        if os.getenv("ULTRON_MT5_ENABLE", "false").lower() != "true":
            raise RuntimeError("Set ULTRON_MT5_ENABLE=true on Windows to enable MT5 terminal access")
        import MetaTrader5 as mt5  # type: ignore[import-untyped]

        if not mt5.initialize():
            raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
        self._mt5 = mt5
        return mt5

    def is_connected(self) -> bool:
        try:
            mt5 = self._client()
            term = mt5.terminal_info()
            return bool(term is not None and getattr(term, "connected", False))
        except Exception:
            return False

    def account_info(self) -> BridgeAccountResponse:
        mt5 = self._client()
        acct = mt5.account_info()
        if acct is None:
            raise RuntimeError("MT5 account_info() returned None")
        return BridgeAccountResponse(
            account_id=str(acct.login),
            server=str(acct.server),
            currency=str(acct.currency),
            balance=float(acct.balance),
            equity=float(acct.equity),
            margin_used=float(acct.margin),
            free_margin=float(acct.margin_free),
            leverage=float(acct.leverage),
            trade_allowed=bool(acct.trade_allowed),
            updated_at_utc=now_utc(),
        )

    def symbol_info(self, symbol: str) -> BridgeSymbolResponse:
        mt5 = self._client()
        mt5.symbol_select(symbol, True)
        info = mt5.symbol_info(symbol)
        tick = mt5.symbol_info_tick(symbol)
        if info is None or tick is None:
            raise RuntimeError(f"Symbol {symbol} unavailable in MT5")
        return BridgeSymbolResponse(
            symbol=symbol,
            bid=float(tick.bid),
            ask=float(tick.ask),
            digits=int(info.digits),
            point=float(info.point),
            volume_min=float(info.volume_min),
            volume_max=float(info.volume_max),
            volume_step=float(info.volume_step),
            contract_size=float(info.trade_contract_size),
            quote_time_utc=datetime.fromtimestamp(int(tick.time), tz=UTC),
        )

    def get_bars(self, symbol: str, timeframe: Timeframe, count: int) -> list[dict[str, Any]]:
        mt5 = self._client()
        tf_map = {
            Timeframe.M1: "TIMEFRAME_M1",
            Timeframe.M5: "TIMEFRAME_M5",
            Timeframe.M15: "TIMEFRAME_M15",
            Timeframe.M30: "TIMEFRAME_M30",
            Timeframe.H1: "TIMEFRAME_H1",
            Timeframe.H4: "TIMEFRAME_H4",
            Timeframe.D1: "TIMEFRAME_D1",
            Timeframe.W1: "TIMEFRAME_W1",
            Timeframe.MN1: "TIMEFRAME_MN1",
        }
        attr = tf_map.get(timeframe)
        if attr is None:
            raise ValueError(f"Unsupported MT5 timeframe: {timeframe}")
        mt5.symbol_select(symbol, True)
        rates = mt5.copy_rates_from_pos(symbol, getattr(mt5, attr), 0, int(count))
        if rates is None:
            raise RuntimeError(f"MT5 copy_rates_from_pos failed: {mt5.last_error()}")
        return [
            {
                "open_time_utc": datetime.fromtimestamp(int(r["time"]), tz=UTC).isoformat(),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r["tick_volume"]),
            }
            for r in rates
        ]

    def submit_order(self, req: BridgeOrderRequest) -> BridgeOrderResponse:
        mt5 = self._client()
        info = mt5.symbol_info(req.symbol)
        tick = mt5.symbol_info_tick(req.symbol)
        if info is None or tick is None:
            return BridgeOrderResponse(
                client_order_id=req.client_order_id,
                status=OrderStatus.BROKER_REJECTED,
                message=f"Symbol {req.symbol} unavailable",
            )
        is_buy = req.side == OrderSide.BUY
        price = req.price if req.price is not None else (float(tick.ask) if is_buy else float(tick.bid))
        payload = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": req.symbol,
            "volume": float(req.lots),
            "type": mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL,
            "price": float(price),
            "sl": float(req.stop_loss),
            "deviation": int(req.deviation_points),
            "comment": req.client_order_id[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        if req.take_profit is not None:
            payload["tp"] = float(req.take_profit)
        res = mt5.order_send(payload)
        if res is None:
            return BridgeOrderResponse(
                client_order_id=req.client_order_id,
                status=OrderStatus.UNKNOWN_OUTCOME,
                message="MT5 order_send returned None",
            )
        oid = str(res.order) if getattr(res, "order", 0) else None
        if res.retcode in (mt5.TRADE_RETCODE_DONE, 10008, 10009):
            return BridgeOrderResponse(
                client_order_id=req.client_order_id,
                broker_order_id=oid,
                status=OrderStatus.FILLED,
                filled_lots=float(getattr(res, "volume", req.lots)),
                avg_fill_price=float(getattr(res, "price", price)),
                broker_deal_id=str(getattr(res, "deal", "")) or None,
                message="MT5 filled",
            )
        return BridgeOrderResponse(
            client_order_id=req.client_order_id,
            broker_order_id=oid,
            status=OrderStatus.BROKER_REJECTED,
            message=f"MT5 retcode={res.retcode}",
        )

    def get_order_by_client_id(self, client_order_id: str) -> BridgeOrderResponse | None:
        mt5 = self._client()
        comment_key = client_order_id[:31]
        orders = mt5.orders_get() or ()
        for o in orders:
            if getattr(o, "comment", "") == comment_key:
                return BridgeOrderResponse(
                    client_order_id=client_order_id,
                    broker_order_id=str(o.ticket),
                    status=OrderStatus.SUBMITTED,
                    message="Found active MT5 order",
                )

        date_to = datetime.now(UTC) + timedelta(minutes=5)
        date_from = date_to - timedelta(days=30)
        hist_orders_fn = getattr(mt5, "history_orders_get", None)
        hist_deals_fn = getattr(mt5, "history_deals_get", None)
        hist_orders: Any = ()
        if callable(hist_orders_fn):
            try:
                hist_orders = hist_orders_fn(date_from, date_to) or ()
            except TypeError:
                hist_orders = hist_orders_fn() or ()
        hist_deals: Any = ()
        if callable(hist_deals_fn):
            try:
                hist_deals = hist_deals_fn(date_from, date_to) or ()
            except TypeError:
                hist_deals = hist_deals_fn() or ()

        deals_by_order: dict[str, list[Any]] = {}
        matching_comment_deals: list[Any] = []
        for d in hist_deals:
            oid_key = str(getattr(d, "order", ""))
            if oid_key:
                deals_by_order.setdefault(oid_key, []).append(d)
            if getattr(d, "comment", "") == comment_key:
                matching_comment_deals.append(d)

        state_filled = getattr(mt5, "ORDER_STATE_FILLED", 4)
        state_partial = getattr(mt5, "ORDER_STATE_PARTIAL", 3)
        state_canceled = getattr(mt5, "ORDER_STATE_CANCELED", 2)
        state_expired = getattr(mt5, "ORDER_STATE_EXPIRED", 6)
        state_rejected = getattr(mt5, "ORDER_STATE_REJECTED", 5)

        for o in hist_orders:
            if getattr(o, "comment", "") != comment_key:
                continue
            oid = str(o.ticket)
            o_deals = deals_by_order.get(oid, [])
            filled_lots = sum(float(getattr(d, "volume", 0.0)) for d in o_deals)
            avg_px: float | None = None
            if filled_lots > 0:
                weighted = sum(
                    float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0))
                    for d in o_deals
                )
                avg_px = weighted / filled_lots
            comm = sum(float(getattr(d, "commission", 0.0)) for d in o_deals)
            deal_id = str(getattr(o_deals[-1], "ticket", "")) or None if o_deals else None

            o_state = getattr(o, "state", None)
            if o_state == state_filled or (filled_lots > 0 and o_state != state_partial):
                status_val = OrderStatus.FILLED
            elif o_state == state_partial:
                status_val = OrderStatus.PARTIALLY_FILLED
            elif o_state == state_canceled:
                status_val = OrderStatus.CANCELLED
            elif o_state == state_expired:
                status_val = OrderStatus.EXPIRED
            elif o_state == state_rejected:
                status_val = OrderStatus.BROKER_REJECTED
            else:
                status_val = OrderStatus.UNKNOWN_OUTCOME

            return BridgeOrderResponse(
                client_order_id=client_order_id,
                broker_order_id=oid,
                status=status_val,
                filled_lots=filled_lots,
                avg_fill_price=avg_px,
                commission_acct=comm,
                broker_deal_id=deal_id,
                message=f"Found historical MT5 order state={o_state}",
            )

        if matching_comment_deals:
            filled_lots = sum(float(getattr(d, "volume", 0.0)) for d in matching_comment_deals)
            avg_px = (
                sum(
                    float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0))
                    for d in matching_comment_deals
                )
                / filled_lots
                if filled_lots > 0
                else None
            )
            comm = sum(float(getattr(d, "commission", 0.0)) for d in matching_comment_deals)
            last_deal = matching_comment_deals[-1]
            return BridgeOrderResponse(
                client_order_id=client_order_id,
                broker_order_id=str(getattr(last_deal, "order", "")) or None,
                status=OrderStatus.FILLED,
                filled_lots=filled_lots,
                avg_fill_price=avg_px,
                commission_acct=comm,
                broker_deal_id=str(getattr(last_deal, "ticket", "")) or None,
                message="Found historical MT5 deal",
            )
        return None

    def positions(self) -> list[BridgePositionResponse]:
        mt5 = self._client()
        rows = mt5.positions_get()
        if rows is None:
            raise RuntimeError(f"MT5 positions_get() failed: {mt5.last_error()}")
        acct_id = ""
        try:
            acct = mt5.account_info()
            if acct is not None:
                acct_id = str(acct.login)
        except Exception:
            acct_id = ""
        out: list[BridgePositionResponse] = []
        for p in rows:
            opened_ts = getattr(p, "time", None)
            opened_dt = (
                datetime.fromtimestamp(int(opened_ts), tz=UTC)
                if opened_ts is not None
                else now_utc()
            )
            out.append(
                BridgePositionResponse(
                    position_id=str(p.ticket),
                    account_id=acct_id or "mt5",
                    strategy_id=str(getattr(p, "comment", "") or "mt5"),
                    symbol=str(p.symbol),
                    side=OrderSide.BUY if getattr(p, "type", 0) == 0 else OrderSide.SELL,
                    lots=float(p.volume),
                    entry_price=float(p.price_open),
                    current_price=float(p.price_current),
                    stop_loss=float(p.sl) if getattr(p, "sl", 0.0) else None,
                    take_profit=float(p.tp) if getattr(p, "tp", 0.0) else None,
                    unrealized_pnl_acct=float(getattr(p, "profit", 0.0)),
                    swap_acct=float(getattr(p, "swap", 0.0)),
                    commission_acct=float(getattr(p, "commission", 0.0)),
                    opened_at_utc=opened_dt,
                )
            )
        return out

    def cancel_order(self, order_id: str) -> BridgeOrderResponse:
        mt5 = self._client()
        res = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": int(order_id)})
        ok = res is not None and res.retcode == mt5.TRADE_RETCODE_DONE
        return BridgeOrderResponse(
            client_order_id=order_id,
            broker_order_id=order_id,
            status=OrderStatus.CANCELLED if ok else OrderStatus.UNKNOWN_OUTCOME,
            message="Cancelled" if ok else "MT5 cancel uncertain",
        )


class MT5BridgeService:
    """Stateful bridge coordinator managing auth, 15s heartbeat TTL, and idempotency."""

    def __init__(
        self,
        *,
        bridge_token: str | None = None,
        hmac_secret: str | None = None,
        backend: MT5Backend | None = None,
        heartbeat_ttl_seconds: float = BRIDGE_HEARTBEAT_TTL_SECONDS,
        max_idempotency_entries: int = 4096,
    ) -> None:
        self._bridge_token = bridge_token if bridge_token is not None else os.getenv("MT5_BRIDGE_TOKEN", "")
        self._hmac_secret = hmac_secret if hmac_secret is not None else os.getenv("MT5_BRIDGE_HMAC_SECRET", "")
        self._backend: MT5Backend = backend or (
            LocalWindowsMT5Backend()
            if os.getenv("ULTRON_MT5_ENABLE", "false").lower() == "true"
            else UnconfiguredMT5Backend()
        )
        self._ttl = heartbeat_ttl_seconds
        self._max_idempotency_entries = max(1, max_idempotency_entries)
        self._lock = RLock()
        self._last_heartbeat_utc: datetime | None = None
        self._idempotency_cache: OrderedDict[str, BridgeOrderResponse] = OrderedDict()

    def _cache_idempotency(self, client_order_id: str, resp: BridgeOrderResponse) -> None:
        if client_order_id in self._idempotency_cache:
            self._idempotency_cache[client_order_id] = resp
            self._idempotency_cache.move_to_end(client_order_id)
            return
        while len(self._idempotency_cache) >= self._max_idempotency_entries:
            self._idempotency_cache.popitem(last=False)
        self._idempotency_cache[client_order_id] = resp

    def verify_auth(
        self,
        *,
        token: str | None,
        timestamp_iso: str | None,
        signature: str | None,
        method: str,
        path: str,
        body_bytes: bytes,
    ) -> None:
        if not self._bridge_token or not self._hmac_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Bridge credentials not configured",
            )
        if not token or not hmac.compare_digest(token, self._bridge_token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid X-Bridge-Token")
        ok, reason = verify_hmac_signature(
            secret=self._hmac_secret,
            method=method,
            path=path,
            timestamp_iso=timestamp_iso or "",
            signature=signature or "",
            body_bytes=body_bytes,
        )
        if not ok:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=reason)

    def heartbeat_fresh(self, now: datetime | None = None) -> bool:
        with self._lock:
            if self._last_heartbeat_utc is None:
                return False
            ref = now or now_utc()
            return (ref - self._last_heartbeat_utc).total_seconds() <= self._ttl

    def record_heartbeat(self, req: BridgeHeartbeatRequest) -> BridgeHeartbeatResponse:
        ts = now_utc()
        with self._lock:
            self._last_heartbeat_utc = ts
        connected = self._backend.is_connected()
        acct_id = ""
        if connected:
            try:
                acct_id = self._backend.account_info().account_id
            except Exception:
                connected = False
        return BridgeHeartbeatResponse(
            status=AdapterStatus.ONLINE if connected else AdapterStatus.OFFLINE,
            server_time_utc=ts,
            ttl_seconds=self._ttl,
            terminal_connected=connected,
            account_id=acct_id,
            message="Heartbeat accepted" if connected else "MT5 terminal disconnected/unconfigured",
        )

    def submit_order_idempotent(self, req: BridgeOrderRequest) -> BridgeOrderResponse:
        with self._lock:
            if req.client_order_id in self._idempotency_cache:
                self._idempotency_cache.move_to_end(req.client_order_id)
                return self._idempotency_cache[req.client_order_id]
        existing = self._backend.get_order_by_client_id(req.client_order_id)
        if existing is not None:
            with self._lock:
                self._cache_idempotency(req.client_order_id, existing)
            return existing
        resp = self._backend.submit_order(req)
        with self._lock:
            self._cache_idempotency(req.client_order_id, resp)
        return resp

    def lookup_order(self, client_order_id: str) -> BridgeOrderResponse | None:
        with self._lock:
            cached = self._idempotency_cache.get(client_order_id)
            if cached is not None:
                self._idempotency_cache.move_to_end(client_order_id)
        if cached is not None:
            return cached
        return self._backend.get_order_by_client_id(client_order_id)


def create_bridge_app(service: MT5BridgeService | None = None) -> FastAPI:
    """Build the standalone Windows FastAPI MT5 Bridge app."""
    svc = service or MT5BridgeService()
    app = FastAPI(title="ULTRON Windows MT5 Bridge", version="1.0.0")
    router = APIRouter(prefix="/bridge/v1", tags=["mt5_bridge"])

    async def _authorize(
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> None:
        body = await request.body()
        svc.verify_auth(
            token=x_bridge_token,
            timestamp_iso=x_bridge_timestamp,
            signature=x_bridge_signature,
            method=request.method,
            path=request.url.path,
            body_bytes=body,
        )

    @router.post("/heartbeat", response_model=BridgeHeartbeatResponse)
    async def heartbeat(
        request: Request,
        payload: BridgeHeartbeatRequest,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeHeartbeatResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        return svc.record_heartbeat(payload)

    @router.get("/account", response_model=BridgeAccountResponse)
    async def get_account(
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeAccountResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        try:
            return svc._backend.account_info()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/symbol/{sym}", response_model=BridgeSymbolResponse)
    async def get_symbol(
        sym: str,
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeSymbolResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        try:
            return svc._backend.symbol_info(sym)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/bars", response_model=BridgeBarsResponse)
    async def get_bars(
        symbol: str,
        timeframe: Timeframe,
        request: Request,
        count: int = 200,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeBarsResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        try:
            bars = svc._backend.get_bars(symbol, timeframe, count)
            return BridgeBarsResponse(symbol=symbol, timeframe=timeframe, bars=bars)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/orders", response_model=BridgeOrderResponse)
    async def submit_order(
        request: Request,
        payload: BridgeOrderRequest,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeOrderResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        if not svc.heartbeat_fresh():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Bridge heartbeat expired (>{svc._ttl}s TTL)",
            )
        return svc.submit_order_idempotent(payload)

    @router.get("/orders/{client_order_id}", response_model=BridgeOrderResponse)
    async def get_order(
        client_order_id: str,
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeOrderResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        found = svc.lookup_order(client_order_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"Order {client_order_id} not found")
        return found

    @router.delete("/orders/{order_id}", response_model=BridgeOrderResponse)
    async def cancel_order(
        order_id: str,
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgeOrderResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        return svc._backend.cancel_order(order_id)

    @router.get("/positions", response_model=BridgePositionsResponse)
    async def get_positions(
        request: Request,
        x_bridge_token: str | None = Header(default=None),
        x_bridge_timestamp: str | None = Header(default=None),
        x_bridge_signature: str | None = Header(default=None),
    ) -> BridgePositionsResponse:
        await _authorize(request, x_bridge_token, x_bridge_timestamp, x_bridge_signature)
        try:
            return BridgePositionsResponse(positions=svc._backend.positions())
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    app.include_router(router)
    app.state.bridge_service = svc
    app.state.instance_id = str(uuid4())
    return app
