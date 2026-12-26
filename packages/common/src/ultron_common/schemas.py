"""Pure Pydantic DTOs shared across ULTRON packages (M1-M6 contract)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ultron_common.enums import (
    QUANTITATIVE_REGIMES,
    AdapterStatus,
    DataFeedState,
    MarketRegime,
    MarketSession,
    OrderSide,
    OrderStatus,
    OrderType,
    SignalAction,
    SignalStatus,
    Timeframe,
)
from ultron_common.time_utils import ensure_utc


class UltronDTO(BaseModel):
    """Base schema with strict finiteness and UTC normalization conventions."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, allow_inf_nan=False)


class Tick(UltronDTO):
    symbol: str
    ts_utc: datetime
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    last: float | None = Field(default=None, gt=0)
    volume: float = Field(default=0.0, ge=0)
    feed_state: DataFeedState
    source: str

    @field_validator("ts_utc", mode="before")
    @classmethod
    def _norm_ts(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @model_validator(mode="after")
    def _validate_bid_ask(self) -> "Tick":
        if self.ask < self.bid:
            raise ValueError(f"Tick ask ({self.ask}) must be >= bid ({self.bid})")
        return self


class Bar(UltronDTO):
    symbol: str
    timeframe: Timeframe
    open_time_utc: datetime
    close_time_utc: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(default=0.0, ge=0)
    spread_pips: float = Field(default=0.0, ge=0)
    feed_state: DataFeedState
    is_closed: bool = True

    @field_validator("open_time_utc", "close_time_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @model_validator(mode="after")
    def _validate_ohlc(self) -> "Bar":
        if self.close_time_utc < self.open_time_utc:
            raise ValueError("close_time_utc must be >= open_time_utc")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("Bar high must be >= open, close, and low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("Bar low must be <= open, close, and high")
        return self


class DatasetManifest(UltronDTO):
    dataset_id: str
    symbol: str
    timeframe: Timeframe
    version: str
    sha256: str
    row_count: int = Field(ge=0)
    start_utc: datetime
    end_utc: datetime
    source_adapter: str

    @field_validator("start_utc", "end_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class DataQualityReport(UltronDTO):
    dataset_id: str | None = None
    symbol: str
    timeframe: Timeframe
    missing_bars: int = Field(default=0, ge=0)
    duplicate_bars: int = Field(default=0, ge=0)
    non_monotonic_count: int = Field(default=0, ge=0)
    invalid_ohlc_count: int = Field(default=0, ge=0)
    outlier_count: int = Field(default=0, ge=0)
    stale_seconds: float = Field(default=0.0, ge=0.0)
    passed: bool
    notes: list[str] = Field(default_factory=list)


class AdapterCapabilities(UltronDTO):
    adapter_id: str
    supports_live: bool = False
    supports_history: bool = False
    supports_ticks: bool = False
    requires_credentials: bool = False
    status: AdapterStatus = AdapterStatus.OFFLINE
    reason: str | None = None


class EconomicCalendarEvent(UltronDTO):
    event_id: str
    currency: str
    title: str
    impact: Literal["LOW", "MEDIUM", "HIGH"]
    period_label: str = ""
    release_time_utc: datetime
    available_at_utc: datetime
    revision_seq: int = Field(default=0, ge=0)
    actual: float | None = None
    forecast: float | None = None
    previous: float | None = None
    revised_previous: float | None = None
    source: str = "calendar"

    @field_validator("release_time_utc", "available_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class MacroSeriesPoint(UltronDTO):
    series_id: str
    currency: str
    period_label: str
    release_time_utc: datetime
    available_at_utc: datetime
    revision_seq: int = Field(default=0, ge=0)
    value: float
    previous: float | None = None
    revised_previous: float | None = None
    unit: str = ""
    source: str = "macro"

    @field_validator("release_time_utc", "available_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class MarketSnapshot(UltronDTO):
    """Dependency-inversion quote/bar snapshot injected into Risk & Strategies."""

    symbol: str
    ts_utc: datetime
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    mid: float = Field(gt=0)
    spread_pips: float = Field(ge=0)
    last_bar_close_utc: datetime | None = None
    quote_age_seconds: float = Field(default=0.0, ge=0.0)
    bar_age_seconds: float = Field(default=0.0, ge=0.0)
    feed_state: DataFeedState
    session: MarketSession = MarketSession.OFF_SESSION

    @field_validator("ts_utc", mode="before")
    @classmethod
    def _norm_ts(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @field_validator("last_bar_close_utc", mode="before")
    @classmethod
    def _norm_bar_ts(cls, v: Any) -> datetime | None:
        return None if v is None else ensure_utc(v)


class VolatilityState(UltronDTO):
    symbol: str
    timeframe: Timeframe
    as_of_utc: datetime
    atr: float = Field(gt=0)
    current_bar_range: float = Field(ge=0)
    spread_atr_ratio: float = Field(ge=0)
    realized_vol_annualized: float = Field(default=0.0, ge=0)
    is_abnormal_volatility: bool = False

    @field_validator("as_of_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class CalendarBlackoutWindow(UltronDTO):
    event_id: str
    currency: str
    title: str
    impact: Literal["LOW", "MEDIUM", "HIGH"]
    start_utc: datetime
    end_utc: datetime

    @field_validator("start_utc", "end_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class FxRateLookup(UltronDTO):
    """Cross-currency conversion rates available as of a specific UTC timestamp."""

    as_of_utc: datetime
    rates: dict[str, float] = Field(default_factory=dict)

    @field_validator("as_of_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class BrokerHealthState(UltronDTO):
    adapter_id: str
    connected: bool
    status: AdapterStatus
    last_heartbeat_utc: datetime | None = None
    reconciliation_required: bool = False
    account_id: str = ""
    message: str = ""

    @field_validator("last_heartbeat_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime | None:
        return None if v is None else ensure_utc(v)


class Signal(UltronDTO):
    """Standardized strategy signal enforcing SignalAction <-> SignalStatus invariants."""

    signal_id: str
    strategy_id: str
    strategy_version: str
    symbol: str
    timeframe: Timeframe
    ts_utc: datetime
    action: SignalAction
    status: SignalStatus
    entry_price: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    regime: MarketRegime = MarketRegime.NO_TRADE
    reason: str = ""
    signal_fingerprint: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("ts_utc", mode="before")
    @classmethod
    def _norm_ts(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @model_validator(mode="after")
    def _enforce_action_status_pairing(self) -> "Signal":
        a, s = self.action, self.status
        if s in (SignalStatus.BLOCKED, SignalStatus.INSUFFICIENT_DATA) and a != SignalAction.NO_TRADE:
            raise ValueError(f"SignalStatus {s} requires SignalAction.NO_TRADE, got {a}")
        if s == SignalStatus.REJECTED and a != SignalAction.REJECTED:
            raise ValueError(f"SignalStatus.REJECTED requires SignalAction.REJECTED, got {a}")
        if s == SignalStatus.EXPIRED and a != SignalAction.EXPIRED:
            raise ValueError(f"SignalStatus.EXPIRED requires SignalAction.EXPIRED, got {a}")
        if s == SignalStatus.ACTIVE and a not in (
            SignalAction.BUY,
            SignalAction.SELL,
            SignalAction.HOLD,
        ):
            raise ValueError(f"SignalStatus.ACTIVE requires BUY/SELL/HOLD, got {a}")
        if s in (SignalStatus.EXECUTED, SignalStatus.CANCELLED) and a not in (
            SignalAction.BUY,
            SignalAction.SELL,
        ):
            raise ValueError(f"SignalStatus {s} requires BUY or SELL, got {a}")
        return self


class OrderRequest(UltronDTO):
    client_order_id: str
    signal_id: str | None = None
    strategy_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    requested_lots: float | None = Field(default=None, gt=0)
    entry_price: float | None = Field(default=None, gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    slippage_pips: float = Field(default=1.0, ge=0.0)
    risk_pct: float | None = Field(default=None, gt=0.0, le=5.0)
    comment: str = ""
    created_at_utc: datetime

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class OrderRecord(UltronDTO):
    order_id: str
    client_order_id: str
    broker_order_id: str | None = None
    account_id: str
    strategy_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    status: OrderStatus
    requested_lots: float = Field(gt=0)
    filled_lots: float = Field(default=0.0, ge=0.0)
    requested_price: float | None = Field(default=None, gt=0)
    avg_fill_price: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    reason: str = ""
    created_at_utc: datetime
    updated_at_utc: datetime

    @field_validator("created_at_utc", "updated_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class FillRecord(UltronDTO):
    fill_id: str
    order_id: str
    broker_deal_id: str | None = None
    symbol: str
    side: OrderSide
    lots: float = Field(gt=0)
    price: float = Field(gt=0)
    commission_acct: float = 0.0
    slippage_pips: float = 0.0
    filled_at_utc: datetime

    @field_validator("filled_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class PositionRecord(UltronDTO):
    position_id: str
    account_id: str
    strategy_id: str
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
    risk_amount_acct: float = Field(default=0.0, ge=0.0)
    opened_at_utc: datetime

    @field_validator("opened_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class RiskDecision(UltronDTO):
    approved: bool
    decision_id: str
    client_order_id: str
    symbol: str
    approved_lots: float = Field(default=0.0, ge=0.0)
    estimated_risk_acct: float = Field(default=0.0, ge=0.0)
    estimated_risk_pct: float = Field(default=0.0, ge=0.0)
    required_margin_acct: float = Field(default=0.0, ge=0.0)
    veto_reasons: list[str] = Field(default_factory=list)
    checks_passed: list[str] = Field(default_factory=list)
    decided_at_utc: datetime

    @field_validator("decided_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class RegimeState(UltronDTO):
    """Normalized 10-regime probability vector + operational NO_TRADE override."""

    symbol: str
    timeframe: Timeframe
    as_of_utc: datetime
    regime_probabilities: dict[MarketRegime, float]
    selected_regime: MarketRegime
    confidence: float = Field(ge=0.0, le=1.0)
    is_no_trade: bool = False
    no_trade_reasons: list[str] = Field(default_factory=list)
    dwell_bars: int = Field(default=1, ge=1)

    @field_validator("as_of_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @model_validator(mode="after")
    def _validate_probabilities(self) -> "RegimeState":
        expected = set(QUANTITATIVE_REGIMES)
        actual = set(self.regime_probabilities.keys())
        if actual != expected:
            missing = sorted(r.value for r in expected - actual)
            extra = sorted(r.value for r in actual - expected)
            raise ValueError(
                f"regime_probabilities must contain exact 10 regimes; missing={missing}, extra={extra}"
            )
        for reg, prob in self.regime_probabilities.items():
            if not (0.0 <= prob <= 1.0):
                raise ValueError(f"Probability for {reg} out of bounds [0, 1]: {prob}")
        total = sum(self.regime_probabilities.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"regime_probabilities must sum to 1.0 +/- 1e-6, got {total}")
        if self.is_no_trade and self.selected_regime != MarketRegime.NO_TRADE:
            raise ValueError("is_no_trade=True requires selected_regime == MarketRegime.NO_TRADE")
        return self


class AgentReport(UltronDTO):
    """Structured report emitted by any of the 17 logical ULTRON AI agents."""

    agent_id: str
    run_id: str
    symbol: str | None = None
    prompt_version: str
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty: Literal["LOW", "MEDIUM", "HIGH", "INSUFFICIENT_EVIDENCE"]
    uncertainty_reasons: list[str] = Field(default_factory=list)
    summary: str
    structured_findings: dict[str, Any] = Field(default_factory=dict)
    token_usage: dict[str, int] = Field(default_factory=dict)
    provider_mode: str = "mock"
    created_at_utc: datetime

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class BacktestAssumptions(UltronDTO):
    """Explicit simulation assumptions persisted with every Lab backtest."""

    initial_capital_acct: float = Field(default=100000.0, gt=0)
    account_currency: str = "USD"
    intrabar_fill_policy: Literal["SL_FIRST"] = "SL_FIRST"
    execution_delay_bars: int = Field(default=1, ge=0)
    spread_mode: Literal["FIXED", "VARIABLE_DATA"] = "VARIABLE_DATA"
    spread_multiplier: float = Field(default=1.0, gt=0)
    slippage_pips: float = Field(default=0.2, ge=0.0)
    commission_multiplier: float = Field(default=1.0, gt=0)
    model_overnight_swap: bool = True
    model_weekend_gaps: bool = True
    annualization_days: int = Field(default=252, gt=0)
    min_trades_for_metrics: int = Field(default=10, ge=1)
    min_trades_for_overfitting: int = Field(default=20, ge=2)
