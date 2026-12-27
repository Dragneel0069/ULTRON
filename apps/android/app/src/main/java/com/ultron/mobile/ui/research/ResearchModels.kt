package com.ultron.mobile.ui.research

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe

enum class ResearchCategory(val label: String) {
    ALL("All (21)"),
    DATA_INTEL("Data & Intel"),
    BACKTEST_CV("Backtest & CV"),
    OPTIMIZE_AI("Optimize & AI"),
    GOVERNANCE_REPORTS("Governance & Reports"),
}

enum class ResearchTab(
    val number: Int,
    val title: String,
    val shortTitle: String,
    val category: ResearchCategory,
) {
    OVERVIEW(1, "Research Overview", "Overview", ResearchCategory.DATA_INTEL),
    DATA_EXPLORER(2, "Data Explorer & Quality Auditor", "Data Quality", ResearchCategory.DATA_INTEL),
    FEATURE_LAB(3, "Feature & Indicator Lab", "Indicators", ResearchCategory.DATA_INTEL),
    STRUCTURE_LAB(4, "Market Structure Lab", "Structure", ResearchCategory.DATA_INTEL),
    REGIME_RESEARCH(5, "Regime Research", "Regimes", ResearchCategory.DATA_INTEL),
    STRATEGY_LIBRARY(6, "Strategy Library & Manifests", "Strategies", ResearchCategory.DATA_INTEL),
    SIGNAL_DIAGNOSTICS(7, "Signal Diagnostics & Decay", "Signals", ResearchCategory.DATA_INTEL),
    BACKTEST_STUDIO(8, "Backtest Studio", "Backtest", ResearchCategory.BACKTEST_CV),
    PORTFOLIO_BACKTESTER(9, "Portfolio Backtester", "Portfolio BT", ResearchCategory.BACKTEST_CV),
    OPTIMIZATION_SWEEPS(10, "Optimization & Sweeps", "Sweeps", ResearchCategory.OPTIMIZE_AI),
    WALK_FORWARD_CV(11, "Walk-Forward & Purged CV", "WF & CV", ResearchCategory.BACKTEST_CV),
    MONTE_CARLO_STRESS(12, "Monte Carlo & Cost Stress", "MC & Stress", ResearchCategory.BACKTEST_CV),
    OVERFITTING_DSR_PBO(13, "Overfitting & DSR/PBO", "DSR & PBO", ResearchCategory.BACKTEST_CV),
    EXPERIMENT_TRACKER(14, "Experiment Tracker", "Experiments", ResearchCategory.OPTIMIZE_AI),
    SELF_IMPROVEMENT(15, "6-Layer Self-Improvement", "Self-Improve", ResearchCategory.OPTIMIZE_AI),
    SHADOW_MONITOR(16, "Shadow Trading Monitor", "Shadow", ResearchCategory.GOVERNANCE_REPORTS),
    STRATEGY_REGISTRY(17, "12-State Strategy Registry", "Registry", ResearchCategory.GOVERNANCE_REPORTS),
    CHAMPION_CHALLENGER(18, "Champion-Challenger", "Champ vs Chal", ResearchCategory.GOVERNANCE_REPORTS),
    AI_RESEARCH_LAB(19, "AI Research & Prompt Lab", "17-Agent AI", ResearchCategory.OPTIMIZE_AI),
    EXECUTION_ATTRIBUTION(20, "Execution & Slippage Attribution", "Cost Drag", ResearchCategory.BACKTEST_CV),
    REPORTS_EXPORT(21, "Research & Validation Reports", "Reports", ResearchCategory.GOVERNANCE_REPORTS),
}

enum class RegistryState(val wireValue: String) {
    DRAFT("DRAFT"),
    RESEARCH_ONLY("RESEARCH_ONLY"),
    BACKTESTED("BACKTESTED"),
    VALIDATED("VALIDATED"),
    PAPER_CANDIDATE("PAPER_CANDIDATE"),
    SHADOW_ACTIVE("SHADOW_ACTIVE"),
    PENDING_APPROVAL("PENDING_APPROVAL"),
    APPROVED("APPROVED"),
    LIVE_CHAMPION("LIVE_CHAMPION"),
    DEGRADED("DEGRADED"),
    DEPRECATED("DEPRECATED"),
    REJECTED("REJECTED");

    companion object {
        fun fromWire(raw: String): RegistryState =
            entries.firstOrNull { it.wireValue.equals(raw, ignoreCase = true) } ?: RESEARCH_ONLY
    }
}

object ResearchCatalog {
    val SYMBOLS: List<String> = listOf("XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY", "AUDUSD")
    val TIMEFRAMES: List<Timeframe> = listOf(
        Timeframe.M5,
        Timeframe.M15,
        Timeframe.M30,
        Timeframe.H1,
        Timeframe.H4,
        Timeframe.D1,
    )
    val STRATEGIES: List<String> = listOf(
        "ts_momentum",
        "ma_trend_following",
        "donchian_breakout",
        "stat_mean_reversion",
        "vol_expansion_breakout",
        "london_session_breakout",
        "fx_carry_rate_diff",
        "fx_relative_strength",
        "liquidity_sweep_structure",
        "gold_macro_trend",
    )
    val REGIMES: List<String> = listOf(
        "STRONG_BULL_TREND",
        "STRONG_BEAR_TREND",
        "WEAK_TREND_DRIFT",
        "RANGING_MEAN_REVERSION",
        "LOW_VOL_COMPRESSION",
        "HIGH_VOL_EXPANSION",
        "BREAKOUT_TRANSITION",
        "MACRO_EVENT_SHOCK",
        "ILLIQUID_OFF_SESSION",
        "CHOPPY_WHIPSAW",
        "NO_TRADE",
    )
}

data class ResearchResult<T>(
    val data: T,
    val isLiveBackend: Boolean,
    val feedState: DataFeedState,
    val sourceLabel: String,
    val errorMessage: String? = null,
)

// 1. Overview
data class ResearchOverviewSnapshot(
    val backtestRunsCount: Int,
    val experimentsCount: Int,
    val registryVersionsCount: Int,
    val lockedHoldoutsCount: Int,
    val registrySnapshot: List<RegistryVersionItem>,
    val feedState: DataFeedState,
)

// 2. Data Explorer & Quality Auditor
data class DatasetItem(
    val datasetId: String,
    val symbol: String,
    val timeframe: String,
    val rowCount: Int,
    val version: String,
    val sourceAdapter: String,
    val sha256: String,
    val qualityPassed: Boolean,
)

data class DatasetQualityReport(
    val datasetId: String,
    val status: String, // PASSED / FAILED
    val missingBars: Int,
    val duplicateBars: Int,
    val nonMonotonicCount: Int,
    val invalidOhlcCount: Int,
    val outlierCount: Int,
    val notes: String = "",
)

data class BarPreviewItem(
    val timeUtc: String,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
    val feedState: DataFeedState,
)

// 3. Feature & Indicator Lab
data class IndicatorSnapshotItem(
    val symbol: String,
    val timeframe: String,
    val asOfUtc: String,
    val ema20: Double,
    val ema50: Double,
    val ema200: Double,
    val rsi14: Double,
    val atr14: Double,
    val adx14: Double,
    val macd: Double,
    val macdSignal: Double,
    val bbUpper: Double,
    val bbLower: Double,
    val vwap: Double,
    val zScore20: Double,
    val feedState: DataFeedState,
)

// 4. Market Structure Lab
data class SwingPointItem(
    val label: String, // HH, HL, LH, LL
    val price: Double,
    val timeUtc: String,
)

data class StructureBreakItem(
    val type: String, // BOS / CHoCH
    val direction: String, // BULLISH / BEARISH
    val level: Double,
    val timeUtc: String,
)

data class FairValueGapItem(
    val direction: String, // BULLISH / BEARISH
    val upper: Double,
    val lower: Double,
    val sizeAtr: Double,
    val filled: Boolean,
)

data class LiquidityPoolItem(
    val side: String, // BUY_SIDE / SELL_SIDE
    val level: Double,
    val swept: Boolean,
    val touches: Int,
)

data class MarketStructureResult(
    val symbol: String,
    val timeframe: String,
    val swingRadius: Int,
    val equalHlToleranceAtr: Double,
    val minFvgAtr: Double,
    val bias: String,
    val swings: List<SwingPointItem>,
    val breaks: List<StructureBreakItem>,
    val fvgs: List<FairValueGapItem>,
    val liquidityPools: List<LiquidityPoolItem>,
    val feedState: DataFeedState,
)

// 5. Regime Research
data class RegimeStrategyPerf(
    val regime: String,
    val strategyId: String,
    val returnPct: Double,
    val sharpe: Double,
    val winRatePct: Double,
    val trades: Int,
)

data class RegimeResearchResult(
    val symbol: String,
    val timeframe: String,
    val dominantRegime: String,
    val probabilities: Map<String, Double>,
    val noTradeRecommended: Boolean,
    val hysteresisTicks: Int,
    val strategyPerformance: List<RegimeStrategyPerf>,
    val feedState: DataFeedState,
)

// 6. Strategy Library & Manifests
data class StrategyPluginItem(
    val strategyId: String,
    val version: String,
    val hypothesisType: String,
    val researchOnly: Boolean,
    val requiredData: List<String>,
    val approvedManifestPresent: Boolean,
    val paperEnabled: Boolean,
    val shadowEnabled: Boolean,
    val disabled: Boolean,
)

data class ManifestIndexStatus(
    val loaded: Boolean,
    val manifestCount: Int,
    val approvedIds: List<String>,
    val indexPath: String,
)

// 7. Signal Diagnostics & Decay
data class SignalDiagnosticItem(
    val signalId: String,
    val strategyId: String,
    val symbol: String,
    val action: String,
    val status: String, // ACTIVE, BLOCKED, INSUFFICIENT_DATA, REJECTED
    val confidence: Double,
    val regime: String,
    val reason: String,
    val tsUtc: String,
)

data class ArbitrationClusterItem(
    val clusterName: String,
    val winnerSignalId: String?,
    val suppressedCount: Int,
    val correlationPenalty: Double,
    val outcome: String,
)

// 8 & 9 & 20. Backtest Studio, Portfolio Backtester & Cost Attribution
data class BacktestMetrics(
    val totalReturnPct: Double,
    val sharpeRatio: Double,
    val sortinoRatio: Double,
    val maxDrawdownPct: Double,
    val profitFactor: Double,
    val winRatePct: Double,
    val tradesCount: Int,
    val exposureTimePct: Double,
    val netPnlAcct: Double,
    val totalCommissionsAcct: Double,
    val totalSpreadDragAcct: Double,
    val totalSlippageDragAcct: Double,
    val totalSwapDragAcct: Double,
    val totalCostDragAcct: Double,
)

data class TradeCostAttributionItem(
    val tradeId: String,
    val symbol: String,
    val side: String,
    val grossPnlAcct: Double,
    val commissionAcct: Double,
    val spreadDragAcct: Double,
    val slippageDragAcct: Double,
    val swapDragAcct: Double,
    val netPnlAcct: Double,
)

data class BacktestRunItem(
    val backtestId: String,
    val strategyIds: List<String>,
    val symbols: List<String>,
    val timeframe: String,
    val engineBadge: String, // EventDrivenSimulator / VectorizedScreener
    val initialCapital: Double,
    val metrics: BacktestMetrics,
    val equityCurve: List<Double>,
    val tradeAttributions: List<TradeCostAttributionItem>,
    val createdAtUtc: String,
    val feedState: DataFeedState,
)

// 10. Optimization & Sweeps
data class SweepTrialItem(
    val trialId: String,
    val trialNumber: Int,
    val status: String, // COMPLETED, FAILED, TIMEOUT
    val objectiveValue: Double?,
    val paramsSummary: String,
    val failureReason: String?,
)

data class SweepResult(
    val experimentId: String,
    val name: String,
    val strategyId: String,
    val symbol: String,
    val sweepType: String,
    val totalTrials: Int,
    val completedTrials: Int,
    val failedTrials: Int,
    val bestParamsSummary: String,
    val trials: List<SweepTrialItem>,
)

// 11, 12, 13. Validation (Walk-Forward, Purged CV, Monte Carlo, Cost Stress, DSR/PBO, Holdouts)
data class WalkForwardFoldItem(
    val foldIndex: Int,
    val trainRange: String,
    val testRange: String,
    val oosReturnPct: Double,
    val oosSharpe: Double,
    val oosMaxDdPct: Double,
    val trades: Int,
)

data class CostStressRow(
    val multiplierLabel: String, // 1.5x, 2.0x, 3.0x
    val netReturnPct: Double,
    val sharpe: Double,
    val passed: Boolean,
)

data class HoldoutLockItem(
    val lockId: String,
    val datasetId: String,
    val symbol: String,
    val timeframe: String,
    val holdoutRange: String,
    val sliceSha256: String,
    val accessCount: Int,
    val locked: Boolean,
)

data class ValidationResult(
    val strategyId: String,
    val symbol: String,
    val timeframe: String,
    // Walk-Forward
    val positiveFolds: Int,
    val totalFolds: Int,
    val stitchedReturnPct: Double,
    val stitchedSharpe: Double,
    val stitchedMaxDdPct: Double,
    val stitchedProfitFactor: Double,
    val wfFolds: List<WalkForwardFoldItem>,
    // Purged / Embargoed CV
    val cvNFolds: Int,
    val purgeBars: Int,
    val embargoBars: Int,
    val meanOosSharpe: Double,
    val meanOosReturnPct: Double,
    // Monte Carlo & Bootstrap
    val mcSimulations: Int,
    val mcP05ReturnPct: Double,
    val mcP50ReturnPct: Double,
    val mcP95ReturnPct: Double,
    val mcP05MaxDdPct: Double,
    val mcP50MaxDdPct: Double,
    val mcP95MaxDdPct: Double,
    val probabilityOfLossPct: Double,
    val bootstrapCiLowPct: Double,
    val bootstrapCiHighPct: Double,
    // Cost Stress
    val costStressRows: List<CostStressRow>,
    val survives2x: Boolean,
    val survives3x: Boolean,
    // Overfitting & DSR / PBO
    val dsr: Double,
    val pbo: Double,
    val sharpe: Double,
    val tailRatio: Double,
    val plateauRatio: Double,
    val isPlateauStable: Boolean,
    val feedState: DataFeedState,
)

// 14. Experiment Tracker
data class ExperimentItem(
    val experimentId: String,
    val name: String,
    val strategyId: String,
    val objectiveMetric: String,
    val status: String,
    val mlflowRunId: String,
    val artifactPath: String,
    val createdAtUtc: String,
)

// 15. 6-Layer Self-Improvement Engine
data class SelfImprovementCycleItem(
    val cycleId: String,
    val strategyId: String,
    val symbol: String,
    val minTradesForDiagnosis: Int,
    val observedTrades: Int,
    val outcome: String, // INSUFFICIENT_SAMPLE, NO_IMPROVEMENT_JUSTIFIED, CHALLENGER_PENDING_APPROVAL
    val diagnosisSummary: String,
    val proposedVersionId: String?,
    val createdAtUtc: String,
)

// 16. Shadow Trading Monitor
data class ShadowEvaluationItem(
    val evaluationId: String,
    val strategyId: String,
    val versionId: String,
    val tradesCount: Int,
    val netPnlAcct: Double,
    val sharpeRatio: Double,
    val maxDrawdownPct: Double,
    val recommendation: String,
    val tsUtc: String,
)

data class ShadowPositionItem(
    val positionId: String,
    val versionId: String,
    val symbol: String,
    val side: String,
    val lots: Double,
    val entryPrice: Double,
    val markPrice: Double,
    val unrealizedPnlAcct: Double,
)

// 17. 12-State Strategy Registry & Approvals
data class RegistryVersionItem(
    val versionId: String,
    val strategyId: String,
    val version: String,
    val state: RegistryState,
    val configSha256: String,
    val sharpe: Double,
    val maxDrawdownPct: Double,
    val createdAtUtc: String,
)

data class RegistryApprovalItem(
    val approvalId: String,
    val versionId: String,
    val fromState: String,
    val toState: String,
    val actor: String,
    val actorRole: String,
    val rationale: String,
    val tsUtc: String,
)

// 19. AI Research & Prompt Lab
data class AgentRunItem(
    val runId: String,
    val agentId: String,
    val symbol: String,
    val promptVersion: String,
    val providerMode: String,
    val uncertainty: Double,
    val summary: String,
    val createdAtUtc: String,
)

data class AgentEvidenceItem(
    val evidenceId: String,
    val runId: String,
    val sourceType: String,
    val contentSha256: String,
    val excerpt: String,
)

data class AgentGatewayStatus(
    val mode: String,
    val activeAgents: Int,
    val budgetRemainingPct: Double,
    val advisoryOnly: Boolean,
)

// 21. Reports Export
data class ReportSummaryResult(
    val title: String,
    val generatedAtUtc: String,
    val operatingMode: String,
    val backtestsCount: Int,
    val registryVersionsCount: Int,
    val selfImprovementCyclesCount: Int,
    val summaryText: String,
)
