"""Isolated OANDA v20 REST BrokerAdapter (never re-exported from ultron_execution.__init__)."""

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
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
from ultron_universe import InstrumentSpec, UniverseRegistry, default_universe

HttpTransport = Callable[[str, str, dict[str, str], dict[str, Any] | None], dict[str, Any]]


def _default_oanda_http(
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return dict(json.loads(raw)) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = redact_text(exc.read().decode("utf-8", errors="replace"))
        raise RuntimeError(f"OANDA HTTP {exc.code}: {detail}") from exc


class OandaBrokerAdapter(BrokerAdapter):
    """Documented OANDA v20 REST client failing closed (OFFLINE/BLOCKED) without credentials."""

    PRACTICE_URL = "https://api-fxpractice.oanda.com/v3"
    LIVE_URL = "https://api-fxtrade.oanda.com/v3"

    def __init__(
        self,
        *,
        api_token: str | None = None,
        account_id: str | None = None,
        environment: str | None = None,
        universe: UniverseRegistry | None = None,
        http_transport: HttpTransport | None = None,
    ) -> None:
        self._api_token = api_token if api_token is not None else os.getenv("OANDA_API_TOKEN", "")
        self._account_id = account_id if account_id is not None else os.getenv("OANDA_ACCOUNT_ID", "")
        env = (environment or os.getenv("OANDA_ENV", "practice")).strip().lower()
        self._environment = "live" if env == "live" else "practice"
        self._base_url = self.LIVE_URL if self._environment == "live" else self.PRACTICE_URL
        self._universe = universe or default_universe()
        self._http = http_transport or _default_oanda_http

    @property
    def adapter_id(self) -> str:
        return "oanda"

    def _is_configured(self) -> bool:
        return bool(self._api_token.strip() and self._account_id.strip())

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
            "Accept-Datetime-Format": "RFC3339",
        }

    def capabilities(self) -> BrokerCapabilities:
        configured = self._is_configured()
        return BrokerCapabilities(
            adapter_id=self.adapter_id,
            is_live=(self._environment == "live"),
            supports_market_orders=True,
            supports_limit_orders=True,
            supports_stop_orders=True,
            supports_partial_fills=True,
            requires_credentials=True,
            status=AdapterStatus.ONLINE if configured else AdapterStatus.OFFLINE,
            reason=(
                None
                if configured
                else "OANDA_API_TOKEN and/or OANDA_ACCOUNT_ID not configured"
            ),
        )

    def _broker_instrument(self, canonical_symbol: str) -> str:
        spec = self._universe.get(canonical_symbol)
        return spec.broker_symbol("oanda")

    @staticmethod
    def _price_decimals(spec: InstrumentSpec) -> int:
        formatted = f"{spec.tick_size:.10f}".rstrip("0")
        if "." in formatted:
            return len(formatted.split(".", 1)[1])
        return 0

    @classmethod
    def _format_price(cls, spec: InstrumentSpec, price: float) -> str:
        rounded = spec.round_price(price)
        decimals = cls._price_decimals(spec)
        return f"{rounded:.{decimals}f}"

    def _units_for_order(self, order: OrderRequest, lots: float) -> str:
        spec = self._universe.get(order.symbol)
        units = int(round(lots * spec.contract_size))
        signed = units if order.side == OrderSide.BUY else -units
        return str(signed)

    def submit_order(
        self,
        order: OrderRequest,
        idempotency_key: str,
        *,
        approved_lots: float | None = None,
    ) -> BrokerOrderResponse:
        if not self._is_configured():
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                status=OrderStatus.BROKER_REJECTED,
                message="OANDA adapter offline: missing OANDA_API_TOKEN or OANDA_ACCOUNT_ID",
            )

        spec = self._universe.get(order.symbol)
        lots = approved_lots if approved_lots is not None else (order.requested_lots or spec.min_lot)
        oanda_type = {
            OrderType.MARKET: "MARKET",
            OrderType.LIMIT: "LIMIT",
            OrderType.STOP: "STOP",
        }[order.order_type]

        order_body: dict[str, Any] = {
            "type": oanda_type,
            "instrument": self._broker_instrument(spec.canonical_symbol),
            "units": self._units_for_order(order, lots),
            "timeInForce": "FOK" if order.order_type == OrderType.MARKET else "GTC",
            "positionFill": "DEFAULT",
            "clientExtensions": {
                "id": idempotency_key[:128],
                "tag": order.strategy_id[:128],
                "comment": order.comment[:128],
            },
            "stopLossOnFill": {"price": self._format_price(spec, order.stop_loss)},
        }
        if order.entry_price is not None and order.order_type != OrderType.MARKET:
            order_body["price"] = self._format_price(spec, order.entry_price)
        if order.take_profit is not None:
            order_body["takeProfitOnFill"] = {"price": self._format_price(spec, order.take_profit)}

        url = f"{self._base_url}/accounts/{self._account_id}/orders"
        try:
            resp = self._http("POST", url, self._headers(), {"order": order_body})
        except Exception as exc:
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                status=OrderStatus.UNKNOWN_OUTCOME,
                message=f"OANDA submit failed: {redact_text(str(exc))}",
            )

        if "orderFillTransaction" in resp:
            tx = resp["orderFillTransaction"]
            filled_units = abs(float(tx.get("units", 0.0)))
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=str(tx.get("orderID") or tx.get("id", "")),
                status=OrderStatus.FILLED,
                filled_lots=round(filled_units / spec.contract_size, 8),
                avg_fill_price=float(tx["price"]) if tx.get("price") else None,
                commission_acct=abs(float(tx.get("commission", 0.0))),
                broker_deal_id=str(tx.get("id", "")) or None,
                message="OANDA order filled",
                raw_metadata={"oanda_tx": tx},
            )
        if "orderCreateTransaction" in resp:
            tx = resp["orderCreateTransaction"]
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=str(tx.get("id", "")),
                status=OrderStatus.ACKNOWLEDGED,
                message="OANDA order accepted",
                raw_metadata={"oanda_tx": tx},
            )
        if "orderCancelTransaction" in resp:
            tx = resp["orderCancelTransaction"]
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=str(tx.get("orderID", "")),
                status=OrderStatus.BROKER_REJECTED,
                message=str(tx.get("reason", "OANDA order cancelled/rejected")),
                raw_metadata={"oanda_tx": tx},
            )
        return BrokerOrderResponse(
            client_order_id=order.client_order_id,
            status=OrderStatus.UNKNOWN_OUTCOME,
            message="Unrecognized OANDA response payload",
        )

    def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        if not self._is_configured():
            return BrokerOrderResponse(
                client_order_id=order_id,
                broker_order_id=order_id,
                status=OrderStatus.BROKER_REJECTED,
                message="OANDA adapter offline",
            )
        url = f"{self._base_url}/accounts/{self._account_id}/orders/{order_id}/cancel"
        try:
            resp = self._http("PUT", url, self._headers(), None)
            tx = resp.get("orderCancelTransaction", {})
            return BrokerOrderResponse(
                client_order_id=order_id,
                broker_order_id=str(tx.get("orderID", order_id)),
                status=OrderStatus.CANCELLED,
                message="OANDA order cancelled",
            )
        except Exception as exc:
            return BrokerOrderResponse(
                client_order_id=order_id,
                broker_order_id=order_id,
                status=OrderStatus.UNKNOWN_OUTCOME,
                message=redact_text(str(exc)),
            )

    def get_order_by_client_id(self, client_order_id: str) -> BrokerOrderResponse | None:
        if not self._is_configured():
            return None
        url = f"{self._base_url}/accounts/{self._account_id}/orders?state=ALL&count=100"
        resp = self._http("GET", url, self._headers(), None)
        for o in resp.get("orders", []):
            ext = o.get("clientExtensions") or {}
            if ext.get("id") == client_order_id:
                state_raw = str(o.get("state", "")).upper()
                state_map = {
                    "PENDING": OrderStatus.ACKNOWLEDGED,
                    "FILLED": OrderStatus.FILLED,
                    "TRIGGERED": OrderStatus.FILLED,
                    "CANCELLED": OrderStatus.CANCELLED,
                }
                status_val = state_map.get(state_raw, OrderStatus.UNKNOWN_OUTCOME)
                instr = str(o.get("instrument", "")).replace("_", "")
                contract_size = 100_000.0
                if instr:
                    try:
                        contract_size = self._universe.get(instr).contract_size
                    except Exception:
                        contract_size = 100_000.0
                raw_filled = o.get("filledUnits")
                if raw_filled is None and status_val == OrderStatus.FILLED:
                    raw_filled = o.get("units")
                filled_units = abs(float(raw_filled)) if raw_filled is not None else 0.0
                filled_lots = round(filled_units / contract_size, 8) if filled_units > 0 else 0.0
                avg_px: float | None = None
                if o.get("averageFillPrice") is not None:
                    avg_px = float(o["averageFillPrice"])
                elif o.get("price") is not None and status_val in (
                    OrderStatus.FILLED,
                    OrderStatus.PARTIALLY_FILLED,
                ):
                    avg_px = float(o["price"])
                return BrokerOrderResponse(
                    client_order_id=client_order_id,
                    broker_order_id=str(o.get("id", "")),
                    status=status_val,
                    filled_lots=filled_lots,
                    avg_fill_price=avg_px,
                    message=f"OANDA state={o.get('state')}",
                )
        return None

    def get_positions(self) -> list[PositionRecord]:
        if not self._is_configured():
            return []
        url = f"{self._base_url}/accounts/{self._account_id}/openPositions"
        resp = self._http("GET", url, self._headers(), None)
        out: list[PositionRecord] = []
        for pos in resp.get("positions", []):
            instr = str(pos.get("instrument", "")).replace("_", "")
            spec = self._universe.get(instr)
            for side_key, side_enum in (("long", OrderSide.BUY), ("short", OrderSide.SELL)):
                leg = pos.get(side_key) or {}
                units = abs(float(leg.get("units", 0.0)))
                if units <= 0:
                    continue
                avg_px = float(leg.get("averagePrice", 1.0))
                out.append(
                    PositionRecord(
                        position_id=f"oanda-{instr}-{side_key}",
                        account_id=self._account_id,
                        strategy_id="external_oanda",
                        symbol=spec.canonical_symbol,
                        side=side_enum,
                        lots=round(units / spec.contract_size, 8),
                        entry_price=avg_px,
                        current_price=avg_px,
                        unrealized_pnl_acct=float(leg.get("unrealizedPL", 0.0)),
                        opened_at_utc=now_utc(),
                    )
                )
        return out

    def get_account(self) -> BrokerAccountSnapshot:
        if not self._is_configured():
            return BrokerAccountSnapshot(
                account_id=self._account_id or "oanda_unconfigured",
                adapter_id=self.adapter_id,
                operating_mode=OperatingMode.SIGNAL_ONLY,
                account_currency="USD",
                initial_balance=1.0,
                balance=0.0,
                equity=0.0,
                free_margin=0.0,
                leverage=30.0,
            )
        url = f"{self._base_url}/accounts/{self._account_id}/summary"
        resp = self._http("GET", url, self._headers(), None)
        acct = resp.get("account", {})
        bal = float(acct.get("balance", 0.0))
        eq = float(acct.get("NAV", bal))
        m_used = float(acct.get("marginUsed", 0.0))
        m_avail = float(acct.get("marginAvailable", max(0.0, eq - m_used)))
        m_rate = float(acct.get("marginRate", 0.0333)) or 0.0333
        return BrokerAccountSnapshot(
            account_id=self._account_id,
            adapter_id=self.adapter_id,
            operating_mode=(
                OperatingMode.LIVE_AUTOMATIC if self._environment == "live" else OperatingMode.PAPER
            ),
            account_currency=str(acct.get("currency", "USD")),
            initial_balance=max(bal, 1.0),
            balance=bal,
            equity=eq,
            realized_pnl=float(acct.get("pl", 0.0)),
            unrealized_pnl=float(acct.get("unrealizedPL", 0.0)),
            margin_used=m_used,
            free_margin=m_avail,
            leverage=round(1.0 / m_rate, 2),
        )

    def health_check(self) -> BrokerHealthState:
        if not self._is_configured():
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=False,
                status=AdapterStatus.BLOCKED,
                account_id=self._account_id,
                message="OANDA credentials absent (OANDA_API_TOKEN / OANDA_ACCOUNT_ID)",
            )
        try:
            self.get_account()
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=True,
                status=AdapterStatus.ONLINE,
                last_heartbeat_utc=now_utc(),
                account_id=self._account_id,
                message=f"OANDA {self._environment} connected",
            )
        except Exception as exc:
            return BrokerHealthState(
                adapter_id=self.adapter_id,
                connected=False,
                status=AdapterStatus.OFFLINE,
                account_id=self._account_id,
                message=redact_text(str(exc)),
            )
