"""Broker-independent ExecutionEngine with intent-before-send, crash recovery, and ReconcileService."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ultron_common.enums import OrderSide, OrderStatus, OrderType, UserRole
from ultron_common.errors import (
    ConfigurationError,
    ReconciliationRequiredError,
    StateTransitionError,
)
from ultron_common.schemas import (
    BrokerHealthState,
    CalendarBlackoutWindow,
    FillRecord,
    FxRateLookup,
    MarketSnapshot,
    OrderRecord,
    OrderRequest,
    RiskDecision,
    VolatilityState,
)
from ultron_common.time_utils import now_utc
from ultron_execution.brokers import (
    BrokerAdapter,
    BrokerOrderResponse,
    ExecutionResult,
    StartupRecoveryReport,
)
from ultron_execution.state_machine import (
    IN_FLIGHT_RECOVERY_STATUSES,
    RECONCILIATION_EXIT_TARGETS,
    OrderStateMachine,
)
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_risk import RiskEngine, RiskPortfolioState
from ultron_storage import (
    AuditLogORM,
    BrokerAccountORM,
    FillORM,
    OrderEventORM,
    OrderORM,
    PositionORM,
    SignalORM,
    StorageEngines,
)
from ultron_universe import UniverseRegistry, default_universe, solve_conversion_rate


def _orm_to_order_record(row: OrderORM) -> OrderRecord:
    return OrderRecord(
        order_id=row.order_id,
        client_order_id=row.client_order_id,
        broker_order_id=row.broker_order_id,
        account_id=row.account_id,
        strategy_id=row.strategy_id,
        symbol=row.symbol,
        side=OrderSide(row.side),
        order_type=OrderType(row.order_type),
        status=OrderStatus(row.status),
        requested_lots=row.requested_lots,
        filled_lots=row.filled_lots,
        requested_price=row.requested_price,
        avg_fill_price=row.avg_fill_price,
        stop_loss=row.stop_loss,
        take_profit=row.take_profit,
        reason=row.reason,
        created_at_utc=row.created_at_utc,
        updated_at_utc=row.updated_at_utc,
    )


def _persist_fills_and_position_if_missing(
    session: Session,
    *,
    ord_row: OrderORM,
    universe: UniverseRegistry,
    account_currency: str,
    filled_lots: float,
    avg_fill_price: float,
    ts: datetime,
    broker_deal_id: str | None = None,
    commission_acct: float = 0.0,
    slippage_pips: float = 0.0,
    position_id: str | None = None,
    fx_rates: FxRateLookup | Mapping[str, float] | None = None,
) -> None:
    """Idempotently persist missing FillORM and PositionORM records for filled/partial orders."""
    if filled_lots <= 0 or avg_fill_price <= 0:
        return

    existing_fills = session.scalars(
        select(FillORM).where(FillORM.order_id == ord_row.order_id)
    ).all()
    existing_filled_lots = sum(float(f.lots) for f in existing_fills)
    delta_lots = round(filled_lots - existing_filled_lots, 8)
    if delta_lots > 1e-9:
        session.add(
            FillORM(
                fill_id=str(uuid4()),
                order_id=ord_row.order_id,
                broker_deal_id=broker_deal_id,
                symbol=ord_row.symbol,
                side=ord_row.side,
                lots=delta_lots,
                price=avg_fill_price,
                commission_acct=commission_acct,
                slippage_pips=slippage_pips,
                filled_at_utc=ts,
            )
        )

    pos_id = position_id or f"POS-{ord_row.order_id[:48]}"
    existing_pos = session.get(PositionORM, pos_id)
    if existing_pos is None and (position_id is not None or existing_filled_lots <= 1e-9):
        spec = universe.get(ord_row.symbol)
        rates_aug = dict(
            fx_rates.rates if isinstance(fx_rates, FxRateLookup) else (fx_rates or {})
        )
        if ord_row.symbol not in rates_aug:
            rates_aug[ord_row.symbol] = avg_fill_price
        q_rate, _ = solve_conversion_rate(spec.quote_currency, account_currency, rates_aug)
        sl_px = ord_row.stop_loss
        risk_acct = (
            filled_lots
            * (abs(avg_fill_price - sl_px) / spec.tick_size)
            * (spec.tick_value_quote * q_rate)
            + commission_acct
            if sl_px is not None and sl_px > 0
            else commission_acct
        )
        session.add(
            PositionORM(
                position_id=pos_id,
                account_id=ord_row.account_id,
                strategy_id=ord_row.strategy_id,
                symbol=ord_row.symbol,
                side=ord_row.side,
                status="OPEN",
                lots=filled_lots,
                entry_price=avg_fill_price,
                current_price=avg_fill_price,
                stop_loss=ord_row.stop_loss,
                take_profit=ord_row.take_profit,
                unrealized_pnl_acct=0.0,
                realized_pnl_acct=0.0,
                swap_acct=0.0,
                commission_acct=commission_acct,
                risk_amount_acct=round(risk_acct, 4),
                opened_at_utc=ts,
            )
        )
    elif existing_pos is not None and filled_lots > existing_pos.lots + 1e-9:
        existing_pos.lots = filled_lots
        existing_pos.entry_price = avg_fill_price
        existing_pos.current_price = avg_fill_price


class ReconcileService:
    """Authoritative reconciliation service for exiting RECONCILIATION_REQUIRED."""

    def __init__(
        self,
        storage: StorageEngines,
        broker: BrokerAdapter,
        *,
        universe: UniverseRegistry | None = None,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.storage = storage
        self.broker = broker
        self.universe = universe or default_universe()
        self.audit = audit_logger or AuditLogger()
        self.metrics = metrics or DEFAULT_METRICS

    def reconcile_order(
        self,
        order_id: str,
        *,
        actor: str,
        actor_role: UserRole | str,
        rationale: str = "",
        broker_response: BrokerOrderResponse | None = None,
        manual_target_status: OrderStatus | None = None,
        manual_filled_lots: float | None = None,
        manual_avg_fill_price: float | None = None,
    ) -> OrderRecord:
        """Resolve an order in RECONCILIATION_REQUIRED via matched broker record or OPERATOR/ADMIN audit."""
        role_str = actor_role.value if isinstance(actor_role, UserRole) else str(actor_role)

        # Fetch order details first, then release DB lock before querying broker if needed
        with self.storage.core_session() as session:
            ord_row = session.get(OrderORM, order_id)
            if ord_row is None:
                ord_row = session.scalar(
                    select(OrderORM).where(OrderORM.client_order_id == order_id)
                )
            if ord_row is None:
                raise KeyError(f"Order not found for reconciliation: {order_id}")
            current_status = OrderStatus(ord_row.status)
            if current_status != OrderStatus.RECONCILIATION_REQUIRED:
                raise StateTransitionError(
                    f"Order {ord_row.order_id} is in {current_status.value}, not RECONCILIATION_REQUIRED"
                )
            client_order_id = ord_row.client_order_id
            account_id = ord_row.account_id
            db_order_id = ord_row.order_id

        matched_resp = broker_response
        if matched_resp is None and manual_target_status is None:
            matched_resp = self.broker.get_order_by_client_id(client_order_id)

        has_matched_broker_record = (
            matched_resp is not None and matched_resp.status in RECONCILIATION_EXIT_TARGETS
        )

        if has_matched_broker_record:
            assert matched_resp is not None
            target_status = matched_resp.status
        elif manual_target_status is not None:
            if not rationale.strip():
                raise StateTransitionError(
                    "Manual reconciliation resolution requires a non-empty audit rationale"
                )
            target_status = manual_target_status
        else:
            raise ReconciliationRequiredError(
                f"No matched terminal/partial broker record found for {client_order_id} and no manual resolution provided"
            )

        OrderStateMachine.validate_transition(
            OrderStatus.RECONCILIATION_REQUIRED,
            target_status,
            via_reconcile=True,
            actor_role=role_str,
            has_matched_broker_record=has_matched_broker_record,
        )

        ts = now_utc()
        with self.storage.core_session() as session:
            ord_row = session.get(OrderORM, db_order_id)
            assert ord_row is not None
            ord_row.status = target_status.value
            ord_row.updated_at_utc = ts
            acct_row = session.get(BrokerAccountORM, account_id)
            acct_ccy = acct_row.account_currency if acct_row is not None else "USD"
            if matched_resp is not None:
                ord_row.broker_order_id = matched_resp.broker_order_id or ord_row.broker_order_id
                ord_row.filled_lots = matched_resp.filled_lots
                ord_row.avg_fill_price = matched_resp.avg_fill_price
                ord_row.reason = matched_resp.message or f"Reconciled via broker ({role_str})"
                if (
                    matched_resp.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED)
                    and matched_resp.filled_lots > 0
                    and matched_resp.avg_fill_price is not None
                ):
                    _persist_fills_and_position_if_missing(
                        session,
                        ord_row=ord_row,
                        universe=self.universe,
                        account_currency=acct_ccy,
                        filled_lots=matched_resp.filled_lots,
                        avg_fill_price=matched_resp.avg_fill_price,
                        ts=ts,
                        broker_deal_id=matched_resp.broker_deal_id,
                        commission_acct=matched_resp.commission_acct,
                        slippage_pips=matched_resp.slippage_pips,
                        position_id=matched_resp.raw_metadata.get("position_id"),
                    )
            else:
                if manual_filled_lots is not None:
                    ord_row.filled_lots = manual_filled_lots
                if manual_avg_fill_price is not None:
                    ord_row.avg_fill_price = manual_avg_fill_price
                ord_row.reason = f"Manual reconcile ({role_str}): {rationale.strip()}"
                if (
                    target_status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED)
                    and ord_row.filled_lots > 0
                    and ord_row.avg_fill_price is not None
                ):
                    _persist_fills_and_position_if_missing(
                        session,
                        ord_row=ord_row,
                        universe=self.universe,
                        account_currency=acct_ccy,
                        filled_lots=ord_row.filled_lots,
                        avg_fill_price=ord_row.avg_fill_price,
                        ts=ts,
                    )

            session.add(
                OrderEventORM(
                    order_id=ord_row.order_id,
                    from_status=OrderStatus.RECONCILIATION_REQUIRED.value,
                    to_status=target_status.value,
                    message=ord_row.reason[:512],
                    payload_json={
                        "actor": actor,
                        "actor_role": role_str,
                        "has_matched_broker_record": has_matched_broker_record,
                        "rationale": rationale,
                    },
                    created_at_utc=ts,
                )
            )
            session.add(
                AuditLogORM(
                    audit_id=str(uuid4()),
                    actor=actor,
                    role=role_str,
                    action="ORDER_RECONCILE",
                    resource=f"order:{ord_row.order_id}",
                    outcome=target_status.value,
                    details_json={
                        "client_order_id": client_order_id,
                        "has_matched_broker_record": has_matched_broker_record,
                        "rationale": rationale,
                    },
                    ts_utc=ts,
                )
            )
            session.flush()

            # Lift account freeze only when zero RECONCILIATION_REQUIRED orders remain
            remaining = session.scalar(
                select(OrderORM.order_id).where(
                    OrderORM.account_id == account_id,
                    OrderORM.status == OrderStatus.RECONCILIATION_REQUIRED.value,
                )
            )
            acct = session.get(BrokerAccountORM, account_id)
            if acct is not None:
                acct.reconciliation_required = remaining is not None
                acct.updated_at_utc = ts

            result = _orm_to_order_record(ord_row)

        self.metrics.inc("orders_reconciled_total", labels={"status": target_status.value})
        self.audit.record(
            actor=actor,
            role=role_str,
            action="ORDER_RECONCILE",
            resource=f"order:{db_order_id}",
            outcome=target_status.value,
            details={"client_order_id": client_order_id, "rationale": rationale},
        )
        return result


class ExecutionEngine:
    """Broker-independent execution coordinator with mandatory RiskEngine and crash recovery."""

    def __init__(
        self,
        *,
        broker: BrokerAdapter,
        risk_engine: RiskEngine,
        storage: StorageEngines,
        universe: UniverseRegistry | None = None,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        if risk_engine is None:
            raise ConfigurationError("ExecutionEngine requires a non-null RiskEngine")
        self.broker = broker
        self.risk_engine = risk_engine
        self.storage = storage
        self.universe = universe or default_universe()
        self.audit = audit_logger or AuditLogger()
        self.metrics = metrics or DEFAULT_METRICS
        self.reconcile_service = ReconcileService(
            storage=self.storage,
            broker=self.broker,
            universe=self.universe,
            audit_logger=self.audit,
            metrics=self.metrics,
        )

    def _ensure_account_exists(self) -> tuple[str, bool]:
        acct_snap = self.broker.get_account()
        with self.storage.core_session() as session:
            acct = session.get(BrokerAccountORM, acct_snap.account_id)
            if acct is None:
                acct = BrokerAccountORM(
                    account_id=acct_snap.account_id,
                    adapter_name=self.broker.adapter_id,
                    operating_mode=acct_snap.operating_mode.value,
                    account_currency=acct_snap.account_currency,
                    initial_balance=acct_snap.initial_balance,
                    balance=acct_snap.balance,
                    equity=acct_snap.equity,
                    realized_pnl=acct_snap.realized_pnl,
                    margin_used=acct_snap.margin_used,
                    free_margin=acct_snap.free_margin,
                    leverage=acct_snap.leverage,
                    reconciliation_required=acct_snap.reconciliation_required,
                    is_active=True,
                    updated_at_utc=now_utc(),
                )
                session.add(acct)
                session.flush()
            unresolved = session.scalar(
                select(OrderORM.order_id).where(
                    OrderORM.account_id == acct.account_id,
                    OrderORM.status == OrderStatus.RECONCILIATION_REQUIRED.value,
                )
            )
            freeze = bool(acct.reconciliation_required or unresolved is not None)
            if freeze and not acct.reconciliation_required:
                acct.reconciliation_required = True
            return acct.account_id, freeze

    def submit_order(
        self,
        request: OrderRequest,
        *,
        market_snapshot: MarketSnapshot | None,
        portfolio: RiskPortfolioState | None = None,
        volatility_state: VolatilityState | None = None,
        calendar_blackouts: Sequence[CalendarBlackoutWindow] = (),
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        broker_health: BrokerHealthState | None = None,
    ) -> ExecutionResult:
        """Execute an OrderRequest through RiskEngine + durable intent-before-send."""
        account_id, db_freeze = self._ensure_account_exists()

        # 1. Idempotency check (read-only short session)
        with self.storage.core_session() as session:
            existing = session.scalar(
                select(OrderORM).where(OrderORM.client_order_id == request.client_order_id)
            )
            if existing is not None:
                fills = [
                    FillRecord(
                        fill_id=f.fill_id,
                        order_id=f.order_id,
                        broker_deal_id=f.broker_deal_id,
                        symbol=f.symbol,
                        side=OrderSide(f.side),
                        lots=f.lots,
                        price=f.price,
                        commission_acct=f.commission_acct,
                        slippage_pips=f.slippage_pips,
                        filled_at_utc=f.filled_at_utc,
                    )
                    for f in session.scalars(
                        select(FillORM).where(FillORM.order_id == existing.order_id)
                    ).all()
                ]
                return ExecutionResult(
                    order=_orm_to_order_record(existing),
                    fills=fills,
                    idempotent_replay=True,
                    reconciliation_freeze_triggered=(
                        OrderStatus(existing.status) == OrderStatus.RECONCILIATION_REQUIRED
                    ),
                )

        # 2. Gather broker health & portfolio state if not explicitly injected
        health = broker_health or self.broker.health_check()
        if db_freeze:
            health = health.model_copy(update={"reconciliation_required": True})

        if portfolio is None:
            acct_snap = self.broker.get_account()
            open_pos = self.broker.get_positions()
            eff_portfolio = RiskPortfolioState(
                account_id=acct_snap.account_id,
                account_currency=acct_snap.account_currency,
                equity_acct=max(acct_snap.equity, 1e-6),
                free_margin_acct=max(acct_snap.free_margin, 0.0),
                account_leverage=acct_snap.leverage,
                open_positions=open_pos,
                operating_mode=acct_snap.operating_mode,
                reconciliation_required=db_freeze or acct_snap.reconciliation_required,
            )
        else:
            eff_portfolio = portfolio.model_copy(
                update={"reconciliation_required": portfolio.reconciliation_required or db_freeze}
            )

        # 3. Mandatory RiskEngine veto gate (cannot be bypassed)
        risk_decision: RiskDecision = self.risk_engine.evaluate_order(
            request,
            portfolio=eff_portfolio,
            market_snapshot=market_snapshot,
            volatility_state=volatility_state,
            calendar_blackouts=calendar_blackouts,
            fx_rates=fx_rates,
            broker_health=health,
            as_of_utc=market_snapshot.ts_utc if market_snapshot else now_utc(),
        )

        canonical_sym = risk_decision.symbol
        order_id = str(uuid4())
        ts = now_utc()

        if not risk_decision.approved:
            OrderStateMachine.validate_transition(OrderStatus.CREATED, OrderStatus.VALIDATED)
            OrderStateMachine.validate_transition(OrderStatus.VALIDATED, OrderStatus.RISK_REJECTED)
            with self.storage.core_session() as session:
                db_signal_id = (
                    request.signal_id
                    if request.signal_id and session.get(SignalORM, request.signal_id) is not None
                    else None
                )
                row = OrderORM(
                    order_id=order_id,
                    client_order_id=request.client_order_id,
                    account_id=account_id,
                    signal_id=db_signal_id,
                    strategy_id=request.strategy_id,
                    symbol=canonical_sym,
                    side=request.side.value,
                    order_type=request.order_type.value,
                    status=OrderStatus.RISK_REJECTED.value,
                    requested_lots=request.requested_lots or 0.01,
                    filled_lots=0.0,
                    requested_price=request.entry_price,
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit,
                    reason="; ".join(risk_decision.veto_reasons)[:512],
                    created_at_utc=request.created_at_utc,
                    updated_at_utc=ts,
                )
                session.add(row)
                session.flush()
                session.add_all(
                    [
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.CREATED.value,
                            to_status=OrderStatus.VALIDATED.value,
                            message="Order schema validated",
                            payload_json={},
                            created_at_utc=ts,
                        ),
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.VALIDATED.value,
                            to_status=OrderStatus.RISK_REJECTED.value,
                            message=row.reason,
                            payload_json={"veto_reasons": risk_decision.veto_reasons},
                            created_at_utc=ts,
                        ),
                    ]
                )
                order_rec = _orm_to_order_record(row)
            return ExecutionResult(order=order_rec, risk_decision=risk_decision)

        # 4. Intent-before-send persistence: commit PERSISTED_INTENT BEFORE broker I/O!
        OrderStateMachine.validate_transition(OrderStatus.CREATED, OrderStatus.VALIDATED)
        OrderStateMachine.validate_transition(OrderStatus.VALIDATED, OrderStatus.RISK_APPROVED)
        OrderStateMachine.validate_transition(OrderStatus.RISK_APPROVED, OrderStatus.PERSISTED_INTENT)

        with self.storage.core_session() as session:
            db_signal_id = (
                request.signal_id
                if request.signal_id and session.get(SignalORM, request.signal_id) is not None
                else None
            )
            row = OrderORM(
                order_id=order_id,
                client_order_id=request.client_order_id,
                account_id=account_id,
                signal_id=db_signal_id,
                strategy_id=request.strategy_id,
                symbol=canonical_sym,
                side=request.side.value,
                order_type=request.order_type.value,
                status=OrderStatus.PERSISTED_INTENT.value,
                requested_lots=risk_decision.approved_lots,
                filled_lots=0.0,
                requested_price=request.entry_price,
                stop_loss=request.stop_loss,
                take_profit=request.take_profit,
                reason="Persisted intent prior to broker dispatch",
                created_at_utc=request.created_at_utc,
                updated_at_utc=ts,
            )
            session.add(row)
            session.flush()
            session.add_all(
                [
                    OrderEventORM(
                        order_id=order_id,
                        from_status=OrderStatus.CREATED.value,
                        to_status=OrderStatus.VALIDATED.value,
                        message="Order validated",
                        payload_json={"signal_id": request.signal_id},
                        created_at_utc=ts,
                    ),
                    OrderEventORM(
                        order_id=order_id,
                        from_status=OrderStatus.VALIDATED.value,
                        to_status=OrderStatus.RISK_APPROVED.value,
                        message=f"Risk approved {risk_decision.approved_lots} lots",
                        payload_json={"decision_id": risk_decision.decision_id},
                        created_at_utc=ts,
                    ),
                    OrderEventORM(
                        order_id=order_id,
                        from_status=OrderStatus.RISK_APPROVED.value,
                        to_status=OrderStatus.PERSISTED_INTENT.value,
                        message="Intent committed before broker call",
                        payload_json={},
                        created_at_utc=ts,
                    ),
                ]
            )
        # DB session is now COMMITTED and CLOSED — no write lock held during broker I/O!

        # 5. Call broker adapter outside any DB lock (NO blind retries!)
        broker_resp: BrokerOrderResponse
        broker_error: str | None = None
        try:
            broker_resp = self.broker.submit_order(
                request,
                request.client_order_id,
                approved_lots=risk_decision.approved_lots,
            )
        except Exception as exc:
            broker_error = str(exc)
            broker_resp = BrokerOrderResponse(
                client_order_id=request.client_order_id,
                status=OrderStatus.UNKNOWN_OUTCOME,
                message=f"Broker dispatch exception: {broker_error}",
            )

        # 6. Persist broker outcome in a fresh short DB session
        ts_after = now_utc()
        persisted_fills: list[FillRecord] = []
        freeze_triggered = False

        with self.storage.core_session() as session:
            ord_row = session.get(OrderORM, order_id)
            assert ord_row is not None
            row = ord_row

            if broker_resp.status in (OrderStatus.UNKNOWN_OUTCOME, OrderStatus.RECONCILIATION_REQUIRED):
                OrderStateMachine.validate_transition(
                    OrderStatus.PERSISTED_INTENT, OrderStatus.UNKNOWN_OUTCOME
                )
                OrderStateMachine.validate_transition(
                    OrderStatus.UNKNOWN_OUTCOME, OrderStatus.RECONCILIATION_REQUIRED
                )
                row.status = OrderStatus.RECONCILIATION_REQUIRED.value
                row.reason = (broker_resp.message or "Unknown broker outcome")[:512]
                row.updated_at_utc = ts_after
                session.add_all(
                    [
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.PERSISTED_INTENT.value,
                            to_status=OrderStatus.UNKNOWN_OUTCOME.value,
                            message=row.reason,
                            payload_json={},
                            created_at_utc=ts_after,
                        ),
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.UNKNOWN_OUTCOME.value,
                            to_status=OrderStatus.RECONCILIATION_REQUIRED.value,
                            message="Frozen until reconciled; no blind retries",
                            payload_json={},
                            created_at_utc=ts_after,
                        ),
                    ]
                )
                acct = session.get(BrokerAccountORM, account_id)
                if acct is not None:
                    acct.reconciliation_required = True
                    acct.updated_at_utc = ts_after
                freeze_triggered = True
                self.metrics.inc("execution_reconciliation_freeze_total", labels={"symbol": canonical_sym})
                self.audit.record(
                    actor="execution_engine",
                    role="SYSTEM",
                    action="RECONCILIATION_FREEZE",
                    resource=f"order:{order_id}",
                    outcome="FROZEN",
                    details={"client_order_id": request.client_order_id, "reason": row.reason},
                )
            else:
                OrderStateMachine.validate_transition(
                    OrderStatus.PERSISTED_INTENT, OrderStatus.SUBMITTED
                )
                session.add(
                    OrderEventORM(
                        order_id=order_id,
                        from_status=OrderStatus.PERSISTED_INTENT.value,
                        to_status=OrderStatus.SUBMITTED.value,
                        message="Submitted to broker",
                        payload_json={"broker_order_id": broker_resp.broker_order_id},
                        created_at_utc=ts_after,
                    )
                )
                if broker_resp.status != OrderStatus.SUBMITTED:
                    OrderStateMachine.validate_transition(
                        OrderStatus.SUBMITTED, broker_resp.status
                    )
                    session.add(
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.SUBMITTED.value,
                            to_status=broker_resp.status.value,
                            message=broker_resp.message[:512],
                            payload_json=broker_resp.raw_metadata,
                            created_at_utc=ts_after,
                        )
                    )
                row.status = broker_resp.status.value
                row.broker_order_id = broker_resp.broker_order_id
                row.filled_lots = broker_resp.filled_lots
                row.avg_fill_price = broker_resp.avg_fill_price
                row.reason = broker_resp.message[:512]
                row.updated_at_utc = ts_after

                if (
                    broker_resp.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED)
                    and broker_resp.filled_lots > 0
                    and broker_resp.avg_fill_price is not None
                ):
                    if not broker_resp.raw_metadata.get("persisted_in_db"):
                        _persist_fills_and_position_if_missing(
                            session,
                            ord_row=row,
                            universe=self.universe,
                            account_currency=eff_portfolio.account_currency,
                            filled_lots=broker_resp.filled_lots,
                            avg_fill_price=broker_resp.avg_fill_price,
                            ts=ts_after,
                            broker_deal_id=broker_resp.broker_deal_id,
                            commission_acct=broker_resp.commission_acct,
                            slippage_pips=broker_resp.slippage_pips,
                            position_id=broker_resp.raw_metadata.get("position_id"),
                            fx_rates=fx_rates,
                        )
                    session.flush()
                    for f in session.scalars(
                        select(FillORM).where(FillORM.order_id == order_id)
                    ).all():
                        persisted_fills.append(
                            FillRecord(
                                fill_id=f.fill_id,
                                order_id=f.order_id,
                                broker_deal_id=f.broker_deal_id,
                                symbol=f.symbol,
                                side=OrderSide(f.side),
                                lots=f.lots,
                                price=f.price,
                                commission_acct=f.commission_acct,
                                slippage_pips=f.slippage_pips,
                                filled_at_utc=f.filled_at_utc,
                            )
                        )

            order_rec = _orm_to_order_record(row)

        self.metrics.inc(
            "orders_submitted_total",
            labels={"status": order_rec.status.value, "symbol": canonical_sym},
        )
        return ExecutionResult(
            order=order_rec,
            risk_decision=risk_decision,
            fills=persisted_fills,
            idempotent_replay=False,
            reconciliation_freeze_triggered=freeze_triggered,
        )

    def recover_on_startup(self, account_id: str | None = None) -> StartupRecoveryReport:
        """Scan in-flight orders on startup, cancel confirmed-unsent intents, freeze unresolved ones."""
        target_account = account_id or self.broker.get_account().account_id
        in_flight_values = [s.value for s in IN_FLIGHT_RECOVERY_STATUSES]

        with self.storage.core_session() as session:
            rows = session.scalars(
                select(OrderORM).where(
                    OrderORM.account_id == target_account,
                    OrderORM.status.in_(in_flight_values),
                )
            ).all()
            pending_snapshots = [
                (r.order_id, r.client_order_id, OrderStatus(r.status)) for r in rows
            ]
            already_recon = session.scalars(
                select(OrderORM.order_id).where(
                    OrderORM.account_id == target_account,
                    OrderORM.status == OrderStatus.RECONCILIATION_REQUIRED.value,
                )
            ).all()

        cancelled_ids: list[str] = []
        reconciled_ids: list[str] = []
        recon_required_ids: list[str] = list(already_recon)

        # Query broker outside DB locks for every in-flight order
        for order_id, client_order_id, current_status in pending_snapshots:
            broker_resp: BrokerOrderResponse | None = None
            query_failed = False
            try:
                broker_resp = self.broker.get_order_by_client_id(client_order_id)
            except Exception:
                query_failed = True

            ts = now_utc()
            with self.storage.core_session() as session:
                row = session.get(OrderORM, order_id)
                if row is None:
                    continue
                if (
                    not query_failed
                    and current_status == OrderStatus.PERSISTED_INTENT
                    and broker_resp is None
                ):
                    # Confirmed unsent intent -> safe to cancel
                    OrderStateMachine.validate_transition(
                        OrderStatus.PERSISTED_INTENT, OrderStatus.CANCELLED
                    )
                    row.status = OrderStatus.CANCELLED.value
                    row.reason = "Startup recovery: confirmed unsent intent cancelled"
                    row.updated_at_utc = ts
                    session.add(
                        OrderEventORM(
                            order_id=order_id,
                            from_status=OrderStatus.PERSISTED_INTENT.value,
                            to_status=OrderStatus.CANCELLED.value,
                            message=row.reason,
                            payload_json={},
                            created_at_utc=ts,
                        )
                    )
                    cancelled_ids.append(order_id)
                elif (
                    not query_failed
                    and broker_resp is not None
                    and current_status != OrderStatus.UNKNOWN_OUTCOME
                    and broker_resp.status
                    in (
                        OrderStatus.FILLED,
                        OrderStatus.PARTIALLY_FILLED,
                        OrderStatus.CANCELLED,
                        OrderStatus.EXPIRED,
                        OrderStatus.BROKER_REJECTED,
                    )
                    and OrderStateMachine.can_transition(current_status, broker_resp.status)
                ):
                    OrderStateMachine.validate_transition(current_status, broker_resp.status)
                    row.status = broker_resp.status.value
                    row.broker_order_id = broker_resp.broker_order_id or row.broker_order_id
                    row.filled_lots = broker_resp.filled_lots
                    row.avg_fill_price = broker_resp.avg_fill_price
                    row.reason = f"Startup recovery synced broker status: {broker_resp.status.value}"
                    row.updated_at_utc = ts
                    if (
                        broker_resp.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED)
                        and broker_resp.filled_lots > 0
                        and broker_resp.avg_fill_price is not None
                        and not broker_resp.raw_metadata.get("persisted_in_db")
                    ):
                        acct_row = session.get(BrokerAccountORM, target_account)
                        acct_ccy = acct_row.account_currency if acct_row is not None else "USD"
                        _persist_fills_and_position_if_missing(
                            session,
                            ord_row=row,
                            universe=self.universe,
                            account_currency=acct_ccy,
                            filled_lots=broker_resp.filled_lots,
                            avg_fill_price=broker_resp.avg_fill_price,
                            ts=ts,
                            broker_deal_id=broker_resp.broker_deal_id,
                            commission_acct=broker_resp.commission_acct,
                            slippage_pips=broker_resp.slippage_pips,
                            position_id=broker_resp.raw_metadata.get("position_id"),
                        )
                    session.add(
                        OrderEventORM(
                            order_id=order_id,
                            from_status=current_status.value,
                            to_status=broker_resp.status.value,
                            message=row.reason,
                            payload_json={},
                            created_at_utc=ts,
                        )
                    )
                    reconciled_ids.append(order_id)
                else:
                    # Unresolved / UNKNOWN_OUTCOME / broker query error -> RECONCILIATION_REQUIRED
                    OrderStateMachine.validate_transition(
                        current_status, OrderStatus.RECONCILIATION_REQUIRED
                    )
                    row.status = OrderStatus.RECONCILIATION_REQUIRED.value
                    row.reason = "Startup recovery: unresolved outcome requires reconciliation"
                    row.updated_at_utc = ts
                    session.add(
                        OrderEventORM(
                            order_id=order_id,
                            from_status=current_status.value,
                            to_status=OrderStatus.RECONCILIATION_REQUIRED.value,
                            message=row.reason,
                            payload_json={"query_failed": query_failed},
                            created_at_utc=ts,
                        )
                    )
                    recon_required_ids.append(order_id)

        freeze_active = len(recon_required_ids) > 0
        with self.storage.core_session() as session:
            acct = session.get(BrokerAccountORM, target_account)
            if acct is not None:
                acct.reconciliation_required = freeze_active
                acct.updated_at_utc = now_utc()

        return StartupRecoveryReport(
            scanned_count=len(pending_snapshots),
            cancelled_unsent_ids=cancelled_ids,
            reconciled_ids=reconciled_ids,
            reconciliation_required_ids=recon_required_ids,
            freeze_active=freeze_active,
        )
