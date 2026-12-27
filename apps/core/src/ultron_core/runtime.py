"""ULTRON CoreRuntime: startup recovery, feed ingestion, intelligence, AI, risk, execution & shutdown."""

from __future__ import annotations

import contextlib
import hashlib
import signal
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from datetime import datetime
from threading import Event, RLock
from typing import Any
from uuid import uuid4

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ultron_ai import (
    AgentContext,
    LLMGateway,
    TokenBudget,
    build_ai_evidence_records,
    build_ai_run_record,
    run_multi_agent_analysis,
)
from ultron_common.config import UltronSettings, get_settings
from ultron_common.enums import (
    DataFeedState,
    OperatingMode,
    OrderSide,
    OrderStatus,
    OrderType,
    SignalAction,
    SignalStatus,
    Timeframe,
)
from ultron_common.schemas import (
    AgentReport,
    Bar,
    CalendarBlackoutWindow,
    DataQualityReport,
    FxRateLookup,
    MarketSnapshot,
    OrderRequest,
    RegimeState,
    RiskDecision,
    Signal,
    UltronDTO,
    VolatilityState,
)
from ultron_common.time_utils import classify_market_session, ensure_utc, now_utc
from ultron_core.broker_connection import BrokerConnectionService
from ultron_core.history import risk_history
from ultron_core.mode_machine import LivePreconditionSnapshot, OperatingModeStateMachine
from ultron_execution import (
    BrokerAccountSnapshot,
    BrokerAdapter,
    ExecutionEngine,
    ExecutionResult,
    OrderStateMachine,
    PaperBroker,
    SimulatedBroker,
    StartupRecoveryReport,
)
from ultron_intelligence import (
    RegimeClassifier,
    analyze_market_structure,
    compute_forex_intelligence,
    compute_gold_intelligence,
    compute_indicator_snapshot,
)
from ultron_market_data import (
    CSVMarketDataAdapter,
    DeterministicReplayEngine,
    LocalCalendarAndMacroAdapter,
    MarketDataQualityAuditor,
    ParquetMarketDataAdapter,
)
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_risk import (
    RiskConfig,
    RiskEngine,
    RiskPortfolioState,
    compute_portfolio_exposure,
    load_risk_config,
)
from ultron_storage import (
    AiEvidenceORM,
    AiRunORM,
    AuditLogORM,
    BrokerAccountORM,
    JournalEntryORM,
    OrderEventORM,
    OrderORM,
    PortfolioSnapshotORM,
    SignalORM,
    StorageEngines,
    build_storage_engines,
)
from ultron_strategies import (
    ApprovedManifestLoader,
    ArbitrationBatchResult,
    SignalArbitrator,
    StrategyMarketContext,
    StrategyPlugin,
    build_candidate_strategy_registry,
)
from ultron_strategies.manifest import StrategyManifest
from ultron_universe import UniverseRegistry, default_universe

_MAX_SEEN_FINGERPRINTS = 10_000


def _bound_pk(prefix: str, suffix: str, max_len: int = 64) -> str:
    raw = f"{prefix}:{suffix}"
    if len(raw) <= max_len:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    head_len = max(1, max_len - 1 - len(digest))
    return f"{prefix[:head_len]}:{digest}"


class CoreStepResult(UltronDTO):
    """Structured outcome of a single CoreRuntime evaluation cycle."""

    cycle_id: str
    as_of_utc: datetime
    operating_mode: OperatingMode
    feed_state: DataFeedState
    calendar_unavailable: list[str] = Field(default_factory=list)
    symbols_processed: list[str] = Field(default_factory=list)
    quality_reports: dict[str, DataQualityReport] = Field(default_factory=dict)
    regimes: dict[str, RegimeState] = Field(default_factory=dict)
    signals: list[Signal] = Field(default_factory=list)
    arbitrated_signals: list[Signal] = Field(default_factory=list)
    executions: list[ExecutionResult] = Field(default_factory=list)
    ai_reports_count: int = 0
    ai_error: str | None = None
    auto_downgrade_reason: str | None = None


class ShutdownSummary(UltronDTO):
    """Graceful shutdown summary for CoreRuntime."""

    reason: str
    cancelled_unsent_orders: list[str] = Field(default_factory=list)
    unreconciled_in_flight_orders: list[str] = Field(default_factory=list)
    snapshot_saved: bool = False
    shutdown_at_utc: datetime


class CoreRuntime:
    """Orchestrates ULTRON Core live/paper/replay execution without importing Lab internals."""

    def __init__(
        self,
        *,
        settings: UltronSettings | None = None,
        storage: StorageEngines | None = None,
        universe: UniverseRegistry | None = None,
        risk_config: RiskConfig | None = None,
        mode_machine: OperatingModeStateMachine | None = None,
        broker: BrokerAdapter | None = None,
        replay_engine: DeterministicReplayEngine | None = None,
        calendar_adapter: LocalCalendarAndMacroAdapter | None = None,
        llm_gateway: LLMGateway | None = None,
        manifest_loader: ApprovedManifestLoader | None = None,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
        initial_mode: OperatingMode | None = None,
        account_id: str = "paper-usd-001",
    ) -> None:
        self.settings = settings or get_settings()
        self.account_id = account_id
        self.storage = storage or build_storage_engines(self.settings)
        self.storage.create_all_tables()
        self.universe = universe or default_universe()
        self.risk_config = risk_config or load_risk_config("configs/risk.paper.yaml")
        self.audit = audit_logger or AuditLogger()
        self.metrics = metrics or DEFAULT_METRICS
        self.manifest_loader = manifest_loader or ApprovedManifestLoader()

        eff_mode = initial_mode or self.settings.ultron_mode
        if not OperatingModeStateMachine.is_core_owned(eff_mode):
            eff_mode = OperatingMode.PAPER

        self.mode_machine = mode_machine or OperatingModeStateMachine(
            storage=self.storage,
            initial_mode=eff_mode,
            enable_live_automatic=self.settings.enable_live_automatic,
            manifest_loader=self.manifest_loader,
            audit_logger=self.audit,
            metrics=self.metrics,
        )

        if broker is not None:
            self.broker: BrokerAdapter = broker
        elif self.mode_machine.current_mode == OperatingMode.HISTORICAL_REPLAY:
            self.broker = SimulatedBroker(
                account_id=account_id,
                account_currency=self.settings.account_currency,
                universe=self.universe,
                operating_mode=OperatingMode.HISTORICAL_REPLAY,
            )
        else:
            self.broker = PaperBroker(
                self.storage,
                account_id=account_id,
                account_currency=self.settings.account_currency,
                universe=self.universe,
            )

        self.risk_engine = RiskEngine(
            self.risk_config,
            universe=self.universe,
            storage=self.storage,
            audit_logger=self.audit,
            metrics=self.metrics,
        )
        self.execution_engine = ExecutionEngine(
            broker=self.broker,
            risk_engine=self.risk_engine,
            storage=self.storage,
            universe=self.universe,
            audit_logger=self.audit,
            metrics=self.metrics,
        )

        self.quality_auditor = MarketDataQualityAuditor()
        self.regime_classifier = RegimeClassifier()
        self.arbitrator = SignalArbitrator()
        self.candidate_strategies: dict[str, StrategyPlugin] = build_candidate_strategy_registry()
        self.disabled_strategies: set[str] = set()
        self.paper_enabled_strategies: set[str] = set(self.candidate_strategies.keys())
        self.shadow_enabled_strategies: set[str] = set()
        self.seen_fingerprints: OrderedDict[str, None] = OrderedDict()

        self.replay_engine = replay_engine
        self.calendar_adapter = calendar_adapter or LocalCalendarAndMacroAdapter()
        self.csv_adapter = CSVMarketDataAdapter()
        self.parquet_adapter = ParquetMarketDataAdapter()
        self.llm_gateway = llm_gateway or LLMGateway(
            budget=TokenBudget(
                max_tokens_per_run=self.settings.llm_max_tokens_per_run,
                max_daily_cost_usd=self.settings.llm_daily_budget_usd,
            )
        )

        self._stop_event = Event()
        self._lock = RLock()
        self._started = False
        self._last_recovery: StartupRecoveryReport | None = None
        self._last_bars_cache: dict[tuple[str, Timeframe], list[Bar]] = {}
        self._last_regimes: dict[str, RegimeState] = {}
        self._last_arbitration: ArbitrationBatchResult | None = None
        self.broker_connection_service = BrokerConnectionService(self)

    @property
    def is_running(self) -> bool:
        return self._started and not self._stop_event.is_set()

    @property
    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    def _ensure_broker_account_row(
        self, session: Session, acct: BrokerAccountSnapshot
    ) -> BrokerAccountORM:
        row = session.get(BrokerAccountORM, acct.account_id)
        if row is None:
            row = BrokerAccountORM(
                account_id=acct.account_id,
                adapter_name=acct.adapter_id,
                operating_mode=acct.operating_mode.value,
                account_currency=acct.account_currency,
                initial_balance=acct.initial_balance,
                balance=acct.balance,
                equity=acct.equity,
                realized_pnl=acct.realized_pnl,
                margin_used=acct.margin_used,
                free_margin=acct.free_margin,
                leverage=acct.leverage,
                reconciliation_required=acct.reconciliation_required,
                is_active=True,
                updated_at_utc=now_utc(),
            )
            session.add(row)
            session.flush()
        else:
            row.balance = acct.balance
            row.equity = acct.equity
            row.realized_pnl = acct.realized_pnl
            row.margin_used = acct.margin_used
            row.free_margin = acct.free_margin
            row.operating_mode = self.mode_machine.current_mode.value
            row.updated_at_utc = now_utc()
        return row

    def set_broker(self, broker: BrokerAdapter) -> None:
        """Swap the active broker adapter across CoreRuntime, ExecutionEngine, and ReconcileService."""
        with self._lock:
            self.broker = broker
            self.execution_engine.broker = broker
            self.execution_engine.reconcile_service.broker = broker
            try:
                acct = broker.get_account()
            except Exception:
                return
            with self.storage.core_session() as session:
                self._ensure_broker_account_row(session, acct)

    def startup(self, *, install_signals: bool = False) -> StartupRecoveryReport:
        """Perform startup order recovery and manifest inspection before processing bars."""
        with self._lock:
            self._stop_event.clear()
            acct = self.broker.get_account()
            with self.storage.core_session() as session:
                self._ensure_broker_account_row(session, acct)
            report = self.execution_engine.recover_on_startup()
            self._last_recovery = report
            self._started = True
            self.manifest_loader.load()
            if install_signals:
                self.install_signal_handlers()
            self.audit.record(
                actor="core_runtime",
                role="SYSTEM",
                action="CORE_STARTUP",
                resource=f"mode:{self.mode_machine.current_mode.value}",
                outcome="OK",
                details={
                    "cancelled_unsent": len(report.cancelled_unsent_ids),
                    "reconciled": len(report.reconciled_ids),
                    "recon_required": len(report.reconciliation_required_ids),
                },
            )
            return report

    def install_signal_handlers(self) -> None:
        """Register SIGINT/SIGTERM graceful shutdown handlers on main thread."""

        def _handle(signum: int, _frame: Any) -> None:
            self._stop_event.set()
            self.shutdown(reason=f"signal:{signum}")

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                with contextlib.suppress(ValueError):
                    signal.signal(sig, _handle)

    def ensure_replay_engine(
        self,
        *,
        replay_dir: str = "data/replay",
        symbols: Sequence[str] | None = None,
        timeframes: Sequence[Timeframe] | None = None,
    ) -> DeterministicReplayEngine:
        if self.replay_engine is None:
            self.replay_engine = DeterministicReplayEngine.from_directory(
                replay_dir,
                symbols=symbols or ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"],
                timeframes=timeframes or [Timeframe.M15, Timeframe.H1],
            )
        return self.replay_engine

    def load_bars(
        self,
        symbol: str,
        timeframe: Timeframe = Timeframe.H1,
        *,
        limit: int = 200,
    ) -> list[Bar]:
        """Load closed bars from cache, replay cursor, Parquet, or CSV fixtures."""
        canonical = self.universe.get(symbol).canonical_symbol
        if self.replay_engine is not None and self.replay_engine.cursor_utc is not None:
            bars = self.replay_engine.visible_bars(canonical, timeframe, limit=limit)
            if bars:
                return bars
        cached = self._last_bars_cache.get((canonical, timeframe))
        if cached:
            return cached[-limit:]
        for adapter in (self.parquet_adapter, self.csv_adapter):
            try:
                loaded = adapter.fetch_bars(
                    canonical, timeframe, requested_feed_state=DataFeedState.FIXTURE
                )
                if loaded:
                    return loaded[-limit:]
            except Exception:
                continue
        return []

    def step_replay(
        self,
        *,
        symbols: Sequence[str] | None = None,
        timeframe: Timeframe = Timeframe.H1,
        run_ai: bool = False,
        replay_dir: str = "data/replay",
    ) -> CoreStepResult | None:
        """Advance DeterministicReplayEngine by 1 step and run the full Core pipeline."""
        engine = self.ensure_replay_engine(replay_dir=replay_dir, symbols=symbols, timeframes=[timeframe])
        frame = engine.step()
        if frame is None:
            return None

        target_symbols = list(symbols) if symbols else ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]
        bars_by_symbol: dict[str, list[Bar]] = {}
        snapshots: dict[str, MarketSnapshot] = {}
        for sym in target_symbols:
            vis = engine.visible_bars(sym, timeframe, as_of_utc=frame.cursor_utc, limit=250)
            if vis:
                bars_by_symbol[sym] = vis
                snap = engine.to_market_snapshot(sym, timeframe)
                snapshots[sym] = snap
                if isinstance(self.broker, (PaperBroker, SimulatedBroker)):
                    self.broker.update_quote(snap)
                    if isinstance(self.broker, SimulatedBroker):
                        for b in frame.bars:
                            if b.symbol == sym and b.timeframe == timeframe:
                                self.broker.process_bar(b)

        return self.process_bars(
            bars_by_symbol,
            timeframe=timeframe,
            as_of_utc=frame.cursor_utc,
            snapshots=snapshots,
            feed_state=DataFeedState.REPLAY,
            run_ai=run_ai,
        )

    def _deployment(self, mode: OperatingMode) -> dict[str, StrategyManifest]:
        if mode not in (OperatingMode.LIVE_AUTOMATIC, OperatingMode.SEMI_AUTOMATIC):
            return {}
        report = self.manifest_loader.load()
        if report.integrity_errors:
            return {}
        selected: dict[str, StrategyManifest] = {}
        for manifest in report.approved_manifests:
            if mode == OperatingMode.LIVE_AUTOMATIC and (
                not report.has_live_champion
                or manifest.version_id != report.live_champion_version_id
                or manifest.state.value != "LIVE_CHAMPION"
            ):
                continue
            sid = manifest.strategy_id
            plugin = self.candidate_strategies.get(sid)
            if (
                plugin is None
                or sid in selected
                or plugin.version != manifest.version
                or not manifest.deployment_verified
                or not manifest.approved_by
                or not manifest.approved_at_utc
                or not manifest.symbols
                or not manifest.timeframes
                or not manifest.verify_integrity()
            ):
                return {}
            params = dict(manifest.params)
            if (
                params.pop("symbols", None) != manifest.symbols
                or params.pop("timeframes", None) != manifest.timeframes
            ):
                return {}
            if set(params) == {"params"}:
                params = params["params"]
            if not isinstance(params, dict) or params.keys() - plugin.default_params.keys():
                return {}
            if sid not in self.disabled_strategies:
                selected[sid] = manifest.model_copy(update={"params": params})
        return selected

    def _active_strategies_for_mode(self, mode: OperatingMode) -> list[StrategyPlugin]:
        if mode in (OperatingMode.LIVE_AUTOMATIC, OperatingMode.SEMI_AUTOMATIC):
            return [self.candidate_strategies[sid] for sid in self._deployment(mode)]
        if mode == OperatingMode.SHADOW:
            enabled = self.shadow_enabled_strategies or set(self.candidate_strategies.keys())
            return [
                plug
                for sid, plug in self.candidate_strategies.items()
                if sid in enabled and sid not in self.disabled_strategies
            ]
        return [
            plug
            for sid, plug in self.candidate_strategies.items()
            if sid in self.paper_enabled_strategies and sid not in self.disabled_strategies
        ]

    def process_bars(
        self,
        bars_by_symbol: Mapping[str, Sequence[Bar]],
        *,
        timeframe: Timeframe = Timeframe.H1,
        as_of_utc: datetime | None = None,
        snapshots: Mapping[str, MarketSnapshot] | None = None,
        feed_state: DataFeedState = DataFeedState.PAPER,
        run_ai: bool = False,
        manual_order_confirmation_token: str | None = None,
    ) -> CoreStepResult:
        """Execute one deterministic Core pipeline pass across provided closed bars."""
        with self._lock:
            if not self._started:
                self.startup()

            cycle_id = str(uuid4())
            mode = self.mode_machine.current_mode
            cutoff = ensure_utc(as_of_utc) if as_of_utc is not None else now_utc()

            # Build normalized closed bar windows and snapshots
            closed_map: dict[str, Sequence[Bar]] = {}
            snap_map: dict[str, MarketSnapshot] = dict(snapshots or {})
            fx_rates_dict: dict[str, float] = {}
            quality_reports: dict[str, DataQualityReport] = {}

            for raw_sym, seq in bars_by_symbol.items():
                canonical = self.universe.get(raw_sym).canonical_symbol
                closed = sorted(
                    [b for b in seq if b.is_closed and ensure_utc(b.close_time_utc) <= cutoff],
                    key=lambda b: b.close_time_utc,
                )
                if not closed:
                    continue
                closed_map[canonical] = closed
                self._last_bars_cache[(canonical, timeframe)] = closed[-500:]
                last_b = closed[-1]
                fx_rates_dict[canonical] = last_b.close
                quality_reports[canonical] = self.quality_auditor.audit_bars(
                    closed[-100:],
                    symbol=canonical,
                    timeframe=timeframe,
                    as_of_utc=cutoff,
                    max_stale_seconds=float(self.risk_config.operational_limits.max_bar_age_sec)
                    if feed_state == DataFeedState.LIVE
                    else None,
                )
                if canonical not in snap_map:
                    spec = self.universe.get(canonical)
                    half_sp = (last_b.spread_pips * spec.pip_size) * 0.5
                    bid = spec.round_price(max(spec.tick_size, last_b.close - half_sp))
                    ask = spec.round_price(max(bid + spec.tick_size, last_b.close + half_sp))
                    bar_age = max(0.0, (cutoff - last_b.close_time_utc).total_seconds())
                    snap = MarketSnapshot(
                        symbol=canonical,
                        ts_utc=cutoff,
                        bid=bid,
                        ask=ask,
                        mid=last_b.close,
                        spread_pips=last_b.spread_pips,
                        last_bar_close_utc=last_b.close_time_utc,
                        quote_age_seconds=0.0 if feed_state != DataFeedState.LIVE else bar_age,
                        bar_age_seconds=0.0 if feed_state != DataFeedState.LIVE else bar_age,
                        feed_state=feed_state,
                        session=classify_market_session(cutoff),
                    )
                    snap_map[canonical] = snap
                if isinstance(self.broker, (PaperBroker, SimulatedBroker)):
                    self.broker.update_quote(snap_map[canonical])

            # Check broker health & kill-switch -> evaluate safety auto-downgrade
            broker_health = self.broker.health_check()
            stale_any = any(
                s.quote_age_seconds > self.risk_config.operational_limits.max_quote_age_sec
                for s in snap_map.values()
            )
            downgrade_ev = self.mode_machine.evaluate_safety_downgrade(
                LivePreconditionSnapshot(
                    broker_connected=broker_health.connected,
                    feed_state=feed_state,
                    stale_data=stale_any,
                    kill_switch_active=self.risk_engine.kill_switch.is_active(),
                    reconciliation_required=broker_health.reconciliation_required,
                    risk_engine_active=True,
                )
            )
            mode = self.mode_machine.current_mode

            # Load point-in-time calendar & macro data
            try:
                pit_macro = self.calendar_adapter.fetch_macro_series(as_of_utc=cutoff)
                pit_events = self.calendar_adapter.fetch_calendar_events(as_of_utc=cutoff)
            except Exception:
                pit_macro = []
                pit_events = []

            regimes: dict[str, RegimeState] = {}
            structures: dict[str, dict[str, Any]] = {}
            indicators_map: dict[str, dict[str, Any]] = {}
            unavailable: list[str] = []
            volatility: dict[str, VolatilityState] = {}
            blackouts_by_symbol: dict[str, list[CalendarBlackoutWindow]] = {}

            for sym, closed_seq in closed_map.items():
                closed = list(closed_seq)
                try:
                    blackouts = self.calendar_adapter.blackout_windows(
                        cutoff,
                        currency=sym,
                        pre_minutes=self.risk_config.operational_limits.calendar_blackout_pre_minutes,
                        post_minutes=self.risk_config.operational_limits.calendar_blackout_post_minutes,
                    )
                except Exception:
                    unavailable.append(sym)
                    blackouts = []
                blackouts_by_symbol[sym] = blackouts

                ind_snap = compute_indicator_snapshot(closed)
                indicators_map[sym] = {
                    k: v for k, v in ind_snap.model_dump(mode="json").items() if v is not None
                }
                struct_snap = analyze_market_structure(closed)
                structures[sym] = struct_snap.model_dump(mode="json")

                cur_atr = ind_snap.atr_14 or max(1e-6, closed[-1].high - closed[-1].low)
                spec = self.universe.get(sym)
                spread_atr = (snap_map[sym].spread_pips * spec.pip_size) / max(cur_atr, 1e-9)
                vol_state = VolatilityState(
                    symbol=sym,
                    timeframe=timeframe,
                    as_of_utc=cutoff,
                    atr=max(1e-9, cur_atr),
                    current_bar_range=max(0.0, closed[-1].high - closed[-1].low),
                    spread_atr_ratio=max(0.0, spread_atr),
                    realized_vol_annualized=ind_snap.realized_vol_20 or 0.0,
                    is_abnormal_volatility=False,
                )
                if ind_snap.atr_14 and ind_snap.atr_14 > 0:
                    volatility[sym] = vol_state
                reg = self.regime_classifier.classify(
                    closed,
                    snapshot=snap_map[sym],
                    vol_state=vol_state,
                    blackout_windows=blackouts,
                    feed_state=feed_state,
                )
                regimes[sym] = reg
                self._last_regimes[sym] = reg

            # Optional advisory 17-agent AI analysis (NEVER disables risk or execution safety)
            ai_reports_count = 0
            ai_error: str | None = None
            if run_ai and closed_map:
                primary_sym = "XAUUSD" if "XAUUSD" in closed_map else next(iter(closed_map))
                try:
                    ai_out = self.run_ai_analysis(
                        primary_sym,
                        timeframe=timeframe,
                        bars=closed_map[primary_sym],
                        as_of_utc=cutoff,
                        regime=regimes.get(primary_sym),
                    )
                    ai_reports_count = len(ai_out.get("reports", {}))
                except Exception as exc:
                    ai_error = f"{type(exc).__name__}: {exc}"
                    self.metrics.inc("ai_advisory_failures_total")

            # Strategy evaluation & SignalArbitrator
            deployment = self._deployment(mode)
            strategies = (
                [self.candidate_strategies[sid] for sid in deployment]
                if mode in (OperatingMode.LIVE_AUTOMATIC, OperatingMode.SEMI_AUTOMATIC)
                else self._active_strategies_for_mode(mode)
            )
            raw_signals: list[Signal] = []
            for sym, closed_seq in closed_map.items():
                closed = list(closed_seq)
                spec = self.universe.get(sym)
                for plug in strategies:
                    manifest = deployment.get(plug.strategy_id)
                    if manifest and (sym not in manifest.symbols or timeframe not in manifest.timeframes):
                        continue
                    ctx = StrategyMarketContext(
                        params=dict(manifest.params) if manifest else {},
                        symbol=sym,
                        timeframe=timeframe,
                        as_of_utc=cutoff,
                        bars=closed,
                        regime=regimes.get(sym),
                        indicators=indicators_map.get(sym, {}),
                        market_structure=structures.get(sym, {}),
                        macro_series=pit_macro,
                        calendar_events=pit_events,
                        cross_bars=dict(closed_map),
                        instrument_pip_size=spec.pip_size,
                        instrument_tick_size=spec.tick_size,
                    )
                    sig = plug.evaluate(ctx)
                    if manifest:
                        if (sig.strategy_id != manifest.strategy_id or sig.strategy_version != manifest.version
                                or sig.symbol != sym or sig.timeframe != timeframe):
                            continue
                        sig.metadata["deployment_version_id"] = manifest.version_id
                        sig.metadata["config_sha256"] = manifest.config_sha256
                    raw_signals.append(sig)
                    self._persist_signal(sig)

            arb_batch = self.arbitrator.arbitrate(raw_signals)
            self._last_arbitration = arb_batch

            # Order dispatch only in execution-permitted Core modes
            executions: list[ExecutionResult] = []
            can_execute = mode in (
                OperatingMode.PAPER,
                OperatingMode.HISTORICAL_REPLAY,
                OperatingMode.SEMI_AUTOMATIC,
                OperatingMode.LIVE_AUTOMATIC,
            )
            if can_execute and not self._stop_event.is_set():
                if mode == OperatingMode.SEMI_AUTOMATIC:
                    token_ok = bool(
                        manual_order_confirmation_token
                        and self.mode_machine.consume_confirmation_token(
                            manual_order_confirmation_token, purpose="SEMI_AUTOMATIC"
                        )
                    )
                else:
                    token_ok = True

                if token_ok:
                    fx_lookup = FxRateLookup(as_of_utc=cutoff, rates=fx_rates_dict)
                    for sig in arb_batch.resolved_signals:
                        if sig.status != SignalStatus.ACTIVE or sig.action not in (
                            SignalAction.BUY,
                            SignalAction.SELL,
                        ):
                            continue
                        if deployment:
                            # Re-read on dispatch so rollback during analysis invalidates the signal.
                            active = self._deployment(mode).get(sig.strategy_id)
                            if (not active or active != deployment.get(sig.strategy_id)
                                    or active.version_id != sig.metadata.get("deployment_version_id")
                                    or self.mode_machine.current_mode != mode):
                                continue
                        if sig.symbol in unavailable or sig.symbol not in volatility:
                            continue
                        if sig.stop_loss is None or sig.stop_loss <= 0:
                            continue
                        req = OrderRequest(
                            client_order_id=f"ultron-{sig.signal_id[:18]}",
                            signal_id=sig.signal_id,
                            strategy_id=sig.strategy_id,
                            symbol=sig.symbol,
                            side=OrderSide.BUY if sig.action == SignalAction.BUY else OrderSide.SELL,
                            order_type=OrderType.MARKET,
                            entry_price=sig.entry_price,
                            stop_loss=sig.stop_loss,
                            take_profit=sig.take_profit,
                            created_at_utc=cutoff,
                        )
                        acct = self.broker.get_account()
                        open_pos = self.broker.get_positions()
                        with self.storage.core_session() as session:
                            history = risk_history(session, acct, cutoff)
                        portfolio = RiskPortfolioState(
                            **history,
                            account_id=acct.account_id,
                            account_currency=acct.account_currency,
                            equity_acct=max(acct.equity, 1e-6),
                            free_margin_acct=max(acct.free_margin, 0.0),
                            account_leverage=acct.leverage,
                            open_positions=open_pos,
                            seen_signal_fingerprints=set(self.seen_fingerprints.keys()),
                            signal_fingerprint=sig.signal_fingerprint,
                            disabled_strategies=set(self.disabled_strategies),
                            operating_mode=mode,
                            reconciliation_required=acct.reconciliation_required,
                        )
                        res = self.execution_engine.submit_order(
                            req,
                            market_snapshot=snap_map.get(sig.symbol),
                            volatility_state=volatility[sig.symbol],
                            portfolio=portfolio,
                            calendar_blackouts=blackouts_by_symbol.get(sig.symbol, ()),
                            fx_rates=fx_lookup,
                            broker_health=broker_health,
                        )
                        executions.append(res)
                        if res.order.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
                            self._record_fingerprint(sig.signal_fingerprint)
                            self._journal_execution(res)

            self.record_portfolio_snapshot(as_of_utc=cutoff, fx_rates=fx_rates_dict)

            return CoreStepResult(
                cycle_id=cycle_id,
                as_of_utc=cutoff,
                operating_mode=mode,
                feed_state=feed_state,
                calendar_unavailable=unavailable,
                symbols_processed=sorted(closed_map.keys()),
                quality_reports=quality_reports,
                regimes=regimes,
                signals=raw_signals,
                arbitrated_signals=arb_batch.resolved_signals,
                executions=executions,
                ai_reports_count=ai_reports_count,
                ai_error=ai_error,
                auto_downgrade_reason=downgrade_ev.reason if downgrade_ev else None,
            )

    def submit_manual_order(
        self,
        request: OrderRequest,
        *,
        market_snapshot: MarketSnapshot | None = None,
        confirmation_token: str | None = None,
    ) -> ExecutionResult:
        """Free-form orders are paper-only. Confirmed strategy signals use process_bars."""
        mode = self.mode_machine.current_mode

        def reject(reason: str) -> ExecutionResult:
            return ExecutionResult(
                order=self._rejected_order_stub(request, reason),
                risk_decision=RiskDecision(
                    approved=False,
                    decision_id=str(uuid4()),
                    client_order_id=request.client_order_id,
                    symbol=request.symbol.upper(),
                    veto_reasons=[reason],
                    decided_at_utc=now_utc(),
                ),
            )

        # Free-form orders have no validated deployment context.
        if mode != OperatingMode.PAPER or not isinstance(self.broker, PaperBroker):
            return reject("MANUAL_ORDER_REQUIRES_PAPER_MODE")
        cutoff = now_utc()
        market_time = (self.replay_engine.cursor_utc if self.replay_engine else None) or cutoff
        try:
            windows = self.calendar_adapter.blackout_windows(
                market_time,
                currency=request.symbol,
                pre_minutes=self.risk_config.operational_limits.calendar_blackout_pre_minutes,
                post_minutes=self.risk_config.operational_limits.calendar_blackout_post_minutes,
            )
        except Exception:
            return reject("CALENDAR_UNAVAILABLE")
        bars = [
            bar
            for bar in self.load_bars(request.symbol, Timeframe.H1, limit=60)
            if bar.is_closed and bar.close_time_utc <= market_time
        ]
        if len(bars) < 15:
            return reject("VOLATILITY_UNAVAILABLE")
        atr = compute_indicator_snapshot(bars).atr_14
        if not atr or atr <= 0:
            return reject("VOLATILITY_UNAVAILABLE")
        snap = market_snapshot
        if snap is None:
            spec = self.universe.get(request.symbol)
            last_b = bars[-1]
            half_sp = (last_b.spread_pips * spec.pip_size) * 0.5
            bid = spec.round_price(max(spec.tick_size, last_b.close - half_sp))
            ask = spec.round_price(max(bid + spec.tick_size, last_b.close + half_sp))
            snap = MarketSnapshot(
                symbol=spec.canonical_symbol,
                ts_utc=now_utc(),
                bid=bid,
                ask=ask,
                mid=last_b.close,
                spread_pips=last_b.spread_pips,
                last_bar_close_utc=last_b.close_time_utc,
                quote_age_seconds=0.0,
                bar_age_seconds=0.0,
                feed_state=DataFeedState.PAPER,
                session=classify_market_session(now_utc()),
            )
        if isinstance(self.broker, (PaperBroker, SimulatedBroker)):
            self.broker.update_quote(snap)

        acct = self.broker.get_account()
        open_pos = self.broker.get_positions()
        vol = VolatilityState(
            symbol=request.symbol,
            timeframe=Timeframe.H1,
            as_of_utc=cutoff,
            atr=atr,
            current_bar_range=bars[-1].high - bars[-1].low,
            spread_atr_ratio=snap.spread_pips * self.universe.get(request.symbol).pip_size / atr,
        )
        with self.storage.core_session() as session:
            history = risk_history(session, acct, cutoff)
        portfolio = RiskPortfolioState(
            **history,
            account_id=acct.account_id,
            account_currency=acct.account_currency,
            equity_acct=max(acct.equity, 1e-6),
            free_margin_acct=max(acct.free_margin, 0.0),
            account_leverage=acct.leverage,
            open_positions=open_pos,
            disabled_strategies=set(self.disabled_strategies),
            operating_mode=mode,
            reconciliation_required=acct.reconciliation_required,
        )
        res = self.execution_engine.submit_order(
            request,
            market_snapshot=snap,
            volatility_state=vol,
            calendar_blackouts=windows,
            portfolio=portfolio,
            broker_health=self.broker.health_check(),
        )
        if res.order.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
            self._journal_execution(res)
            self.record_portfolio_snapshot()
        return res

    def _rejected_order_stub(self, request: OrderRequest, reason: str) -> Any:
        from ultron_common.schemas import OrderRecord

        ts = now_utc()
        return OrderRecord(
            order_id=str(uuid4()),
            client_order_id=request.client_order_id,
            account_id=self.broker.get_account().account_id,
            strategy_id=request.strategy_id,
            symbol=request.symbol.upper(),
            side=request.side,
            order_type=request.order_type,
            status=OrderStatus.RISK_REJECTED,
            requested_lots=request.requested_lots or 0.01,
            filled_lots=0.0,
            requested_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            reason=reason,
            created_at_utc=request.created_at_utc,
            updated_at_utc=ts,
        )

    def run_ai_analysis(
        self,
        symbol: str,
        *,
        timeframe: Timeframe = Timeframe.H1,
        bars: Sequence[Bar] | None = None,
        as_of_utc: datetime | None = None,
        regime: RegimeState | None = None,
        news_items: Sequence[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        """Execute 17-agent advisory workflow and persist AiRunORM + AiEvidenceORM."""
        canonical = self.universe.get(symbol).canonical_symbol
        bar_seq = list(bars) if bars is not None else self.load_bars(canonical, timeframe, limit=250)
        cutoff = ensure_utc(as_of_utc) if as_of_utc is not None else (
            bar_seq[-1].close_time_utc if bar_seq else now_utc()
        )
        run_id = f"airun-{uuid4().hex[:12]}"
        eff_regime = regime or self._last_regimes.get(canonical)
        if eff_regime is None and bar_seq:
            eff_regime = self.regime_classifier.classify(bar_seq)

        indicators = (
            {
                k: v
                for k, v in compute_indicator_snapshot(bar_seq).model_dump(mode="json").items()
                if v is not None
            }
            if bar_seq
            else {}
        )
        structure = analyze_market_structure(bar_seq).model_dump(mode="json") if bar_seq else {}
        fx_intel: dict[str, Any] = {}
        gold_intel: dict[str, Any] = {}
        if bar_seq:
            fx_intel = compute_forex_intelligence({canonical: bar_seq}, as_of_utc=cutoff).model_dump(mode="json")
            if canonical == "XAUUSD":
                gold_intel = compute_gold_intelligence(bar_seq, as_of_utc=cutoff).model_dump(mode="json")

        try:
            pit_macro = self.calendar_adapter.fetch_macro_series(as_of_utc=cutoff)
            pit_events = self.calendar_adapter.fetch_calendar_events(as_of_utc=cutoff)
        except Exception:
            pit_macro = []
            pit_events = []

        ctx = AgentContext(
            run_id=run_id,
            symbol=canonical,
            timeframe=timeframe,
            as_of_utc=cutoff,
            bars=bar_seq,
            indicators=indicators,
            market_structure=structure,
            regime=eff_regime,
            forex_intel=fx_intel,
            gold_intel=gold_intel,
            macro_series=pit_macro,
            calendar_events=pit_events,
            news_items=list(news_items),
            instrument_spec=self.universe.get(canonical),
            lab_mode=False,
        )
        wf_res, ev_store, reports = run_multi_agent_analysis(
            ctx,
            gateway=self.llm_gateway,
            include_lab_synthesizer=False,
        )
        self._persist_ai_run(run_id, reports, ev_store)
        return {
            "run_id": run_id,
            "symbol": canonical,
            "timeframe": timeframe.value,
            "completed": wf_res.completed,
            "terminated_reason": wf_res.terminated_reason,
            "reports": {k: v.model_dump(mode="json") for k, v in reports.items()},
            "evidence": [r.model_dump(mode="json") for r in ev_store.all_records()],
        }

    def _record_fingerprint(self, fingerprint: str) -> None:
        if fingerprint in self.seen_fingerprints:
            self.seen_fingerprints.move_to_end(fingerprint)
        else:
            self.seen_fingerprints[fingerprint] = None
            while len(self.seen_fingerprints) > _MAX_SEEN_FINGERPRINTS:
                self.seen_fingerprints.popitem(last=False)

    def _persist_ai_run(
        self, run_id: str, reports: Mapping[str, AgentReport], ev_store: Any
    ) -> None:
        with self.storage.core_session() as session:
            first_run_pk: str | None = None
            for rep in reports.values():
                row_data = build_ai_run_record(rep)
                pk = _bound_pk(run_id, rep.agent_id)
                row_data["run_id"] = pk
                row_data["agent_id"] = str(row_data.get("agent_id", ""))[:64]
                row_data["prompt_version"] = str(row_data.get("prompt_version", ""))[:64]
                row_data["provider_mode"] = str(row_data.get("provider_mode", ""))[:32]
                if first_run_pk is None:
                    first_run_pk = pk
                session.merge(AiRunORM(**row_data))
            session.flush()
            if first_run_pk is not None:
                for ev_row in build_ai_evidence_records(ev_store):
                    ev_payload = dict(ev_row)
                    ev_payload["evidence_id"] = _bound_pk(run_id, str(ev_payload["evidence_id"]))
                    ev_payload["run_id"] = first_run_pk
                    ev_payload["source_type"] = str(ev_payload.get("source_type", ""))[:32]
                    session.merge(AiEvidenceORM(**ev_payload))

    def _persist_signal(self, sig: Signal) -> None:
        with self.storage.core_session() as session:
            if session.get(SignalORM, sig.signal_id) is None:
                session.add(
                    SignalORM(
                        signal_id=sig.signal_id,
                        strategy_id=sig.strategy_id,
                        strategy_version=sig.strategy_version,
                        symbol=sig.symbol,
                        timeframe=sig.timeframe.value,
                        ts_utc=sig.ts_utc,
                        action=sig.action.value,
                        status=sig.status.value,
                        entry_price=sig.entry_price,
                        stop_loss=sig.stop_loss,
                        take_profit=sig.take_profit,
                        confidence=sig.confidence,
                        regime=sig.regime.value,
                        reason=sig.reason[:512],
                        signal_fingerprint=sig.signal_fingerprint,
                        metadata_json=sig.metadata,
                    )
                )

    def _journal_execution(self, result: ExecutionResult) -> None:
        ord_rec = result.order
        with self.storage.core_session() as session:
            session.add(
                JournalEntryORM(
                    entry_id=f"jrn-{uuid4().hex[:12]}",
                    position_id=ord_rec.broker_order_id,
                    symbol=ord_rec.symbol,
                    category="AUTO_EXECUTION",
                    title=f"{ord_rec.side.value} {ord_rec.symbol} ({ord_rec.strategy_id})",
                    body=(
                        f"Order {ord_rec.order_id} {ord_rec.status.value} "
                        f"{ord_rec.filled_lots} lots @ {ord_rec.avg_fill_price} | SL={ord_rec.stop_loss}"
                    ),
                    tags_json=[ord_rec.strategy_id, ord_rec.symbol, ord_rec.side.value],
                    author="core_runtime",
                    created_at_utc=now_utc(),
                )
            )

    def record_portfolio_snapshot(
        self,
        *,
        as_of_utc: datetime | None = None,
        fx_rates: Mapping[str, float] | None = None,
    ) -> BrokerAccountSnapshot:
        acct = self.broker.get_account()
        open_pos = self.broker.get_positions()
        exposure = compute_portfolio_exposure(
            open_positions=open_pos,
            equity_acct=max(acct.equity, 1e-6),
            universe=self.universe,
            fx_rates=fx_rates,
            account_currency=acct.account_currency,
            correlated_clusters=self.risk_config.portfolio_limits.correlated_clusters,
        )
        dd_pct = (
            max(0.0, ((acct.initial_balance - acct.equity) / acct.initial_balance) * 100.0)
            if acct.initial_balance > 0
            else 0.0
        )
        with self.storage.core_session() as session:
            self._ensure_broker_account_row(session, acct)
            session.add(
                PortfolioSnapshotORM(
                    account_id=acct.account_id,
                    ts_utc=ensure_utc(as_of_utc) if as_of_utc is not None else now_utc(),
                    balance=acct.balance,
                    equity=acct.equity,
                    margin_used=acct.margin_used,
                    free_margin=acct.free_margin,
                    open_risk_pct=exposure.total_open_risk_pct,
                    drawdown_pct=round(dd_pct, 4),
                    exposure_json=exposure.model_dump(mode="json"),
                )
            )
        return acct

    def shutdown(self, *, reason: str = "graceful_shutdown") -> ShutdownSummary:
        """Drain in-flight state, cancel unsent intents, flag untracked SUBMITTED orders, save snapshot."""
        with self._lock:
            self._stop_event.set()
            ts = now_utc()
            cancelled_unsent: list[str] = []
            unreconciled: list[str] = []

            with self.storage.core_session() as session:
                unsent_rows = session.scalars(
                    select(OrderORM).where(
                        OrderORM.status.in_(
                            [
                                OrderStatus.CREATED.value,
                                OrderStatus.VALIDATED.value,
                                OrderStatus.PERSISTED_INTENT.value,
                            ]
                        )
                    )
                ).all()
                for row in unsent_rows:
                    prev_status = OrderStatus(row.status)
                    if prev_status == OrderStatus.PERSISTED_INTENT and row.broker_order_id is not None:
                        continue
                    if OrderStateMachine.can_transition(prev_status, OrderStatus.CANCELLED):
                        row.status = OrderStatus.CANCELLED.value
                        row.reason = f"Cancelled during graceful shutdown ({reason})"
                        row.updated_at_utc = ts
                        session.add(
                            OrderEventORM(
                                order_id=row.order_id,
                                from_status=prev_status.value,
                                to_status=OrderStatus.CANCELLED.value,
                                message=row.reason[:512],
                                payload_json={"reason": reason},
                                created_at_utc=ts,
                            )
                        )
                        cancelled_unsent.append(row.order_id)

                in_flight_rows = session.scalars(
                    select(OrderORM).where(
                        OrderORM.status.in_(
                            [
                                OrderStatus.SUBMITTED.value,
                                OrderStatus.UNKNOWN_OUTCOME.value,
                            ]
                        )
                    )
                ).all()
                for row in in_flight_rows:
                    prev_status = OrderStatus(row.status)
                    if prev_status == OrderStatus.UNKNOWN_OUTCOME:
                        row.status = OrderStatus.RECONCILIATION_REQUIRED.value
                        row.reason = f"Shutdown flagged for reconciliation ({reason})"
                        row.updated_at_utc = ts
                        session.add(
                            OrderEventORM(
                                order_id=row.order_id,
                                from_status=prev_status.value,
                                to_status=OrderStatus.RECONCILIATION_REQUIRED.value,
                                message=row.reason[:512],
                                payload_json={"reason": reason},
                                created_at_utc=ts,
                            )
                        )
                    unreconciled.append(row.order_id)

                session.add(
                    AuditLogORM(
                        audit_id=str(uuid4()),
                        actor="core_runtime",
                        role="SYSTEM",
                        action="CORE_SHUTDOWN",
                        resource="core:runtime",
                        outcome="OK",
                        details_json={
                            "reason": reason,
                            "cancelled_unsent": cancelled_unsent,
                            "unreconciled": unreconciled,
                        },
                        ts_utc=ts,
                    )
                )

            snapshot_saved = False
            try:
                self.record_portfolio_snapshot(as_of_utc=ts)
                snapshot_saved = True
            except Exception:
                snapshot_saved = False

            self._started = False
            return ShutdownSummary(
                reason=reason,
                cancelled_unsent_orders=cancelled_unsent,
                unreconciled_in_flight_orders=unreconciled,
                snapshot_saved=snapshot_saved,
                shutdown_at_utc=ts,
            )
