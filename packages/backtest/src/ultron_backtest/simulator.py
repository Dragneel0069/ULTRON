"""Execution-aware, zero-lookahead event-driven simulator for Forex and Gold."""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from uuid import uuid4

from ultron_backtest.metrics import compute_performance_metrics
from ultron_backtest.models import (
    BacktestResult,
    BacktestTrade,
    EquityPoint,
    StrategyEvaluator,
)
from ultron_common.enums import (
    AssetClass,
    MarketRegime,
    MarketSession,
    OrderSide,
    SignalAction,
    SignalStatus,
    SwapCalcMode,
    Timeframe,
)
from ultron_common.errors import LookaheadViolationError
from ultron_common.schemas import BacktestAssumptions, Bar, FxRateLookup, Signal
from ultron_common.time_utils import (
    classify_market_session,
    is_fx_weekend_closed,
    is_gold_daily_break,
)
from ultron_universe.converter import convert_amount
from ultron_universe.instruments import InstrumentSpec, UniverseRegistry, default_universe

StrategyCallable = Callable[
    [str, Timeframe, Sequence[Bar], dict[str, Any] | None],
    Signal | None,
]

_WEEKDAY_MAP: dict[str, int] = {
    "MONDAY": 0,
    "TUESDAY": 1,
    "WEDNESDAY": 2,
    "THURSDAY": 3,
    "FRIDAY": 4,
    "SATURDAY": 5,
    "SUNDAY": 6,
}


def is_nautilus_available() -> bool:
    """Return True if optional `nautilus_trader` package is installed."""
    return importlib.util.find_spec("nautilus_trader") is not None


@dataclass
class _PendingOrder:
    strategy_id: str
    symbol: str
    side: OrderSide
    requested_lots: float
    stop_loss: float | None
    take_profit: float | None
    execute_at_bar_idx: int
    regime: MarketRegime
    signal_ts_utc: datetime
    close_opposite: bool = True


@dataclass
class _OpenPosition:
    trade_id: str
    strategy_id: str
    symbol: str
    side: OrderSide
    lots: float
    raw_entry_price: float
    effective_entry_price: float
    entry_half_spread: float
    entry_slippage: float
    entry_commission_acct: float
    entry_time_utc: datetime
    entry_bar_idx: int
    stop_loss: float | None
    take_profit: float | None
    regime: MarketRegime
    swap_acct: float = 0.0
    margin_acct: float = 0.0
    risk_acct: float | None = None
    last_rollover_checked_utc: datetime = field(default_factory=datetime.utcnow)


class EventDrivenSimulator:
    """Zero-lookahead, execution-aware event-driven backtester for FX and XAUUSD."""

    def __init__(self, universe_registry: UniverseRegistry | None = None) -> None:
        self._universe = universe_registry or default_universe()

    def run_single(
        self,
        strategy: StrategyEvaluator | StrategyCallable,
        bars: Sequence[Bar],
        symbol: str,
        timeframe: Timeframe,
        *,
        assumptions: BacktestAssumptions | None = None,
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        conversion_bars: Mapping[str, Sequence[Bar]] | None = None,
        extra_timeframe_bars: Mapping[tuple[str, Timeframe], Sequence[Bar]] | None = None,
        default_lots: float = 0.10,
        risk_per_trade_pct: float | None = None,
        enforce_session_restrictions: bool = False,
        allowed_sessions: set[MarketSession] | None = None,
        require_stop_loss: bool = False,
        model_partial_fills: bool = False,
        max_volume_participation: float = 0.10,
        max_spread_pips: float | None = None,
        close_at_end: bool = True,
        use_nautilus_if_installed: bool = False,
    ) -> BacktestResult:
        """Simulate a single strategy on one instrument."""
        return self.run_portfolio(
            strategies=[strategy],
            bars_by_symbol={symbol: bars},
            timeframe=timeframe,
            assumptions=assumptions,
            fx_rates=fx_rates,
            conversion_bars=conversion_bars,
            extra_timeframe_bars=extra_timeframe_bars,
            default_lots=default_lots,
            risk_per_trade_pct=risk_per_trade_pct,
            enforce_session_restrictions=enforce_session_restrictions,
            allowed_sessions=allowed_sessions,
            require_stop_loss=require_stop_loss,
            model_partial_fills=model_partial_fills,
            max_volume_participation=max_volume_participation,
            max_spread_pips=max_spread_pips,
            close_at_end=close_at_end,
            use_nautilus_if_installed=use_nautilus_if_installed,
        )

    def run_portfolio(
        self,
        strategies: Sequence[StrategyEvaluator | StrategyCallable],
        bars_by_symbol: Mapping[str, Sequence[Bar]],
        timeframe: Timeframe,
        *,
        assumptions: BacktestAssumptions | None = None,
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        conversion_bars: Mapping[str, Sequence[Bar]] | None = None,
        extra_timeframe_bars: Mapping[tuple[str, Timeframe], Sequence[Bar]] | None = None,
        default_lots: float = 0.10,
        risk_per_trade_pct: float | None = None,
        enforce_session_restrictions: bool = False,
        allowed_sessions: set[MarketSession] | None = None,
        require_stop_loss: bool = False,
        model_partial_fills: bool = False,
        max_volume_participation: float = 0.10,
        max_spread_pips: float | None = None,
        close_at_end: bool = True,
        use_nautilus_if_installed: bool = False,
    ) -> BacktestResult:
        """Simulate single/multi-strategy portfolio across multiple instruments and timeframes."""
        if not strategies:
            raise ValueError("At least one strategy evaluator is required")
        if not bars_by_symbol:
            raise ValueError("bars_by_symbol cannot be empty")

        cfg = assumptions or BacktestAssumptions()
        specs: dict[str, InstrumentSpec] = {}
        validated_bars: dict[str, list[Bar]] = {}

        for raw_sym, seq in bars_by_symbol.items():
            spec = self._universe.get(raw_sym)
            canon = spec.canonical_symbol
            specs[canon] = spec
            bar_list = list(seq)
            self._validate_bar_series(bar_list, canon)
            validated_bars[canon] = bar_list

        validated_mtf: dict[tuple[str, Timeframe], list[Bar]] = {}
        if extra_timeframe_bars:
            for (raw_sym, tf), seq in extra_timeframe_bars.items():
                spec = self._universe.get(raw_sym)
                bar_list = list(seq)
                self._validate_bar_series(bar_list, spec.canonical_symbol)
                validated_mtf[(spec.canonical_symbol, tf)] = bar_list

        # Conversion-only quotes never enter the strategy's instrument universe.
        # Use the synchronized opening price, available at the start of each
        # execution bar. Missing quotes block the simulation.
        conversion_opens: dict[str, dict[datetime, float]] = {}
        for raw_sym, series in (conversion_bars or {}).items():
            conversion_symbol = self._universe.get(raw_sym).canonical_symbol
            self._validate_bar_series(list(series), conversion_symbol)
            if any(b.timeframe != timeframe for b in series):
                raise ValueError("Conversion quotes must match simulation timeframe")
            conversion_opens[conversion_symbol] = {
                b.open_time_utc: float(b.open) for b in series
            }

        # Build chronological timeline of (close_time_utc, symbol, bar_idx)
        events: list[tuple[datetime, str, int]] = []
        for canon, bar_list in validated_bars.items():
            for idx, b in enumerate(bar_list):
                events.append((b.close_time_utc, canon, idx))
        events.sort(key=lambda item: (item[0], item[1]))

        if not events:
            raise ValueError("No bars present in bars_by_symbol")

        start_utc = min(bl[0].open_time_utc for bl in validated_bars.values())
        end_utc = max(bl[-1].close_time_utc for bl in validated_bars.values())

        # Static base FX rates + live bar-close FX rates updated strictly causally
        live_fx_rates: dict[str, float] = {}
        if isinstance(fx_rates, FxRateLookup):
            live_fx_rates.update(fx_rates.rates)
        elif fx_rates is not None:
            live_fx_rates.update({str(k): float(v) for k, v in fx_rates.items()})

        balance = float(cfg.initial_capital_acct)
        peak_equity = balance
        open_positions: dict[tuple[str, str], _OpenPosition] = {}
        pending_orders: list[_PendingOrder] = []
        trades: list[BacktestTrade] = []
        equity_curve: list[EquityPoint] = []
        rejected_orders: list[dict[str, Any]] = []
        partial_fills_count = 0
        latest_bars: dict[str, Bar] = {}
        mtf_cursors: dict[tuple[str, Timeframe], int] = {k: 0 for k in validated_mtf}

        strategy_ids = [self._get_strategy_id(s) for s in strategies]

        for ts_utc, canon, bar_idx in events:
            bar = validated_bars[canon][bar_idx]
            spec = specs[canon]
            latest_bars[canon] = bar
            live_fx_rates[canon] = float(bar.close)
            for conversion_symbol, opens in conversion_opens.items():
                if bar.open_time_utc not in opens:
                    raise ValueError(f"Missing synchronized conversion quote for {conversion_symbol}")
                live_fx_rates[conversion_symbol] = opens[bar.open_time_utc]

            # Advance causal MTF cursors strictly <= current bar close
            mtf_snapshot: dict[tuple[str, Timeframe], tuple[Bar, ...]] = {}
            for mtf_key, mtf_bars in validated_mtf.items():
                cur = mtf_cursors[mtf_key]
                while cur < len(mtf_bars) and mtf_bars[cur].close_time_utc <= ts_utc:
                    cur += 1
                mtf_cursors[mtf_key] = cur
                mtf_snapshot[mtf_key] = tuple(mtf_bars[:cur])

            # 1) Conservative SL_FIRST intrabar exits for open positions on `canon`
            for pos_key in list(open_positions.keys()):
                _strat_id, pos_sym = pos_key
                if pos_sym != canon:
                    continue
                pos = open_positions[pos_key]

                exit_info = self._check_intrabar_sl_tp(pos, bar)
                if exit_info is not None:
                    raw_exit_px, exit_reason = exit_info
                    if (
                        cfg.model_overnight_swap
                        and pos.last_rollover_checked_utc < bar.close_time_utc
                    ):
                        swap_delta = self._compute_rollover_swap(
                            pos=pos,
                            spec=spec,
                            prev_ts_utc=pos.last_rollover_checked_utc,
                            curr_ts_utc=bar.close_time_utc,
                            account_currency=cfg.account_currency,
                            fx_rates=live_fx_rates,
                            mark_price=bar.close,
                        )
                        pos.swap_acct += swap_delta
                        pos.last_rollover_checked_utc = bar.close_time_utc
                    closed_trade = self._close_position(
                        pos=pos,
                        spec=spec,
                        raw_exit_price=raw_exit_px,
                        exit_time_utc=bar.close_time_utc,
                        exit_bar_idx=bar_idx,
                        exit_reason=exit_reason,
                        bar=bar,
                        assumptions=cfg,
                        fx_rates=live_fx_rates,
                    )
                    balance += closed_trade.net_pnl_acct
                    trades.append(closed_trade)
                    del open_positions[pos_key]

            # 2) Execute pending orders scheduled for bar_idx on `canon`
            remaining_pending: list[_PendingOrder] = []
            for order in pending_orders:
                if order.symbol != canon or order.execute_at_bar_idx > bar_idx:
                    remaining_pending.append(order)
                    continue

                pos_key = (order.strategy_id, canon)
                # Close opposite position if open
                if pos_key in open_positions and order.close_opposite:
                    existing = open_positions[pos_key]
                    if existing.side != order.side:
                        closed_trade = self._close_position(
                            pos=existing,
                            spec=spec,
                            raw_exit_price=bar.open,
                            exit_time_utc=bar.open_time_utc,
                            exit_bar_idx=bar_idx,
                            exit_reason="SIGNAL",
                            bar=bar,
                            assumptions=cfg,
                            fx_rates=live_fx_rates,
                        )
                        balance += closed_trade.net_pnl_acct
                        trades.append(closed_trade)
                        del open_positions[pos_key]
                    else:
                        # Already holding same-side position for this strategy+symbol
                        continue

                # Check order rejection gates
                rejection = self._check_order_rejection(
                    order=order,
                    bar=bar,
                    spec=spec,
                    assumptions=cfg,
                    balance=balance,
                    open_positions=open_positions,
                    fx_rates=live_fx_rates,
                    enforce_session_restrictions=enforce_session_restrictions,
                    allowed_sessions=allowed_sessions,
                    require_stop_loss=require_stop_loss,
                    max_spread_pips=max_spread_pips,
                )
                if rejection is not None:
                    rejected_orders.append(
                        {
                            "symbol": canon,
                            "strategy_id": order.strategy_id,
                            "ts_utc": bar.open_time_utc.isoformat(),
                            "reason": rejection,
                        }
                    )
                    continue

                fill_lots = spec.normalize_lot(order.requested_lots)
                if fill_lots <= 0.0:
                    rejected_orders.append(
                        {
                            "symbol": canon,
                            "strategy_id": order.strategy_id,
                            "ts_utc": bar.open_time_utc.isoformat(),
                            "reason": "Normalized lots below min_lot",
                        }
                    )
                    continue

                if model_partial_fills and bar.volume > 0.0:
                    max_fillable = spec.normalize_lot(bar.volume * max_volume_participation)
                    if max_fillable <= 0.0:
                        rejected_orders.append(
                            {
                                "symbol": canon,
                                "strategy_id": order.strategy_id,
                                "ts_utc": bar.open_time_utc.isoformat(),
                                "reason": "Insufficient bar volume for min_lot partial fill",
                            }
                        )
                        continue
                    if max_fillable < fill_lots:
                        fill_lots = max_fillable
                        partial_fills_count += 1

                spread_pips = self._effective_spread_pips(bar, spec, cfg)
                half_spread_px = 0.5 * spread_pips * spec.pip_size
                slip_px = cfg.slippage_pips * spec.pip_size
                raw_entry = float(bar.open)
                eff_entry = (
                    raw_entry + half_spread_px + slip_px
                    if order.side == OrderSide.BUY
                    else raw_entry - half_spread_px - slip_px
                )
                entry_comm = spec.commission_per_lot * fill_lots * cfg.commission_multiplier
                req_margin = self._compute_margin_acct(
                    lots=fill_lots,
                    price=raw_entry,
                    spec=spec,
                    account_currency=cfg.account_currency,
                    fx_rates=live_fx_rates,
                )
                risk_acct: float | None = None
                if order.stop_loss is not None:
                    sl_dist_quote = (
                        abs(raw_entry - order.stop_loss) * fill_lots * spec.contract_size
                    )
                    risk_acct = self._quote_to_acct(
                        sl_dist_quote, spec, cfg.account_currency, live_fx_rates
                    )

                new_pos = _OpenPosition(
                    trade_id=str(uuid4()),
                    strategy_id=order.strategy_id,
                    symbol=canon,
                    side=order.side,
                    lots=fill_lots,
                    raw_entry_price=raw_entry,
                    effective_entry_price=eff_entry,
                    entry_half_spread=half_spread_px,
                    entry_slippage=slip_px,
                    entry_commission_acct=entry_comm,
                    entry_time_utc=bar.open_time_utc,
                    entry_bar_idx=bar_idx,
                    stop_loss=order.stop_loss,
                    take_profit=order.take_profit,
                    regime=order.regime,
                    margin_acct=req_margin,
                    risk_acct=risk_acct,
                    last_rollover_checked_utc=bar.open_time_utc,
                )
                # Immediate intrabar SL/TP check on entry bar (excluding open gap since entered at open)
                if cfg.execution_delay_bars >= 1:
                    immediate_exit = self._check_intrabar_sl_tp(new_pos, bar, check_open=False)
                    if immediate_exit is not None:
                        raw_exit_px, exit_reason = immediate_exit
                        if (
                            cfg.model_overnight_swap
                            and new_pos.last_rollover_checked_utc < bar.close_time_utc
                        ):
                            swap_delta = self._compute_rollover_swap(
                                pos=new_pos,
                                spec=spec,
                                prev_ts_utc=new_pos.last_rollover_checked_utc,
                                curr_ts_utc=bar.close_time_utc,
                                account_currency=cfg.account_currency,
                                fx_rates=live_fx_rates,
                                mark_price=bar.close,
                            )
                            new_pos.swap_acct += swap_delta
                            new_pos.last_rollover_checked_utc = bar.close_time_utc
                        closed_trade = self._close_position(
                            pos=new_pos,
                            spec=spec,
                            raw_exit_price=raw_exit_px,
                            exit_time_utc=bar.close_time_utc,
                            exit_bar_idx=bar_idx,
                            exit_reason=exit_reason,
                            bar=bar,
                            assumptions=cfg,
                            fx_rates=live_fx_rates,
                        )
                        balance += closed_trade.net_pnl_acct
                        trades.append(closed_trade)
                        continue

                open_positions[pos_key] = new_pos

            pending_orders = remaining_pending

            # 2b) Apply overnight rollover swap for open positions on `canon` held across rollover_time_utc
            if cfg.model_overnight_swap:
                for pos in open_positions.values():
                    if pos.symbol == canon and pos.last_rollover_checked_utc < bar.close_time_utc:
                        swap_delta = self._compute_rollover_swap(
                            pos=pos,
                            spec=spec,
                            prev_ts_utc=pos.last_rollover_checked_utc,
                            curr_ts_utc=bar.close_time_utc,
                            account_currency=cfg.account_currency,
                            fx_rates=live_fx_rates,
                            mark_price=bar.close,
                        )
                        pos.swap_acct += swap_delta
                        pos.last_rollover_checked_utc = bar.close_time_utc

            # 3) Zero-lookahead strategy evaluation strictly on closed bars[:bar_idx + 1]
            closed_history = tuple(validated_bars[canon][: bar_idx + 1])
            eval_context: dict[str, Any] = {
                "mtf_bars": mtf_snapshot,
                "latest_bars": dict(latest_bars),
                "equity_acct": balance,
                "fx_rates": dict(live_fx_rates),
            }
            balance_ref = [balance]
            for strat in strategies:
                strat_id = self._get_strategy_id(strat)
                signal = self._call_strategy(strat, canon, timeframe, closed_history, eval_context)
                if signal is None:
                    continue
                if signal.status != SignalStatus.ACTIVE or signal.action not in (
                    SignalAction.BUY,
                    SignalAction.SELL,
                ):
                    continue

                side = OrderSide.BUY if signal.action == SignalAction.BUY else OrderSide.SELL
                est_lots = self._size_from_signal_or_default(
                    signal=signal,
                    bar=bar,
                    spec=spec,
                    balance=balance_ref[0],
                    default_lots=default_lots,
                    risk_per_trade_pct=risk_per_trade_pct,
                    account_currency=cfg.account_currency,
                    fx_rates=live_fx_rates,
                )

                if cfg.execution_delay_bars == 0:
                    # Immediate execution at current close when explicitly configured delay=0
                    was_partial = self._execute_immediate_at_close(
                        strat_id=strat_id,
                        canon=canon,
                        side=side,
                        requested_lots=est_lots,
                        signal=signal,
                        bar=bar,
                        bar_idx=bar_idx,
                        spec=spec,
                        cfg=cfg,
                        live_fx_rates=live_fx_rates,
                        open_positions=open_positions,
                        trades=trades,
                        rejected_orders=rejected_orders,
                        enforce_session_restrictions=enforce_session_restrictions,
                        allowed_sessions=allowed_sessions,
                        require_stop_loss=require_stop_loss,
                        max_spread_pips=max_spread_pips,
                        model_partial_fills=model_partial_fills,
                        max_volume_participation=max_volume_participation,
                        balance_ref=balance_ref,
                    )
                    if was_partial:
                        partial_fills_count += 1
                    eval_context["equity_acct"] = balance_ref[0]
                else:
                    pending_orders.append(
                        _PendingOrder(
                            strategy_id=strat_id,
                            symbol=canon,
                            side=side,
                            requested_lots=est_lots,
                            stop_loss=signal.stop_loss,
                            take_profit=signal.take_profit,
                            execute_at_bar_idx=bar_idx + cfg.execution_delay_bars,
                            regime=signal.regime,
                            signal_ts_utc=bar.close_time_utc,
                        )
                    )

            # Recompute balance accurately if delay == 0 modified balance_ref
            # (Handled cleanly via realized trades sum + initial capital)
            balance = float(cfg.initial_capital_acct) + sum(t.net_pnl_acct for t in trades)

            # 4) Mark-to-market open positions at bar close
            floating_pnl = 0.0
            exposure_notional = 0.0
            for pos in open_positions.values():
                pos_bar = latest_bars[pos.symbol]
                pos_spec = specs[pos.symbol]
                side_sign = 1.0 if pos.side == OrderSide.BUY else -1.0
                unreal_quote = (
                    (float(pos_bar.close) - pos.raw_entry_price)
                    * side_sign
                    * pos.lots
                    * pos_spec.contract_size
                )
                floating_pnl += self._quote_to_acct(
                    unreal_quote, pos_spec, cfg.account_currency, live_fx_rates
                ) + pos.swap_acct - pos.entry_commission_acct
                notional_base = pos.lots * pos_spec.contract_size * float(pos_bar.close)
                exposure_notional += self._quote_to_acct(
                    notional_base, pos_spec, cfg.account_currency, live_fx_rates
                )

            equity = balance + floating_pnl
            peak_equity = max(peak_equity, equity)
            dd_pct = ((peak_equity - equity) / peak_equity) * 100.0 if peak_equity > 0.0 else 0.0

            equity_curve.append(
                EquityPoint(
                    ts_utc=ts_utc,
                    balance_acct=round(balance, 6),
                    equity_acct=round(equity, 6),
                    drawdown_pct=round(max(0.0, dd_pct), 6),
                    open_positions=len(open_positions),
                    exposure_notional_acct=round(exposure_notional, 6),
                )
            )

        # Optional close at end of dataset
        if close_at_end and open_positions:
            for pos_key in list(open_positions.keys()):
                pos = open_positions[pos_key]
                last_bar = latest_bars[pos.symbol]
                pos_spec = specs[pos.symbol]
                closed_trade = self._close_position(
                    pos=pos,
                    spec=pos_spec,
                    raw_exit_price=float(last_bar.close),
                    exit_time_utc=last_bar.close_time_utc,
                    exit_bar_idx=len(validated_bars[pos.symbol]) - 1,
                    exit_reason="END_OF_DATA",
                    bar=last_bar,
                    assumptions=cfg,
                    fx_rates=live_fx_rates,
                )
                trades.append(closed_trade)
                del open_positions[pos_key]
            balance = float(cfg.initial_capital_acct) + sum(t.net_pnl_acct for t in trades)
            if equity_curve:
                last_pt = equity_curve[-1]
                peak_equity = max(peak_equity, balance)
                dd_pct = ((peak_equity - balance) / peak_equity) * 100.0 if peak_equity > 0.0 else 0.0
                equity_curve[-1] = EquityPoint(
                    ts_utc=last_pt.ts_utc,
                    balance_acct=round(balance, 6),
                    equity_acct=round(balance, 6),
                    drawdown_pct=round(max(0.0, dd_pct), 6),
                    open_positions=0,
                    exposure_notional_acct=0.0,
                )

        metrics = compute_performance_metrics(trades, equity_curve, assumptions=cfg)
        engine_name = "ultron_event_driven"
        return BacktestResult(
            backtest_id=str(uuid4()),
            strategy_id="+".join(strategy_ids),
            symbols=list(validated_bars.keys()),
            timeframe=timeframe,
            start_utc=start_utc,
            end_utc=end_utc,
            assumptions=cfg,
            metrics=metrics,
            trades=trades,
            equity_curve=equity_curve,
            rejected_orders=rejected_orders,
            partial_fills_count=partial_fills_count,
            engine_name=engine_name,
            metadata={
                "strategy_ids": strategy_ids,
                "nautilus_available": is_nautilus_available(),
                "zero_lookahead_verified": True,
            },
        )

    @staticmethod
    def _validate_bar_series(bars: Sequence[Bar], symbol: str) -> None:
        if not bars:
            raise ValueError(f"Empty bar series for {symbol}")
        for idx, b in enumerate(bars):
            if not b.is_closed:
                raise LookaheadViolationError(
                    f"Unclosed bar detected in simulation input for {symbol} at {b.open_time_utc}"
                )
            if idx > 0 and b.open_time_utc <= bars[idx - 1].open_time_utc:
                raise LookaheadViolationError(
                    f"Non-monotonic or duplicate bar timestamp for {symbol}: {b.open_time_utc}"
                )

    @staticmethod
    def _get_strategy_id(strategy: StrategyEvaluator | StrategyCallable) -> str:
        sid = getattr(strategy, "strategy_id", None)
        if isinstance(sid, str) and sid.strip():
            return sid.strip()
        name = getattr(strategy, "__name__", "callable_strategy")
        return str(name)

    @staticmethod
    def _call_strategy(
        strategy: StrategyEvaluator | StrategyCallable,
        symbol: str,
        timeframe: Timeframe,
        history: Sequence[Bar],
        context: dict[str, Any],
    ) -> Signal | None:
        if hasattr(strategy, "evaluate") and callable(strategy.evaluate):
            return strategy.evaluate(symbol, timeframe, history, context)
        if callable(strategy):
            return strategy(symbol, timeframe, history, context)
        raise TypeError("Strategy must implement StrategyEvaluator.evaluate or be callable")

    @staticmethod
    def _effective_spread_pips(
        bar: Bar, spec: InstrumentSpec, cfg: BacktestAssumptions
    ) -> float:
        base_spread = (
            float(bar.spread_pips)
            if (cfg.spread_mode == "VARIABLE_DATA" and bar.spread_pips > 0.0)
            else float(spec.default_spread_pips)
        )
        return base_spread * float(cfg.spread_multiplier)

    @staticmethod
    def _quote_to_acct(
        amount_quote: float,
        spec: InstrumentSpec,
        account_currency: str,
        fx_rates: Mapping[str, float],
    ) -> float:
        if spec.quote_currency == account_currency:
            return float(amount_quote)
        return convert_amount(amount_quote, spec.quote_currency, account_currency, fx_rates)

    @staticmethod
    def _compute_margin_acct(
        *,
        lots: float,
        price: float,
        spec: InstrumentSpec,
        account_currency: str,
        fx_rates: Mapping[str, float],
    ) -> float:
        notional_quote = lots * spec.contract_size * price
        margin_quote = notional_quote * spec.margin_rate
        return EventDrivenSimulator._quote_to_acct(margin_quote, spec, account_currency, fx_rates)

    def _size_from_signal_or_default(
        self,
        *,
        signal: Signal,
        bar: Bar,
        spec: InstrumentSpec,
        balance: float,
        default_lots: float,
        risk_per_trade_pct: float | None,
        account_currency: str,
        fx_rates: Mapping[str, float],
    ) -> float:
        meta_lots = signal.metadata.get("requested_lots")
        if isinstance(meta_lots, (int, float)) and meta_lots > 0:
            return float(meta_lots)
        if risk_per_trade_pct is not None and signal.stop_loss is not None and balance > 0:
            stop_dist = abs(float(bar.close) - float(signal.stop_loss))
            if stop_dist > 0:
                ticks = stop_dist / spec.tick_size
                v_tick_acct = self._quote_to_acct(
                    spec.tick_value_quote, spec, account_currency, fx_rates
                )
                if ticks > 0 and v_tick_acct > 0:
                    raw_lots = (balance * (risk_per_trade_pct / 100.0)) / (ticks * v_tick_acct)
                    return max(0.0, raw_lots)
        return float(default_lots)

    def _check_order_rejection(
        self,
        *,
        order: _PendingOrder,
        bar: Bar,
        spec: InstrumentSpec,
        assumptions: BacktestAssumptions,
        balance: float,
        open_positions: Mapping[tuple[str, str], _OpenPosition],
        fx_rates: Mapping[str, float],
        enforce_session_restrictions: bool,
        allowed_sessions: set[MarketSession] | None,
        require_stop_loss: bool,
        max_spread_pips: float | None,
    ) -> str | None:
        if require_stop_loss and order.stop_loss is None:
            return "Missing mandatory stop loss"
        if order.stop_loss is not None:
            if order.side == OrderSide.BUY and order.stop_loss >= bar.open:
                return "Invalid BUY stop loss >= entry open"
            if order.side == OrderSide.SELL and order.stop_loss <= bar.open:
                return "Invalid SELL stop loss <= entry open"

        spread_pips = self._effective_spread_pips(bar, spec, assumptions)
        if max_spread_pips is not None and spread_pips > max_spread_pips:
            return f"Spread {spread_pips:.2f} pips exceeds max_spread_pips {max_spread_pips:.2f}"

        if enforce_session_restrictions:
            if is_fx_weekend_closed(bar.open_time_utc):
                return "FX market weekend closed"
            if spec.asset_class == AssetClass.GOLD and is_gold_daily_break(bar.open_time_utc):
                return "XAUUSD daily rollover break"
            if allowed_sessions is not None:
                sess = classify_market_session(bar.open_time_utc)
                if sess not in allowed_sessions:
                    return f"Session {sess.value} outside allowed sessions"

        norm_lots = spec.normalize_lot(order.requested_lots)
        if norm_lots <= 0.0:
            return "Requested lots below min_lot"

        used_margin = sum(p.margin_acct for p in open_positions.values())
        req_margin = self._compute_margin_acct(
            lots=norm_lots,
            price=float(bar.open),
            spec=spec,
            account_currency=assumptions.account_currency,
            fx_rates=fx_rates,
        )
        if used_margin + req_margin > balance:
            return "Insufficient free margin"

        return None

    @staticmethod
    def _check_intrabar_sl_tp(
        pos: _OpenPosition, bar: Bar, *, check_open: bool = True
    ) -> tuple[float, str] | None:
        """Conservative intrabar resolution: gap-through fills at open, SL_FIRST if both hit."""
        o = float(bar.open)
        h = float(bar.high)
        lo = float(bar.low)
        sl = pos.stop_loss
        tp = pos.take_profit

        if pos.side == OrderSide.BUY:
            if check_open:
                if sl is not None and o <= sl:
                    return o, "SL"
                if tp is not None and o >= tp:
                    return o, "TP"
            if sl is not None and lo <= sl:
                return float(sl), "SL"
            if tp is not None and h >= tp:
                return float(tp), "TP"
        else:
            if check_open:
                if sl is not None and o >= sl:
                    return o, "SL"
                if tp is not None and o <= tp:
                    return o, "TP"
            if sl is not None and h >= sl:
                return float(sl), "SL"
            if tp is not None and lo <= tp:
                return float(tp), "TP"
        return None

    def _compute_rollover_swap(
        self,
        *,
        pos: _OpenPosition,
        spec: InstrumentSpec,
        prev_ts_utc: datetime,
        curr_ts_utc: datetime,
        account_currency: str,
        fx_rates: Mapping[str, float],
        mark_price: float,
    ) -> float:
        """Calculate overnight swap when position crosses rollover_time_utc."""
        if curr_ts_utc <= prev_ts_utc:
            return 0.0
        parts = [int(p) for p in spec.rollover_time_utc.split(":")]
        roll_t = time(parts[0], parts[1], parts[2] if len(parts) > 2 else 0)
        triple_day = _WEEKDAY_MAP.get(spec.triple_swap_day.strip().upper(), 2)

        swap_points = (
            spec.swap_long_points if pos.side == OrderSide.BUY else spec.swap_short_points
        )
        if swap_points == 0.0:
            return 0.0

        total_swap_acct = 0.0
        day_cursor = prev_ts_utc.date()
        end_date = curr_ts_utc.date()
        while day_cursor <= end_date:
            roll_dt = datetime.combine(day_cursor, roll_t, tzinfo=prev_ts_utc.tzinfo)
            if prev_ts_utc < roll_dt <= curr_ts_utc:
                if roll_dt.weekday() in (5, 6):
                    day_cursor += timedelta(days=1)
                    continue
                mult = 3.0 if roll_dt.weekday() == triple_day else 1.0
                if spec.swap_calc_mode == SwapCalcMode.POINTS:
                    quote_amt = swap_points * spec.tick_value_quote * pos.lots * mult
                    total_swap_acct += self._quote_to_acct(
                        quote_amt, spec, account_currency, fx_rates
                    )
                elif spec.swap_calc_mode == SwapCalcMode.QUOTE_CURRENCY:
                    quote_amt = swap_points * pos.lots * mult
                    total_swap_acct += self._quote_to_acct(
                        quote_amt, spec, account_currency, fx_rates
                    )
                else:
                    notional_quote = pos.lots * spec.contract_size * mark_price
                    notional_acct = self._quote_to_acct(
                        notional_quote, spec, account_currency, fx_rates
                    )
                    total_swap_acct += notional_acct * (swap_points / 100.0 / 365.0) * mult
            day_cursor += timedelta(days=1)
        return total_swap_acct

    def _close_position(
        self,
        *,
        pos: _OpenPosition,
        spec: InstrumentSpec,
        raw_exit_price: float,
        exit_time_utc: datetime,
        exit_bar_idx: int,
        exit_reason: str,
        bar: Bar,
        assumptions: BacktestAssumptions,
        fx_rates: Mapping[str, float],
    ) -> BacktestTrade:
        spread_pips = self._effective_spread_pips(bar, spec, assumptions)
        exit_half_spread = 0.5 * spread_pips * spec.pip_size
        exit_slip = assumptions.slippage_pips * spec.pip_size
        side_sign = 1.0 if pos.side == OrderSide.BUY else -1.0

        eff_exit_px = (
            raw_exit_price - exit_half_spread - exit_slip
            if pos.side == OrderSide.BUY
            else raw_exit_price + exit_half_spread + exit_slip
        )

        gross_quote = (raw_exit_price - pos.raw_entry_price) * side_sign * pos.lots * spec.contract_size
        spread_quote = (pos.entry_half_spread + exit_half_spread) * pos.lots * spec.contract_size
        slip_quote = (pos.entry_slippage + exit_slip) * pos.lots * spec.contract_size

        gross_acct = self._quote_to_acct(
            gross_quote, spec, assumptions.account_currency, fx_rates
        )
        spread_acct = self._quote_to_acct(
            spread_quote, spec, assumptions.account_currency, fx_rates
        )
        slip_acct = self._quote_to_acct(
            slip_quote, spec, assumptions.account_currency, fx_rates
        )
        exit_comm = spec.commission_per_lot * pos.lots * assumptions.commission_multiplier
        total_comm = pos.entry_commission_acct + exit_comm
        net_acct = gross_acct - spread_acct - slip_acct - total_comm + pos.swap_acct

        notional_quote = pos.lots * spec.contract_size * pos.raw_entry_price
        notional_acct = self._quote_to_acct(
            notional_quote, spec, assumptions.account_currency, fx_rates
        )
        r_mult = (
            net_acct / pos.risk_acct
            if (pos.risk_acct is not None and pos.risk_acct > 1e-12)
            else None
        )
        reason_lit: Any = exit_reason if exit_reason in {"SL", "TP", "SIGNAL", "TIME", "END_OF_DATA", "MARGIN_CALL"} else "TIME"

        return BacktestTrade(
            trade_id=pos.trade_id,
            strategy_id=pos.strategy_id,
            symbol=pos.symbol,
            side=pos.side,
            lots=pos.lots,
            entry_time_utc=pos.entry_time_utc,
            exit_time_utc=exit_time_utc,
            entry_price=round(pos.effective_entry_price, 8),
            exit_price=round(max(eff_exit_px, 1e-8), 8),
            stop_loss=pos.stop_loss,
            take_profit=pos.take_profit,
            gross_pnl_acct=round(gross_acct, 6),
            net_pnl_acct=round(net_acct, 6),
            commission_acct=round(total_comm, 6),
            spread_drag_acct=round(spread_acct, 6),
            slippage_drag_acct=round(slip_acct, 6),
            swap_acct=round(pos.swap_acct, 6),
            r_multiple=round(r_mult, 6) if r_mult is not None else None,
            exit_reason=reason_lit,
            bars_held=max(0, exit_bar_idx - pos.entry_bar_idx),
            regime=pos.regime,
            notional_acct=round(notional_acct, 6),
        )

    def _execute_immediate_at_close(
        self,
        *,
        strat_id: str,
        canon: str,
        side: OrderSide,
        requested_lots: float,
        signal: Signal,
        bar: Bar,
        bar_idx: int,
        spec: InstrumentSpec,
        cfg: BacktestAssumptions,
        live_fx_rates: Mapping[str, float],
        open_positions: dict[tuple[str, str], _OpenPosition],
        trades: list[BacktestTrade],
        rejected_orders: list[dict[str, Any]],
        enforce_session_restrictions: bool,
        allowed_sessions: set[MarketSession] | None,
        require_stop_loss: bool,
        max_spread_pips: float | None,
        model_partial_fills: bool = False,
        max_volume_participation: float = 0.10,
        balance_ref: list[float],
    ) -> bool:
        pos_key = (strat_id, canon)
        if pos_key in open_positions:
            existing = open_positions[pos_key]
            if existing.side != side:
                closed_trade = self._close_position(
                    pos=existing,
                    spec=spec,
                    raw_exit_price=float(bar.close),
                    exit_time_utc=bar.close_time_utc,
                    exit_bar_idx=bar_idx,
                    exit_reason="SIGNAL",
                    bar=bar,
                    assumptions=cfg,
                    fx_rates=live_fx_rates,
                )
                balance_ref[0] += closed_trade.net_pnl_acct
                trades.append(closed_trade)
                del open_positions[pos_key]
            else:
                return False

        dummy_order = _PendingOrder(
            strategy_id=strat_id,
            symbol=canon,
            side=side,
            requested_lots=requested_lots,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            execute_at_bar_idx=bar_idx,
            regime=signal.regime,
            signal_ts_utc=bar.close_time_utc,
        )
        rejection = self._check_order_rejection(
            order=dummy_order,
            bar=bar,
            spec=spec,
            assumptions=cfg,
            balance=balance_ref[0],
            open_positions=open_positions,
            fx_rates=live_fx_rates,
            enforce_session_restrictions=enforce_session_restrictions,
            allowed_sessions=allowed_sessions,
            require_stop_loss=require_stop_loss,
            max_spread_pips=max_spread_pips,
        )
        if rejection is not None:
            rejected_orders.append(
                {
                    "symbol": canon,
                    "strategy_id": strat_id,
                    "ts_utc": bar.close_time_utc.isoformat(),
                    "reason": rejection,
                }
            )
            return False

        fill_lots = spec.normalize_lot(requested_lots)
        if fill_lots <= 0.0:
            rejected_orders.append(
                {
                    "symbol": canon,
                    "strategy_id": strat_id,
                    "ts_utc": bar.close_time_utc.isoformat(),
                    "reason": "Normalized lots below min_lot",
                }
            )
            return False

        was_partial = False
        if model_partial_fills and bar.volume > 0.0:
            max_fillable = spec.normalize_lot(bar.volume * max_volume_participation)
            if max_fillable <= 0.0:
                rejected_orders.append(
                    {
                        "symbol": canon,
                        "strategy_id": strat_id,
                        "ts_utc": bar.close_time_utc.isoformat(),
                        "reason": "Insufficient bar volume for min_lot partial fill",
                    }
                )
                return False
            if max_fillable < fill_lots:
                fill_lots = max_fillable
                was_partial = True
        spread_pips = self._effective_spread_pips(bar, spec, cfg)
        half_spread_px = 0.5 * spread_pips * spec.pip_size
        slip_px = cfg.slippage_pips * spec.pip_size
        raw_entry = float(bar.close)
        eff_entry = (
            raw_entry + half_spread_px + slip_px
            if side == OrderSide.BUY
            else raw_entry - half_spread_px - slip_px
        )
        entry_comm = spec.commission_per_lot * fill_lots * cfg.commission_multiplier
        req_margin = self._compute_margin_acct(
            lots=fill_lots,
            price=raw_entry,
            spec=spec,
            account_currency=cfg.account_currency,
            fx_rates=live_fx_rates,
        )
        risk_acct: float | None = None
        if signal.stop_loss is not None:
            sl_dist_quote = abs(raw_entry - signal.stop_loss) * fill_lots * spec.contract_size
            risk_acct = self._quote_to_acct(
                sl_dist_quote, spec, cfg.account_currency, live_fx_rates
            )

        open_positions[pos_key] = _OpenPosition(
            trade_id=str(uuid4()),
            strategy_id=strat_id,
            symbol=canon,
            side=side,
            lots=fill_lots,
            raw_entry_price=raw_entry,
            effective_entry_price=eff_entry,
            entry_half_spread=half_spread_px,
            entry_slippage=slip_px,
            entry_commission_acct=entry_comm,
            entry_time_utc=bar.close_time_utc,
            entry_bar_idx=bar_idx,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            regime=signal.regime,
            margin_acct=req_margin,
            risk_acct=risk_acct,
            last_rollover_checked_utc=bar.close_time_utc,
        )
        return was_partial
