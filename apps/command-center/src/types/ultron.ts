export type OperatingMode =
  | 'RESEARCH'
  | 'BACKTEST'
  | 'HISTORICAL_REPLAY'
  | 'PAPER'
  | 'SHADOW'
  | 'SIGNAL_ONLY'
  | 'SEMI_AUTOMATIC'
  | 'LIVE_AUTOMATIC';

export type DataFeedState =
  | 'LIVE'
  | 'DELAYED'
  | 'REPLAY'
  | 'PAPER'
  | 'FIXTURE'
  | 'OFFLINE';

export type AdapterStatus = 'ONLINE' | 'OFFLINE' | 'BLOCKED';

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

export type SignalAction =
  | 'BUY'
  | 'SELL'
  | 'HOLD'
  | 'NO_TRADE'
  | 'REJECTED'
  | 'EXPIRED';

export type SignalStatus =
  | 'ACTIVE'
  | 'BLOCKED'
  | 'INSUFFICIENT_DATA'
  | 'REJECTED'
  | 'EXPIRED'
  | 'EXECUTED'
  | 'CANCELLED';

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

export type OrderSide = 'BUY' | 'SELL';
export type OrderType = 'MARKET' | 'LIMIT' | 'STOP';

export type OrderStatus =
  | 'CREATED'
  | 'VALIDATED'
  | 'RISK_APPROVED'
  | 'RISK_REJECTED'
  | 'PERSISTED_INTENT'
  | 'SUBMITTED'
  | 'ACKNOWLEDGED'
  | 'PARTIALLY_FILLED'
  | 'FILLED'
  | 'CANCEL_PENDING'
  | 'CANCELLED'
  | 'EXPIRED'
  | 'BROKER_REJECTED'
  | 'UNKNOWN_OUTCOME'
  | 'RECONCILIATION_REQUIRED';

export type UserRole = 'VIEWER' | 'RESEARCHER' | 'OPERATOR' | 'ADMIN';
export type AssetClass = 'GOLD' | 'FOREX';
export type MarketSession = 'ASIA' | 'LONDON' | 'NEW_YORK' | 'OVERLAP_LDN_NY' | 'OFF_SESSION';
export type UncertaintyLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'INSUFFICIENT_EVIDENCE';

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

export const ALL_17_AGENTS = [
  'MarketStructureAnalyst',
  'TechnicalIndicatorAnalyst',
  'RegimeClassificationAnalyst',
  'ForexMacroEconomist',
  'GoldMacroAnalyst',
  'CalendarEventAnalyst',
  'SentimentNewsAnalyst',
  'SessionLiquidityAnalyst',
  'BullThesisResearcher',
  'BearThesisResearcher',
  'ThesisDebateModerator',
  'StrategyFitEvaluator',
  'ExecutionCostAnalyst',
  'CorrelationExposureAnalyst',
  'DevilsAdvocateRiskReviewer',
  'PostTradeJournalReviewer',
  'ResearchHypothesisSynthesizer',
] as const;

export interface InstrumentSpec {
  canonical_symbol: string;
  base_currency: string;
  quote_currency: string;
  asset_class: AssetClass;
  pip_size: number;
  tick_size: number;
  tick_value_quote: number;
  contract_size: number;
  min_lot: number;
  max_lot: number;
  lot_step: number;
  margin_rate: number;
  default_spread_pips: number;
  commission_per_lot: number;
  trading_hours_utc: string;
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
  display_time?: string;
}

export interface SwingPoint {
  index: number;
  confirmed_at_bar: number;
  ts_utc: string;
  confirmed_at_utc: string;
  side: 'HIGH' | 'LOW';
  kind: 'HH' | 'HL' | 'LH' | 'LL';
  price: number;
}

export interface StructureBreak {
  break_type: 'BOS' | 'CHoCH';
  direction: 1 | -1;
  level: number;
  bar_index: number;
  confirmed_at_bar: number;
  confirmed_at_utc: string;
  is_displacement: boolean;
}

export interface SRZone {
  kind: 'SUPPORT' | 'RESISTANCE';
  low: number;
  high: number;
  mid: number;
  touches: number;
  strength: number;
}

export interface FairValueGap {
  direction: 1 | -1;
  low: number;
  high: number;
  confirmed_at_utc: string;
  mitigated: boolean;
}

export interface LiquiditySweep {
  pool_id: string;
  pool_kind: string;
  direction: 1 | -1;
  level: number;
  extreme: number;
  confirmed_at_utc: string;
  reclaimed: boolean;
}

export interface Mt5Terminal {
  id: string;
  label: string;
  ambiguous: boolean;
}

export interface Mt5MarketWatch {
  connected: boolean;
  source: 'MT5_DEMO';
  terminal_id: string;
  connection_id: string;
  server: string;
  variants: Record<string, string[]>;
  defaults: Record<string, string | null>;
  symbols: string[];
  excluded: string[];
  checked_at_utc: string;
}

export interface Mt5ChartQuote {
  bid: number;
  ask: number;
  ts_utc: string;
  age_seconds: number;
}

export interface Mt5BrokerSpec {
  broker_symbol: string;
  digits: number;
  point: number | null;
  tick_size: number | null;
  contract_size: number | null;
  volume_min: number | null;
  volume_max: number | null;
  volume_step: number | null;
  swap_long: number | null;
  swap_short: number | null;
  swap_mode: number | null;
}

export interface Mt5ChartResponse {
  symbol: string;
  timeframe: Timeframe;
  feed_state: DataFeedState;
  source: 'MT5_DEMO';
  terminal_id: string;
  broker_spec: Mt5BrokerSpec;
  bars: Bar[];
  quote: Mt5ChartQuote | null;
  market_structure: MarketStructureSnapshot | null;
}

export interface MarketStructureSnapshot {
  symbol: string;
  timeframe: Timeframe;
  bias: string;
  swings: SwingPoint[];
  structure_breaks: StructureBreak[];
  sr_zones: SRZone[];
  fair_value_gaps: FairValueGap[];
  liquidity_sweeps: LiquiditySweep[];
  session_levels?: Array<{
    session: MarketSession;
    session_date: string;
    high: number;
    low: number;
  }>;
}

export interface IndicatorSnapshot {
  symbol: string;
  timeframe: Timeframe;
  as_of_utc: string;
  bar_index: number;
  close: number;
  log_return: number | null;
  sma_20: number | null;
  ema_20: number | null;
  ema_50: number | null;
  ema_200: number | null;
  rsi_14: number | null;
  atr_14: number | null;
  macd: number | null;
  macd_signal: number | null;
  macd_hist: number | null;
  adx_14: number | null;
  plus_di_14: number | null;
  minus_di_14: number | null;
  bb_upper: number | null;
  bb_middle: number | null;
  bb_lower: number | null;
  bb_bandwidth: number | null;
  bb_pct_b: number | null;
  keltner_upper: number | null;
  keltner_lower: number | null;
  donchian_upper: number | null;
  donchian_lower: number | null;
  zscore_20: number | null;
  ker_10: number | null;
  realized_vol_20: number | null;
}

export interface RegimeState {
  symbol: string;
  timeframe: Timeframe;
  as_of_utc: string;
  regime_probabilities: Record<string, number>;
  selected_regime: MarketRegime;
  confidence: number;
  is_no_trade: boolean;
  no_trade_reasons: string[];
  dwell_bars: number;
}

export interface ForexIntelligenceSnapshot {
  as_of_utc: string;
  timeframe: Timeframe;
  currency_strength: Record<string, number>;
  policy_rates: Record<string, number>;
  carry_differentials: Record<string, number>;
  pair_correlations: Record<string, Record<string, number>>;
  session: MarketSession;
  session_liquidity_state: 'HIGH' | 'NORMAL' | 'THIN' | 'CLOSED';
}

export interface GoldIntelligenceSnapshot {
  as_of_utc: string;
  timeframe: Timeframe;
  symbol: string;
  trend_state: 'STRONG_BULL' | 'BULLISH' | 'NEUTRAL' | 'BEARISH' | 'STRONG_BEAR';
  ema_slope_pct: number;
  adx_14: number | null;
  usd_proxy_correlation: number | null;
  real_yield_level: number | null;
  real_yield_change: number | null;
  real_yield_regime: 'FALLING_TAILWIND' | 'RISING_HEADWIND' | 'NEUTRAL' | 'UNAVAILABLE';
  session: MarketSession;
  session_volatility_annualized: number | null;
  atr_pct_of_price: number | null;
  in_daily_rollover_break: boolean;
}

export interface IntelligenceBundle {
  symbol: string;
  timeframe: Timeframe;
  feed_state: DataFeedState;
  indicators: IndicatorSnapshot | null;
  market_structure: MarketStructureSnapshot | null;
  regime: RegimeState | null;
  forex_intel: ForexIntelligenceSnapshot | null;
  gold_intel: GoldIntelligenceSnapshot | null;
}

export interface AgentReport {
  agent_id: string;
  run_id: string;
  symbol: string | null;
  prompt_version: string;
  evidence_ids: string[];
  uncertainty: UncertaintyLevel;
  uncertainty_reasons: string[];
  summary: string;
  structured_findings: Record<string, unknown>;
  token_usage: Record<string, number>;
  provider_mode: string;
  created_at_utc: string;
}

export interface LLMGatewayStatus {
  provider: string;
  provider_mode: string;
  provider_status: AdapterStatus;
  circuit_breaker: 'CLOSED' | 'OPEN' | 'HALF_OPEN';
  budget: {
    day_utc: string;
    daily_tokens_used: number;
    max_daily_tokens: number;
    daily_cost_usd: number;
    max_daily_cost_usd: number;
    run_tokens_used: number;
    max_tokens_per_run: number;
  };
}

export interface Signal {
  signal_id: string;
  strategy_id: string;
  strategy_version: string;
  symbol: string;
  timeframe: Timeframe;
  ts_utc: string;
  action: SignalAction;
  status: SignalStatus;
  entry_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  confidence: number;
  regime: MarketRegime;
  reason: string;
  signal_fingerprint: string;
  metadata: Record<string, unknown>;
}

export interface CorrelationClusterRecord {
  cluster_id: string;
  symbol: string;
  direction: SignalAction;
  representative_signal_id: string;
  representative_strategy_id: string;
  member_strategy_ids: string[];
  dropped_signal_ids: string[];
  max_pairwise_rho: number | null;
}

export interface SymbolArbitrationOutcome {
  symbol: string;
  resolved_signal: Signal;
  independent_buy_votes: number;
  independent_sell_votes: number;
  raw_buy_count: number;
  raw_sell_count: number;
  clusters: CorrelationClusterRecord[];
  dropped_correlated_signal_ids: string[];
  rejected_invalid_signal_ids: string[];
  conflict_detected: boolean;
  confidence_used_for_sizing: boolean;
  confidence_treated_as_pop: boolean;
}

export interface ArbitrationBatchResult {
  outcomes_by_symbol: Record<string, SymbolArbitrationOutcome>;
  resolved_signals: Signal[];
  decided_at_utc: string;
}

export interface OrderRecord {
  order_id: string;
  client_order_id: string;
  broker_order_id: string | null;
  account_id: string;
  signal_id?: string | null;
  strategy_id: string;
  symbol: string;
  side: OrderSide;
  order_type: OrderType;
  status: OrderStatus;
  requested_lots: number;
  filled_lots: number;
  requested_price: number | null;
  avg_fill_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  reason: string;
  created_at_utc: string;
  updated_at_utc: string;
}

export interface ManualOrderPayload {
  symbol: string;
  side: OrderSide;
  order_type: OrderType;
  requested_lots: number;
  stop_loss: number;
  take_profit?: number;
  entry_price?: number;
  slippage_pips?: number;
  comment?: string;
  confirmation_token?: string;
}

export interface PositionRecord {
  position_id: string;
  account_id: string;
  strategy_id: string;
  symbol: string;
  side: OrderSide;
  status?: string;
  lots: number;
  entry_price: number;
  current_price: number;
  exit_price?: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  unrealized_pnl_acct: number;
  realized_pnl_acct?: number;
  swap_acct: number;
  commission_acct: number;
  risk_amount_acct: number;
  opened_at_utc: string;
  closed_at_utc?: string | null;
}

export interface BrokerAccountSnapshot {
  account_id: string;
  adapter_id: string;
  operating_mode: OperatingMode;
  account_currency: string;
  initial_balance: number;
  balance: number;
  equity: number;
  realized_pnl: number;
  unrealized_pnl: number;
  margin_used: number;
  free_margin: number;
  leverage: number;
  reconciliation_required: boolean;
  updated_at_utc: string;
}

export interface ExposureBreakdown {
  total_open_risk_acct: number;
  total_open_risk_pct: number;
  total_notional_acct: number;
  portfolio_leverage: number;
  currency_risk_pct: Record<string, number>;
  signed_currency_risk_pct: Record<string, number>;
  cluster_risk_pct: Record<string, number>;
}

export interface RiskDrawdownResponse {
  account_id: string;
  balance: number;
  equity: number;
  peak_equity: number;
  drawdown_pct: number;
  max_drawdown_halt_pct: number;
  realized_pnl: number;
  unrealized_pnl: number;
}

export interface PortfolioSummary {
  account: BrokerAccountSnapshot;
  open_positions_count: number;
  exposure: ExposureBreakdown;
  drawdown: RiskDrawdownResponse;
}

export interface EquityPoint {
  ts_utc: string;
  balance: number;
  equity: number;
  margin_used?: number;
  free_margin?: number;
  open_risk_pct?: number;
  drawdown_pct: number;
}

export interface RiskDecision {
  approved: boolean;
  decision_id: string;
  client_order_id: string;
  symbol: string;
  approved_lots: number;
  estimated_risk_acct: number;
  estimated_risk_pct: number;
  required_margin_acct: number;
  veto_reasons: string[];
  checks_passed: string[];
  decided_at_utc: string;
}

export interface KillSwitchState {
  active: boolean;
  reason: string;
  triggered_by: string;
  updated_at_utc: string;
}

export interface RiskConfigPayload {
  profile_name: string;
  live_execution_allowed: boolean;
  account_currency: string;
  trade_limits: {
    max_risk_per_trade_pct: number;
    require_stop_loss: boolean;
    min_stop_ticks: number;
    max_stop_distance_pct: number;
    max_spread_atr_ratio: number;
    max_slippage_pips: number;
  };
  portfolio_limits: {
    max_aggregate_open_risk_pct: number;
    daily_loss_limit_pct: number;
    weekly_loss_limit_pct: number;
    max_drawdown_halt_pct: number;
    max_simultaneous_positions: number;
    max_positions_per_symbol: number;
    max_currency_exposure_pct: number;
    max_correlated_cluster_risk_pct: number;
    correlated_clusters: Record<string, string[]>;
    max_leverage: number;
    max_consecutive_losses: number;
  };
}

export interface RiskLimitsResponse {
  config: RiskConfigPayload;
  kill_switch: KillSwitchState;
  operating_mode: OperatingMode;
}

export interface RiskExposureResponse {
  account_id: string;
  equity_acct: number;
  open_positions_count: number;
  exposure: ExposureBreakdown;
}

export interface RiskStatusSnapshot {
  config: RiskConfigPayload;
  kill_switch: KillSwitchState;
  operating_mode: OperatingMode;
  exposure: ExposureBreakdown;
  drawdown: RiskDrawdownResponse;
  open_positions_count: number;
}

export interface EconomicCalendarEvent {
  event_id: string;
  currency: string;
  title: string;
  impact: 'LOW' | 'MEDIUM' | 'HIGH';
  period_label: string;
  release_time_utc: string;
  available_at_utc: string;
  revision_seq: number;
  actual: number | null;
  forecast: number | null;
  previous: number | null;
  revised_previous: number | null;
  source: string;
  display_release_time?: string;
}

export interface CalendarBlackoutWindow {
  event_id: string;
  currency: string;
  title: string;
  impact: 'LOW' | 'MEDIUM' | 'HIGH';
  start_utc: string;
  end_utc: string;
}

export interface JournalEntry {
  entry_id: string;
  position_id: string | null;
  symbol: string;
  category: string;
  title: string;
  body: string;
  tags: string[];
  realized_pnl_acct: number | null;
  author: string;
  created_at_utc: string;
}

export interface DataAdapterCapability {
  adapter_id: string;
  supports_live: boolean;
  supports_history: boolean;
  supports_ticks: boolean;
  requires_credentials: boolean;
  status: AdapterStatus;
  reason?: string | null;
}

export interface SystemHealthResponse {
  status: string;
  operating_mode: OperatingMode;
  enable_live_automatic: boolean;
  display_timezone: string;
  kill_switch_active: boolean;
  broker: {
    adapter_id: string;
    connected: boolean;
    status: AdapterStatus;
    last_heartbeat_utc: string | null;
    reconciliation_required: boolean;
    account_id: string;
    message: string;
  };
  cache_backend: string;
  llm_gateway: LLMGatewayStatus;
  approved_manifests: {
    approved_count: number;
    has_live_champion: boolean;
    notes?: string[];
  };
  data_adapters: DataAdapterCapability[];
  ws_subscribers: Record<string, number>;
  ts_utc: string;
}

export interface ReadinessResponse {
  status: string;
  core_db: boolean;
  lab_db: boolean;
  ts_utc: string;
}

export interface FeedStatusResponse {
  operating_mode: OperatingMode;
  replay: {
    initialized: boolean;
    cursor_index: number;
    total_steps: number;
    cursor_utc: string | null;
    paused: boolean;
    speed: number;
  };
  adapters: DataAdapterCapability[];
  ts_utc: string;
}

export interface AuthUser {
  user_id: string;
  username: string;
  role: UserRole;
  jti?: string;
  permissions?: string[];
}

export interface SettingsPayload {
  operating_mode: OperatingMode;
  enable_live_automatic: boolean;
  display_timezone: string;
  account_currency: string;
  environment: string;
  broker: {
    adapter_id: string;
    connected: boolean;
    status: AdapterStatus;
    account_id: string;
  };
  llm_gateway: LLMGatewayStatus;
  mode_audit_history: Array<{
    from_mode: string;
    to_mode: string;
    actor: string;
    role?: string;
    reason: string;
    ts_utc: string;
  }>;
}

export interface WsEnvelope<T = unknown> {
  type: string;
  seq: number;
  ts_utc: string;
  data: T;
}
