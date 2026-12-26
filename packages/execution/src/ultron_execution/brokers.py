"""Broker-independent adapter interface and shared execution DTOs."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from pydantic import Field

from ultron_common.enums import AdapterStatus, OperatingMode, OrderSide, OrderStatus
from ultron_common.schemas import (
    BrokerHealthState,
    FillRecord,
    OrderRecord,
    OrderRequest,
    PositionRecord,
    RiskDecision,
    UltronDTO,
)
from ultron_common.time_utils import now_utc


class BrokerCapabilities(UltronDTO):
    adapter_id: str
    is_live: bool = False
    supports_market_orders: bool = True
    supports_limit_orders: bool = True
    supports_stop_orders: bool = True
    supports_partial_fills: bool = False
    requires_credentials: bool = False
    status: AdapterStatus = AdapterStatus.ONLINE
    reason: str | None = None


class BrokerAccountSnapshot(UltronDTO):
    account_id: str
    adapter_id: str
    operating_mode: OperatingMode = OperatingMode.PAPER
    account_currency: str = "USD"
    initial_balance: float = Field(gt=0)
    balance: float
    equity: float
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    margin_used: float = 0.0
    free_margin: float = 0.0
    leverage: float = Field(default=30.0, gt=0)
    reconciliation_required: bool = False
    updated_at_utc: datetime = Field(default_factory=now_utc)


class BrokerOrderResponse(UltronDTO):
    client_order_id: str
    broker_order_id: str | None = None
    status: OrderStatus
    filled_lots: float = Field(default=0.0, ge=0.0)
    avg_fill_price: float | None = Field(default=None, gt=0)
    commission_acct: float = 0.0
    slippage_pips: float = 0.0
    broker_deal_id: str | None = None
    message: str = ""
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    responded_at_utc: datetime = Field(default_factory=now_utc)


class ExecutionResult(UltronDTO):
    order: OrderRecord
    risk_decision: RiskDecision | None = None
    fills: list[FillRecord] = Field(default_factory=list)
    idempotent_replay: bool = False
    reconciliation_freeze_triggered: bool = False


class StartupRecoveryReport(UltronDTO):
    scanned_count: int = 0
    cancelled_unsent_ids: list[str] = Field(default_factory=list)
    reconciled_ids: list[str] = Field(default_factory=list)
    reconciliation_required_ids: list[str] = Field(default_factory=list)
    freeze_active: bool = False


class BrokerAdapter(ABC):
    """Abstract broker interface isolating ExecutionEngine from specific broker transports."""

    @property
    @abstractmethod
    def adapter_id(self) -> str:
        """Unique identifier for this broker adapter."""

    @abstractmethod
    def capabilities(self) -> BrokerCapabilities:
        """Return adapter capabilities and credential/connectivity status."""

    @abstractmethod
    def submit_order(
        self,
        order: OrderRequest,
        idempotency_key: str,
        *,
        approved_lots: float | None = None,
    ) -> BrokerOrderResponse:
        """Submit an order idempotently to the broker."""

    @abstractmethod
    def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        """Cancel a pending/resting order by broker_order_id or client_order_id."""

    @abstractmethod
    def get_order_by_client_id(self, client_order_id: str) -> BrokerOrderResponse | None:
        """Query broker state for an order using its client_order_id."""

    @abstractmethod
    def get_positions(self) -> list[PositionRecord]:
        """Return all open positions held by the broker."""

    @abstractmethod
    def get_account(self) -> BrokerAccountSnapshot:
        """Return current broker account balances, equity, and margin."""

    @abstractmethod
    def health_check(self) -> BrokerHealthState:
        """Return current connectivity and health status."""


def compute_position_pnl_acct(
    *,
    side: OrderSide,
    lots: float,
    entry_price: float,
    exit_or_mark_price: float,
    tick_size: float,
    tick_value_acct: float,
) -> float:
    """Compute exact tick-based position PnL in account currency."""
    direction = 1.0 if side == OrderSide.BUY else -1.0
    ticks = ((exit_or_mark_price - entry_price) * direction) / tick_size
    return float(ticks * tick_value_acct * lots)
