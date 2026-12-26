"""Deterministic, fail-closed independent RiskEngine outside AI/LLM control."""

import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from uuid import uuid4

from pydantic import Field

from ultron_common.enums import AdapterStatus, DataFeedState, OperatingMode, OrderSide, OrderType
from ultron_common.errors import RiskVetoError, UniverseValidationError
from ultron_common.schemas import (
    BrokerHealthState,
    CalendarBlackoutWindow,
    FxRateLookup,
    MarketSnapshot,
    OrderRequest,
    PositionRecord,
    RiskDecision,
    UltronDTO,
    VolatilityState,
)
from ultron_common.time_utils import ensure_utc, now_utc
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_risk.config import RiskConfig, load_risk_config
from ultron_risk.exposure import compute_portfolio_exposure
from ultron_risk.kill_switch import KillSwitchManager
from ultron_risk.prohibited import (
    OrderModificationRequest,
    RiskLimitMutationAttempt,
    check_prohibited_entry_practices,
    reject_autonomous_limit_edit,
    validate_order_modification,
)
from ultron_risk.sizing import compute_position_size
from ultron_storage import RiskDecisionORM, StorageEngines
from ultron_universe import (
    UniverseRegistry,
    convert_amount,
    default_universe,
    solve_conversion_rate,
)

TRADABLE_FEED_STATES: frozenset[DataFeedState] = frozenset(
    {DataFeedState.LIVE, DataFeedState.PAPER, DataFeedState.REPLAY}
)


class RiskPortfolioState(UltronDTO):
    """Snapshot of portfolio state evaluated deterministically by RiskEngine."""

    account_id: str = "paper_default"
    account_currency: str = "USD"
    equity_acct: float = Field(gt=0)
    free_margin_acct: float = Field(ge=0)
    account_leverage: float = Field(default=30.0, gt=0)
    reference_equity_day_acct: float | None = Field(default=None, gt=0)
    reference_equity_week_acct: float | None = Field(default=None, gt=0)
    peak_equity_acct: float | None = Field(default=None, gt=0)
    daily_realized_pnl_acct: float = 0.0
    weekly_realized_pnl_acct: float = 0.0
    consecutive_losses: int = Field(default=0, ge=0)
    open_positions: list[PositionRecord] = Field(default_factory=list)
    recent_closed_pnls_acct: list[float] = Field(default_factory=list)
    last_trade_lots: float | None = None
    last_trade_risk_pct: float | None = None
    seen_client_order_ids: set[str] = Field(default_factory=set)
    seen_signal_fingerprints: set[str] = Field(default_factory=set)
    signal_fingerprint: str = ""
    disabled_strategies: set[str] = Field(default_factory=set)
    operating_mode: OperatingMode = OperatingMode.PAPER
    reconciliation_required: bool = False


class RiskEngine:
    """Deterministic, fail-closed risk gate with veto authority over every order and modification."""

    def __init__(
        self,
        config: RiskConfig | None = None,
        *,
        universe: UniverseRegistry | None = None,
        storage: StorageEngines | None = None,
        kill_switch: KillSwitchManager | None = None,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.config = config or load_risk_config()
        self.universe = universe or default_universe()
        self.storage = storage
        self.audit = audit_logger or AuditLogger()
        self.metrics = metrics or DEFAULT_METRICS
        self.kill_switch = kill_switch or KillSwitchManager(
            storage=storage, audit_logger=self.audit, metrics=self.metrics
        )

    def evaluate_order(
        self,
        request: OrderRequest,
        *,
        portfolio: RiskPortfolioState,
        market_snapshot: MarketSnapshot | None,
        volatility_state: VolatilityState | None = None,
        calendar_blackouts: Sequence[CalendarBlackoutWindow] = (),
        fx_rates: FxRateLookup | Mapping[str, float] | None = None,
        broker_health: BrokerHealthState | None = None,
        as_of_utc: datetime | None = None,
    ) -> RiskDecision:
        """Evaluate an OrderRequest against all trade, portfolio, operational, and prohibited-practice rules."""
        decided_at = ensure_utc(as_of_utc) if as_of_utc is not None else now_utc()
        veto_reasons: list[str] = []
        checks_passed: list[str] = []

        # 1. Operating mode & live execution gate
        if portfolio.operating_mode == OperatingMode.LIVE_AUTOMATIC and not self.config.live_execution_allowed:
            veto_reasons.append("LIVE_EXECUTION_DISABLED: live_execution_allowed is false in RiskConfig")
        elif portfolio.operating_mode in (OperatingMode.RESEARCH, OperatingMode.SIGNAL_ONLY):
            veto_reasons.append(
                f"MODE_DISALLOWS_EXECUTION: operating mode '{portfolio.operating_mode}' cannot submit orders"
            )
        else:
            checks_passed.append("operating_mode_gate")

        # 2. Persistent emergency kill switch
        if self.kill_switch.is_active():
            ks_status = self.kill_switch.status()
            veto_reasons.append(f"KILL_SWITCH_ACTIVE: {ks_status.reason or 'trading suspended'}")
        else:
            checks_passed.append("kill_switch_clear")

        # 3. Reconciliation freeze check
        if self.config.operational_limits.freeze_on_reconciliation_required and (
            portfolio.reconciliation_required
            or (broker_health is not None and broker_health.reconciliation_required)
        ):
            veto_reasons.append("RECONCILIATION_FREEZE: unresolved order state freezes new entries")
        else:
            checks_passed.append("reconciliation_clear")

        # 4. Broker connectivity check
        if self.config.operational_limits.require_broker_connected:
            if (
                broker_health is None
                or not broker_health.connected
                or broker_health.status != AdapterStatus.ONLINE
            ):
                msg = broker_health.message if broker_health else "missing broker health"
                veto_reasons.append(f"BROKER_DISCONNECTED: {msg or 'broker offline'}")
            else:
                checks_passed.append("broker_connected")

        # 5. Instrument metadata check (closed-scope Forex + Gold universe)
        spec = None
        try:
            spec = self.universe.get(request.symbol)
            checks_passed.append("instrument_metadata_present")
        except UniverseValidationError as exc:
            veto_reasons.append(f"MISSING_OR_INVALID_INSTRUMENT: {exc.message}")

        # 6. Market snapshot, feed safety & staleness checks
        if market_snapshot is None:
            veto_reasons.append("MISSING_MARKET_SNAPSHOT: no quote snapshot provided")
        else:
            if spec is not None and market_snapshot.symbol.upper() != spec.canonical_symbol:
                veto_reasons.append(
                    f"SNAPSHOT_SYMBOL_MISMATCH: expected {spec.canonical_symbol}, got {market_snapshot.symbol}"
                )
            if market_snapshot.feed_state not in TRADABLE_FEED_STATES:
                veto_reasons.append(
                    f"UNSAFE_FEED_STATE: feed_state '{market_snapshot.feed_state}' is not tradable"
                )
            elif (
                portfolio.operating_mode == OperatingMode.LIVE_AUTOMATIC
                and market_snapshot.feed_state != DataFeedState.LIVE
            ):
                veto_reasons.append(
                    f"LIVE_REQUIRES_LIVE_FEED: got '{market_snapshot.feed_state}'"
                )
            else:
                checks_passed.append("feed_state_valid")

            if market_snapshot.quote_age_seconds > self.config.operational_limits.max_quote_age_sec:
                veto_reasons.append(
                    f"STALE_QUOTE: age {market_snapshot.quote_age_seconds:.1f}s > {self.config.operational_limits.max_quote_age_sec:.1f}s"
                )
            else:
                checks_passed.append("quote_fresh")

            if market_snapshot.bar_age_seconds > self.config.operational_limits.max_bar_age_sec:
                veto_reasons.append(
                    f"STALE_BAR: age {market_snapshot.bar_age_seconds:.1f}s > {self.config.operational_limits.max_bar_age_sec:.1f}s"
                )
            else:
                checks_passed.append("bar_fresh")

        # 7. Abnormal volatility & spread-to-ATR ratio
        if volatility_state is not None:
            max_range = volatility_state.atr * self.config.operational_limits.abnormal_volatility_atr_mult
            if volatility_state.is_abnormal_volatility or volatility_state.current_bar_range > max_range:
                veto_reasons.append(
                    f"ABNORMAL_VOLATILITY: range {volatility_state.current_bar_range:.5f} exceeds limit {max_range:.5f}"
                )
            else:
                checks_passed.append("volatility_normal")

            if volatility_state.spread_atr_ratio > self.config.trade_limits.max_spread_atr_ratio:
                veto_reasons.append(
                    f"SPREAD_ATR_RATIO_EXCEEDED: {volatility_state.spread_atr_ratio:.3f} > {self.config.trade_limits.max_spread_atr_ratio:.3f}"
                )
            else:
                checks_passed.append("spread_atr_ratio_ok")

        # 8. Economic calendar blackout windows
        if self.config.operational_limits.enforce_calendar_blackout and spec is not None:
            affected = {spec.base_currency, spec.quote_currency, "ALL"}
            eval_ts = market_snapshot.ts_utc if market_snapshot is not None else decided_at
            pre = timedelta(minutes=self.config.operational_limits.calendar_blackout_pre_minutes)
            post = timedelta(minutes=self.config.operational_limits.calendar_blackout_post_minutes)
            in_blackout = False
            for win in calendar_blackouts:
                if win.currency.strip().upper() not in affected:
                    continue
                if win.start_utc == win.end_utc:
                    win_start = win.start_utc - pre
                    win_end = win.end_utc + post
                else:
                    win_start = win.start_utc
                    win_end = win.end_utc
                if win_start <= eval_ts <= win_end:
                    veto_reasons.append(
                        f"CALENDAR_BLACKOUT: '{win.title}' ({win.currency} {win.impact}) active at {eval_ts.isoformat()}"
                    )
                    in_blackout = True
                    break
            if not in_blackout:
                checks_passed.append("calendar_blackout_clear")

        # 9. Duplicate order / signal fingerprint & disabled strategy checks
        if request.client_order_id in portfolio.seen_client_order_ids:
            veto_reasons.append(f"DUPLICATE_CLIENT_ORDER_ID: {request.client_order_id}")
        else:
            checks_passed.append("client_order_id_unique")

        if (
            not self.config.trade_limits.allow_duplicate_signal_fingerprint
            and portfolio.signal_fingerprint
            and portfolio.signal_fingerprint in portfolio.seen_signal_fingerprints
        ):
            veto_reasons.append(
                f"DUPLICATE_SIGNAL_FINGERPRINT: {portfolio.signal_fingerprint}"
            )
        else:
            checks_passed.append("signal_fingerprint_unique")

        if request.strategy_id in portfolio.disabled_strategies:
            veto_reasons.append(f"STRATEGY_DISABLED: '{request.strategy_id}' is disabled")
        else:
            checks_passed.append("strategy_enabled")

        # 10. Trade-level controls (spread, slippage, stop loss distance)
        if request.order_type == OrderType.MARKET:
            entry_price = (
                (market_snapshot.ask if request.side == OrderSide.BUY else market_snapshot.bid)
                if market_snapshot is not None
                else None
            )
        else:
            entry_price = request.entry_price
            if entry_price is None and market_snapshot is not None:
                entry_price = market_snapshot.ask if request.side == OrderSide.BUY else market_snapshot.bid

        if spec is not None and market_snapshot is not None:
            max_spread = self.config.max_spread_for_asset(spec.asset_class)
            if market_snapshot.spread_pips > max_spread:
                veto_reasons.append(
                    f"SPREAD_TOO_WIDE: {market_snapshot.spread_pips:.2f} pips > {max_spread:.2f} pips"
                )
            else:
                checks_passed.append("spread_within_limit")

        if request.slippage_pips > self.config.trade_limits.max_slippage_pips:
            veto_reasons.append(
                f"SLIPPAGE_TOLERANCE_EXCEEDED: {request.slippage_pips:.2f} > {self.config.trade_limits.max_slippage_pips:.2f}"
            )
        else:
            checks_passed.append("slippage_within_limit")

        if self.config.trade_limits.require_stop_loss:
            if not math.isfinite(request.stop_loss) or request.stop_loss <= 0:
                veto_reasons.append("MISSING_STOP_LOSS: stop_loss must be > 0")
            elif entry_price is not None:
                if request.side == OrderSide.BUY and request.stop_loss >= entry_price:
                    veto_reasons.append("INVALID_STOP_DIRECTION: BUY stop_loss must be < entry_price")
                elif request.side == OrderSide.SELL and request.stop_loss <= entry_price:
                    veto_reasons.append("INVALID_STOP_DIRECTION: SELL stop_loss must be > entry_price")
                elif spec is not None:
                    stop_dist = abs(entry_price - request.stop_loss)
                    min_dist = max(
                        self.config.trade_limits.min_stop_distance,
                        self.config.trade_limits.min_stop_ticks * spec.tick_size,
                    )
                    if stop_dist + 1e-12 < min_dist:
                        veto_reasons.append(
                            f"STOP_TOO_TIGHT: distance {stop_dist:.6f} < minimum {min_dist:.6f}"
                        )
                    else:
                        checks_passed.append("stop_min_distance_ok")
                    stop_pct = (stop_dist / entry_price) * 100.0
                    if stop_pct > self.config.trade_limits.max_stop_distance_pct:
                        veto_reasons.append(
                            f"STOP_TOO_WIDE: {stop_pct:.2f}% > {self.config.trade_limits.max_stop_distance_pct:.2f}%"
                        )
                    else:
                        checks_passed.append("stop_max_distance_ok")

        # 11. Portfolio loss limits, drawdown halt, consecutive losses, position counts
        day_ref = portfolio.reference_equity_day_acct or portfolio.equity_acct
        week_ref = portfolio.reference_equity_week_acct or portfolio.equity_acct
        peak_eq = portfolio.peak_equity_acct or portfolio.equity_acct

        daily_limit_acct = day_ref * (self.config.portfolio_limits.daily_loss_limit_pct / 100.0)
        effective_daily_pnl = (
            min(
                portfolio.daily_realized_pnl_acct,
                portfolio.equity_acct - portfolio.reference_equity_day_acct,
            )
            if portfolio.reference_equity_day_acct is not None
            else portfolio.daily_realized_pnl_acct
        )
        if effective_daily_pnl <= -daily_limit_acct:
            veto_reasons.append(
                f"DAILY_LOSS_LIMIT_REACHED: {effective_daily_pnl:.2f} <= -{daily_limit_acct:.2f}"
            )
        else:
            checks_passed.append("daily_loss_within_limit")

        weekly_limit_acct = week_ref * (self.config.portfolio_limits.weekly_loss_limit_pct / 100.0)
        effective_weekly_pnl = (
            min(
                portfolio.weekly_realized_pnl_acct,
                portfolio.equity_acct - portfolio.reference_equity_week_acct,
            )
            if portfolio.reference_equity_week_acct is not None
            else portfolio.weekly_realized_pnl_acct
        )
        if effective_weekly_pnl <= -weekly_limit_acct:
            veto_reasons.append(
                f"WEEKLY_LOSS_LIMIT_REACHED: {effective_weekly_pnl:.2f} <= -{weekly_limit_acct:.2f}"
            )
        else:
            checks_passed.append("weekly_loss_within_limit")

        dd_pct = ((peak_eq - portfolio.equity_acct) / peak_eq) * 100.0 if peak_eq > 0 else 0.0
        if dd_pct >= self.config.portfolio_limits.max_drawdown_halt_pct:
            veto_reasons.append(
                f"MAX_DRAWDOWN_HALT: drawdown {dd_pct:.2f}% >= {self.config.portfolio_limits.max_drawdown_halt_pct:.2f}%"
            )
        else:
            checks_passed.append("drawdown_within_limit")

        if portfolio.consecutive_losses >= self.config.portfolio_limits.max_consecutive_losses:
            veto_reasons.append(
                f"CONSECUTIVE_LOSS_CIRCUIT_BREAKER: {portfolio.consecutive_losses} >= {self.config.portfolio_limits.max_consecutive_losses}"
            )
        else:
            checks_passed.append("consecutive_losses_ok")

        if len(portfolio.open_positions) >= self.config.portfolio_limits.max_simultaneous_positions:
            veto_reasons.append(
                f"MAX_SIMULTANEOUS_POSITIONS: {len(portfolio.open_positions)} >= {self.config.portfolio_limits.max_simultaneous_positions}"
            )
        else:
            checks_passed.append("simultaneous_positions_ok")

        if spec is not None:
            sym_open = 0
            for p in portfolio.open_positions:
                try:
                    p_canon = self.universe.get(p.symbol).canonical_symbol
                except UniverseValidationError:
                    p_canon = p.symbol.strip().upper().replace("/", "").replace("_", "").replace("-", "")
                if p_canon == spec.canonical_symbol:
                    sym_open += 1
            if sym_open >= self.config.portfolio_limits.max_positions_per_symbol:
                veto_reasons.append(
                    f"MAX_POSITIONS_PER_SYMBOL: {sym_open} >= {self.config.portfolio_limits.max_positions_per_symbol} on {spec.canonical_symbol}"
                )
            else:
                checks_passed.append("positions_per_symbol_ok")

        # 12. Tick-value sizing, explicit requested_lots validation, prohibited practices & exposure
        approved_lots = 0.0
        estimated_risk_acct = 0.0
        estimated_risk_pct = 0.0
        required_margin_acct = 0.0

        target_risk_pct = (
            request.risk_pct
            if request.risk_pct is not None
            else self.config.trade_limits.max_risk_per_trade_pct
        )
        if target_risk_pct > self.config.trade_limits.max_risk_per_trade_pct + 1e-9:
            veto_reasons.append(
                f"RISK_PER_TRADE_EXCEEDED: requested {target_risk_pct:.3f}% > max {self.config.trade_limits.max_risk_per_trade_pct:.3f}%"
            )
        else:
            checks_passed.append("risk_per_trade_pct_ok")

        if spec is not None and entry_price is not None and request.stop_loss > 0:
            can_size = (
                (request.side == OrderSide.BUY and request.stop_loss < entry_price)
                or (request.side == OrderSide.SELL and request.stop_loss > entry_price)
            )
            if can_size:
                if request.requested_lots is not None:
                    if request.requested_lots < spec.min_lot:
                        veto_reasons.append(
                            f"BELOW_MIN_LOT: requested {request.requested_lots} < {spec.min_lot}"
                        )
                    elif request.requested_lots > spec.max_lot:
                        veto_reasons.append(
                            f"EXCEEDS_MAX_LOT: requested {request.requested_lots} > {spec.max_lot}"
                        )

                try:
                    if request.requested_lots is not None:
                        norm_req = spec.normalize_lot(request.requested_lots)
                        if norm_req < spec.min_lot:
                            veto_reasons.append(
                                f"BELOW_MIN_LOT: normalized requested_lots {norm_req} < {spec.min_lot}"
                            )
                            prop_notional = 0.0
                        else:
                            # Compute exact risk and margin for explicitly requested lots
                            rates_aug = dict(
                                fx_rates.rates if isinstance(fx_rates, FxRateLookup) else (fx_rates or {})
                            )
                            if spec.canonical_symbol not in rates_aug:
                                rates_aug[spec.canonical_symbol] = entry_price
                            q_rate, _ = solve_conversion_rate(
                                spec.quote_currency, portfolio.account_currency, rates_aug
                            )
                            comm_acct = convert_amount(
                                spec.commission_per_lot * norm_req,
                                spec.quote_currency,
                                portfolio.account_currency,
                                rates_aug,
                            )
                            d_ticks = abs(entry_price - request.stop_loss) / spec.tick_size
                            v_tick_acct = spec.tick_value_quote * q_rate
                            req_risk_acct = norm_req * d_ticks * v_tick_acct + comm_acct
                            req_risk_pct = (req_risk_acct / portfolio.equity_acct) * 100.0
                            notional_acct = norm_req * spec.contract_size * entry_price * q_rate
                            eff_lev = min(
                                portfolio.account_leverage,
                                1.0 / spec.margin_rate,
                                self.config.portfolio_limits.max_leverage,
                            )
                            req_margin = notional_acct / eff_lev

                            # Check prohibited practices BEFORE clamping or rejecting size
                            veto_reasons.extend(
                                check_prohibited_entry_practices(
                                    request=request,
                                    proposed_lots=norm_req,
                                    proposed_risk_pct=req_risk_pct,
                                    open_positions=portfolio.open_positions,
                                    recent_closed_pnls_acct=portfolio.recent_closed_pnls_acct,
                                    last_trade_lots=portfolio.last_trade_lots,
                                    last_trade_risk_pct=portfolio.last_trade_risk_pct,
                                    config=self.config,
                                )
                            )
                            if req_risk_pct > self.config.trade_limits.max_risk_per_trade_pct + 1e-6:
                                veto_reasons.append(
                                    f"REQUESTED_LOTS_EXCEEDS_RISK_LIMIT: {norm_req:.2f} lots implies {req_risk_pct:.3f}% risk > max {self.config.trade_limits.max_risk_per_trade_pct:.3f}%"
                                )
                            if req_margin > portfolio.free_margin_acct:
                                veto_reasons.append(
                                    f"INSUFFICIENT_MARGIN: required {req_margin:.2f} > free {portfolio.free_margin_acct:.2f}"
                                )
                            approved_lots = norm_req
                            estimated_risk_acct = req_risk_acct
                            estimated_risk_pct = req_risk_pct
                            required_margin_acct = req_margin
                            prop_notional = notional_acct
                    else:
                        budget_size = compute_position_size(
                            equity_acct=portfolio.equity_acct,
                            free_margin_acct=portfolio.free_margin_acct,
                            risk_pct=target_risk_pct,
                            entry_price=entry_price,
                            stop_loss=request.stop_loss,
                            side=request.side,
                            spec=spec,
                            fx_rates=fx_rates,
                            account_currency=portfolio.account_currency,
                            account_leverage=portfolio.account_leverage,
                            max_leverage_cap=self.config.portfolio_limits.max_leverage,
                        )
                        approved_lots = budget_size.approved_lots
                        estimated_risk_acct = budget_size.estimated_risk_acct
                        estimated_risk_pct = budget_size.estimated_risk_pct
                        required_margin_acct = budget_size.required_margin_acct
                        prop_notional = budget_size.notional_acct
                        veto_reasons.extend(
                            check_prohibited_entry_practices(
                                request=request,
                                proposed_lots=approved_lots,
                                proposed_risk_pct=estimated_risk_pct,
                                open_positions=portfolio.open_positions,
                                recent_closed_pnls_acct=portfolio.recent_closed_pnls_acct,
                                last_trade_lots=portfolio.last_trade_lots,
                                last_trade_risk_pct=portfolio.last_trade_risk_pct,
                                config=self.config,
                            )
                        )

                    # Portfolio exposure, currency, joint USD+XAU cluster, and leverage checks
                    exposure = compute_portfolio_exposure(
                        open_positions=portfolio.open_positions,
                        equity_acct=portfolio.equity_acct,
                        universe=self.universe,
                        fx_rates=fx_rates,
                        account_currency=portfolio.account_currency,
                        correlated_clusters=self.config.portfolio_limits.correlated_clusters,
                        proposed_symbol=spec.canonical_symbol,
                        proposed_side=request.side,
                        proposed_risk_acct=estimated_risk_acct,
                        proposed_notional_acct=prop_notional,
                    )
                    if (
                        exposure.total_open_risk_pct
                        > self.config.portfolio_limits.max_aggregate_open_risk_pct + 1e-6
                    ):
                        veto_reasons.append(
                            f"MAX_AGGREGATE_OPEN_RISK: {exposure.total_open_risk_pct:.2f}% > {self.config.portfolio_limits.max_aggregate_open_risk_pct:.2f}%"
                        )
                    else:
                        checks_passed.append("aggregate_open_risk_ok")

                    if exposure.portfolio_leverage > self.config.portfolio_limits.max_leverage + 1e-6:
                        veto_reasons.append(
                            f"MAX_LEVERAGE_EXCEEDED: {exposure.portfolio_leverage:.2f}x > {self.config.portfolio_limits.max_leverage:.2f}x"
                        )
                    else:
                        checks_passed.append("portfolio_leverage_ok")

                    for ccy in (spec.base_currency, spec.quote_currency):
                        ccy_pct = exposure.currency_risk_pct.get(ccy, 0.0)
                        if ccy_pct > self.config.portfolio_limits.max_currency_exposure_pct + 1e-6:
                            veto_reasons.append(
                                f"MAX_CURRENCY_EXPOSURE ({ccy}): {ccy_pct:.2f}% > {self.config.portfolio_limits.max_currency_exposure_pct:.2f}%"
                            )

                    for cluster_name, cluster_pct in exposure.cluster_risk_pct.items():
                        members = self.config.portfolio_limits.correlated_clusters.get(cluster_name, [])
                        if (
                            (spec.base_currency in members or spec.quote_currency in members)
                            and cluster_pct
                            > self.config.portfolio_limits.max_correlated_cluster_risk_pct + 1e-6
                        ):
                            veto_reasons.append(
                                f"CORRELATED_CLUSTER_RISK_EXCEEDED ({cluster_name}): {cluster_pct:.2f}% > {self.config.portfolio_limits.max_correlated_cluster_risk_pct:.2f}%"
                            )
                except (RiskVetoError, UniverseValidationError) as exc:
                    veto_reasons.append(str(exc))

        approved = len(veto_reasons) == 0
        decision = RiskDecision(
            approved=approved,
            decision_id=str(uuid4()),
            client_order_id=request.client_order_id,
            symbol=spec.canonical_symbol if spec is not None else request.symbol.upper(),
            approved_lots=approved_lots if approved else 0.0,
            estimated_risk_acct=round(estimated_risk_acct, 4) if approved else 0.0,
            estimated_risk_pct=round(estimated_risk_pct, 6) if approved else 0.0,
            required_margin_acct=round(required_margin_acct, 4) if approved else 0.0,
            veto_reasons=veto_reasons,
            checks_passed=checks_passed,
            decided_at_utc=decided_at,
        )
        self._persist_and_record(decision)
        return decision

    def validate_order_modification(
        self,
        mod: OrderModificationRequest,
        *,
        market_snapshot: MarketSnapshot | None = None,
    ) -> RiskDecision:
        """Validate protective SL/TP modifications against prohibited-practice rules."""
        vetoes = validate_order_modification(mod=mod, config=self.config)
        try:
            spec = self.universe.get(mod.symbol)
            if (
                mod.proposed_stop_loss is not None
                and mod.proposed_stop_loss > 0
                and market_snapshot is not None
            ):
                mark = market_snapshot.bid if mod.side == OrderSide.BUY else market_snapshot.ask
                if mod.side == OrderSide.BUY and mod.proposed_stop_loss >= mark:
                    vetoes.append("INVALID_SL_VS_MARK: BUY stop_loss must be below current market")
                elif mod.side == OrderSide.SELL and mod.proposed_stop_loss <= mark:
                    vetoes.append("INVALID_SL_VS_MARK: SELL stop_loss must be above current market")
            if mod.proposed_stop_loss is not None and mod.proposed_stop_loss > 0:
                stop_pct = (abs(mod.entry_price - mod.proposed_stop_loss) / mod.entry_price) * 100.0
                if stop_pct > self.config.trade_limits.max_stop_distance_pct:
                    vetoes.append(
                        f"STOP_TOO_WIDE: {stop_pct:.2f}% > {self.config.trade_limits.max_stop_distance_pct:.2f}%"
                    )
            canonical = spec.canonical_symbol
        except UniverseValidationError as exc:
            vetoes.append(f"MISSING_OR_INVALID_INSTRUMENT: {exc.message}")
            canonical = mod.symbol.upper()

        decision = RiskDecision(
            approved=len(vetoes) == 0,
            decision_id=str(uuid4()),
            client_order_id=f"mod-{mod.position_id}",
            symbol=canonical,
            approved_lots=0.0,
            veto_reasons=vetoes,
            checks_passed=[] if vetoes else ["modification_valid"],
            decided_at_utc=now_utc(),
        )
        self._persist_and_record(decision)
        return decision

    def reject_limit_mutation(self, attempt: RiskLimitMutationAttempt) -> RiskDecision:
        """Explicitly block autonomous or programmatic attempts to modify risk limits."""
        vetoes = reject_autonomous_limit_edit(attempt=attempt, config=self.config)
        decision = RiskDecision(
            approved=False,
            decision_id=str(uuid4()),
            client_order_id=f"limit-edit-{attempt.field}",
            symbol="PORTFOLIO",
            veto_reasons=vetoes or ["PROHIBITED_AUTONOMOUS_LIMIT_EDIT"],
            checks_passed=[],
            decided_at_utc=now_utc(),
        )
        self._persist_and_record(decision)
        return decision

    def _persist_and_record(self, decision: RiskDecision) -> None:
        self.metrics.inc(
            "risk_decisions_total",
            labels={"approved": str(decision.approved).lower(), "symbol": decision.symbol},
        )
        if not decision.approved:
            self.metrics.inc("risk_vetoes_total", labels={"symbol": decision.symbol})
            self.audit.record(
                actor="risk_engine",
                role="SYSTEM",
                action="RISK_VETO",
                resource=f"order:{decision.client_order_id}",
                outcome="REJECTED",
                details={"symbol": decision.symbol, "reasons": decision.veto_reasons},
            )
        if self.storage is not None:
            with self.storage.core_session() as session:
                session.add(
                    RiskDecisionORM(
                        decision_id=decision.decision_id,
                        client_order_id=decision.client_order_id,
                        symbol=decision.symbol,
                        approved=decision.approved,
                        approved_lots=decision.approved_lots,
                        estimated_risk_acct=decision.estimated_risk_acct,
                        estimated_risk_pct=decision.estimated_risk_pct,
                        required_margin_acct=decision.required_margin_acct,
                        veto_reasons=list(decision.veto_reasons),
                        checks_passed=list(decision.checks_passed),
                        decided_at_utc=decision.decided_at_utc,
                    )
                )
