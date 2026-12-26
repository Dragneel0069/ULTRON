"""Initial ULTRON Core & Lab normalized schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-25 13:25:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _current_scope() -> str:
    return str(context.config.attributes.get("ultron_db_scope", "all"))


def _upgrade_core() -> None:
    op.create_table(
        "instruments",
        sa.Column("canonical_symbol", sa.String(length=16), primary_key=True),
        sa.Column("base_currency", sa.String(length=8), nullable=False),
        sa.Column("quote_currency", sa.String(length=8), nullable=False),
        sa.Column("asset_class", sa.String(length=16), nullable=False),
        sa.Column("pip_size", sa.Float(), nullable=False),
        sa.Column("tick_size", sa.Float(), nullable=False),
        sa.Column("tick_value_quote", sa.Float(), nullable=False),
        sa.Column("contract_size", sa.Float(), nullable=False),
        sa.Column("min_lot", sa.Float(), nullable=False),
        sa.Column("max_lot", sa.Float(), nullable=False),
        sa.Column("lot_step", sa.Float(), nullable=False),
        sa.Column("margin_rate", sa.Float(), nullable=False),
        sa.Column("default_spread_pips", sa.Float(), nullable=False),
        sa.Column("commission_per_lot", sa.Float(), nullable=False),
        sa.Column("swap_long_points", sa.Float(), nullable=False, server_default="0"),
        sa.Column("swap_short_points", sa.Float(), nullable=False, server_default="0"),
        sa.Column("swap_calc_mode", sa.String(length=24), nullable=False, server_default="POINTS"),
        sa.Column("rollover_time_utc", sa.String(length=16), nullable=False, server_default="22:00:00"),
        sa.Column("triple_swap_day", sa.String(length=16), nullable=False, server_default="WEDNESDAY"),
        sa.Column("trading_hours_utc", sa.String(length=128), nullable=False),
        sa.Column("broker_symbol_map", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "broker_accounts",
        sa.Column("account_id", sa.String(length=64), primary_key=True),
        sa.Column("adapter_name", sa.String(length=32), nullable=False),
        sa.Column("operating_mode", sa.String(length=32), nullable=False),
        sa.Column("account_currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("initial_balance", sa.Float(), nullable=False),
        sa.Column("balance", sa.Float(), nullable=False),
        sa.Column("equity", sa.Float(), nullable=False),
        sa.Column("realized_pnl", sa.Float(), nullable=False, server_default="0"),
        sa.Column("margin_used", sa.Float(), nullable=False, server_default="0"),
        sa.Column("free_margin", sa.Float(), nullable=False),
        sa.Column("leverage", sa.Float(), nullable=False, server_default="30"),
        sa.Column("reconciliation_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "datasets",
        sa.Column("dataset_id", sa.String(length=64), primary_key=True),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("file_format", sa.String(length=16), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_adapter", sa.String(length=32), nullable=False),
        sa.Column("quality_passed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("quality_report", sa.JSON(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_datasets_symbol", "datasets", ["symbol"])
    op.create_index("ix_datasets_timeframe", "datasets", ["timeframe"])

    op.create_table(
        "market_bars_meta",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "dataset_id",
            sa.String(length=64),
            sa.ForeignKey("datasets.dataset_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("open_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("feed_state", sa.String(length=16), nullable=False),
        sa.Column("spread_pips", sa.Float(), nullable=False, server_default="0"),
        sa.UniqueConstraint("symbol", "timeframe", "open_time_utc", name="uq_bars_sym_tf_time"),
    )
    op.create_index("ix_market_bars_meta_symbol", "market_bars_meta", ["symbol"])

    op.create_table(
        "economic_calendar_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("impact", sa.String(length=16), nullable=False),
        sa.Column("period_label", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("release_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actual", sa.Float(), nullable=True),
        sa.Column("forecast", sa.Float(), nullable=True),
        sa.Column("previous", sa.Float(), nullable=True),
        sa.Column("revised_previous", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="calendar"),
        sa.UniqueConstraint("event_id", "revision_seq", name="uq_cal_event_rev"),
    )
    op.create_index("ix_economic_calendar_events_event_id", "economic_calendar_events", ["event_id"])
    op.create_index(
        "ix_cal_currency_available",
        "economic_calendar_events",
        ["currency", "available_at_utc"],
    )

    op.create_table(
        "macro_series",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("series_id", sa.String(length=64), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("period_label", sa.String(length=64), nullable=False),
        sa.Column("release_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("previous", sa.Float(), nullable=True),
        sa.Column("revised_previous", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="macro"),
        sa.UniqueConstraint("series_id", "period_label", "revision_seq", name="uq_macro_series_rev"),
    )
    op.create_index("ix_macro_series_series_id", "macro_series", ["series_id"])
    op.create_index("ix_macro_series_avail", "macro_series", ["series_id", "available_at_utc"])

    op.create_table(
        "operating_mode_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("from_mode", sa.String(length=32), nullable=False),
        sa.Column("to_mode", sa.String(length=32), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.Column("transitioned_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_operating_mode_audit_ts", "operating_mode_audit", ["transitioned_at_utc"])

    op.create_table(
        "signals",
        sa.Column("signal_id", sa.String(length=64), primary_key=True),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("strategy_version", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("regime", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("signal_fingerprint", sa.String(length=128), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_signals_strategy_id", "signals", ["strategy_id"])
    op.create_index("ix_signals_symbol", "signals", ["symbol"])
    op.create_index("ix_signals_ts_utc", "signals", ["ts_utc"])
    op.create_index("ix_signals_fingerprint", "signals", ["signal_fingerprint"])

    op.create_table(
        "orders",
        sa.Column("order_id", sa.String(length=64), primary_key=True),
        sa.Column("client_order_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("broker_order_id", sa.String(length=64), nullable=True),
        sa.Column(
            "account_id",
            sa.String(length=64),
            sa.ForeignKey("broker_accounts.account_id"),
            nullable=False,
        ),
        sa.Column(
            "signal_id",
            sa.String(length=64),
            sa.ForeignKey("signals.signal_id"),
            nullable=True,
        ),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requested_lots", sa.Float(), nullable=False),
        sa.Column("filled_lots", sa.Float(), nullable=False, server_default="0"),
        sa.Column("requested_price", sa.Float(), nullable=True),
        sa.Column("avg_fill_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("reason", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_orders_broker_order_id", "orders", ["broker_order_id"])
    op.create_index("ix_orders_strategy_id", "orders", ["strategy_id"])
    op.create_index("ix_orders_symbol", "orders", ["symbol"])
    op.create_index("ix_orders_status", "orders", ["status"])

    op.create_table(
        "order_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "order_id",
            sa.String(length=64),
            sa.ForeignKey("orders.order_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(length=32), nullable=False),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("message", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_order_events_order_id", "order_events", ["order_id"])

    op.create_table(
        "fills",
        sa.Column("fill_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "order_id",
            sa.String(length=64),
            sa.ForeignKey("orders.order_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("broker_deal_id", sa.String(length=64), nullable=True),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("lots", sa.Float(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("commission_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("slippage_pips", sa.Float(), nullable=False, server_default="0"),
        sa.Column("filled_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_fills_order_id", "fills", ["order_id"])
    op.create_index("ix_fills_symbol", "fills", ["symbol"])

    op.create_table(
        "positions",
        sa.Column("position_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "account_id",
            sa.String(length=64),
            sa.ForeignKey("broker_accounts.account_id"),
            nullable=False,
        ),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="OPEN"),
        sa.Column("lots", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("current_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("unrealized_pnl_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("realized_pnl_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("swap_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("commission_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("risk_amount_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("opened_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_positions_strategy_id", "positions", ["strategy_id"])
    op.create_index("ix_positions_symbol", "positions", ["symbol"])
    op.create_index("ix_positions_status", "positions", ["status"])

    op.create_table(
        "portfolio_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "account_id",
            sa.String(length=64),
            sa.ForeignKey("broker_accounts.account_id"),
            nullable=False,
        ),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("balance", sa.Float(), nullable=False),
        sa.Column("equity", sa.Float(), nullable=False),
        sa.Column("margin_used", sa.Float(), nullable=False),
        sa.Column("free_margin", sa.Float(), nullable=False),
        sa.Column("open_risk_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("drawdown_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("exposure_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_portfolio_snapshots_account", "portfolio_snapshots", ["account_id"])
    op.create_index("ix_portfolio_snapshots_ts", "portfolio_snapshots", ["ts_utc"])

    op.create_table(
        "risk_decisions",
        sa.Column("decision_id", sa.String(length=64), primary_key=True),
        sa.Column("client_order_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("approved_lots", sa.Float(), nullable=False, server_default="0"),
        sa.Column("estimated_risk_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("estimated_risk_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("required_margin_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("veto_reasons", sa.JSON(), nullable=False),
        sa.Column("checks_passed", sa.JSON(), nullable=False),
        sa.Column("decided_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_risk_decisions_client_order_id", "risk_decisions", ["client_order_id"])
    op.create_index("ix_risk_decisions_symbol", "risk_decisions", ["symbol"])

    op.create_table(
        "kill_switch_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reason", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("triggered_by", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "journal_entries",
        sa.Column("entry_id", sa.String(length=64), primary_key=True),
        sa.Column("position_id", sa.String(length=64), nullable=True),
        sa.Column("symbol", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="TRADE_NOTE"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.JSON(), nullable=False),
        sa.Column("realized_pnl_acct", sa.Float(), nullable=True),
        sa.Column("author", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_journal_entries_position_id", "journal_entries", ["position_id"])

    op.create_table(
        "ai_runs",
        sa.Column("run_id", sa.String(length=64), primary_key=True),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("provider_mode", sa.String(length=32), nullable=False, server_default="mock"),
        sa.Column("uncertainty", sa.String(length=32), nullable=False),
        sa.Column("uncertainty_reasons", sa.JSON(), nullable=False),
        sa.Column("evidence_ids", sa.JSON(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("structured_findings", sa.JSON(), nullable=False),
        sa.Column("token_usage", sa.JSON(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_runs_agent_id", "ai_runs", ["agent_id"])
    op.create_index("ix_ai_runs_symbol", "ai_runs", ["symbol"])

    op.create_table(
        "ai_evidence",
        sa.Column("evidence_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(length=64),
            sa.ForeignKey("ai_runs.run_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_evidence_run_id", "ai_evidence", ["run_id"])

    op.create_table(
        "audit_logs",
        sa.Column("audit_id", sa.String(length=64), primary_key=True),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_actor", "audit_logs", ["actor"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_ts_utc", "audit_logs", ["ts_utc"])

    op.create_table(
        "users_roles",
        sa.Column("user_id", sa.String(length=64), primary_key=True),
        sa.Column("username", sa.String(length=64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "user_sessions",
        sa.Column("jti", sa.String(length=64), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users_roles.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("issued_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])


def _downgrade_core() -> None:
    op.drop_table("user_sessions")
    op.drop_table("users_roles")
    op.drop_table("audit_logs")
    op.drop_table("ai_evidence")
    op.drop_table("ai_runs")
    op.drop_table("journal_entries")
    op.drop_table("kill_switch_state")
    op.drop_table("risk_decisions")
    op.drop_table("portfolio_snapshots")
    op.drop_table("positions")
    op.drop_table("fills")
    op.drop_table("order_events")
    op.drop_table("orders")
    op.drop_table("signals")
    op.drop_table("operating_mode_audit")
    op.drop_table("macro_series")
    op.drop_table("economic_calendar_events")
    op.drop_table("market_bars_meta")
    op.drop_table("datasets")
    op.drop_table("broker_accounts")
    op.drop_table("instruments")


def _upgrade_lab() -> None:
    op.create_table(
        "strategies",
        sa.Column("strategy_id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("family", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_hypothesis", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "strategy_versions",
        sa.Column("version_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "strategy_id",
            sa.String(length=64),
            sa.ForeignKey("strategies.strategy_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("code_commit", sa.String(length=64), nullable=False, server_default="workspace"),
        sa.Column("dataset_provenance", sa.JSON(), nullable=False),
        sa.Column("validation_metrics", sa.JSON(), nullable=False),
        sa.Column("rollback_parent_version_id", sa.String(length=64), nullable=True),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("strategy_id", "version", name="uq_strategy_version"),
    )
    op.create_index("ix_strategy_versions_state", "strategy_versions", ["state"])

    op.create_table(
        "strategy_approvals",
        sa.Column("approval_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "version_id",
            sa.String(length=64),
            sa.ForeignKey("strategy_versions.version_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_state", sa.String(length=32), nullable=False),
        sa.Column("to_state", sa.String(length=32), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("actor_role", sa.String(length=24), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "holdout_locks",
        sa.Column("lock_id", sa.String(length=64), primary_key=True),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("holdout_start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("holdout_end_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("slice_sha256", sa.String(length=64), nullable=False),
        sa.Column("access_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_holdout_locks_dataset_id", "holdout_locks", ["dataset_id"])

    op.create_table(
        "backtest_runs",
        sa.Column("backtest_id", sa.String(length=64), primary_key=True),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("version_id", sa.String(length=64), nullable=True),
        sa.Column("engine_type", sa.String(length=32), nullable=False),
        sa.Column("symbols_json", sa.JSON(), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("assumptions_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="COMPLETED"),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_backtest_runs_strategy_id", "backtest_runs", ["strategy_id"])

    op.create_table(
        "experiments",
        sa.Column("experiment_id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("objective_metric", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="CREATED"),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_experiments_strategy_id", "experiments", ["strategy_id"])

    op.create_table(
        "experiment_trials",
        sa.Column("trial_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "experiment_id",
            sa.String(length=64),
            sa.ForeignKey("experiments.experiment_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trial_number", sa.Integer(), nullable=False),
        sa.Column("params_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("failure_reason", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "self_improvement_cycles",
        sa.Column("cycle_id", sa.String(length=64), primary_key=True),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("diagnosis_sample_size", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=48), nullable=False),
        sa.Column("hypothesis_json", sa.JSON(), nullable=False),
        sa.Column("validation_summary", sa.JSON(), nullable=False),
        sa.Column("recommended_version_id", sa.String(length=64), nullable=True),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_self_imp_strategy_id", "self_improvement_cycles", ["strategy_id"])

    op.create_table(
        "shadow_positions",
        sa.Column("shadow_position_id", sa.String(length=64), primary_key=True),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("lots", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("pnl_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="OPEN"),
        sa.Column("opened_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_shadow_positions_strategy_id", "shadow_positions", ["strategy_id"])

    op.create_table(
        "shadow_evaluations",
        sa.Column("evaluation_id", sa.String(length=64), primary_key=True),
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("champion_version_id", sa.String(length=64), nullable=True),
        sa.Column("trades_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_pnl_acct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sharpe_ratio", sa.Float(), nullable=True),
        sa.Column("max_drawdown_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("recommendation", sa.String(length=32), nullable=False, server_default="CONTINUE_SHADOW"),
        sa.Column("evaluated_at_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shadow_evaluations_version_id", "shadow_evaluations", ["version_id"])


def _downgrade_lab() -> None:
    op.drop_table("shadow_evaluations")
    op.drop_table("shadow_positions")
    op.drop_table("self_improvement_cycles")
    op.drop_table("experiment_trials")
    op.drop_table("experiments")
    op.drop_table("backtest_runs")
    op.drop_table("holdout_locks")
    op.drop_table("strategy_approvals")
    op.drop_table("strategy_versions")
    op.drop_table("strategies")


def upgrade() -> None:
    scope = _current_scope()
    if scope in ("core", "all"):
        _upgrade_core()
    if scope in ("lab", "all"):
        _upgrade_lab()


def downgrade() -> None:
    scope = _current_scope()
    if scope in ("lab", "all"):
        _downgrade_lab()
    if scope in ("core", "all"):
        _downgrade_core()
