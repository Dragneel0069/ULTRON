"""Windows MT5 Bridge protocol schemas and HMAC-SHA256 timestamp authentication."""

import hashlib
import hmac
from datetime import datetime
from typing import Any

from pydantic import Field

from ultron_common.enums import AdapterStatus, OrderSide, OrderStatus, OrderType, Timeframe
from ultron_common.schemas import UltronDTO
from ultron_common.time_utils import ensure_utc, now_utc

BRIDGE_HEARTBEAT_TTL_SECONDS = 15.0
MAX_SIGNATURE_SKEW_SECONDS = 30.0


def compute_hmac_signature(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp_iso: str,
    body_bytes: bytes = b"",
) -> str:
    """Compute canonical HMAC-SHA256 signature over method, path, timestamp, and body."""
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical = f"{method.upper()}\n{path}\n{timestamp_iso}\n{body_hash}".encode()
    return hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def verify_hmac_signature(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp_iso: str,
    signature: str,
    body_bytes: bytes = b"",
    now: datetime | None = None,
    max_skew_seconds: float = MAX_SIGNATURE_SKEW_SECONDS,
) -> tuple[bool, str]:
    """Verify HMAC-SHA256 timestamp signature and prevent replay outside skew window."""
    if not secret or not timestamp_iso or not signature:
        return False, "Missing signature headers or secret"
    try:
        req_ts = ensure_utc(timestamp_iso)
    except Exception:
        return False, "Malformed X-Bridge-Timestamp"

    ref_now = ensure_utc(now) if now is not None else now_utc()
    skew = abs((ref_now - req_ts).total_seconds())
    if skew > max_skew_seconds:
        return False, f"Timestamp skew {skew:.1f}s exceeds {max_skew_seconds:.1f}s"

    expected = compute_hmac_signature(
        secret=secret,
        method=method,
        path=path,
        timestamp_iso=timestamp_iso,
        body_bytes=body_bytes,
    )
    if not hmac.compare_digest(expected, signature.strip().lower()):
        return False, "Invalid HMAC signature"
    return True, "ok"


class BridgeHeartbeatRequest(UltronDTO):
    client_id: str = "ultron_core"
    sent_at_utc: datetime = Field(default_factory=now_utc)


class BridgeHeartbeatResponse(UltronDTO):
    status: AdapterStatus
    server_time_utc: datetime = Field(default_factory=now_utc)
    ttl_seconds: float = BRIDGE_HEARTBEAT_TTL_SECONDS
    terminal_connected: bool = False
    account_id: str = ""
    message: str = ""


class BridgeAccountResponse(UltronDTO):
    account_id: str
    server: str = ""
    currency: str = "USD"
    balance: float
    equity: float
    margin_used: float = 0.0
    free_margin: float = 0.0
    leverage: float = 30.0
    trade_allowed: bool = False
    updated_at_utc: datetime = Field(default_factory=now_utc)


class BridgeSymbolResponse(UltronDTO):
    symbol: str
    bid: float
    ask: float
    digits: int
    point: float
    volume_min: float
    volume_max: float
    volume_step: float
    contract_size: float
    quote_time_utc: datetime


class BridgeBarsResponse(UltronDTO):
    symbol: str
    timeframe: Timeframe
    bars: list[dict[str, Any]] = Field(default_factory=list)


class BridgeOrderRequest(UltronDTO):
    client_order_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    lots: float = Field(gt=0)
    price: float | None = Field(default=None, gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    deviation_points: int = Field(default=20, ge=0)
    comment: str = ""


class BridgeOrderResponse(UltronDTO):
    client_order_id: str
    broker_order_id: str | None = None
    status: OrderStatus
    filled_lots: float = 0.0
    avg_fill_price: float | None = None
    commission_acct: float = 0.0
    broker_deal_id: str | None = None
    message: str = ""
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class BridgePositionResponse(UltronDTO):
    position_id: str
    account_id: str = "mt5"
    strategy_id: str = "mt5"
    symbol: str
    side: OrderSide
    lots: float = Field(gt=0)
    entry_price: float = Field(gt=0)
    current_price: float = Field(gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    unrealized_pnl_acct: float = 0.0
    swap_acct: float = 0.0
    commission_acct: float = 0.0
    opened_at_utc: datetime = Field(default_factory=now_utc)


class BridgePositionsResponse(UltronDTO):
    positions: list[BridgePositionResponse] = Field(default_factory=list)
