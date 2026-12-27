package com.ultron.mobile.ui.commandcenter

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.offline.OfflineCalendarEvent
import com.ultron.mobile.offline.OfflinePortfolioSnapshot
import com.ultron.mobile.offline.OfflineRegimeSnapshot
import com.ultron.mobile.offline.OfflineSignal
import com.ultron.mobile.offline.OfflineTick
import java.time.Instant

enum class CommandCenterSection(val title: String) {
    OVERVIEW("Overview"),
    LIVE_CHARTS("Live Charts"),
    MARKET_INTELLIGENCE("Intelligence"),
    AI_ANALYSIS("AI Analysis"),
    SIGNAL_CENTER("Signals"),
    POSITIONS_ORDERS("Positions & Orders"),
    RISK_CENTER("Risk Center"),
    ECONOMIC_CALENDAR("Calendar"),
    TRADE_JOURNAL("Journal"),
    PERFORMANCE_ANALYTICS("Analytics"),
    SYSTEM_HEALTH("System Health"),
    SETTINGS("Settings"),
}

data class CandleBar(
    val symbol: String,
    val timeframe: Timeframe,
    val openTimeUtc: Instant,
    val closeTimeUtc: Instant,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
    val feedState: DataFeedState,
)

data class MarketStructureSnapshot(
    val symbol: String,
    val timeframe: Timeframe,
    val trendBias: String,
    val swingHigh: Double,
    val swingLow: Double,
    val bosCount: Int,
    val chochCount: Int,
    val fvgCount: Int,
    val liquiditySweepPrice: Double?,
    val feedState: DataFeedState,
    val tsUtc: Instant,
)

data class ReplayState(
    val active: Boolean = false,
    val paused: Boolean = true,
    val cursorIndex: Int = 20,
    val totalBars: Int = 50,
    val speedMultiplier: Double = 1.0,
    val feedState: DataFeedState = DataFeedState.REPLAY,
)

data class IndicatorSnapshot(
    val symbol: String,
    val timeframe: Timeframe,
    val rsi14: Double,
    val ema20: Double,
    val ema50: Double,
    val atr14: Double,
    val macdHistogram: Double,
    val adx14: Double,
    val feedState: DataFeedState,
    val tsUtc: Instant,
)

data class FxGoldIntelSnapshot(
    val symbol: String,
    val dxyCorrelation: Double,
    val realYieldImpact: String,
    val sessionName: String,
    val carryBias: String,
    val volatilityPercentile: Double,
    val feedState: DataFeedState,
)

data class AgentRunSummary(
    val runId: String,
    val agentId: String,
    val symbol: String,
    val summary: String,
    val providerMode: String,
    val uncertainty: Double,
    val evidenceIds: List<String>,
    val bullThesis: String,
    val bearThesis: String,
    val createdAtUtc: Instant,
)

data class AgentEvidenceItem(
    val evidenceId: String,
    val runId: String,
    val sourceType: String,
    val excerpt: String,
    val contentSha256: String,
)

data class LlmGatewayStatus(
    val provider: String = "deterministic_offline",
    val mode: String = "ADVISORY_ONLY",
    val healthy: Boolean = true,
    val agentCount: Int = 17,
    val fallbackActive: Boolean = true,
)

data class ArbitrationCluster(
    val clusterName: String,
    val netDirection: String,
    val conflictCount: Int,
    val winnerSignalId: String,
    val symbols: List<String>,
)

data class OrderItem(
    val orderId: String,
    val clientOrderId: String,
    val symbol: String,
    val side: String,
    val orderType: String,
    val status: String,
    val requestedLots: Double,
    val filledLots: Double,
    val requestedPrice: Double?,
    val avgFillPrice: Double?,
    val stopLoss: Double,
    val takeProfit: Double?,
    val reason: String,
    val createdAtUtc: Instant,
    val feedState: DataFeedState,
)

data class OrderEventItem(
    val eventId: String,
    val orderId: String,
    val fromStatus: String?,
    val toStatus: String,
    val reason: String,
    val tsUtc: Instant,
)

data class PositionItem(
    val positionId: String,
    val symbol: String,
    val side: String,
    val status: String,
    val lots: Double,
    val entryPrice: Double,
    val currentPrice: Double,
    val stopLoss: Double,
    val takeProfit: Double?,
    val unrealizedPnl: Double,
    val realizedPnl: Double,
    val openedAtUtc: Instant,
)

data class RiskLimitsSnapshot(
    val maxRiskPerTradePct: Double = 1.0,
    val maxDailyLossPct: Double = 3.0,
    val maxDrawdownHaltPct: Double = 8.0,
    val maxOpenPositions: Int = 5,
    val killSwitchActive: Boolean = false,
    val killSwitchReason: String = "",
    val operatingMode: OperatingMode = OperatingMode.PAPER,
)

data class RiskExposureSnapshot(
    val equity: Double = 100_000.0,
    val totalExposurePct: Double = 0.0,
    val currencyExposure: Map<String, Double> = emptyMap(),
    val usdXauClusterPct: Double = 0.0,
    val openPositionsCount: Int = 0,
)

data class RiskDecisionItem(
    val decisionId: String,
    val symbol: String,
    val approved: Boolean,
    val approvedLots: Double,
    val estimatedRiskPct: Double,
    val vetoReasons: List<String>,
    val decidedAtUtc: Instant,
)

data class MacroSeriesItem(
    val seriesId: String,
    val name: String,
    val currency: String,
    val latestValue: String,
    val previousValue: String,
    val availableAtUtc: Instant,
)

data class CalendarBlackoutItem(
    val blackoutId: String,
    val currency: String,
    val title: String,
    val startUtc: Instant,
    val endUtc: Instant,
    val active: Boolean,
)

data class JournalEntryItem(
    val entryId: String,
    val symbol: String,
    val category: String,
    val title: String,
    val body: String,
    val tags: List<String>,
    val realizedPnl: Double?,
    val author: String,
    val createdAtUtc: Instant,
)

data class EquityPoint(
    val tsUtc: Instant,
    val equity: Double,
    val balance: Double,
    val drawdownPct: Double,
)

data class PerformanceMetrics(
    val totalReturnPct: Double = 0.0,
    val winRatePct: Double = 0.0,
    val profitFactor: Double = 0.0,
    val sharpeRatio: Double = 0.0,
    val maxDrawdownPct: Double = 0.0,
    val totalTrades: Int = 0,
    val netPnl: Double = 0.0,
)

data class SystemHealthSnapshot(
    val liveStatus: String = "ok",
    val readyStatus: String = "standalone",
    val coreDb: Boolean = false,
    val labDb: Boolean = false,
    val operatingMode: OperatingMode = OperatingMode.PAPER,
    val enableLiveAutomatic: Boolean = false,
    val killSwitchActive: Boolean = false,
    val wsSubscribers: Map<String, Int> = emptyMap(),
    val prometheusPreview: String = "",
    val adapterCapabilities: List<String> = emptyList(),
)

data class ModeAuditItem(
    val fromMode: String,
    val toMode: String,
    val actor: String,
    val reason: String,
    val tsUtc: Instant,
)

data class CommandCenterUiState(
    val symbol: String = "XAUUSD",
    val timeframe: Timeframe = Timeframe.H1,
    val portfolio: OfflinePortfolioSnapshot? = null,
    val latestTick: OfflineTick? = null,
    val bars: List<CandleBar> = emptyList(),
    val structure: MarketStructureSnapshot? = null,
    val replayState: ReplayState = ReplayState(),
    val indicators: IndicatorSnapshot? = null,
    val fxGoldIntel: FxGoldIntelSnapshot? = null,
    val regime: OfflineRegimeSnapshot? = null,
    val agentRuns: List<AgentRunSummary> = emptyList(),
    val agentEvidence: List<AgentEvidenceItem> = emptyList(),
    val llmGateway: LlmGatewayStatus = LlmGatewayStatus(),
    val signals: List<OfflineSignal> = emptyList(),
    val arbitrationClusters: List<ArbitrationCluster> = emptyList(),
    val orders: List<OrderItem> = emptyList(),
    val selectedOrderEvents: List<OrderEventItem> = emptyList(),
    val positions: List<PositionItem> = emptyList(),
    val riskLimits: RiskLimitsSnapshot = RiskLimitsSnapshot(),
    val riskExposure: RiskExposureSnapshot = RiskExposureSnapshot(),
    val riskDecisions: List<RiskDecisionItem> = emptyList(),
    val calendarEvents: List<OfflineCalendarEvent> = emptyList(),
    val blackouts: List<CalendarBlackoutItem> = emptyList(),
    val macroSeries: List<MacroSeriesItem> = emptyList(),
    val journalEntries: List<JournalEntryItem> = emptyList(),
    val journalExportPreview: String? = null,
    val equityCurve: List<EquityPoint> = emptyList(),
    val performanceMetrics: PerformanceMetrics = PerformanceMetrics(),
    val systemHealth: SystemHealthSnapshot = SystemHealthSnapshot(),
    val operatingMode: OperatingMode = OperatingMode.PAPER,
    val enableLiveAutomatic: Boolean = false,
    val confirmToken: String? = null,
    val confirmTokenExpiresAtUtc: Instant? = null,
    val modeAuditHistory: List<ModeAuditItem> = emptyList(),
    val lastActionMessage: String? = null,
    val lastErrorMessage: String? = null,
    val isBusy: Boolean = false,
)
