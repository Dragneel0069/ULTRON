"""Persistent PaperBroker backed by ultron_storage surviving process restarts."""

from collections.abc import Mapping
from datetime import datetime
from threading import RLock
from uuid import uuid4

from sqlalchemy import select

from ultron_common.enums import AdapterStatus, OperatingMode, OrderSide, OrderStatus, OrderType
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    FxRateLookup,
    MarketSnapshot,
    OrderRequest,
    PositionRecord,
)
from ultron_common.time_utils import now_utc
from ultron_execution.brokers import (
    BrokerAccountSnapshot,
    BrokerAdapter,
    BrokerCapabilities,
    BrokerOrderResponse,
    compute_position_pnl_acct,
)
from ultron_storage import (
    BrokerAccountORM,
    FillORM,
    OrderEventORM,
    OrderORM,
    PositionORM,
    StorageEngines,
)
from ultron_universe import (
    InstrumentSpec,
    UniverseRegistry,
    convert_amount,
    default_universe,
    solve_conversion_rate,
)


class PaperBroker(BrokerAdapter):
    """Persistent local paper broker surviving process restarts via SQLAlchemy Core DB."""

    def __init__(
        self,
        storage: StorageEngines,
        *,
        account_id: str = "paper_default",
        account_currency: str = "USD",
        initial_balance: float = 100_000.0,
        leverage: float = 30.0,
        universe: UniverseRegistry | None = None,
        slippage_pips: float = 0.2,
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
    ) -> None:
        self._adapter_id = "paper"
        self._storage = storage
        self._account_id = account_id
        self._account_currency = account_currency.upper()
        self._initial_balance = float(initial_balance)
        self._leverage = float(leverage)
        self._universe = universe or default_universe()
        self._default_slippage_pips = float(slippage_pips)
        self._fx_rates: dict[str, float] = (
            dict(fx_rates.rates)
            if isinstance(fx_rates, FxRateLookup)
            else {str(k): float(v) for k, v in (fx_rates or {}).items()}
        )
        self._quotes: dict[str, MarketSnapshot] = {}
        self._connected = True
        self._last_heartbeat: datetime = now_utc()
        self._lock = RLock()
        self._ensure_account_row()

    @property
    def adapter_id(self) -> str:
        return self._adapter_id

    def _ensure_account_row(self) -> None:
        with self._storage.core_session() as session:
            acct = session.get(BrokerAccountORM, self._account_id)
            if acct is None:
                acct = BrokerAccountORM(
                    account_id=self._account_id,
                    adapter_name=self._adapter_id,
                    operating_mode=OperatingMode.PAPER.value,
                    account_currency=self._account_currency,
                    initial_balance=self._initial_balance,
                    balance=self._initial_balance,
                    equity=self._initial_balance,
                    realized_pnl=0.0,
                    margin_used=0.0,
                    free_margin=self._initial_balance,
                    leverage=self._leverage,
                    reconciliation_required=False,
                    is_active=True,
                    updated_at_utc=now_utc(),
                )
                session.add(acct)
            else:
                self._account_currency = acct.account_currency
                self._leverage = acct.leverage

    def capabilities(self) -> BrokerCapabilities:
        return BrokerCapabilities(
            adapter_id=self._adapter_id,
            is_live=False,
            supports_market_orders=True,
            supports_limit_orders=True,
            supports_stop_orders=True,
            supports_partial_fills=False,
            requires_credentials=False,
            status=AdapterStatus.ONLINE if self._connected else AdapterStatus.OFFLINE,
        )

    def set_connected(self, connected: bool) -> None:
        with self._lock:
            self._connected = connected
            self._last_heartbeat = now_utc()

    def update_quote(self, snapshot: MarketSnapshot) -> None:
        with self._lock:
            sym = snapshot.symbol.upper()
            self._quotes[sym] = snapshot
            self._fx_rates[sym] = snapshot.mid
            self._last_heartbeat = snapshot.ts_utc
            self._process_resting_orders_for_quote_locked(sym, snapshot)
            self._revalue_account_db()

    def process_bar(self, bar: Bar) -> list[str]:
        """Evaluate resting LIMIT/STOP orders against a closed bar and revalue open positions."""
        filled_order_ids: list[str] = []
        with self._lock:
            sym = bar.symbol.upper()
            self._fx_rates[sym] = bar.close
            self._last_heartbeat = bar.close_time_utc
            filled_order_ids = self._process_resting_orders_for_bar_locked(sym, bar)
            self._revalue_account_db()
        return filled_order_ids

    def _execute_resting_fill_db(
        self,
        *,
        ord_row: OrderORM,
        spec: InstrumentSpec,
        fill_px: float,
        slip_pips: float,
        ts: datetime,
    ) -> None:
        lots = spec.normalize_lot(ord_row.requested_lots)
        side = OrderSide(ord_row.side)
        sl = ord_row.stop_loss
        if sl is not None and (
            (side == OrderSide.BUY and sl >= fill_px)
            or (side == OrderSide.SELL and sl <= fill_px)
        ):
            ord_row.status = OrderStatus.BROKER_REJECTED.value
            ord_row.reason = "Invalid stop_loss vs triggered fill price"
            ord_row.updated_at_utc = ts
            return

        acct_snap = self._revalue_account_db()
        req_margin = self._compute_margin_acct(spec, lots, fill_px, acct_snap.leverage)
        if req_margin > acct_snap.free_margin:
            ord_row.status = OrderStatus.BROKER_REJECTED.value
            ord_row.reason = f"Insufficient free margin on trigger: {req_margin:.2f} > {acct_snap.free_margin:.2f}"
            ord_row.updated_at_utc = ts
            return

        q_rate = self._quote_to_acct_rate(spec, fill_px)
        comm_acct = convert_amount(
            spec.commission_per_lot * lots,
            spec.quote_currency,
            self._account_currency,
            dict(self._fx_rates, **{spec.canonical_symbol: fill_px}),
        )
        v_tick_acct = spec.tick_value_quote * q_rate
        risk_acct = (
            lots * (abs(fill_px - sl) / spec.tick_size) * v_tick_acct + comm_acct
            if sl is not None and sl > 0
            else comm_acct
        )

        pos_id = f"PPOS-{uuid4().hex[:12]}"
        fill_id = f"PFILL-{uuid4().hex[:12]}"
        deal_id = f"PDEAL-{uuid4().hex[:12]}"

        with self._storage.core_session() as session:
            db_ord = session.get(OrderORM, ord_row.order_id)
            acct = session.get(BrokerAccountORM, self._account_id)
            if db_ord is None or acct is None:
                return
            if db_ord.status != OrderStatus.ACKNOWLEDGED.value:
                return
            db_ord.status = OrderStatus.FILLED.value
            db_ord.filled_lots = lots
            db_ord.avg_fill_price = fill_px
            db_ord.reason = f"Resting {db_ord.order_type} order triggered"
            db_ord.updated_at_utc = ts
            session.add(
                OrderEventORM(
                    order_id=db_ord.order_id,
                    from_status=OrderStatus.ACKNOWLEDGED.value,
                    to_status=OrderStatus.FILLED.value,
                    message=db_ord.reason,
                    payload_json={"fill_price": fill_px},
                    created_at_utc=ts,
                )
            )
            session.add(
                FillORM(
                    fill_id=fill_id,
                    order_id=db_ord.order_id,
                    broker_deal_id=deal_id,
                    symbol=spec.canonical_symbol,
                    side=db_ord.side,
                    lots=lots,
                    price=fill_px,
                    commission_acct=round(comm_acct, 4),
                    slippage_pips=slip_pips,
                    filled_at_utc=ts,
                )
            )
            session.add(
                PositionORM(
                    position_id=pos_id,
                    account_id=self._account_id,
                    strategy_id=db_ord.strategy_id,
                    symbol=spec.canonical_symbol,
                    side=db_ord.side,
                    status="OPEN",
                    lots=lots,
                    entry_price=fill_px,
                    current_price=fill_px,
                    stop_loss=db_ord.stop_loss,
                    take_profit=db_ord.take_profit,
                    unrealized_pnl_acct=0.0,
                    realized_pnl_acct=0.0,
                    swap_acct=0.0,
                    commission_acct=round(comm_acct, 4),
                    risk_amount_acct=round(risk_acct, 4),
                    opened_at_utc=ts,
                )
            )
            acct.balance = round(acct.balance - comm_acct, 4)
            acct.realized_pnl = round(acct.realized_pnl - comm_acct, 4)
            acct.updated_at_utc = ts

    def _process_resting_orders_for_quote_locked(
        self, sym: str, snapshot: MarketSnapshot
    ) -> list[str]:
        with self._storage.core_session() as session:
            resting = session.scalars(
                select(OrderORM).where(
                    OrderORM.account_id == self._account_id,
                    OrderORM.symbol == sym,
                    OrderORM.status == OrderStatus.ACKNOWLEDGED.value,
                    OrderORM.order_type.in_([OrderType.LIMIT.value, OrderType.STOP.value]),
                )
            ).all()
            candidates = [
                (
                    r.order_id,
                    r.side,
                    r.order_type,
                    r.requested_price,
                    r.requested_lots,
                    r.stop_loss,
                )
                for r in resting
            ]

        filled_ids: list[str] = []
        spec = self._universe.get(sym)
        for oid, side_val, otype_val, req_px, _req_lots, _sl in candidates:
            if req_px is None:
                continue
            side = OrderSide(side_val)
            otype = OrderType(otype_val)
            base_px = snapshot.ask if side == OrderSide.BUY else snapshot.bid
            triggered = False
            fill_px = req_px
            slip_pips = 0.0

            if otype == OrderType.LIMIT:
                if (side == OrderSide.BUY and base_px <= req_px) or (
                    side == OrderSide.SELL and base_px >= req_px
                ):
                    triggered = True
                    fill_px = spec.round_price(base_px)
            elif otype == OrderType.STOP and (
                (side == OrderSide.BUY and base_px >= req_px)
                or (side == OrderSide.SELL and base_px <= req_px)
            ):
                triggered = True
                slip_pips = self._default_slippage_pips
                slip_px = slip_pips * spec.pip_size
                fill_px = spec.round_price(
                    base_px + slip_px if side == OrderSide.BUY else base_px - slip_px
                )

            if not triggered:
                continue

            with self._storage.core_session() as session:
                ord_row = session.get(OrderORM, oid)
                if ord_row is None:
                    continue
                session.expunge(ord_row)
            self._execute_resting_fill_db(
                ord_row=ord_row,
                spec=spec,
                fill_px=fill_px,
                slip_pips=slip_pips,
                ts=snapshot.ts_utc,
            )
            filled_ids.append(oid)
        return filled_ids

    def _process_resting_orders_for_bar_locked(self, sym: str, bar: Bar) -> list[str]:
        with self._storage.core_session() as session:
            resting = session.scalars(
                select(OrderORM).where(
                    OrderORM.account_id == self._account_id,
                    OrderORM.symbol == sym,
                    OrderORM.status == OrderStatus.ACKNOWLEDGED.value,
                    OrderORM.order_type.in_([OrderType.LIMIT.value, OrderType.STOP.value]),
                )
            ).all()
            candidates = [
                (r.order_id, r.side, r.order_type, r.requested_price) for r in resting
            ]

        filled_ids: list[str] = []
        spec = self._universe.get(sym)
        half_spread = (bar.spread_pips * spec.pip_size) * 0.5
        for oid, side_val, otype_val, req_px in candidates:
            if req_px is None:
                continue
            side = OrderSide(side_val)
            otype = OrderType(otype_val)
            triggered = False
            fill_px = req_px
            slip_pips = 0.0

            if otype == OrderType.LIMIT:
                if side == OrderSide.BUY and (bar.low + half_spread) <= req_px:
                    triggered = True
                    fill_px = spec.round_price(min(bar.open + half_spread, req_px))
                elif side == OrderSide.SELL and (bar.high - half_spread) >= req_px:
                    triggered = True
                    fill_px = spec.round_price(max(bar.open - half_spread, req_px))
            elif otype == OrderType.STOP:
                slip_pips = self._default_slippage_pips
                slip_px = slip_pips * spec.pip_size
                if side == OrderSide.BUY and (bar.high + half_spread) >= req_px:
                    triggered = True
                    fill_px = spec.round_price(max(bar.open + half_spread, req_px) + slip_px)
                elif side == OrderSide.SELL and (bar.low - half_spread) <= req_px:
                    triggered = True
                    fill_px = spec.round_price(min(bar.open - half_spread, req_px) - slip_px)

            if not triggered:
                continue

            with self._storage.core_session() as session:
                ord_row = session.get(OrderORM, oid)
                if ord_row is None:
                    continue
                session.expunge(ord_row)
            self._execute_resting_fill_db(
                ord_row=ord_row,
                spec=spec,
                fill_px=fill_px,
                slip_pips=slip_pips,
                ts=bar.close_time_utc,
            )
            filled_ids.append(oid)
        return filled_ids

    def _quote_to_acct_rate(self, spec: InstrumentSpec, ref_price: float) -> float:
        rates = dict(self._fx_rates)
        if spec.canonical_symbol not in rates and ref_price > 0:
            rates[spec.canonical_symbol] = ref_price
        rate, _ = solve_conversion_rate(spec.quote_currency, self._account_currency, rates)
        return rate

    def _compute_margin_acct(self, spec: InstrumentSpec, lots: float, price: float, leverage: float) -> float:
        q_rate = self._quote_to_acct_rate(spec, price)
        notional_acct = lots * spec.contract_size * price * q_rate
        eff_lev = min(leverage, 1.0 / spec.margin_rate)
        return notional_acct / eff_lev

    def _revalue_account_db(self) -> BrokerAccountSnapshot:
        with self._storage.core_session() as session:
            acct = session.get(BrokerAccountORM, self._account_id)
            assert acct is not None
            open_rows = session.scalars(
                select(PositionORM).where(
                    PositionORM.account_id == self._account_id, PositionORM.status == "OPEN"
                )
            ).all()
            upnl_total = 0.0
            margin_total = 0.0
            for pos in open_rows:
                spec = self._universe.get(pos.symbol)
                snap = self._quotes.get(pos.symbol)
                mark = (
                    (snap.bid if pos.side == OrderSide.BUY.value else snap.ask)
                    if snap is not None
                    else pos.current_price
                )
                q_rate = self._quote_to_acct_rate(spec, mark)
                v_tick_acct = spec.tick_value_quote * q_rate
                upnl = compute_position_pnl_acct(
                    side=OrderSide(pos.side),
                    lots=pos.lots,
                    entry_price=pos.entry_price,
                    exit_or_mark_price=mark,
                    tick_size=spec.tick_size,
                    tick_value_acct=v_tick_acct,
                )
                pos.current_price = mark
                pos.unrealized_pnl_acct = round(upnl, 4)
                upnl_total += upnl
                margin_total += self._compute_margin_acct(
                    spec, pos.lots, pos.entry_price, acct.leverage
                )

            acct.equity = round(acct.balance + upnl_total, 4)
            acct.margin_used = round(margin_total, 4)
            acct.free_margin = round(acct.equity - margin_total, 4)
            acct.updated_at_utc = now_utc()
            return BrokerAccountSnapshot(
                account_id=acct.account_id,
                adapter_id=self._adapter_id,
                operating_mode=OperatingMode(acct.operating_mode),
                account_currency=acct.account_currency,
                initial_balance=acct.initial_balance,
                balance=acct.balance,
                equity=acct.equity,
                realized_pnl=acct.realized_pnl,
                unrealized_pnl=round(upnl_total, 4),
                margin_used=acct.margin_used,
                free_margin=acct.free_margin,
                leverage=acct.leverage,
                reconciliation_required=acct.reconciliation_required,
                updated_at_utc=acct.updated_at_utc,
            )

    def submit_order(
        self,
        order: OrderRequest,
        idempotency_key: str,
        *,
        approved_lots: float | None = None,
    ) -> BrokerOrderResponse:
        with self._lock:
            existing = self.get_order_by_client_id(order.client_order_id)
            if existing is not None and existing.status not in (
                OrderStatus.CREATED,
                OrderStatus.VALIDATED,
                OrderStatus.RISK_APPROVED,
                OrderStatus.PERSISTED_INTENT,
            ):
                return existing

            if not self._connected:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message="PaperBroker is offline",
                )

            spec = self._universe.get(order.symbol)
            raw_lots = approved_lots if approved_lots is not None else (order.requested_lots or spec.min_lot)
            lots = spec.normalize_lot(raw_lots)
            if lots < spec.min_lot:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"Lots {raw_lots} below min_lot {spec.min_lot}",
                )

            snap = self._quotes.get(spec.canonical_symbol)

            if order.order_type in (OrderType.LIMIT, OrderType.STOP):
                if order.entry_price is None:
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message=f"{order.order_type.value} order requires entry_price",
                    )
                target_px = spec.round_price(order.entry_price)
                if (order.side == OrderSide.BUY and order.stop_loss >= target_px) or (
                    order.side == OrderSide.SELL and order.stop_loss <= target_px
                ):
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message="Invalid stop_loss vs order entry_price",
                    )

                triggered = False
                base_px = target_px
                if snap is not None:
                    live_px = snap.ask if order.side == OrderSide.BUY else snap.bid
                    if order.order_type == OrderType.LIMIT:
                        triggered = (order.side == OrderSide.BUY and live_px <= target_px) or (
                            order.side == OrderSide.SELL and live_px >= target_px
                        )
                        base_px = live_px if triggered else target_px
                    else:
                        triggered = (order.side == OrderSide.BUY and live_px >= target_px) or (
                            order.side == OrderSide.SELL and live_px <= target_px
                        )
                        base_px = live_px if triggered else target_px

                if not triggered:
                    acct_snap = self._revalue_account_db()
                    req_margin = self._compute_margin_acct(
                        spec, lots, target_px, acct_snap.leverage
                    )
                    if req_margin > acct_snap.free_margin:
                        return BrokerOrderResponse(
                            client_order_id=order.client_order_id,
                            status=OrderStatus.BROKER_REJECTED,
                            message=f"Insufficient free margin: {req_margin:.2f} > {acct_snap.free_margin:.2f}",
                        )
                    broker_oid = f"PAPER-{uuid4().hex[:12]}"
                    ts = now_utc()
                    with self._storage.core_session() as session:
                        ord_row = session.scalar(
                            select(OrderORM).where(
                                OrderORM.client_order_id == order.client_order_id
                            )
                        )
                        if ord_row is None:
                            ord_row = OrderORM(
                                order_id=str(uuid4()),
                                client_order_id=order.client_order_id,
                                broker_order_id=broker_oid,
                                account_id=self._account_id,
                                signal_id=order.signal_id,
                                strategy_id=order.strategy_id,
                                symbol=spec.canonical_symbol,
                                side=order.side.value,
                                order_type=order.order_type.value,
                                status=OrderStatus.ACKNOWLEDGED.value,
                                requested_lots=lots,
                                filled_lots=0.0,
                                requested_price=target_px,
                                avg_fill_price=None,
                                stop_loss=order.stop_loss,
                                take_profit=order.take_profit,
                                reason=f"Resting {order.order_type.value} order acknowledged",
                                created_at_utc=order.created_at_utc,
                                updated_at_utc=ts,
                            )
                            session.add(ord_row)
                            session.flush()
                            session.add(
                                OrderEventORM(
                                    order_id=ord_row.order_id,
                                    from_status=OrderStatus.CREATED.value,
                                    to_status=OrderStatus.ACKNOWLEDGED.value,
                                    message=ord_row.reason,
                                    payload_json={"broker_order_id": broker_oid},
                                    created_at_utc=ts,
                                )
                            )
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        broker_order_id=broker_oid,
                        status=OrderStatus.ACKNOWLEDGED,
                        filled_lots=0.0,
                        message=f"Resting {order.order_type.value} order acknowledged",
                    )

                slip_pips = (
                    0.0
                    if order.order_type == OrderType.LIMIT
                    else min(self._default_slippage_pips, order.slippage_pips)
                )
                slip_px = slip_pips * spec.pip_size
                fill_px = spec.round_price(
                    base_px + slip_px if order.side == OrderSide.BUY else base_px - slip_px
                )
            else:
                if snap is not None:
                    base_px = snap.ask if order.side == OrderSide.BUY else snap.bid
                elif order.entry_price is not None:
                    half_spread = (spec.default_spread_pips * spec.pip_size) / 2.0
                    base_px = (
                        order.entry_price + half_spread
                        if order.side == OrderSide.BUY
                        else order.entry_price - half_spread
                    )
                else:
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message=f"No quote or entry_price for {spec.canonical_symbol}",
                    )

                slip_pips = min(self._default_slippage_pips, order.slippage_pips)
                slip_px = slip_pips * spec.pip_size
                fill_px = spec.round_price(
                    base_px + slip_px if order.side == OrderSide.BUY else base_px - slip_px
                )
                if (order.side == OrderSide.BUY and order.stop_loss >= fill_px) or (
                    order.side == OrderSide.SELL and order.stop_loss <= fill_px
                ):
                    return BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message="Invalid stop_loss vs fill price",
                    )

            acct_snap = self._revalue_account_db()
            req_margin = self._compute_margin_acct(spec, lots, fill_px, acct_snap.leverage)
            if req_margin > acct_snap.free_margin:
                return BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"Insufficient free margin: {req_margin:.2f} > {acct_snap.free_margin:.2f}",
                )

            q_rate = self._quote_to_acct_rate(spec, fill_px)
            comm_acct = convert_amount(
                spec.commission_per_lot * lots,
                spec.quote_currency,
                self._account_currency,
                dict(self._fx_rates, **{spec.canonical_symbol: fill_px}),
            )
            v_tick_acct = spec.tick_value_quote * q_rate
            risk_acct = (
                lots * (abs(fill_px - order.stop_loss) / spec.tick_size) * v_tick_acct + comm_acct
            )

            broker_oid = f"PAPER-{uuid4().hex[:12]}"
            deal_id = f"PDEAL-{uuid4().hex[:12]}"
            pos_id = f"PPOS-{uuid4().hex[:12]}"
            fill_id = f"PFILL-{uuid4().hex[:12]}"
            ts = now_utc()

            with self._storage.core_session() as session:
                acct = session.get(BrokerAccountORM, self._account_id)
                assert acct is not None

                ord_row = session.scalar(
                    select(OrderORM).where(OrderORM.client_order_id == order.client_order_id)
                )
                if ord_row is None:
                    ord_row = OrderORM(
                        order_id=str(uuid4()),
                        client_order_id=order.client_order_id,
                        broker_order_id=broker_oid,
                        account_id=self._account_id,
                        signal_id=order.signal_id,
                        strategy_id=order.strategy_id,
                        symbol=spec.canonical_symbol,
                        side=order.side.value,
                        order_type=order.order_type.value,
                        status=OrderStatus.FILLED.value,
                        requested_lots=lots,
                        filled_lots=lots,
                        requested_price=order.entry_price,
                        avg_fill_price=fill_px,
                        stop_loss=order.stop_loss,
                        take_profit=order.take_profit,
                        reason="PaperBroker immediate fill",
                        created_at_utc=order.created_at_utc,
                        updated_at_utc=ts,
                    )
                    session.add(ord_row)
                    session.flush()
                    session.add(
                        OrderEventORM(
                            order_id=ord_row.order_id,
                            from_status=OrderStatus.CREATED.value,
                            to_status=OrderStatus.FILLED.value,
                            message="PaperBroker standalone fill",
                            payload_json={"broker_order_id": broker_oid},
                            created_at_utc=ts,
                        )
                    )

                session.add(
                    FillORM(
                        fill_id=fill_id,
                        order_id=ord_row.order_id,
                        broker_deal_id=deal_id,
                        symbol=spec.canonical_symbol,
                        side=order.side.value,
                        lots=lots,
                        price=fill_px,
                        commission_acct=round(comm_acct, 4),
                        slippage_pips=slip_pips,
                        filled_at_utc=ts,
                    )
                )
                session.add(
                    PositionORM(
                        position_id=pos_id,
                        account_id=self._account_id,
                        strategy_id=order.strategy_id,
                        symbol=spec.canonical_symbol,
                        side=order.side.value,
                        status="OPEN",
                        lots=lots,
                        entry_price=fill_px,
                        current_price=fill_px,
                        stop_loss=order.stop_loss,
                        take_profit=order.take_profit,
                        unrealized_pnl_acct=0.0,
                        realized_pnl_acct=0.0,
                        swap_acct=0.0,
                        commission_acct=round(comm_acct, 4),
                        risk_amount_acct=round(risk_acct, 4),
                        opened_at_utc=order.created_at_utc,
                    )
                )
                acct.balance = round(acct.balance - comm_acct, 4)
                acct.realized_pnl = round(acct.realized_pnl - comm_acct, 4)
                acct.updated_at_utc = ts

            self._revalue_account_db()
            return BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=broker_oid,
                status=OrderStatus.FILLED,
                filled_lots=lots,
                avg_fill_price=fill_px,
                commission_acct=round(comm_acct, 4),
                slippage_pips=slip_pips,
                broker_deal_id=deal_id,
                message="Paper order filled",
                raw_metadata={"persisted_in_db": True, "position_id": pos_id, "fill_id": fill_id},
            )

    def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        with self._storage.core_session() as session:
            ord_row = session.scalar(
                select(OrderORM).where(
                    (OrderORM.broker_order_id == order_id)
                    | (OrderORM.order_id == order_id)
                    | (OrderORM.client_order_id == order_id)
                )
            )
            if ord_row is None:
                return BrokerOrderResponse(
                    client_order_id=order_id,
                    broker_order_id=order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message="Order not found",
                )
            current = OrderStatus(ord_row.status)
            if current in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.BROKER_REJECTED):
                return BrokerOrderResponse(
                    client_order_id=ord_row.client_order_id,
                    broker_order_id=ord_row.broker_order_id,
                    status=current,
                    filled_lots=ord_row.filled_lots,
                    avg_fill_price=ord_row.avg_fill_price,
                    message="Order already terminal",
                )
            ts = now_utc()
            ord_row.status = OrderStatus.CANCELLED.value
            ord_row.updated_at_utc = ts
            session.add(
                OrderEventORM(
                    order_id=ord_row.order_id,
                    from_status=current.value,
                    to_status=OrderStatus.CANCELLED.value,
                    message="Cancelled by PaperBroker",
                    payload_json={},
                    created_at_utc=ts,
                )
            )
            return BrokerOrderResponse(
                client_order_id=ord_row.client_order_id,
                broker_order_id=ord_row.broker_order_id,
                status=OrderStatus.CANCELLED,
                message="Cancelled",
            )

    def get_order_by_client_id(self, client_order_id: str) -> BrokerOrderResponse | None:
        with self._storage.core_session() as session:
            ord_row = session.scalar(
                select(OrderORM).where(OrderORM.client_order_id == client_order_id)
            )
            if ord_row is None:
                return None
            # An order still in PERSISTED_INTENT with no broker_order_id was never sent to broker
            status = OrderStatus(ord_row.status)
            if status == OrderStatus.PERSISTED_INTENT and ord_row.broker_order_id is None:
                return None
            return BrokerOrderResponse(
                client_order_id=ord_row.client_order_id,
                broker_order_id=ord_row.broker_order_id,
                status=status,
                filled_lots=ord_row.filled_lots,
                avg_fill_price=ord_row.avg_fill_price,
                message=ord_row.reason,
            )

    def get_positions(self) -> list[PositionRecord]:
        with self._lock:
            self._revalue_account_db()
            with self._storage.core_session() as session:
                rows = session.scalars(
                    select(PositionORM).where(
                        PositionORM.account_id == self._account_id, PositionORM.status == "OPEN"
                    )
                ).all()
                return [
                    PositionRecord(
                        position_id=r.position_id,
                        account_id=r.account_id,
                        strategy_id=r.strategy_id,
                        symbol=r.symbol,
                        side=OrderSide(r.side),
                        lots=r.lots,
                        entry_price=r.entry_price,
                        current_price=r.current_price,
                        stop_loss=r.stop_loss,
                        take_profit=r.take_profit,
                        unrealized_pnl_acct=r.unrealized_pnl_acct,
                        swap_acct=r.swap_acct,
                        commission_acct=r.commission_acct,
                        risk_amount_acct=r.risk_amount_acct,
                        opened_at_utc=r.opened_at_utc,
                    )
                    for r in rows
                ]

    def get_account(self) -> BrokerAccountSnapshot:
        with self._lock:
            return self._revalue_account_db()

    def health_check(self) -> BrokerHealthState:
        acct = self.get_account()
        return BrokerHealthState(
            adapter_id=self._adapter_id,
            connected=self._connected,
            status=AdapterStatus.ONLINE if self._connected else AdapterStatus.OFFLINE,
            last_heartbeat_utc=self._last_heartbeat,
            reconciliation_required=acct.reconciliation_required,
            account_id=self._account_id,
            message="PaperBroker ready" if self._connected else "PaperBroker offline",
        )

    def close_position(self, position_id: str, exit_price: float) -> float:
        """Close an open paper position and persist realized PnL across restarts."""
        with self._lock:
            ts = now_utc()
            with self._storage.core_session() as session:
                pos = session.get(PositionORM, position_id)
                if pos is None or pos.status != "OPEN":
                    raise KeyError(f"Open position not found: {position_id}")
                spec = self._universe.get(pos.symbol)
                q_rate = self._quote_to_acct_rate(spec, exit_price)
                v_tick_acct = spec.tick_value_quote * q_rate
                gross_pnl = compute_position_pnl_acct(
                    side=OrderSide(pos.side),
                    lots=pos.lots,
                    entry_price=pos.entry_price,
                    exit_or_mark_price=exit_price,
                    tick_size=spec.tick_size,
                    tick_value_acct=v_tick_acct,
                )
                net_pnl = round(gross_pnl + pos.swap_acct, 4)
                pos.status = "CLOSED"
                pos.exit_price = exit_price
                pos.current_price = exit_price
                pos.unrealized_pnl_acct = 0.0
                pos.realized_pnl_acct = net_pnl
                pos.closed_at_utc = ts

                acct = session.get(BrokerAccountORM, self._account_id)
                if acct is not None:
                    acct.balance = round(acct.balance + net_pnl, 4)
                    acct.realized_pnl = round(acct.realized_pnl + net_pnl, 4)
                    acct.updated_at_utc = ts

            self._revalue_account_db()
            return net_pnl
