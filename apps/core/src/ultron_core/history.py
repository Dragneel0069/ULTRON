"""Account-scoped, point-in-time inputs for both Core order paths."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ultron_common.time_utils import ensure_utc
from ultron_execution import BrokerAccountSnapshot
from ultron_storage.models import PortfolioSnapshotORM as Snapshot
from ultron_storage.models import PositionORM as Position


def risk_history(
    session: Session, account: BrokerAccountSnapshot, cutoff: datetime
) -> dict[str, Any]:
    cutoff = ensure_utc(cutoff)
    day = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    snapshots = (Snapshot.account_id == account.account_id, Snapshot.ts_utc <= cutoff)
    peak = session.scalar(select(func.max(Snapshot.equity)).where(*snapshots))

    def reference(start: datetime) -> float:
        previous = session.scalar(
            select(Snapshot.equity)
            .where(*snapshots, Snapshot.ts_utc < start)
            .order_by(Snapshot.ts_utc.desc(), Snapshot.id.desc())
            .limit(1)
        )
        if previous is None:
            return account.initial_balance
        if previous <= 0:
            raise ValueError("Invalid opening equity")
        return previous

    closed = (
        Position.account_id == account.account_id,
        Position.status == "CLOSED",
        Position.closed_at_utc <= cutoff,
    )

    def realized(start: datetime) -> float:
        # The paper broker debits commission at entry and credits P&L plus swap at exit.
        commission = session.scalar(
            select(func.sum(Position.commission_acct)).where(
                Position.account_id == account.account_id,
                Position.opened_at_utc >= start,
                Position.opened_at_utc <= cutoff,
            )
        )
        return float(
            session.scalar(
                select(func.sum(Position.realized_pnl_acct)).where(
                    *closed, Position.closed_at_utc >= start
                )
            )
            or 0
        ) - float(commission or 0)

    recent: list[float] = []
    lots = None
    for pnl, size in session.execute(
        select(Position.realized_pnl_acct - Position.commission_acct, Position.lots)
        .where(*closed)
        .order_by(Position.closed_at_utc.desc(), Position.position_id.desc())
    ):
        if not recent:
            lots = size
        if pnl >= 0:
            break
        recent.append(pnl)
    return dict(
        reference_equity_day_acct=reference(day),
        reference_equity_week_acct=reference(week),
        peak_equity_acct=max(account.initial_balance, peak or 0, account.equity),
        daily_realized_pnl_acct=realized(day),
        weekly_realized_pnl_acct=realized(week),
        consecutive_losses=len(recent),
        recent_closed_pnls_acct=recent[::-1],
        last_trade_lots=lots,
    )
