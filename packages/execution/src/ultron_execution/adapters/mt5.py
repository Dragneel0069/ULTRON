"""Isolated MetaTrader 5 BrokerAdapter (direct Windows MT5 or authenticated Windows MT5 Bridge)."""

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ultron_common.enums import AdapterStatus, OperatingMode, OrderSide, OrderStatus, OrderType
from ultron_common.redaction import redact_text
from ultron_common.schemas import BrokerHealthState, OrderRequest, PositionRecord
from ultron_common.time_utils import now_utc
from ultron_execution.brokers import (
    BrokerAccountSnapshot,
    BrokerAdapter,
    BrokerCapabilities,
    BrokerOrderResponse,
)
from ultron_execution.mt5_bridge.protocol import (
    BRIDGE_HEARTBEAT_TTL_SECONDS,
    BridgeAccountResponse,
    BridgeHeartbeatRequest,
    BridgeOrderRequest,
    BridgeOrderResponse,
    BridgePositionsResponse,
    compute_hmac_signature,
)
from ultron_universe import UniverseRegistry, default_universe

BridgeHttpFn = Callable[[str, str, dict[str, str], bytes], tuple[int, dict[str, Any]]]


def _default_bridge_http(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes,
) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        url,
        data=body if body else None,
        headers=headers,
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (dict(json.loads(raw)) if raw else {})
    except urllib.error.HTTPError as exc:
        detail = redact_text(exc.read().decode("utf-8", errors="replace"))
        raise RuntimeError(f"MT5 Bridge HTTP {exc.code}: {detail}") from exc


class MT5BrokerAdapter(BrokerAdapter):
    """MT5 BrokerAdapter supporting local Windows MetaTrader5 or HMAC-authenticated MT5 Bridge."""

    def __init__(
        self,
        *,
        bridge_url: str | None = None,
        bridge_token: str | None = None,
        bridge_hmac_secret: str | None = None,
        direct_enabled: bool | None = None,
        mt5_login: str | None = None,
        mt5_server: str | None = None,
        mt5_client: Any | None = None,
        bridge_http: BridgeHttpFn | None = None,
        universe: UniverseRegistry | None = None,
    ) -> None:
        self._bridge_url = (bridge_url if bridge_url is not None else os.getenv("MT5_BRIDGE_URL", "")).rstrip("/")
        self._bridge_token = bridge_token if bridge_token is not None else os.getenv("MT5_BRIDGE_TOKEN", "")
        self._bridge_secret = (
            bridge_hmac_secret
            if bridge_hmac_secret is not None
            else os.getenv("MT5_BRIDGE_HMAC_SECRET", "")
        )
        self._direct_enabled = (
            direct_enabled
            if direct_enabled is not None
            else (os.getenv("ULTRON_MT5_ENABLE", "false").lower() == "true")
        )
        self._mt5_login = mt5_login if mt5_login is not None else os.getenv("MT5_LOGIN", "")
        self._mt5_server = mt5_server if mt5_server is not None else os.getenv("MT5_SERVER", "")
        self._mt5 = mt5_client
        self._bridge_http = bridge_http or _default_bridge_http
        self._universe = universe or default_universe()
        self._last_heartbeat_utc: datetime | None = None

    @property
    def adapter_id(self) -> str:
        return "mt5"

    def _bridge_configured(self) -> bool:
        return bool(self._bridge_url and self._bridge_token and self._bridge_secret)

    def _direct_configured(self) -> bool:
        if self._mt5 is not None:
            return True
        return bool(self._direct_enabled and self._mt5_login and self._mt5_server)

    def _mode(self) -> str:
        if self._bridge_configured():
            return "bridge"
        if self._direct_configured():
            return "direct"
        return "unconfigured"

    def capabilities(self) -> BrokerCapabilities:
        mode = self._mode()
        if mode == "unconfigured":
            return BrokerCapabilities(
                adapter_id=self.adapter_id,
                is_live=True,
                supports_market_orders=True,
                supports_limit_orders=True,
                supports_stop_orders=True,
                supports_partial_fills=True,
                requires_credentials=True,
                status=AdapterStatus.BLOCKED,
                reason="MT5 unconfigured: set ULTRON_MT5_ENABLE=true (+ MT5_LOGIN/MT5_SERVER) or MT5_BRIDGE_URL/TOKEN/HMAC_SECRET",
            )
        return BrokerCapabilities(
            adapter_id=self.adapter_id,
            is_live=True,
            supports_market_orders=True,
            supports_limit_orders=True,
            supports_stop_orders=True,
            supports_partial_fills=True,
            requires_credentials=True,
            status=AdapterStatus.ONLINE,
            reason=f"MT5 mode={mode}",
        )

    def _direct_client(self) -> Any:
        if self._mt5 is not None:
            return self._mt5
        if not self._direct_configured():
            raise RuntimeError("Direct MT5 is disabled or unconfigured")
        import MetaTrader5 as mt5  # type: ignore[import-untyped]

        if not mt5.initialize():
            raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")
        self._mt5 = mt5
        return mt5

    def _call_bridge(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else b""
        ts_iso = now_utc().isoformat()
        sig = compute_hmac_signature(
            secret=self._bridge_secret,
            method=method,
            path=path,
            timestamp_iso=ts_iso,
            body_bytes=body_bytes,
        )
        headers = {
            "Content-Type": "application/json",
            "X-Bridge-Token": self._bridge_token,
            "X-Bridge-Timestamp": ts_iso,
            "X-Bridge-Signature": sig,
        }
        _, data = self._bridge_http(method, f"{self._bridge_url}{path}", headers, body_bytes)
        return data

    def send_bridge_heartbeat(self) -> BrokerHealthState:
        if not self._bridge_configured():
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=False,
                status=AdapterStatus.BLOCKED,
                message="MT5 bridge not configured",
            )
        req = BridgeHeartbeatRequest()
        raw = self._call_bridge("POST", "/bridge/v1/heartbeat", req.model_dump(mode="json"))
        self._last_heartbeat_utc = now_utc()
        term_ok = bool(raw.get("terminal_connected", False))
        return BrokerHealthState(
            adapter_id=self.adapter_id,
            connected=term_ok,
            status=AdapterStatus.ONLINE if term_ok else AdapterStatus.OFFLINE,
            last_heartbeat_utc=self._last_heartbeat_utc,
            account_id=str(raw.get("account_id", "")),
            message=str(raw.get("message", "")),
        )

    def _bridge_heartbeat_fresh(self) -> bool:
        if self._last_heartbeat_utc is None:
            return False
        return (now_utc() - self._last_heartbeat_utc).total_seconds() <= BRIDGE_HEARTBEAT_TTL_SECONDS

    def submit_order(
        self,
        order: OrderRequest,
        idempotency_key: str,
        *,
        approved_lots: float | None = None,
    ) -> BrokerOrderResponse:
        mode = self._mode()
        if mode == "unconfigured":
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                status=OrderStatus.BROKER_REJECTED,
                message="MT5 adapter offline/unconfigured",
            )

        spec = self._universe.get(order.symbol)
        broker_sym = spec.broker_symbol("mt5")
        lots = spec.normalize_lot(
            approved_lots if approved_lots is not None else (order.requested_lots or spec.min_lot)
        )

        if mode == "bridge":
            if not self._bridge_heartbeat_fresh():
                hb = self.send_bridge_heartbeat()
                if not hb.connected:
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message=f"MT5 bridge offline: {hb.message}",
                    )
            req = BridgeOrderRequest(
                client_order_id=idempotency_key,
                symbol=broker_sym,
                side=order.side,
                order_type=order.order_type,
                lots=lots,
                price=order.entry_price,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                comment=order.comment,
            )
            try:
                raw = self._call_bridge("POST", "/bridge/v1/orders", req.model_dump(mode="json"))
                parsed = BridgeOrderResponse(**raw)
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    broker_order_id=parsed.broker_order_id,
                    status=parsed.status,
                    filled_lots=parsed.filled_lots,
                    avg_fill_price=parsed.avg_fill_price,
                    commission_acct=parsed.commission_acct,
                    broker_deal_id=parsed.broker_deal_id,
                    message=parsed.message,
                    raw_metadata=parsed.raw_metadata,
                )
            except Exception as exc:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.UNKNOWN_OUTCOME,
                    message=f"MT5 bridge error: {redact_text(str(exc))}",
                )

        # Direct Windows MetaTrader5 execution
        try:
            mt = self._direct_client()
            tick = mt.symbol_info_tick(broker_sym)
            if tick is None:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"MT5 tick unavailable for {broker_sym}",
                )
            is_buy = order.side == OrderSide.BUY
            px = order.entry_price or (float(tick.ask) if is_buy else float(tick.bid))
            kind = (
                (mt.ORDER_TYPE_BUY if is_buy else mt.ORDER_TYPE_SELL)
                if order.order_type == OrderType.MARKET
                else (mt.ORDER_TYPE_BUY_LIMIT if is_buy else mt.ORDER_TYPE_SELL_LIMIT)
            )
            payload: dict[str, Any] = {
                "action": mt.TRADE_ACTION_DEAL if order.order_type == OrderType.MARKET else mt.TRADE_ACTION_PENDING,
                "symbol": broker_sym,
                "volume": float(lots),
                "type": kind,
                "price": float(px),
                "sl": float(order.stop_loss),
                "deviation": 20,
                "comment": idempotency_key[:31],
                "type_time": mt.ORDER_TIME_GTC,
                "type_filling": mt.ORDER_FILLING_IOC,
            }
            if order.take_profit is not None:
                payload["tp"] = float(order.take_profit)
            res = mt.order_send(payload)
            if res is None:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.UNKNOWN_OUTCOME,
                    message="MT5 order_send returned None",
                )
            oid = str(res.order) if getattr(res, "order", 0) else None
            if res.retcode in (getattr(mt, "TRADE_RETCODE_DONE", 10009), 10008, 10009):
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    broker_order_id=oid,
                    status=OrderStatus.FILLED,
                    filled_lots=float(getattr(res, "volume", lots)),
                    avg_fill_price=float(getattr(res, "price", px)),
                    broker_deal_id=str(getattr(res, "deal", "")) or None,
                    message="MT5 filled",
                )
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=oid,
                status=OrderStatus.BROKER_REJECTED,
                message=f"MT5 retcode={res.retcode}",
            )
        except Exception as exc:
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                status=OrderStatus.UNKNOWN_OUTCOME,
                message=f"MT5 direct error: {redact_text(str(exc))}",
            )

    def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        mode = self._mode()
        if mode == "unconfigured":
            return BrokerOrderResponse(
                client_order_id=order_id,
                broker_order_id=order_id,
                status=OrderStatus.BROKER_REJECTED,
                message="MT5 unconfigured",
            )
        if mode == "bridge":
            raw = self._call_bridge("DELETE", f"/bridge/v1/orders/{order_id}", None)
            parsed = BridgeOrderResponse(**raw)
            return BrokerOrderResponse(
                client_order_id=parsed.client_order_id,
                broker_order_id=parsed.broker_order_id,
                status=parsed.status,
                message=parsed.message,
            )
        mt = self._direct_client()
        res = mt.order_send({"action": mt.TRADE_ACTION_REMOVE, "order": int(order_id)})
        ok = res is not None and res.retcode == getattr(mt, "TRADE_RETCODE_DONE", 10009)
        return BrokerOrderResponse(
            client_order_id=order_id,
            broker_order_id=order_id,
            status=OrderStatus.CANCELLED if ok else OrderStatus.UNKNOWN_OUTCOME,
            message="Cancelled" if ok else "MT5 cancel uncertain",
        )

    def get_order_by_client_id(self, client_order_id: str) -> BrokerOrderResponse | None:
        mode = self._mode()
        if mode == "unconfigured":
            return None
        if mode == "bridge":
            try:
                raw = self._call_bridge("GET", f"/bridge/v1/orders/{client_order_id}", None)
                parsed = BridgeOrderResponse(**raw)
                return BrokerOrderResponse(
                    client_order_id=parsed.client_order_id,
                    broker_order_id=parsed.broker_order_id,
                    status=parsed.status,
                    filled_lots=parsed.filled_lots,
                    avg_fill_price=parsed.avg_fill_price,
                    message=parsed.message,
                )
            except RuntimeError as exc:
                if "HTTP 404" in str(exc):
                    return None
                raise
        mt = self._direct_client()
        comment_key = client_order_id[:31]
        for o in mt.orders_get() or ():
            if getattr(o, "comment", "") == comment_key:
                return BrokerOrderResponse(
                    client_order_id=client_order_id,
                    broker_order_id=str(o.ticket),
                    status=OrderStatus.SUBMITTED,
                    message="Active MT5 order",
                )

        date_to = datetime.now(UTC) + timedelta(minutes=5)
        date_from = date_to - timedelta(days=30)
        hist_orders_fn = getattr(mt, "history_orders_get", None)
        hist_deals_fn = getattr(mt, "history_deals_get", None)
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

        state_filled = getattr(mt, "ORDER_STATE_FILLED", 4)
        state_partial = getattr(mt, "ORDER_STATE_PARTIAL", 3)
        state_canceled = getattr(mt, "ORDER_STATE_CANCELED", 2)
        state_expired = getattr(mt, "ORDER_STATE_EXPIRED", 6)
        state_rejected = getattr(mt, "ORDER_STATE_REJECTED", 5)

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

            return BrokerOrderResponse(
                client_order_id=client_order_id,
                broker_order_id=oid,
                status=status_val,
                filled_lots=filled_lots,
                avg_fill_price=avg_px,
                commission_acct=comm,
                broker_deal_id=deal_id,
                message=f"Historical MT5 order state={o_state}",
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
            return BrokerOrderResponse(
                client_order_id=client_order_id,
                broker_order_id=str(getattr(last_deal, "order", "")) or None,
                status=OrderStatus.FILLED,
                filled_lots=filled_lots,
                avg_fill_price=avg_px,
                commission_acct=comm,
                broker_deal_id=str(getattr(last_deal, "ticket", "")) or None,
                message="Historical MT5 deal",
            )
        return None

    def get_positions(self) -> list[PositionRecord]:
        mode = self._mode()
        if mode == "bridge":
            raw = self._call_bridge("GET", "/bridge/v1/positions", None)
            parsed = BridgePositionsResponse(**raw)
            out: list[PositionRecord] = []
            for p in parsed.positions:
                try:
                    canon_sym = self._universe.get(p.symbol).canonical_symbol
                except Exception:
                    canon_sym = p.symbol.strip().upper()
                out.append(
                    PositionRecord(
                        position_id=p.position_id,
                        account_id=p.account_id,
                        strategy_id=p.strategy_id,
                        symbol=canon_sym,
                        side=p.side,
                        lots=p.lots,
                        entry_price=p.entry_price,
                        current_price=p.current_price,
                        stop_loss=p.stop_loss,
                        take_profit=p.take_profit,
                        unrealized_pnl_acct=p.unrealized_pnl_acct,
                        swap_acct=p.swap_acct,
                        commission_acct=p.commission_acct,
                        opened_at_utc=p.opened_at_utc,
                    )
                )
            return out
        if mode != "direct":
            return []
        mt = self._direct_client()
        rows = mt.positions_get()
        if rows is None:
            raise RuntimeError(f"MT5 positions_get() failed: {mt.last_error()}")
        return [
            PositionRecord(
                position_id=str(p.ticket),
                account_id=self._mt5_login or "mt5",
                strategy_id="mt5",
                symbol=str(p.symbol),
                side=OrderSide.BUY if p.type == 0 else OrderSide.SELL,
                lots=float(p.volume),
                entry_price=float(p.price_open),
                current_price=float(p.price_current),
                stop_loss=float(p.sl) if p.sl else None,
                take_profit=float(p.tp) if p.tp else None,
                unrealized_pnl_acct=float(p.profit),
                swap_acct=float(getattr(p, "swap", 0.0)),
                opened_at_utc=now_utc(),
            )
            for p in rows
        ]

    def get_account(self) -> BrokerAccountSnapshot:
        mode = self._mode()
        if mode == "bridge":
            raw = self._call_bridge("GET", "/bridge/v1/account", None)
            acct = BridgeAccountResponse(**raw)
            return BrokerAccountSnapshot(
                account_id=acct.account_id,
                adapter_id=self.adapter_id,
                operating_mode=OperatingMode.LIVE_AUTOMATIC,
                account_currency=acct.currency,
                initial_balance=max(acct.balance, 1.0),
                balance=acct.balance,
                equity=acct.equity,
                margin_used=acct.margin_used,
                free_margin=acct.free_margin,
                leverage=acct.leverage,
                updated_at_utc=acct.updated_at_utc,
            )
        if mode == "direct":
            mt = self._direct_client()
            acct = mt.account_info()
            if acct is not None:
                return BrokerAccountSnapshot(
                    account_id=str(acct.login),
                    adapter_id=self.adapter_id,
                    operating_mode=OperatingMode.LIVE_AUTOMATIC,
                    account_currency=str(acct.currency),
                    initial_balance=max(float(acct.balance), 1.0),
                    balance=float(acct.balance),
                    equity=float(acct.equity),
                    margin_used=float(acct.margin),
                    free_margin=float(acct.margin_free),
                    leverage=float(acct.leverage),
                )
        return BrokerAccountSnapshot(
            account_id="mt5_unconfigured",
            adapter_id=self.adapter_id,
            operating_mode=OperatingMode.SIGNAL_ONLY,
            account_currency="USD",
            initial_balance=1.0,
            balance=0.0,
            equity=0.0,
            free_margin=0.0,
            leverage=30.0,
        )

    def health_check(self) -> BrokerHealthState:
        mode = self._mode()
        if mode == "unconfigured":
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=False,
                status=AdapterStatus.BLOCKED,
                message="MT5 adapter unconfigured (OFFLINE/BLOCKED)",
            )
        if mode == "bridge":
            try:
                return self.send_bridge_heartbeat()
            except Exception as exc:
                return BrokerHealthState(
                    adapter_id=self.adapter_id,
                    connected=False,
                    status=AdapterStatus.OFFLINE,
                    message=redact_text(str(exc)),
                )
        try:
            mt = self._direct_client()
            term = mt.terminal_info()
            connected = bool(term is not None and getattr(term, "connected", False))
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=connected,
                status=AdapterStatus.ONLINE if connected else AdapterStatus.OFFLINE,
                last_heartbeat_utc=now_utc(),
                account_id=self._mt5_login,
                message="MT5 direct terminal connected" if connected else "MT5 terminal disconnected",
            )
        except Exception as exc:
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=False,
                status=AdapterStatus.OFFLINE,
                message=redact_text(str(exc)),
            )
