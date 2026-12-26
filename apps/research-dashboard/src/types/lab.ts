export type DataFeedState =
  | 'LIVE'
  | 'DELAYED'
  | 'REPLAY'
  | 'PAPER'
  | 'FIXTURE'
  | 'OFFLINE';

export type Timeframe =
  | 'TICK'
  | '1m'
  | '5m'
  | '15m'
  | '30m'
  | '1h'
  | '4h'
  | '1d'
  | '1w'
  | '1M';

export type MarketRegime =
  | 'STRONG_BULL_TREND'
  | 'STRONG_BEAR_TREND'
  | 'WEAK_TREND_DRIFT'
  | 'RANGING_MEAN_REVERSION'
  | 'LOW_VOL_COMPRESSION'
  | 'HIGH_VOL_EXPANSION'
  | 'BREAKOUT_TRANSITION'
  | 'MACRO_EVENT_SHOCK'
  | 'ILLIQUID_OFF_SESSION'
  | 'CHOPPY_WHIPSAW'
  | 'NO_TRADE';

export type RegistryState =
  | 'DRAFT'
  | 'RESEARCH_ONLY'
  | 'BACKTESTED'
  | 'VALIDATED'
  | 'PAPER_CANDIDATE'
  | 'SHADOW_ACTIVE'
  | 'PENDING_APPROVAL'
  | 'APPROVED'
  | 'LIVE_CHAMPION'
  | 'DEGRADED'
  | 'DEPRECATED'
  | 'REJECTED';

export type UserRole = 'VIEWER' | 'RESEARCHER' | 'OPERATOR' | 'ADMIN';
export type MetricStatus = 'OK' | 'INSUFFICIENT_DATA' | 'NOT_APPLICABLE';

export const CLOSED_UNIVERSE_SYMBOLS = [
  'XAUUSD',
  'EURUSD',
  'GBPUSD',
  'USDJPY',
  'USDCHF',
  'USDCAD',
  'AUDUSD',
  'NZDUSD',
  'EURJPY',
  'GBPJPY',
  'EURGBP',
  'AUDJPY',
] as const;

export const SUPPORTED_TIMEFRAMES: Timeframe[] = [
  '1m',
  '5m',
  '15m',
  '30m',
  '1h',
  '4h',
  '1d',
  '1w',
  '1M',
];

export const REGISTRY_STATES: RegistryState[] = [
  'DRAFT',
  'RESEARCH_ONLY',
  'BACKTESTED',
  'VALIDATED',
  'PAPER_CANDIDATE',
  'SHADOW_ACTIVE',
  'PENDING_APPROVAL',
  'APPROVED',
  'LIVE_CHAMPION',
  'DEGRADED',
  'DEPRECATED',
  'REJECTED',
];

export const CANDIDATE_STRATEGY_IDS = [
  'ts_momentum',
  'ma_trend_following',
  'donchian_breakout',
  'stat_mean_reversion',
  'vol_expansion_breakout',
  'london_session_breakout',
  'fx_carry_rate_diff',
  'fx_relative_strength',
  'liquidity_sweep_structure',
  'gold_macro_trend',
] as const;

export interface MetricValue {
  value: number | null;
  status: MetricStatus;
  reason: string;
}

export interface DatasetManifest {
  dataset_id: string;
  symbol: string;
  timeframe: Timeframe;
  version: string;
  sha256: string;
  storage_path?: string;
  file_format?: string;
  row_count: number;
  start_utc: string;
  end_utc: string;
  source_adapter: string;
  quality_passed?: boolean;
}

export interface DataQualityReport {
  dataset_id: string | null;
  symbol: string;
  timeframe: Timeframe;
  missing_bars: number;
  duplicate_bars: number;
  non_monotonic_count: number;
  invalid_ohlc_count: number;
  outlier_count: number;
  stale_seconds: number;
  passed: boolean;
  notes: string[];
}

export interface Bar {
  symbol: string;
  timeframe: Timeframe;
  open_time_utc: string;
  close_time_utc: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  spread_pips: number;
  feed_state: DataFeedState;
  is_closed: boolean;
}

export interface StrategyCandidateMeta {
  strategy_id: string;
  version: string;
  hypothesis_type: 'RESEARCH_ONLY' | 'HYPOTHESIS_TESTABLE' | string;
  research_only: boolean;
  required_data: string[];
  default_params: Record<string, unknown>;
  approved_manifest_present: boolean;
  paper_enabled: boolean;
  shadow_enabled: boolean;
  disabled: boolean;
}

export interface BacktestAssumptions {
  initial_capital_acct: number;
  account_currency: string;
  intrabar_fill_policy: 'SL_FIRST';
  execution_delay_bars: number;
  spread_mode: 'FIXED' | 'VARIABLE_DATA';
  spread_multiplier: number;
  slippage_pips: number;
  commission_multiplier: number;
  model_overnight_swap: boolean;
  model_weekend_gaps: boolean;
  annualization_days: number;
  min_trades_for_metrics: number;
  min_trades_for_overfitting: number;
}

export interface PerformanceMetrics {
  annualization_days: number;
  annualization_convention: string;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  breakeven_trades: number;
  observation_count: number;
  total_return_pct: MetricValue;
  net_pnl_acct: number;
  cagr_pct: MetricValue;
  annualized_volatility_pct: MetricValue;
  sharpe_ratio: MetricValue;
  sortino_ratio: MetricValue;
  calmar_ratio: MetricValue;
  max_drawdown_pct: MetricValue;
  max_drawdown_acct: MetricValue;
  max_drawdown_duration_bars: number;
  max_drawdown_duration_days: number;
  ulcer_index: MetricValue;
  profit_factor: MetricValue;
  expectancy_acct: MetricValue;
  expectancy_r: MetricValue;
  win_rate_pct: MetricValue;
  avg_win_loss_ratio: MetricValue;
  payoff_ratio: MetricValue;
  recovery_factor: MetricValue;
  tail_ratio: MetricValue;
  var_95_pct: MetricValue;
  cvar_95_pct: MetricValue;
  turnover: MetricValue;
  exposure_time_pct: MetricValue;
  total_commissions_acct: number;
  total_spread_drag_acct: number;
  total_slippage_drag_acct: number;
  total_swap_drag_acct: number;
  total_cost_drag_acct: number;
  deflated_sharpe_ratio: MetricValue;
  probability_of_backtest_overfitting: MetricValue;
}

export interface BacktestTrade {
  trade_id: string;
  strategy_id: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  lots: number;
  entry_time_utc: string;
  exit_time_utc: string;
  entry_price: number;
  exit_price: number;
  gross_pnl_acct: number;
  net_pnl_acct: number;
  commission_acct: number;
  spread_drag_acct: number;
  slippage_drag_acct: number;
  swap_acct: number;
  r_multiple: number | null;
  exit_reason: string;
  regime: MarketRegime;
}

export interface EquityPoint {
  ts_utc: string;
  balance_acct: number;
  equity_acct: number;
  drawdown_pct: number;
}

export interface BacktestResult {
  backtest_id: string;
  strategy_id: string;
  version_id?: string | null;
  symbols: string[];
  timeframe: Timeframe;
  start_utc: string;
  end_utc: string;
  assumptions: BacktestAssumptions;
  metrics: PerformanceMetrics;
  trades?: BacktestTrade[];
  equity_curve?: EquityPoint[];
  rejected_orders?: Array<Record<string, unknown>>;
  partial_fills_count?: number;
  engine_name?: string;
  engine_type?: string;
  status?: string;
  created_at_utc?: string;
}

export interface BacktestCreatePayload {
  strategy_ids: string[];
  symbols: string[];
  timeframe: Timeframe;
  params?: Record<string, unknown>;
  assumptions?: Partial<BacktestAssumptions>;
  bars_limit?: number;
  version_id?: string | null;
}

export interface WalkForwardFold {
  fold_index: number;
  window_type: 'anchored' | 'rolling';
  train_start_utc: string;
  train_end_utc: string;
  test_start_utc: string;
  test_end_utc: string;
  selected_params: Record<string, unknown>;
  train_objective: number;
  oos_metrics: PerformanceMetrics;
  oos_trades_count: number;
}

export interface WalkForwardResult {
  symbol: string;
  timeframe: Timeframe;
  window_type: 'anchored' | 'rolling';
  folds: WalkForwardFold[];
  stitched_oos_metrics: PerformanceMetrics;
  positive_folds: number;
  total_folds: number;
}

export interface PurgedCVResult {
  symbol: string;
  timeframe: Timeframe;
  n_folds: number;
  purge_bars: number;
  embargo_bars: number;
  mean_oos_sharpe: MetricValue;
  mean_oos_return_pct: number;
  folds: Array<{
    fold_index: number;
    train_indices_count: number;
    test_indices_count: number;
    purged_count: number;
    embargoed_count: number;
    oos_metrics: PerformanceMetrics;
  }>;
}

export interface MonteCarloResult {
  simulations: number;
  seed: number;
  trades_count: number;
  return_p05_pct: number;
  return_p50_pct: number;
  return_p95_pct: number;
  max_dd_p05_pct: number;
  max_dd_p50_pct: number;
  max_dd_p95_pct: number;
  probability_of_loss_pct: number;
}

export interface BootstrapCI {
  simulations: number;
  block_size: number;
  horizon_days: number;
  seed?: number;
  return_p05_pct: number;
  return_p50_pct: number;
  return_p95_pct: number;
  max_dd_p50_pct: number;
  max_dd_p95_pct: number;
  probability_of_loss_pct: number;
}

export interface CostStressResult {
  levels: Array<{
    multiplier: number;
    net_pnl_acct: number;
    total_return_pct: MetricValue;
    sharpe_ratio: MetricValue;
    profit_factor: MetricValue;
    max_drawdown_pct: MetricValue;
    profitable: boolean;
  }>;
  survives_2x: boolean;
  survives_3x: boolean;
}

export interface HoldoutSlice {
  lock_id?: string;
  dataset_id: string;
  symbol: string;
  timeframe: Timeframe;
  holdout_start_utc: string;
  holdout_end_utc: string;
  slice_sha256: string;
  locked: boolean;
  access_count: number;
  created_at_utc?: string;
}

export interface ValidationSuiteResult {
  strategy_id: string;
  symbol: string;
  timeframe: Timeframe;
  split_counts?: {
    train: number;
    validation: number;
    holdout: number;
  };
  base_metrics?: PerformanceMetrics;
  walk_forward: WalkForwardResult | null;
  purged_cv: PurgedCVResult | null;
  monte_carlo: MonteCarloResult | null;
  block_bootstrap: BootstrapCI | null;
  parameter_stability: {
    best_params: Record<string, unknown>;
    best_objective: number;
    neighbor_count: number;
    plateau_neighbors: number;
    plateau_ratio: number;
    threshold_ratio: number;
    is_stable: boolean;
  } | null;
  parameter_sensitivity: {
    base_objective: number;
    worst_degradation_pct: number;
    is_robust: boolean;
    items: Array<{
      param_name: string;
      perturbation_pct: number;
      base_value: number;
      perturbed_value: number;
      objective_value: number;
      degradation_pct: number;
    }>;
  } | null;
  cost_stress: CostStressResult | null;
  regime_breakdown: Array<{
    regime: MarketRegime;
    trades_count: number;
    win_rate_pct: MetricValue;
    net_pnl_acct: number;
    profit_factor: MetricValue;
    expectancy_acct: MetricValue;
  }>;
  cross_instrument?: Record<string, unknown> | null;
  dsr?: MetricValue;
  pbo?: MetricValue;
}

export interface TrialRecord {
  trial_id: string;
  experiment_id: string;
  trial_number: number;
  params: Record<string, unknown>;
  metrics: Record<string, unknown>;
  objective_value?: number | null;
  status: 'COMPLETED' | 'FAILED' | 'TIMEOUT';
  failure_reason: string;
  created_at_utc: string;
}

export interface ExperimentSummary {
  experiment_id: string;
  name: string;
  strategy_id: string;
  objective_metric: string;
  status: 'COMPLETED' | 'FAILED' | 'PARTIAL' | string;
  config?: Record<string, unknown>;
  created_at_utc?: string;
  total_trials?: number;
  completed_trials?: number;
  failed_trials?: number;
  best_trial?: TrialRecord | null;
  trials?: TrialRecord[];
  artifact_path?: string;
  mlflow_run_id?: string | null;
}

export interface SelfImprovementReport {
  cycle_id: string;
  strategy_id: string;
  diagnosis_sample_size: number;
  outcome:
    | 'INSUFFICIENT_SAMPLE'
    | 'NO_ACTION_HEALTHY'
    | 'NO_IMPROVEMENT_JUSTIFIED'
    | 'CHALLENGER_PENDING_APPROVAL'
    | string;
  diagnosis?: {
    strategy_id: string;
    sample_size: number;
    min_sample_required: number;
    status: 'INSUFFICIENT_SAMPLE' | 'HEALTHY' | 'DECAY_DETECTED';
    reasons: string[];
    attribution: {
      sample_size: number;
      net_pnl_acct: number;
      win_rate_pct: number;
      expectancy_acct: number;
      profit_factor: number | null;
      total_cost_drag_acct: number;
      by_symbol: Record<string, number>;
      by_regime: Record<string, number>;
    };
  };
  hypotheses_tested?: Array<{
    hypothesis_id: string;
    rationale: string;
    proposed_params: Record<string, unknown>;
    regime_filter: string[];
    modifies_risk_limits: boolean;
    modifies_code: boolean;
    modifies_ai_permissions: boolean;
  }>;
  hypothesis?: Array<Record<string, unknown>> | Record<string, unknown>;
  validation_summary: Record<string, unknown>;
  recommended_version_id: string | null;
  reasons?: string[];
  created_at_utc?: string;
}

export interface ShadowPositionDTO {
  shadow_position_id: string;
  strategy_id: string;
  version_id: string;
  symbol: string;
  side: 'BUY' | 'SELL';
  lots: number;
  entry_price: number;
  exit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  pnl_acct: number;
  status: 'OPEN' | 'CLOSED';
  opened_at_utc: string;
  closed_at_utc: string | null;
}

export interface ShadowEvaluationDTO {
  evaluation_id: string;
  version_id: string;
  champion_version_id: string | null;
  trades_count: number;
  net_pnl_acct: number;
  sharpe_ratio: number | null;
  max_drawdown_pct: number;
  recommendation: 'CONTINUE_SHADOW' | 'READY_FOR_APPROVAL' | 'REJECT_CHALLENGER';
  evaluated_at_utc: string;
}

export interface ShadowStepPayload {
  strategy_id: string;
  version_id: string;
  symbols: string[];
  timeframe: Timeframe;
  bars_limit?: number;
}

export interface StrategyVersionRecord {
  version_id: string;
  strategy_id: string;
  version: string;
  state: RegistryState;
  config_json: Record<string, unknown>;
  config_sha256: string;
  code_commit: string;
  dataset_provenance: Record<string, unknown>;
  validation_metrics: Record<string, unknown>;
  rollback_parent_version_id: string | null;
  created_at_utc: string;
}

export interface ApprovalAuditRecord {
  approval_id: string;
  version_id: string;
  from_state: RegistryState;
  to_state: RegistryState;
  actor: string;
  actor_role: UserRole | 'SYSTEM_LAB';
  rationale: string;
  decided_at_utc: string;
}

export interface AuthUser {
  user_id: string;
  username: string;
  role: UserRole;
  jti?: string;
  permissions?: string[];
}

export interface ReportRequest {
  title?: string;
  include_backtests?: boolean;
  include_registry?: boolean;
  format: 'csv' | 'json' | 'html' | 'pdf';
}
