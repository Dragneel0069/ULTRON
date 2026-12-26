"""Shared domain enumerations for the ULTRON ecosystem."""

from enum import StrEnum


class OperatingMode(StrEnum):
    """Central operating-mode state machine across Lab and Core."""

    RESEARCH = "RESEARCH"
    BACKTEST = "BACKTEST"
    HISTORICAL_REPLAY = "HISTORICAL_REPLAY"
    PAPER = "PAPER"
    SHADOW = "SHADOW"
    SIGNAL_ONLY = "SIGNAL_ONLY"
    SEMI_AUTOMATIC = "SEMI_AUTOMATIC"
    LIVE_AUTOMATIC = "LIVE_AUTOMATIC"


LAB_OWNED_MODES: frozenset[OperatingMode] = frozenset(
    {OperatingMode.RESEARCH, OperatingMode.BACKTEST}
)
CORE_OWNED_MODES: frozenset[OperatingMode] = frozenset(
    {
        OperatingMode.HISTORICAL_REPLAY,
        OperatingMode.PAPER,
        OperatingMode.SHADOW,
        OperatingMode.SIGNAL_ONLY,
        OperatingMode.SEMI_AUTOMATIC,
        OperatingMode.LIVE_AUTOMATIC,
    }
)


class DataFeedState(StrEnum):
    """Explicit market data provenance and freshness state."""

    LIVE = "LIVE"
    DELAYED = "DELAYED"
    REPLAY = "REPLAY"
    PAPER = "PAPER"
    FIXTURE = "FIXTURE"
    OFFLINE = "OFFLINE"


class AdapterStatus(StrEnum):
    """Operational availability status for external/local data or broker adapters."""

    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    BLOCKED = "BLOCKED"


class Timeframe(StrEnum):
    """Supported market timeframes from Tick through Monthly."""

    TICK = "TICK"
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"
    MN1 = "1M"


class SignalAction(StrEnum):
    """Standardized strategy signal actions."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    NO_TRADE = "NO_TRADE"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class SignalStatus(StrEnum):
    """Lifecycle status paired strictly with SignalAction."""

    ACTIVE = "ACTIVE"
    BLOCKED = "BLOCKED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"


class MarketRegime(StrEnum):
    """10 quantitative market regimes plus explicit operational NO_TRADE."""

    STRONG_BULL_TREND = "STRONG_BULL_TREND"
    STRONG_BEAR_TREND = "STRONG_BEAR_TREND"
    WEAK_TREND_DRIFT = "WEAK_TREND_DRIFT"
    RANGING_MEAN_REVERSION = "RANGING_MEAN_REVERSION"
    LOW_VOL_COMPRESSION = "LOW_VOL_COMPRESSION"
    HIGH_VOL_EXPANSION = "HIGH_VOL_EXPANSION"
    BREAKOUT_TRANSITION = "BREAKOUT_TRANSITION"
    MACRO_EVENT_SHOCK = "MACRO_EVENT_SHOCK"
    ILLIQUID_OFF_SESSION = "ILLIQUID_OFF_SESSION"
    CHOPPY_WHIPSAW = "CHOPPY_WHIPSAW"
    NO_TRADE = "NO_TRADE"


QUANTITATIVE_REGIMES: tuple[MarketRegime, ...] = (
    MarketRegime.STRONG_BULL_TREND,
    MarketRegime.STRONG_BEAR_TREND,
    MarketRegime.WEAK_TREND_DRIFT,
    MarketRegime.RANGING_MEAN_REVERSION,
    MarketRegime.LOW_VOL_COMPRESSION,
    MarketRegime.HIGH_VOL_EXPANSION,
    MarketRegime.BREAKOUT_TRANSITION,
    MarketRegime.MACRO_EVENT_SHOCK,
    MarketRegime.ILLIQUID_OFF_SESSION,
    MarketRegime.CHOPPY_WHIPSAW,
)


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class OrderStatus(StrEnum):
    """Durable order state machine supporting crash recovery without blind retries."""

    CREATED = "CREATED"
    VALIDATED = "VALIDATED"
    RISK_APPROVED = "RISK_APPROVED"
    RISK_REJECTED = "RISK_REJECTED"
    PERSISTED_INTENT = "PERSISTED_INTENT"
    SUBMITTED = "SUBMITTED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    BROKER_REJECTED = "BROKER_REJECTED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class RegistryState(StrEnum):
    """12-state Champion-Challenger Strategy Registry lifecycle."""

    DRAFT = "DRAFT"
    RESEARCH_ONLY = "RESEARCH_ONLY"
    BACKTESTED = "BACKTESTED"
    VALIDATED = "VALIDATED"
    PAPER_CANDIDATE = "PAPER_CANDIDATE"
    SHADOW_ACTIVE = "SHADOW_ACTIVE"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    LIVE_CHAMPION = "LIVE_CHAMPION"
    DEGRADED = "DEGRADED"
    DEPRECATED = "DEPRECATED"
    REJECTED = "REJECTED"


class UserRole(StrEnum):
    """RBAC roles ordered by privilege tier."""

    VIEWER = "VIEWER"
    RESEARCHER = "RESEARCHER"
    OPERATOR = "OPERATOR"
    ADMIN = "ADMIN"


class SwapCalcMode(StrEnum):
    POINTS = "POINTS"
    PERCENTAGE = "PERCENTAGE"
    QUOTE_CURRENCY = "QUOTE_CURRENCY"


class AssetClass(StrEnum):
    """Exclusive tradable asset classes in ULTRON."""

    GOLD = "GOLD"
    FOREX = "FOREX"


class MarketSession(StrEnum):
    ASIA = "ASIA"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"
    OVERLAP_LDN_NY = "OVERLAP_LDN_NY"
    OFF_SESSION = "OFF_SESSION"
