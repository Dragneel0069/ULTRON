"""Deterministic simulated broker for historical replay and backtesting."""

import math
from collections.abc import Mapping
from datetime import datetime
from threading import RLock
from uuid import uuid4

from ultron_common.enums import (
    AdapterStatus,
    OperatingMode,
    OrderSide,
    OrderStatus,
    OrderType,
    SwapCalcMode,
)
from ultron_common.schemas import (
    Bar,
    BrokerHealthState,
    FxRateLookup,
    MarketSnapshot,
    OrderRequest,
    PositionRecord,
)
from ultron_common.time_utils import ensure_utc, now_utc
from ultron_execution.brokers import (
    BrokerAccountSnapshot,
    BrokerAdapter,
    BrokerCapabilities,
    BrokerOrderResponse,
    compute_position_pnl_acct,
)
from ultron_universe import (
    InstrumentSpec,
    UniverseRegistry,
    convert_amount,
    default_universe,
    solve_conversion_rate,
)


class SimulatedBroker(BrokerAdapter):
    """Realistic local broker modeling spread, slippage, commission, swap, margin, and partial fills."""

    def __init__(
        self,
        *,
        account_id: str = "sim_default",
        account_currency: str = "USD",
        initial_balance: float = 100_000.0,
        leverage: float = 30.0,
        universe: UniverseRegistry | None = None,
        slippage_pips: float = 0.2,
        partial_fill_ratio: float = 1.0,
        connected: bool = True,
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        operating_mode: OperatingMode = OperatingMode.HISTORICAL_REPLAY,
    ) -> None:
        if initial_balance <= 0 or leverage <= 0:
            raise ValueError("initial_balance and leverage must be > 0")
        if not (0.0 < partial_fill_ratio <= 1.0):
            raise ValueError("partial_fill_ratio must be in (0, 1]")

        self._adapter_id = "simulated"
        self._account_id = account_id
        self._account_currency = account_currency.upper()
        self._initial_balance = float(initial_balance)
        self._balance = float(initial_balance)
        self._realized_pnl = 0.0
        self._leverage = float(leverage)
        self._universe = universe or default_universe()
        self._default_slippage_pips = float(slippage_pips)
        self._partial_fill_ratio = float(partial_fill_ratio)
        self._connected = connected
        self._reconciliation_required = False
        self._operating_mode = operating_mode
        self._fx_rates: dict[str, float] = (
            dict(fx_rates.rates)
            if isinstance(fx_rates, FxRateLookup)
            else {str(k): float(v) for k, v in (fx_rates or {}).items()}
        )

        self._lock = RLock()
        self._quotes: dict[str, MarketSnapshot] = {}
        self._orders_by_client_id: dict[str, BrokerOrderResponse] = {}
        self._orders_by_broker_id: dict[str, BrokerOrderResponse] = {}
        self._resting_orders: dict[str, tuple[OrderRequest, float, str]] = {}
        self._open_positions: dict[str, PositionRecord] = {}
        self._closed_positions: list[PositionRecord] = []
        self._last_heartbeat: datetime = now_utc()

    @property
    def adapter_id(self) -> str:
        return self._adapter_id

    def capabilities(self) -> BrokerCapabilities:
        return BrokerCapabilities(
            adapter_id=self._adapter_id,
            is_live=False,
            supports_market_orders=True,
            supports_limit_orders=True,
            supports_stop_orders=True,
            supports_partial_fills=True,
            requires_credentials=False,
            status=AdapterStatus.ONLINE if self._connected else AdapterStatus.OFFLINE,
        )

    def set_connected(self, connected: bool) -> None:
        with self._lock:
            self._connected = connected
            self._last_heartbeat = now_utc()

    def update_fx_rates(self, fx_rates: FxRateLookup | Mapping[str, float]) -> None:
        with self._lock:
            if isinstance(fx_rates, FxRateLookup):
                self._fx_rates.update(fx_rates.rates)
            else:
                self._fx_rates.update({str(k): float(v) for k, v in fx_rates.items()})

    def update_quote(self, snapshot: MarketSnapshot) -> None:
        with self._lock:
            sym = snapshot.symbol.upper()
            self._quotes[sym] = snapshot
            self._fx_rates[sym] = snapshot.mid
            self._last_heartbeat = snapshot.ts_utc
            self._evaluate_resting_orders_for_quote_locked(sym, snapshot)
            self._revalue_positions_locked()

    def _fill_order_locked(
        self,
        *,
        order: OrderRequest,
        spec: InstrumentSpec,
        lots: float,
        fill_px: float,
        slip_pips: float,
        broker_oid: str | None = None,
        filled_at: datetime | None = None,
    ) -> BrokerOrderResponse:
        if fill_px <= 0 or not math.isfinite(fill_px):
            resp = BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=broker_oid,
                status=OrderStatus.BROKER_REJECTED,
                message="Computed invalid fill price",
            )
            self._orders_by_client_id[order.client_order_id] = resp
            if broker_oid:
                self._orders_by_broker_id[broker_oid] = resp
            return resp
        if (order.side == OrderSide.BUY and order.stop_loss >= fill_px) or (
            order.side == OrderSide.SELL and order.stop_loss <= fill_px
        ):
            resp = BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=broker_oid,
                status=OrderStatus.BROKER_REJECTED,
                message=f"{order.side.value} stop_loss incompatible with fill price {fill_px}",
            )
            self._orders_by_client_id[order.client_order_id] = resp
            if broker_oid:
                self._orders_by_broker_id[broker_oid] = resp
            return resp

        filled_lots = spec.normalize_lot(lots * self._partial_fill_ratio)
        if filled_lots < spec.min_lot:
            filled_lots = spec.min_lot if lots >= spec.min_lot else 0.0

        _, used_margin = self._revalue_positions_locked()
        free_margin = self.get_account().free_margin
        req_margin = self._compute_margin_acct(spec, filled_lots, fill_px)
        if req_margin > free_margin:
            resp = BrokerOrderResponse(
                client_order_id=order.client_order_id,
                broker_order_id=broker_oid,
                status=OrderStatus.BROKER_REJECTED,
                message=f"Insufficient free margin: req {req_margin:.2f} > free {free_margin:.2f}",
            )
            self._orders_by_client_id[order.client_order_id] = resp
            if broker_oid:
                self._orders_by_broker_id[broker_oid] = resp
            return resp

        q_rate = self._quote_to_acct_rate(spec, fill_px)
        comm_acct = convert_amount(
            spec.commission_per_lot * filled_lots,
            spec.quote_currency,
            self._account_currency,
            dict(self._fx_rates, **{spec.canonical_symbol: fill_px}),
        )
        self._balance -= comm_acct
        self._realized_pnl -= comm_acct

        v_tick_acct = spec.tick_value_quote * q_rate
        risk_acct = (
            filled_lots * (abs(fill_px - order.stop_loss) / spec.tick_size) * v_tick_acct
            + comm_acct
        )

        pos_id = f"POS-{uuid4().hex[:12]}"
        pos = PositionRecord(
            position_id=pos_id,
            account_id=self._account_id,
            strategy_id=order.strategy_id,
            symbol=spec.canonical_symbol,
            side=order.side,
            lots=filled_lots,
            entry_price=fill_px,
            current_price=fill_px,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            unrealized_pnl_acct=0.0,
            swap_acct=0.0,
            commission_acct=round(comm_acct, 4),
            risk_amount_acct=round(risk_acct, 4),
            opened_at_utc=filled_at or order.created_at_utc,
        )
        self._open_positions[pos_id] = pos
        self._revalue_positions_locked()

        is_partial = filled_lots + 1e-9 < lots
        resolved_oid = broker_oid or f"SIM-{uuid4().hex[:12]}"
        deal_id = f"DEAL-{uuid4().hex[:12]}"
        resp = BrokerOrderResponse(
            client_order_id=order.client_order_id,
            broker_order_id=resolved_oid,
            status=OrderStatus.PARTIALLY_FILLED if is_partial else OrderStatus.FILLED,
            filled_lots=filled_lots,
            avg_fill_price=fill_px,
            commission_acct=round(comm_acct, 4),
            slippage_pips=slip_pips,
            broker_deal_id=deal_id,
            message="Partially filled" if is_partial else "Filled",
            raw_metadata={"position_id": pos_id, "remaining_lots": round(lots - filled_lots, 8)},
        )
        self._orders_by_client_id[order.client_order_id] = resp
        self._orders_by_broker_id[resolved_oid] = resp
        return resp

    def _evaluate_resting_orders_for_quote_locked(
        self, sym: str, snapshot: MarketSnapshot
    ) -> None:
        for cid in list(self._resting_orders.keys()):
            order, lots, broker_oid = self._resting_orders[cid]
            spec = self._universe.get(order.symbol)
            if spec.canonical_symbol != sym or order.entry_price is None:
                continue
            base_px = snapshot.ask if order.side == OrderSide.BUY else snapshot.bid
            triggered = False
            fill_px = spec.round_price(order.entry_price)
            slip_pips = 0.0
            if order.order_type == OrderType.LIMIT:
                if (order.side == OrderSide.BUY and base_px <= order.entry_price) or (
                    order.side == OrderSide.SELL and base_px >= order.entry_price
                ):
                    triggered = True
                    fill_px = spec.round_price(base_px)
            elif order.order_type == OrderType.STOP and (
                (order.side == OrderSide.BUY and base_px >= order.entry_price)
                or (order.side == OrderSide.SELL and base_px <= order.entry_price)
            ):
                triggered = True
                slip_pips = min(self._default_slippage_pips, order.slippage_pips)
                slip_px = slip_pips * spec.pip_size
                fill_px = spec.round_price(
                    base_px + slip_px if order.side == OrderSide.BUY else base_px - slip_px
                )
            if triggered:
                self._resting_orders.pop(cid, None)
                self._fill_order_locked(
                    order=order,
                    spec=spec,
                    lots=lots,
                    fill_px=fill_px,
                    slip_pips=slip_pips,
                    broker_oid=broker_oid,
                    filled_at=snapshot.ts_utc,
                )

    def _evaluate_resting_orders_for_bar_locked(self, sym: str, bar: Bar) -> None:
        for cid in list(self._resting_orders.keys()):
            order, lots, broker_oid = self._resting_orders[cid]
            spec = self._universe.get(order.symbol)
            if spec.canonical_symbol != sym or order.entry_price is None:
                continue
            half_spread = (bar.spread_pips * spec.pip_size) * 0.5
            triggered = False
            fill_px = spec.round_price(order.entry_price)
            slip_pips = 0.0
            if order.order_type == OrderType.LIMIT:
                if order.side == OrderSide.BUY and (bar.low + half_spread) <= order.entry_price:
                    triggered = True
                    fill_px = spec.round_price(min(bar.open + half_spread, order.entry_price))
                elif order.side == OrderSide.SELL and (bar.high - half_spread) >= order.entry_price:
                    triggered = True
                    fill_px = spec.round_price(max(bar.open - half_spread, order.entry_price))
            elif order.order_type == OrderType.STOP:
                slip_pips = min(self._default_slippage_pips, order.slippage_pips)
                slip_px = slip_pips * spec.pip_size
                if order.side == OrderSide.BUY and (bar.high + half_spread) >= order.entry_price:
                    triggered = True
                    fill_px = spec.round_price(max(bar.open + half_spread, order.entry_price) + slip_px)
                elif order.side == OrderSide.SELL and (bar.low - half_spread) <= order.entry_price:
                    triggered = True
                    fill_px = spec.round_price(min(bar.open - half_spread, order.entry_price) - slip_px)
            if triggered:
                self._resting_orders.pop(cid, None)
                self._fill_order_locked(
                    order=order,
                    spec=spec,
                    lots=lots,
                    fill_px=fill_px,
                    slip_pips=slip_pips,
                    broker_oid=broker_oid,
                    filled_at=bar.close_time_utc,
                )

    def _quote_to_acct_rate(self, spec: InstrumentSpec, ref_price: float) -> float:
        rates = dict(self._fx_rates)
        if spec.canonical_symbol not in rates and ref_price > 0:
            rates[spec.canonical_symbol] = ref_price
        rate, _ = solve_conversion_rate(spec.quote_currency, self._account_currency, rates)
        return rate

    def _compute_margin_acct(self, spec: InstrumentSpec, lots: float, price: float) -> float:
        q_rate = self._quote_to_acct_rate(spec, price)
        notional_acct = lots * spec.contract_size * price * q_rate
        eff_lev = min(self._leverage, 1.0 / spec.margin_rate)
        return notional_acct / eff_lev

    def _revalue_positions_locked(self) -> tuple[float, float]:
        total_unrealized = 0.0
        total_margin = 0.0
        for pid, pos in list(self._open_positions.items()):
            spec = self._universe.get(pos.symbol)
            snap = self._quotes.get(pos.symbol)
            if snap is not None:
                mark = snap.bid if pos.side == OrderSide.BUY else snap.ask
            else:
                mark = pos.current_price
            q_rate = self._quote_to_acct_rate(spec, mark)
            v_tick_acct = spec.tick_value_quote * q_rate
            upnl = compute_position_pnl_acct(
                side=pos.side,
                lots=pos.lots,
                entry_price=pos.entry_price,
                exit_or_mark_price=mark,
                tick_size=spec.tick_size,
                tick_value_acct=v_tick_acct,
            )
            pos.current_price = mark
            pos.unrealized_pnl_acct = round(upnl, 4)
            self._open_positions[pid] = pos
            total_unrealized += upnl
            total_margin += self._compute_margin_acct(spec, pos.lots, pos.entry_price)
        return total_unrealized, total_margin

    def submit_order(
        self,
        order: OrderRequest,
        idempotency_key: str,
        *,
        approved_lots: float | None = None,
    ) -> BrokerOrderResponse:
        with self._lock:
            if idempotency_key in self._orders_by_client_id:
                return self._orders_by_client_id[idempotency_key]
            if order.client_order_id in self._orders_by_client_id:
                return self._orders_by_client_id[order.client_order_id]

            if not self._connected:
                resp = BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message="SimulatedBroker is offline",
                )
                self._orders_by_client_id[order.client_order_id] = resp
                return resp

            try:
                spec = self._universe.get(order.symbol)
            except Exception as exc:
                resp = BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"Invalid instrument: {exc}",
                )
                self._orders_by_client_id[order.client_order_id] = resp
                return resp

            raw_lots = approved_lots if approved_lots is not None else (order.requested_lots or spec.min_lot)
            lots = spec.normalize_lot(raw_lots)
            if lots < spec.min_lot:
                resp = BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"Order lots {raw_lots} below min_lot {spec.min_lot}",
                )
                self._orders_by_client_id[order.client_order_id] = resp
                return resp

            snap = self._quotes.get(spec.canonical_symbol)

            if order.order_type in (OrderType.LIMIT, OrderType.STOP):
                if order.entry_price is None:
                    resp = BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message=f"{order.order_type.value} order requires entry_price",
                    )
                    self._orders_by_client_id[order.client_order_id] = resp
                    return resp
                target_px = spec.round_price(order.entry_price)
                if (order.side == OrderSide.BUY and order.stop_loss >= target_px) or (
                    order.side == OrderSide.SELL and order.stop_loss <= target_px
                ):
                    resp = BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        status=OrderStatus.BROKER_REJECTED,
                        message="Invalid stop_loss vs entry_price",
                    )
                    self._orders_by_client_id[order.client_order_id] = resp
                    return resp

                triggered = False
                base_px = target_px
                if snap is not None:
                    live_px = snap.ask if order.side == OrderSide.BUY else snap.bid
                    if order.order_type == OrderType.LIMIT:
                        triggered = (order.side == OrderSide.BUY and live_px <= target_px) or (
                            order.side == OrderSide.SELL and live_px >= target_px
                        )
                    else:
                        triggered = (order.side == OrderSide.BUY and live_px >= target_px) or (
                            order.side == OrderSide.SELL and live_px <= target_px
                        )
                    base_px = live_px if triggered else target_px

                if not triggered:
                    broker_oid = f"SIM-{uuid4().hex[:12]}"
                    resp = BrokerOrderResponse(
                        client_order_id=order.client_order_id,
                        broker_order_id=broker_oid,
                        status=OrderStatus.ACKNOWLEDGED,
                        filled_lots=0.0,
                        message=f"Resting {order.order_type.value} order acknowledged",
                        raw_metadata={"requested_lots": lots, "order": order.model_dump(mode="json")},
                    )
                    self._resting_orders[order.client_order_id] = (order, lots, broker_oid)
                    self._orders_by_client_id[order.client_order_id] = resp
                    self._orders_by_broker_id[broker_oid] = resp
                    return resp

                if order.order_type == OrderType.LIMIT:
                    slip_pips = 0.0
                    fill_px = target_px
                else:
                    slip_pips = min(self._default_slippage_pips, order.slippage_pips)
                    slip_px = slip_pips * spec.pip_size
                    fill_px = spec.round_price(
                        base_px + slip_px if order.side == OrderSide.BUY else base_px - slip_px
                    )
                return self._fill_order_locked(
                    order=order, spec=spec, lots=lots, fill_px=fill_px, slip_pips=slip_pips
                )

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
                resp = BrokerOrderResponse(
                    client_order_id=order.client_order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message=f"No quote or entry_price available for {spec.canonical_symbol}",
                )
                self._orders_by_client_id[order.client_order_id] = resp
                return resp

            slip_pips = min(self._default_slippage_pips, order.slippage_pips)
            slip_px = slip_pips * spec.pip_size
            fill_px = spec.round_price(
                base_px + slip_px if order.side == OrderSide.BUY else base_px - slip_px
            )
            return self._fill_order_locked(
                order=order, spec=spec, lots=lots, fill_px=fill_px, slip_pips=slip_pips
            )

    def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        with self._lock:
            existing = self._orders_by_broker_id.get(order_id) or self._orders_by_client_id.get(order_id)
            if existing is None:
                return BrokerOrderResponse(
                    client_order_id=order_id,
                    broker_order_id=order_id,
                    status=OrderStatus.BROKER_REJECTED,
                    message="Order not found",
                )
            if existing.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.BROKER_REJECTED):
                return existing
            self._resting_orders.pop(existing.client_order_id, None)
            cancelled = existing.model_copy(
                update={"status": OrderStatus.CANCELLED, "message": "Cancelled", "responded_at_utc": now_utc()}
            )
            self._orders_by_client_id[cancelled.client_order_id] = cancelled
            if cancelled.broker_order_id:
                self._orders_by_broker_id[cancelled.broker_order_id] = cancelled
            return cancelled

    def get_order_by_client_id(self, client_order_id: str) -> BrokerOrderResponse | None:
        with self._lock:
            return self._orders_by_client_id.get(client_order_id)

    def get_positions(self) -> list[PositionRecord]:
        with self._lock:
            self._revalue_positions_locked()
            return list(self._open_positions.values())

    def get_account(self) -> BrokerAccountSnapshot:
        with self._lock:
            upnl, used_margin = self._revalue_positions_locked()
            equity = self._balance + upnl
            free_margin = equity - used_margin
            return BrokerAccountSnapshot(
                account_id=self._account_id,
                adapter_id=self._adapter_id,
                operating_mode=self._operating_mode,
                account_currency=self._account_currency,
                initial_balance=self._initial_balance,
                balance=round(self._balance, 4),
                equity=round(equity, 4),
                realized_pnl=round(self._realized_pnl, 4),
                unrealized_pnl=round(upnl, 4),
                margin_used=round(used_margin, 4),
                free_margin=round(free_margin, 4),
                leverage=self._leverage,
                reconciliation_required=self._reconciliation_required,
                updated_at_utc=self._last_heartbeat,
            )

    def health_check(self) -> BrokerHealthState:
        with self._lock:
            return BrokerHealthState(
                adapter_id=self._adapter_id,
                connected=self._connected,
                status=AdapterStatus.ONLINE if self._connected else AdapterStatus.OFFLINE,
                last_heartbeat_utc=self._last_heartbeat,
                reconciliation_required=self._reconciliation_required,
                account_id=self._account_id,
                message="SimulatedBroker ready" if self._connected else "SimulatedBroker disconnected",
            )

    def close_position(
        self, position_id: str, exit_price: float, *, reason: str = "MANUAL_CLOSE"
    ) -> PositionRecord:
        """Close an open position at `exit_price`, realizing PnL into balance."""
        with self._lock:
            pos = self._open_positions.pop(position_id, None)
            if pos is None:
                raise KeyError(f"Position not found: {position_id}")
            spec = self._universe.get(pos.symbol)
            q_rate = self._quote_to_acct_rate(spec, exit_price)
            v_tick_acct = spec.tick_value_quote * q_rate
            gross_pnl = compute_position_pnl_acct(
                side=pos.side,
                lots=pos.lots,
                entry_price=pos.entry_price,
                exit_or_mark_price=exit_price,
                tick_size=spec.tick_size,
                tick_value_acct=v_tick_acct,
            )
            net_pnl = gross_pnl + pos.swap_acct
            self._balance += net_pnl
            self._realized_pnl += net_pnl
            closed = pos.model_copy(
                update={
                    "current_price": exit_price,
                    "unrealized_pnl_acct": round(net_pnl, 4),
                }
            )
            self._closed_positions.append(closed)
            return closed

    def apply_rollover_swap(self, rollover_ts_utc: datetime) -> float:
        """Apply overnight swap/rollover charges (with triple swap on triple_swap_day)."""
        ts = ensure_utc(rollover_ts_utc)
        weekday_name = ts.strftime("%A").upper()
        total_swap_delta = 0.0
        with self._lock:
            for pid, pos in list(self._open_positions.items()):
                spec = self._universe.get(pos.symbol)
                pts = spec.swap_long_points if pos.side == OrderSide.BUY else spec.swap_short_points
                mult = 3.0 if weekday_name == spec.triple_swap_day.upper() else 1.0
                q_rate = self._quote_to_acct_rate(spec, pos.current_price)
                if spec.swap_calc_mode == SwapCalcMode.POINTS:
                    swap_acct = pts * spec.tick_value_quote * q_rate * pos.lots * mult
                else:
                    swap_acct = pts * q_rate * pos.lots * mult
                pos.swap_acct = round(pos.swap_acct + swap_acct, 4)
                self._open_positions[pid] = pos
                total_swap_delta += swap_acct
        return round(total_swap_delta, 4)

    def process_bar(self, bar: Bar) -> list[str]:
        """Process a closed bar with conservative SL-before-TP intrabar execution."""
        closed_ids: list[str] = []
        with self._lock:
            sym = bar.symbol.upper()
            self._fx_rates[sym] = bar.close
            self._last_heartbeat = bar.close_time_utc
            self._evaluate_resting_orders_for_bar_locked(sym, bar)
            for pid, pos in list(self._open_positions.items()):
                if pos.symbol != sym:
                    continue
                sl = pos.stop_loss
                tp = pos.take_profit
                if pos.side == OrderSide.BUY:
                    if sl is not None and bar.open <= sl:
                        self.close_position(pid, bar.open, reason="GAP_STOP_LOSS")
                        closed_ids.append(pid)
                    elif sl is not None and bar.low <= sl:
                        self.close_position(pid, sl, reason="STOP_LOSS")
                        closed_ids.append(pid)
                    elif tp is not None and bar.open >= tp:
                        self.close_position(pid, bar.open, reason="GAP_TAKE_PROFIT")
                        closed_ids.append(pid)
                    elif tp is not None and bar.high >= tp:
                        self.close_position(pid, tp, reason="TAKE_PROFIT")
                        closed_ids.append(pid)
                else:
                    if sl is not None and bar.open >= sl:
                        self.close_position(pid, bar.open, reason="GAP_STOP_LOSS")
                        closed_ids.append(pid)
                    elif sl is not None and bar.high >= sl:
                        self.close_position(pid, sl, reason="STOP_LOSS")
                        closed_ids.append(pid)
                    elif tp is not None and bar.open <= tp:
                        self.close_position(pid, bar.open, reason="GAP_TAKE_PROFIT")
                        closed_ids.append(pid)
                    elif tp is not None and bar.low <= tp:
                        self.close_position(pid, tp, reason="TAKE_PROFIT")
                        closed_ids.append(pid)
            self._revalue_positions_locked()
        return closed_ids
