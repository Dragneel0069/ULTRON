"""Typed schemas and strategy evaluation protocols for ULTRON Backtest."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import Field, field_validator, model_validator

from ultron_common.enums import MarketRegime, OrderSide, Timeframe
from ultron_common.schemas import BacktestAssumptions, Bar, Signal, UltronDTO
from ultron_common.time_utils import ensure_utc

MetricStatus = Literal["OK", "INSUFFICIENT_DATA", "NOT_APPLICABLE"]


class MetricValue(UltronDTO):
    """Guarded metric value that never emits NaN, Inf, or silent 0.0 on invalid denominators/samples."""

    value: float | None = None
    status: MetricStatus
    reason: str = ""

    @model_validator(mode="after")
    def _validate_guard(self) -> "MetricValue":
        import math

        if self.status == "OK":
            if self.value is None or not math.isfinite(self.value):
                raise ValueError(f"MetricValue with status='OK' must be finite, got {self.value}")
        elif self.value is not None:
            raise ValueError(
                f"MetricValue with status='{self.status}' must have value=None, got {self.value}"
            )
        return self


@runtime_checkable
class StrategyEvaluator(Protocol):
    """Protocol decoupling backtest simulation from M3 strategy internals."""

    strategy_id: str

    def evaluate(
        self,
        symbol: str,
        timeframe: Timeframe,
        bars_history: Sequence[Bar],
        context: dict[str, Any] | None = None,
    ) -> Signal | None:
        """Evaluate strictly closed historical bars `bars_history` (bars[:t+1]) and return Signal or None."""
        ...


class BacktestTrade(UltronDTO):
    trade_id: str
    strategy_id: str
    symbol: str
    side: OrderSide
    lots: float = Field(gt=0)
    entry_time_utc: datetime
    exit_time_utc: datetime
    entry_price: float = Field(gt=0)
    exit_price: float = Field(gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    gross_pnl_acct: float
    net_pnl_acct: float
    commission_acct: float = 0.0
    spread_drag_acct: float = 0.0
    slippage_drag_acct: float = 0.0
    swap_acct: float = 0.0
    r_multiple: float | None = None
    exit_reason: Literal["SL", "TP", "SIGNAL", "TIME", "END_OF_DATA", "MARGIN_CALL"]
    bars_held: int = Field(default=1, ge=0)
    regime: MarketRegime = MarketRegime.NO_TRADE
    notional_acct: float = Field(default=0.0, ge=0.0)

    @field_validator("entry_time_utc", "exit_time_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class EquityPoint(UltronDTO):
    ts_utc: datetime
    balance_acct: float
    equity_acct: float
    drawdown_pct: float = Field(ge=0.0)
    open_positions: int = Field(default=0, ge=0)
    exposure_notional_acct: float = Field(default=0.0, ge=0.0)

    @field_validator("ts_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class PerformanceMetrics(UltronDTO):
    """Complete guarded performance & statistical validation metrics."""

    annualization_days: int = 252
    annualization_convention: str = (
        "Daily equity curve returns annualized by sqrt(252) / 252 trading days"
    )
    total_trades: int = Field(ge=0)
    winning_trades: int = Field(ge=0)
    losing_trades: int = Field(ge=0)
    breakeven_trades: int = Field(ge=0)
    observation_count: int = Field(ge=0)

    total_return_pct: MetricValue
    net_pnl_acct: float
    cagr_pct: MetricValue
    annualized_volatility_pct: MetricValue
    sharpe_ratio: MetricValue
    sortino_ratio: MetricValue
    calmar_ratio: MetricValue
    max_drawdown_pct: MetricValue
    max_drawdown_acct: MetricValue
    max_drawdown_duration_bars: int = Field(default=0, ge=0)
    max_drawdown_duration_days: float = Field(default=0.0, ge=0.0)
    ulcer_index: MetricValue
    profit_factor: MetricValue
    expectancy_acct: MetricValue
    expectancy_r: MetricValue
    win_rate_pct: MetricValue
    avg_win_loss_ratio: MetricValue
    payoff_ratio: MetricValue
    recovery_factor: MetricValue
    tail_ratio: MetricValue
    var_95_pct: MetricValue
    cvar_95_pct: MetricValue
    turnover: MetricValue
    exposure_time_pct: MetricValue

    total_commissions_acct: float = 0.0
    total_spread_drag_acct: float = 0.0
    total_slippage_drag_acct: float = 0.0
    total_swap_drag_acct: float = 0.0
    total_cost_drag_acct: float = 0.0

    deflated_sharpe_ratio: MetricValue
    probability_of_backtest_overfitting: MetricValue


class BacktestResult(UltronDTO):
    backtest_id: str
    strategy_id: str
    symbols: list[str]
    timeframe: Timeframe
    start_utc: datetime
    end_utc: datetime
    assumptions: BacktestAssumptions
    metrics: PerformanceMetrics
    trades: list[BacktestTrade] = Field(default_factory=list)
    equity_curve: list[EquityPoint] = Field(default_factory=list)
    rejected_orders: list[dict[str, Any]] = Field(default_factory=list)
    partial_fills_count: int = Field(default=0, ge=0)
    engine_name: str = "ultron_event_driven"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("start_utc", "end_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class ScreenerCandidate(UltronDTO):
    params: dict[str, Any]
    total_return_pct: float
    sharpe_ratio: MetricValue
    max_drawdown_pct: float
    trades_count: int
    win_rate_pct: MetricValue
    total_cost_drag_pct: float


class ScreenerResult(UltronDTO):
    symbol: str
    timeframe: Timeframe
    engine: str
    bars_count: int
    candidates: list[ScreenerCandidate]
    best_params: dict[str, Any] | None = None
    causal_alignment_enforced: bool = True


class HoldoutSlice(UltronDTO):
    dataset_id: str
    symbol: str
    timeframe: Timeframe
    holdout_start_utc: datetime
    holdout_end_utc: datetime
    slice_sha256: str
    locked: bool = True
    access_count: int = 0

    @field_validator("holdout_start_utc", "holdout_end_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class WalkForwardFold(UltronDTO):
    fold_index: int
    window_type: Literal["anchored", "rolling"]
    train_start_utc: datetime
    train_end_utc: datetime
    test_start_utc: datetime
    test_end_utc: datetime
    selected_params: dict[str, Any]
    train_objective: float
    oos_metrics: PerformanceMetrics
    oos_trades_count: int

    @field_validator(
        "train_start_utc", "train_end_utc", "test_start_utc", "test_end_utc", mode="before"
    )
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class WalkForwardResult(UltronDTO):
    symbol: str
    timeframe: Timeframe
    window_type: Literal["anchored", "rolling"]
    folds: list[WalkForwardFold]
    stitched_oos_metrics: PerformanceMetrics
    positive_folds: int
    total_folds: int


class PurgedCVFold(UltronDTO):
    fold_index: int
    train_indices_count: int
    test_indices_count: int
    purged_count: int
    embargoed_count: int
    oos_metrics: PerformanceMetrics


class PurgedCVResult(UltronDTO):
    symbol: str
    timeframe: Timeframe
    n_folds: int
    purge_bars: int
    embargo_bars: int
    folds: list[PurgedCVFold]
    mean_oos_sharpe: MetricValue
    mean_oos_return_pct: float


class MonteCarloResult(UltronDTO):
    simulations: int
    seed: int
    trades_count: int
    return_p05_pct: float
    return_p50_pct: float
    return_p95_pct: float
    max_dd_p05_pct: float
    max_dd_p50_pct: float
    max_dd_p95_pct: float
    probability_of_loss_pct: float


class BootstrapCI(UltronDTO):
    simulations: int
    block_size: int
    horizon_days: int
    seed: int
    return_p05_pct: float
    return_p50_pct: float
    return_p95_pct: float
    max_dd_p50_pct: float
    max_dd_p95_pct: float
    probability_of_loss_pct: float


class ParamStabilityResult(UltronDTO):
    best_params: dict[str, Any]
    best_objective: float
    neighbor_count: int
    plateau_neighbors: int
    plateau_ratio: float
    threshold_ratio: float
    is_stable: bool


class ParamSensitivityItem(UltronDTO):
    param_name: str
    perturbation_pct: float
    base_value: float
    perturbed_value: float
    objective_value: float
    degradation_pct: float


class ParamSensitivityResult(UltronDTO):
    base_objective: float
    items: list[ParamSensitivityItem]
    worst_degradation_pct: float
    is_robust: bool


class CostStressLevel(UltronDTO):
    multiplier: float
    net_pnl_acct: float
    total_return_pct: MetricValue
    sharpe_ratio: MetricValue
    profit_factor: MetricValue
    max_drawdown_pct: MetricValue
    profitable: bool


class CostStressResult(UltronDTO):
    levels: list[CostStressLevel]
    survives_2x: bool
    survives_3x: bool


class RegimeBreakdown(UltronDTO):
    regime: MarketRegime
    trades_count: int
    win_rate_pct: MetricValue
    net_pnl_acct: float
    profit_factor: MetricValue
    expectancy_acct: MetricValue


class CrossInstrumentItem(UltronDTO):
    symbol: str
    trades_count: int
    net_pnl_acct: float
    sharpe_ratio: MetricValue
    max_drawdown_pct: MetricValue
    profitable: bool


class CrossInstrumentResult(UltronDTO):
    items: list[CrossInstrumentItem]
    profitable_count: int
    total_instruments: int
    pass_rate: float


class ValidationSuiteResult(UltronDTO):
    strategy_id: str
    symbol: str
    timeframe: Timeframe
    walk_forward: WalkForwardResult | None = None
    purged_cv: PurgedCVResult | None = None
    monte_carlo: MonteCarloResult | None = None
    bootstrap: BootstrapCI | None = None
    param_stability: ParamStabilityResult | None = None
    param_sensitivity: ParamSensitivityResult | None = None
    cost_stress: CostStressResult | None = None
    regime_breakdown: list[RegimeBreakdown] = Field(default_factory=list)
    cross_instrument: CrossInstrumentResult | None = None
