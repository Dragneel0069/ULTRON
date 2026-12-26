"""Normalized SQLAlchemy 2.x ORM models for ULTRON Core (21 tables) & Lab (10 tables)."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ultron_common.time_utils import now_utc
from ultron_storage.db import CoreBase, LabBase

# ============================================================================
# ULTRON CORE TABLES (21 tables)
# ============================================================================


class InstrumentORM(CoreBase):
    __tablename__ = "instruments"

    canonical_symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    asset_class: Mapped[str] = mapped_column(String(16), nullable=False)
    pip_size: Mapped[float] = mapped_column(Float, nullable=False)
    tick_size: Mapped[float] = mapped_column(Float, nullable=False)
    tick_value_quote: Mapped[float] = mapped_column(Float, nullable=False)
    contract_size: Mapped[float] = mapped_column(Float, nullable=False)
    min_lot: Mapped[float] = mapped_column(Float, nullable=False)
    max_lot: Mapped[float] = mapped_column(Float, nullable=False)
    lot_step: Mapped[float] = mapped_column(Float, nullable=False)
    margin_rate: Mapped[float] = mapped_column(Float, nullable=False)
    default_spread_pips: Mapped[float] = mapped_column(Float, nullable=False)
    commission_per_lot: Mapped[float] = mapped_column(Float, nullable=False)
    swap_long_points: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    swap_short_points: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    swap_calc_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="POINTS")
    rollover_time_utc: Mapped[str] = mapped_column(String(16), nullable=False, default="22:00:00")
    triple_swap_day: Mapped[str] = mapped_column(String(16), nullable=False, default="WEDNESDAY")
    trading_hours_utc: Mapped[str] = mapped_column(String(128), nullable=False)
    broker_symbol_map: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class BrokerAccountORM(CoreBase):
    __tablename__ = "broker_accounts"

    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    adapter_name: Mapped[str] = mapped_column(String(32), nullable=False)
    operating_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    account_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    initial_balance: Mapped[float] = mapped_column(Float, nullable=False)
    balance: Mapped[float] = mapped_column(Float, nullable=False)
    equity: Mapped[float] = mapped_column(Float, nullable=False)
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    margin_used: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    free_margin: Mapped[float] = mapped_column(Float, nullable=False)
    leverage: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    reconciliation_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class DatasetORM(CoreBase):
    __tablename__ = "datasets"

    dataset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_adapter: Mapped[str] = mapped_column(String(32), nullable=False)
    quality_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    quality_report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class MarketBarsMetaORM(CoreBase):
    __tablename__ = "market_bars_meta"
    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "open_time_utc", name="uq_bars_sym_tf_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("datasets.dataset_id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    open_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    close_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    feed_state: Mapped[str] = mapped_column(String(16), nullable=False)
    spread_pips: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class EconomicCalendarEventORM(CoreBase):
    __tablename__ = "economic_calendar_events"
    __table_args__ = (
        UniqueConstraint("event_id", "revision_seq", name="uq_cal_event_rev"),
        Index("ix_cal_currency_available", "currency", "available_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    impact: Mapped[str] = mapped_column(String(16), nullable=False)
    period_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    release_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    forecast: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    revised_previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="calendar")


class MacroSeriesORM(CoreBase):
    __tablename__ = "macro_series"
    __table_args__ = (
        UniqueConstraint("series_id", "period_label", "revision_seq", name="uq_macro_series_rev"),
        Index("ix_macro_series_avail", "series_id", "available_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    period_label: Mapped[str] = mapped_column(String(64), nullable=False)
    release_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    revised_previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="macro")


class OperatingModeAuditORM(CoreBase):
    __tablename__ = "operating_mode_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    to_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    transitioned_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, index=True
    )


class SignalORM(CoreBase):
    __tablename__ = "signals"

    signal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    strategy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    regime: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    signal_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class OrderORM(CoreBase):
    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    broker_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    account_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("broker_accounts.account_id"), nullable=False
    )
    signal_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("signals.signal_id"), nullable=True
    )
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    requested_lots: Mapped[float] = mapped_column(Float, nullable=False)
    filled_lots: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    requested_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class OrderEventORM(CoreBase):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("orders.order_id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class FillORM(CoreBase):
    __tablename__ = "fills"

    fill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("orders.order_id", ondelete="CASCADE"), nullable=False, index=True
    )
    broker_deal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    lots: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    commission_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    slippage_pips: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    filled_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class PositionORM(CoreBase):
    __tablename__ = "positions"

    position_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("broker_accounts.account_id"), nullable=False
    )
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)
    lots: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    current_price: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    unrealized_pnl_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    realized_pnl_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    swap_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    commission_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    risk_amount_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    opened_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    closed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PortfolioSnapshotORM(CoreBase):
    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("broker_accounts.account_id"), nullable=False, index=True
    )
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    balance: Mapped[float] = mapped_column(Float, nullable=False)
    equity: Mapped[float] = mapped_column(Float, nullable=False)
    margin_used: Mapped[float] = mapped_column(Float, nullable=False)
    free_margin: Mapped[float] = mapped_column(Float, nullable=False)
    open_risk_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    exposure_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class RiskDecisionORM(CoreBase):
    __tablename__ = "risk_decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False)
    approved_lots: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estimated_risk_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estimated_risk_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    required_margin_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    veto_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    checks_passed: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    decided_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class KillSwitchStateORM(CoreBase):
    __tablename__ = "kill_switch_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    triggered_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class JournalEntryORM(CoreBase):
    __tablename__ = "journal_entries"

    entry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    position_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="TRADE_NOTE")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    tags_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    realized_pnl_acct: Mapped[float | None] = mapped_column(Float, nullable=True)
    author: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class AiRunORM(CoreBase):
    __tablename__ = "ai_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="mock")
    uncertainty: Mapped[str] = mapped_column(String(32), nullable=False)
    uncertainty_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    structured_findings: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    token_usage: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class AiEvidenceORM(CoreBase):
    __tablename__ = "ai_evidence"

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("ai_runs.run_id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class AuditLogORM(CoreBase):
    __tablename__ = "audit_logs"

    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)


class UserRoleORM(CoreBase):
    __tablename__ = "users_roles"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class UserSessionORM(CoreBase):
    __tablename__ = "user_sessions"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users_roles.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    issued_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


# ============================================================================
# ULTRON LAB TABLES (10 tables)
# ============================================================================


class StrategyORM(LabBase):
    __tablename__ = "strategies"

    strategy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    family: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_hypothesis: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class StrategyVersionORM(LabBase):
    __tablename__ = "strategy_versions"
    __table_args__ = (
        UniqueConstraint("strategy_id", "version", name="uq_strategy_version"),
    )

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("strategies.strategy_id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT", index=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    code_commit: Mapped[str] = mapped_column(String(64), nullable=False, default="workspace")
    dataset_provenance: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    validation_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rollback_parent_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class StrategyApprovalORM(LabBase):
    __tablename__ = "strategy_approvals"

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("strategy_versions.version_id", ondelete="CASCADE"), nullable=False
    )
    from_state: Mapped[str] = mapped_column(String(32), nullable=False)
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(24), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class HoldoutLockORM(LabBase):
    __tablename__ = "holdout_locks"

    lock_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    holdout_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    holdout_end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    slice_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    access_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class BacktestRunORM(LabBase):
    __tablename__ = "backtest_runs"

    backtest_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    engine_type: Mapped[str] = mapped_column(String(32), nullable=False)
    symbols_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    assumptions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED")
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ExperimentORM(LabBase):
    __tablename__ = "experiments"

    experiment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    objective_metric: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="CREATED")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ExperimentTrialORM(LabBase):
    __tablename__ = "experiment_trials"

    trial_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    experiment_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("experiments.experiment_id", ondelete="CASCADE"), nullable=False
    )
    trial_number: Mapped[int] = mapped_column(Integer, nullable=False)
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    failure_reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class SelfImprovementCycleORM(LabBase):
    __tablename__ = "self_improvement_cycles"

    cycle_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    diagnosis_sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(48), nullable=False)
    hypothesis_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    validation_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recommended_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ShadowPositionORM(LabBase):
    __tablename__ = "shadow_positions"

    shadow_position_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    lots: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    pnl_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")
    opened_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    closed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ShadowEvaluationORM(LabBase):
    __tablename__ = "shadow_evaluations"

    # Reserved for independently reconciled forward observations. Simulations leave this null.
    forward_config_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    champion_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trades_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_pnl_acct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sharpe_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    recommendation: Mapped[str] = mapped_column(String(32), nullable=False, default="CONTINUE_SHADOW")
    evaluated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
