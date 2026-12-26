"""Shadow Trading Evaluator updating Lab DB `shadow_positions` & `shadow_evaluations`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal
from uuid import uuid4

from ultron_backtest.metrics import compute_performance_metrics
from ultron_backtest.models import BacktestTrade, EquityPoint, StrategyEvaluator
from ultron_backtest.simulator import EventDrivenSimulator, StrategyCallable
from ultron_common.enums import OrderSide, Timeframe
from ultron_common.schemas import BacktestAssumptions, Bar
from ultron_common.time_utils import now_utc
from ultron_lab_engine.models import ShadowEvaluationDTO, ShadowPositionDTO
from ultron_storage.db import StorageEngines
from ultron_storage.models import ShadowEvaluationORM, ShadowPositionORM


def _to_shadow_pos(row: ShadowPositionORM) -> ShadowPositionDTO:
    return ShadowPositionDTO(
        shadow_position_id=row.shadow_position_id,
        strategy_id=row.strategy_id,
        version_id=row.version_id,
        symbol=row.symbol,
        side=OrderSide(row.side),
        lots=row.lots,
        entry_price=row.entry_price,
        exit_price=row.exit_price,
        stop_loss=row.stop_loss,
        take_profit=row.take_profit,
        pnl_acct=row.pnl_acct,
        status="CLOSED" if row.status == "CLOSED" else "OPEN",
        opened_at_utc=row.opened_at_utc,
        closed_at_utc=row.closed_at_utc,
    )


def _to_shadow_eval(row: ShadowEvaluationORM) -> ShadowEvaluationDTO:
    rec: Literal["CONTINUE_SHADOW", "READY_FOR_APPROVAL", "REJECT_CHALLENGER"]
    if row.recommendation == "READY_FOR_APPROVAL":
        rec = "READY_FOR_APPROVAL"
    elif row.recommendation == "REJECT_CHALLENGER":
        rec = "REJECT_CHALLENGER"
    else:
        rec = "CONTINUE_SHADOW"
    return ShadowEvaluationDTO(
        evaluation_id=row.evaluation_id,
        version_id=row.version_id,
        champion_version_id=row.champion_version_id,
        trades_count=row.trades_count,
        net_pnl_acct=row.net_pnl_acct,
        sharpe_ratio=row.sharpe_ratio,
        max_drawdown_pct=row.max_drawdown_pct,
        recommendation=rec,
        evaluated_at_utc=row.evaluated_at_utc,
    )


class ShadowEvaluator:
    """Evaluates shadow/challenger strategies on replay or paper bars without live order authority."""

    def __init__(self, storage: StorageEngines) -> None:
        self._storage = storage
        self._simulator = EventDrivenSimulator()

    def open_position(
        self,
        *,
        strategy_id: str,
        version_id: str,
        symbol: str,
        side: OrderSide,
        lots: float,
        entry_price: float,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        opened_at_utc: datetime | None = None,
    ) -> ShadowPositionDTO:
        pos_id = str(uuid4())
        ts = opened_at_utc or now_utc()
        with self._storage.lab_session() as session:
            row = ShadowPositionORM(
                shadow_position_id=pos_id,
                strategy_id=strategy_id,
                version_id=version_id,
                symbol=symbol.strip().upper(),
                side=side.value,
                lots=lots,
                entry_price=entry_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                pnl_acct=0.0,
                status="OPEN",
                opened_at_utc=ts,
            )
            session.add(row)
            session.flush()
            return _to_shadow_pos(row)

    def close_position(
        self,
        shadow_position_id: str,
        *,
        exit_price: float,
        pnl_acct: float,
        closed_at_utc: datetime | None = None,
    ) -> ShadowPositionDTO:
        with self._storage.lab_session() as session:
            row = (
                session.query(ShadowPositionORM)
                .filter(ShadowPositionORM.shadow_position_id == shadow_position_id)
                .first()
            )
            if row is None:
                raise KeyError(f"ShadowPosition '{shadow_position_id}' not found")
            row.exit_price = exit_price
            row.pnl_acct = round(float(pnl_acct), 6)
            row.status = "CLOSED"
            row.closed_at_utc = closed_at_utc or now_utc()
            session.flush()
            return _to_shadow_pos(row)

    def step_bars(
        self,
        *,
        strategy_id: str,
        version_id: str,
        strategy: StrategyEvaluator | StrategyCallable,
        bars_by_symbol: Mapping[str, Sequence[Bar]],
        timeframe: Timeframe,
        champion_version_id: str | None = None,
        champion_net_pnl_acct: float | None = None,
        assumptions: BacktestAssumptions | None = None,
        min_trades_ready: int = 10,
    ) -> ShadowEvaluationDTO:
        """Simulate challenger on closed bars, persist `shadow_positions` & `shadow_evaluations`."""
        cfg = assumptions or BacktestAssumptions()
        res = self._simulator.run_portfolio(
            strategies=[strategy],
            bars_by_symbol=bars_by_symbol,
            timeframe=timeframe,
            assumptions=cfg,
        )

        with self._storage.lab_session() as session:
            for t in res.trades:
                session.add(
                    ShadowPositionORM(
                        shadow_position_id=str(uuid4()),
                        strategy_id=strategy_id,
                        version_id=version_id,
                        symbol=t.symbol,
                        side=t.side.value,
                        lots=t.lots,
                        entry_price=t.entry_price,
                        exit_price=t.exit_price,
                        stop_loss=t.stop_loss,
                        take_profit=t.take_profit,
                        pnl_acct=t.net_pnl_acct,
                        status="CLOSED",
                        opened_at_utc=t.entry_time_utc,
                        closed_at_utc=t.exit_time_utc,
                    )
                )
            session.flush()

            all_closed_rows = (
                session.query(ShadowPositionORM)
                .filter(
                    ShadowPositionORM.version_id == version_id,
                    ShadowPositionORM.status == "CLOSED",
                )
                .order_by(ShadowPositionORM.closed_at_utc.asc())
                .all()
            )
            trades_count = len(all_closed_rows)
            net_pnl = float(sum(r.pnl_acct for r in all_closed_rows))

            # Compute evaluation metrics across persisted shadow trades
            sharpe_val: float | None = (
                res.metrics.sharpe_ratio.value
                if res.metrics.sharpe_ratio.status == "OK"
                else None
            )
            max_dd_pct = (
                res.metrics.max_drawdown_pct.value
                if res.metrics.max_drawdown_pct.status == "OK"
                and res.metrics.max_drawdown_pct.value is not None
                else 0.0
            )
            if trades_count > len(res.trades) and all_closed_rows:
                synthetic_trades: list[BacktestTrade] = []
                synthetic_eq: list[EquityPoint] = []
                eq = float(cfg.initial_capital_acct)
                peak = eq
                for r in all_closed_rows:
                    eq += r.pnl_acct
                    peak = max(peak, eq)
                    dd = ((peak - eq) / peak) * 100.0 if peak > 0 else 0.0
                    ts = r.closed_at_utc or r.opened_at_utc
                    synthetic_trades.append(
                        BacktestTrade(
                            trade_id=r.shadow_position_id,
                            strategy_id=r.strategy_id,
                            symbol=r.symbol,
                            side=OrderSide(r.side),
                            lots=r.lots,
                            entry_time_utc=r.opened_at_utc,
                            exit_time_utc=ts,
                            entry_price=r.entry_price,
                            exit_price=r.exit_price or r.entry_price,
                            gross_pnl_acct=r.pnl_acct,
                            net_pnl_acct=r.pnl_acct,
                            exit_reason="SIGNAL",
                        )
                    )
                    synthetic_eq.append(
                        EquityPoint(
                            ts_utc=ts,
                            balance_acct=eq,
                            equity_acct=eq,
                            drawdown_pct=dd,
                        )
                    )
                agg_m = compute_performance_metrics(synthetic_trades, synthetic_eq, assumptions=cfg)
                sharpe_val = agg_m.sharpe_ratio.value if agg_m.sharpe_ratio.status == "OK" else None
                if (
                    agg_m.max_drawdown_pct.status == "OK"
                    and agg_m.max_drawdown_pct.value is not None
                ):
                    max_dd_pct = agg_m.max_drawdown_pct.value

            rec: Literal["CONTINUE_SHADOW", "READY_FOR_APPROVAL", "REJECT_CHALLENGER"]
            if trades_count < min_trades_ready:
                rec = "CONTINUE_SHADOW"
            elif net_pnl <= 0.0 or (
                champion_net_pnl_acct is not None and net_pnl < champion_net_pnl_acct
            ):
                rec = "REJECT_CHALLENGER"
            else:
                rec = "READY_FOR_APPROVAL"

            eval_row = ShadowEvaluationORM(
                evaluation_id=str(uuid4()),
                version_id=version_id,
                champion_version_id=champion_version_id,
                trades_count=trades_count,
                net_pnl_acct=round(net_pnl, 6),
                sharpe_ratio=sharpe_val,
                max_drawdown_pct=round(float(max_dd_pct), 6),
                recommendation=rec,
                evaluated_at_utc=now_utc(),
            )
            session.add(eval_row)
            session.flush()
            return _to_shadow_eval(eval_row)

    def list_positions(self, version_id: str | None = None) -> list[ShadowPositionDTO]:
        with self._storage.lab_session() as session:
            q = session.query(ShadowPositionORM)
            if version_id is not None:
                q = q.filter(ShadowPositionORM.version_id == version_id)
            rows = q.order_by(ShadowPositionORM.opened_at_utc.asc()).all()
            return [_to_shadow_pos(r) for r in rows]

    def list_evaluations(self, version_id: str | None = None) -> list[ShadowEvaluationDTO]:
        with self._storage.lab_session() as session:
            q = session.query(ShadowEvaluationORM)
            if version_id is not None:
                q = q.filter(ShadowEvaluationORM.version_id == version_id)
            rows = q.order_by(ShadowEvaluationORM.evaluated_at_utc.asc()).all()
            return [_to_shadow_eval(r) for r in rows]
