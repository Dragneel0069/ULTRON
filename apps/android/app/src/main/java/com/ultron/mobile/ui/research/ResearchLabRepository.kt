package com.ultron.mobile.ui.research

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.OfflineBar
import com.ultron.mobile.offline.StandaloneOfflineEngine
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.security.MessageDigest
import java.time.Instant
import java.util.Locale
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

class ResearchLabRepository(
    private val apiClient: UltronApiClient,
    private val offlineEngine: StandaloneOfflineEngine,
) {
    // Deterministic in-memory stores for offline interactive workflows
    private val offlineBacktests = mutableListOf<BacktestRunItem>()
    private val offlineExperiments = mutableListOf<ExperimentItem>()
    private val offlineTrialsByExperiment = mutableMapOf<String, List<SweepTrialItem>>()
    private val offlineSelfImprovementCycles = mutableListOf<SelfImprovementCycleItem>()
    private val offlineShadowEvaluations = mutableListOf<ShadowEvaluationItem>()
    private val offlineShadowPositions = mutableListOf<ShadowPositionItem>()
    private val offlineRegistryVersions = mutableListOf<RegistryVersionItem>()
    private val offlineApprovalsByVersion = mutableMapOf<String, MutableList<RegistryApprovalItem>>()
    private val offlineStrategies = mutableListOf<StrategyPluginItem>()
    private val offlineAgentRuns = mutableListOf<AgentRunItem>()
    private val offlineEvidenceByRun = mutableMapOf<String, List<AgentEvidenceItem>>()

    init {
        seedOfflineState()
    }

    private fun seedOfflineState() {
        val now = "2026-12-27T00:00:00Z"
        // Seed 10 RESEARCH_ONLY strategies
        ResearchCatalog.STRATEGIES.forEachIndexed { idx, sid ->
            offlineStrategies += StrategyPluginItem(
                strategyId = sid,
                version = "1.${idx % 3}.0",
                hypothesisType = when (idx % 4) {
                    0 -> "trend_momentum"
                    1 -> "volatility_breakout"
                    2 -> "mean_reversion"
                    else -> "macro_structure"
                },
                researchOnly = true,
                requiredData = if (sid.contains("gold") || sid.contains("macro")) {
                    listOf("ohlcv_1h", "macro_rates", "calendar_events")
                } else {
                    listOf("ohlcv_1h", "market_structure")
                },
                approvedManifestPresent = idx < 3,
                paperEnabled = idx < 2,
                shadowEnabled = idx == 0 || idx == 2,
                disabled = idx >= 7,
            )
        }

        // Seed initial registry versions across states
        val initialVersions = listOf(
            Triple("ver-tsm-100", "ts_momentum", RegistryState.LIVE_CHAMPION),
            Triple("ver-matf-101", "ma_trend_following", RegistryState.APPROVED),
            Triple("ver-dbk-102", "donchian_breakout", RegistryState.SHADOW_ACTIVE),
            Triple("ver-lss-103", "liquidity_sweep_structure", RegistryState.PENDING_APPROVAL),
            Triple("ver-smr-104", "stat_mean_reversion", RegistryState.VALIDATED),
            Triple("ver-veb-105", "vol_expansion_breakout", RegistryState.BACKTESTED),
            Triple("ver-lsb-106", "london_session_breakout", RegistryState.PAPER_CANDIDATE),
            Triple("ver-fcr-107", "fx_carry_rate_diff", RegistryState.RESEARCH_ONLY),
            Triple("ver-frs-108", "fx_relative_strength", RegistryState.DRAFT),
            Triple("ver-gmt-109", "gold_macro_trend", RegistryState.DEGRADED),
            Triple("ver-tsm-090", "ts_momentum", RegistryState.DEPRECATED),
            Triple("ver-dbk-080", "donchian_breakout", RegistryState.REJECTED),
        )
        initialVersions.forEachIndexed { idx, (vid, sid, state) ->
            val ver = "1.0.$idx"
            offlineRegistryVersions += RegistryVersionItem(
                versionId = vid,
                strategyId = sid,
                version = ver,
                state = state,
                configSha256 = sha256Hex("$vid:$sid:$ver"),
                sharpe = 1.85 - idx * 0.11,
                maxDrawdownPct = 4.2 + idx * 0.7,
                createdAtUtc = now,
            )
            offlineApprovalsByVersion[vid] = mutableListOf(
                RegistryApprovalItem(
                    approvalId = "apr-${vid}-1",
                    versionId = vid,
                    fromState = RegistryState.DRAFT.wireValue,
                    toState = state.wireValue,
                    actor = "fixture_researcher",
                    actorRole = "RESEARCHER",
                    rationale = "Deterministic fixture initialization",
                    tsUtc = now,
                ),
            )
        }

        // Seed 2 initial backtests
        offlineBacktests += buildDeterministicBacktest(
            backtestId = "bt-fix-001",
            strategyIds = listOf("ts_momentum"),
            symbols = listOf("XAUUSD"),
            timeframe = Timeframe.H1,
            initialCapital = 100_000.0,
            spreadMult = 1.0,
            slippagePips = 0.5,
            delayBars = 0,
            includeSwap = true,
            includeWeekendGaps = true,
            engineBadge = "EventDrivenSimulator",
        )
        offlineBacktests += buildDeterministicBacktest(
            backtestId = "bt-fix-002",
            strategyIds = listOf("ma_trend_following", "donchian_breakout"),
            symbols = listOf("EURUSD", "GBPUSD"),
            timeframe = Timeframe.H4,
            initialCapital = 100_000.0,
            spreadMult = 1.2,
            slippagePips = 0.8,
            delayBars = 1,
            includeSwap = true,
            includeWeekendGaps = true,
            engineBadge = "VectorizedScreener",
        )

        // Seed initial sweep experiment with COMPLETED + FAILED + TIMEOUT trials
        val expId = "exp-fix-001"
        val seededTrials = listOf(
            SweepTrialItem("tr-1", 1, "COMPLETED", 1.72, "fast=8, slow=24", null),
            SweepTrialItem("tr-2", 2, "COMPLETED", 1.94, "fast=10, slow=30", null),
            SweepTrialItem("tr-3", 3, "FAILED", null, "fast=25, slow=20", "ConstraintViolation: fast_period >= slow_period"),
            SweepTrialItem("tr-4", 4, "TIMEOUT", null, "fast=5, slow=120", "SubprocessTimeout: exceeded 300s"),
            SweepTrialItem("tr-5", 5, "COMPLETED", 1.61, "fast=12, slow=36", null),
        )
        offlineExperiments += ExperimentItem(
            experimentId = expId,
            name = "xauusd_optuna_sweep_01",
            strategyId = "ma_trend_following",
            objectiveMetric = "sharpe_ratio",
            status = "COMPLETED",
            mlflowRunId = "mlf-${sha256Hex(expId).take(12)}",
            artifactPath = "data/experiments/$expId/artifacts",
            createdAtUtc = now,
        )
        offlineTrialsByExperiment[expId] = seededTrials

        // Seed self-improvement cycle
        offlineSelfImprovementCycles += SelfImprovementCycleItem(
            cycleId = "si-fix-001",
            strategyId = "ma_trend_following",
            symbol = "XAUUSD",
            minTradesForDiagnosis = 30,
            observedTrades = 42,
            outcome = "NO_IMPROVEMENT_JUSTIFIED",
            diagnosisSummary = "Baseline Sharpe 1.68 vs challenger 1.64; delta below promotion threshold.",
            proposedVersionId = null,
            createdAtUtc = now,
        )

        // Seed shadow evaluation & position
        offlineShadowEvaluations += ShadowEvaluationItem(
            evaluationId = "sh-ev-001",
            strategyId = "ts_momentum",
            versionId = "ver-dbk-102",
            tradesCount = 18,
            netPnlAcct = 1420.50,
            sharpeRatio = 1.64,
            maxDrawdownPct = 3.85,
            recommendation = "CONTINUE_SHADOW",
            tsUtc = now,
        )
        offlineShadowPositions += ShadowPositionItem(
            positionId = "sh-pos-001",
            versionId = "ver-dbk-102",
            symbol = "XAUUSD",
            side = "BUY",
            lots = 0.25,
            entryPrice = 2642.10,
            markPrice = 2645.50,
            unrealizedPnlAcct = 85.00,
        )

        // Seed 17-agent run & evidence
        val runId = "agent-run-001"
        offlineAgentRuns += AgentRunItem(
            runId = runId,
            agentId = "macro_regime_synthesizer",
            symbol = "XAUUSD",
            promptVersion = "v3.2.0",
            providerMode = "FIXTURE_ADVISORY",
            uncertainty = 0.24,
            summary = "Advisory: Gold trend intact above 2630; real-yield sensitivity remains elevated.",
            createdAtUtc = now,
        )
        offlineEvidenceByRun[runId] = listOf(
            AgentEvidenceItem(
                evidenceId = "ev-001",
                runId = runId,
                sourceType = "market_structure",
                contentSha256 = sha256Hex("xauusd-structure-h1"),
                excerpt = "[e1] H1 Higher-High at 2648.20 with bullish FVG support 2638.40-2641.00.",
            ),
            AgentEvidenceItem(
                evidenceId = "ev-002",
                runId = runId,
                sourceType = "macro_series",
                contentSha256 = sha256Hex("us10y-real-yield"),
                excerpt = "[e2] Point-in-time US10Y TIPS real yield 1.92% (available_at_utc <= as_of_utc).",
            ),
        )
    }

    private suspend fun <T> callWithFallback(
        isOnline: Boolean,
        onlineCall: suspend () -> T,
        offlineCall: () -> T,
    ): ResearchResult<T> {
        if (!isOnline) {
            return ResearchResult(
                data = offlineCall(),
                isLiveBackend = false,
                feedState = DataFeedState.FIXTURE,
                sourceLabel = "STANDALONE (FIXTURE)",
            )
        }
        return try {
            val result = onlineCall()
            ResearchResult(
                data = result,
                isLiveBackend = true,
                feedState = DataFeedState.PAPER,
                sourceLabel = "CONNECTED",
            )
        } catch (t: Throwable) {
            ResearchResult(
                data = offlineCall(),
                isLiveBackend = false,
                feedState = DataFeedState.FIXTURE,
                sourceLabel = "STANDALONE (FIXTURE)",
                errorMessage = t.message ?: "Backend unreachable; using deterministic fixture",
            )
        }
    }

    // 1. Overview
    suspend fun loadOverview(isOnline: Boolean): ResearchResult<ResearchOverviewSnapshot> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val btResp = apiClient.service().getBacktests()
                val expResp = apiClient.service().getExperiments()
                val regResp = apiClient.service().getRegistryVersions()
                val holdResp = apiClient.service().getHoldouts()
                if (!btResp.isSuccessful || !expResp.isSuccessful || !regResp.isSuccessful || !holdResp.isSuccessful) {
                    error("HTTP error loading overview")
                }
                val btObj = btResp.body()?.asObj()
                val expObj = expResp.body()?.asObj()
                val regObj = regResp.body()?.asObj()
                val holdObj = holdResp.body()?.asObj()

                val versions = parseRegistryVersions(regObj)
                ResearchOverviewSnapshot(
                    backtestRunsCount = btObj?.int("count") ?: btObj?.array("backtests")?.size ?: 0,
                    experimentsCount = expObj?.int("count") ?: expObj?.array("experiments")?.size ?: 0,
                    registryVersionsCount = regObj?.int("count") ?: versions.size,
                    lockedHoldoutsCount = holdObj?.int("count") ?: holdObj?.array("holdouts")?.size ?: 0,
                    registrySnapshot = versions,
                    feedState = DataFeedState.PAPER,
                )
            },
            offlineCall = {
                ResearchOverviewSnapshot(
                    backtestRunsCount = offlineBacktests.size,
                    experimentsCount = offlineExperiments.size,
                    registryVersionsCount = offlineRegistryVersions.size,
                    lockedHoldoutsCount = offlineHoldouts().size,
                    registrySnapshot = offlineRegistryVersions.toList(),
                    feedState = DataFeedState.FIXTURE,
                )
            },
        )

    // 2. Data Explorer & Quality Auditor
    suspend fun loadDatasets(isOnline: Boolean): ResearchResult<List<DatasetItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getDatasets()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("datasets") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    DatasetItem(
                        datasetId = o.str("dataset_id", "ds-unknown"),
                        symbol = o.str("symbol", "XAUUSD"),
                        timeframe = o.str("timeframe", "1h"),
                        rowCount = o.int("row_count") ?: 0,
                        version = o.str("version", "v1"),
                        sourceAdapter = o.str("source_adapter", "parquet"),
                        sha256 = o.str("sha256", sha256Hex("ds")),
                        qualityPassed = o.bool("quality_passed", true),
                    )
                }
            },
            offlineCall = {
                ResearchCatalog.SYMBOLS.mapIndexed { idx, sym ->
                    val tf = if (idx % 2 == 0) "1h" else "15m"
                    val bars = offlineEngine.getBars(sym, Timeframe.fromWire(tf), count = 120)
                    DatasetItem(
                        datasetId = "ds-${sym.lowercase(Locale.US)}-$tf",
                        symbol = sym,
                        timeframe = tf,
                        rowCount = bars.size,
                        version = "2026.12.27-r1",
                        sourceAdapter = "fixture_parquet_adapter",
                        sha256 = sha256Hex("$sym:$tf:${bars.size}"),
                        qualityPassed = true,
                    )
                }
            },
        )

    suspend fun loadDatasetQuality(
        isOnline: Boolean,
        dataset: DatasetItem,
    ): ResearchResult<Pair<DatasetQualityReport, List<BarPreviewItem>>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val qResp = apiClient.service().getDatasetQuality(dataset.datasetId)
                val bResp = apiClient.service().getMarketBars(dataset.symbol, dataset.timeframe, limit = 15)
                if (!qResp.isSuccessful) error("HTTP ${qResp.code()}")
                val root = qResp.body()?.asObj() ?: JsonObject(emptyMap())
                val qr = root.obj("quality_report") ?: root
                val passed = qr.bool("passed", qr.bool("quality_passed", dataset.qualityPassed))
                val report = DatasetQualityReport(
                    datasetId = dataset.datasetId,
                    status = if (passed) "PASSED" else "FAILED",
                    missingBars = qr.int("missing_bars") ?: 0,
                    duplicateBars = qr.int("duplicate_bars") ?: 0,
                    nonMonotonicCount = qr.int("non_monotonic_count") ?: 0,
                    invalidOhlcCount = qr.int("invalid_ohlc_count") ?: 0,
                    outlierCount = qr.int("outlier_count") ?: 0,
                    notes = qr.str("notes", "MarketDataQualityAuditor check complete"),
                )
                val barsArr = bResp.body()?.asObj()?.array("bars") ?: JsonArray(emptyList())
                val bars = barsArr.mapNotNull { el ->
                    val b = el.asObj() ?: return@mapNotNull null
                    BarPreviewItem(
                        timeUtc = b.str("open_time_utc", ""),
                        open = b.dbl("open", 0.0),
                        high = b.dbl("high", 0.0),
                        low = b.dbl("low", 0.0),
                        close = b.dbl("close", 0.0),
                        volume = b.dbl("volume", 0.0),
                        feedState = DataFeedState.PAPER,
                    )
                }
                report to bars
            },
            offlineCall = {
                val tf = Timeframe.fromWire(dataset.timeframe)
                val bars = offlineEngine.getBars(dataset.symbol, tf, count = 15)
                val report = DatasetQualityReport(
                    datasetId = dataset.datasetId,
                    status = "PASSED",
                    missingBars = 0,
                    duplicateBars = 0,
                    nonMonotonicCount = 0,
                    invalidOhlcCount = 0,
                    outlierCount = 0,
                    notes = "Fixture bars verified monotonic OHLCV with zero gaps",
                )
                val previews = bars.takeLast(10).map { b ->
                    BarPreviewItem(
                        timeUtc = b.openTimeUtc.toString(),
                        open = b.open,
                        high = b.high,
                        low = b.low,
                        close = b.close,
                        volume = b.volume,
                        feedState = b.feedState,
                    )
                }
                report to previews
            },
        )

    // 3. Feature & Indicator Lab
    suspend fun loadIndicators(
        isOnline: Boolean,
        symbol: String,
        timeframe: Timeframe,
    ): ResearchResult<IndicatorSnapshotItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getIndicators(symbol, timeframe.wireValue)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: error("Empty indicator body")
                IndicatorSnapshotItem(
                    symbol = o.str("symbol", symbol),
                    timeframe = o.str("timeframe", timeframe.wireValue),
                    asOfUtc = o.str("as_of_utc", Instant.now().toString()),
                    ema20 = o.dbl("ema_20", 0.0),
                    ema50 = o.dbl("ema_50", 0.0),
                    ema200 = o.dbl("ema_200", 0.0),
                    rsi14 = o.dbl("rsi_14", 50.0),
                    atr14 = o.dbl("atr_14", 0.0),
                    adx14 = o.dbl("adx_14", 20.0),
                    macd = o.dbl("macd", 0.0),
                    macdSignal = o.dbl("macd_signal", 0.0),
                    bbUpper = o.dbl("bb_upper", 0.0),
                    bbLower = o.dbl("bb_lower", 0.0),
                    vwap = o.dbl("vwap", 0.0),
                    zScore20 = o.dbl("z_score_20", 0.0),
                    feedState = DataFeedState.PAPER,
                )
            },
            offlineCall = {
                val bars = offlineEngine.getBars(symbol, timeframe, count = 60)
                val closes = bars.map { it.close }
                val last = closes.last()
                val ema20 = closes.takeLast(20).average()
                val ema50 = closes.takeLast(50).average()
                val ema200 = closes.average()
                val atr14 = bars.takeLast(14).map { it.high - it.low }.average()
                val std20 = stdDev(closes.takeLast(20))
                val z = if (std20 > 1e-9) (last - ema20) / std20 else 0.0
                IndicatorSnapshotItem(
                    symbol = symbol,
                    timeframe = timeframe.wireValue,
                    asOfUtc = bars.last().closeTimeUtc.toString(),
                    ema20 = ema20,
                    ema50 = ema50,
                    ema200 = ema200,
                    rsi14 = computeRsi(closes, 14),
                    atr14 = atr14,
                    adx14 = 24.6,
                    macd = ema20 - ema50,
                    macdSignal = (ema20 - ema50) * 0.85,
                    bbUpper = ema20 + 2.0 * std20,
                    bbLower = ema20 - 2.0 * std20,
                    vwap = bars.takeLast(20).sumOf { it.close * it.volume } /
                        max(1.0, bars.takeLast(20).sumOf { it.volume }),
                    zScore20 = z,
                    feedState = DataFeedState.FIXTURE,
                )
            },
        )

    // 4. Market Structure Lab
    suspend fun loadMarketStructure(
        isOnline: Boolean,
        symbol: String,
        timeframe: Timeframe,
        swingRadius: Int,
        equalHlToleranceAtr: Double,
        minFvgAtr: Double,
    ): ResearchResult<MarketStructureResult> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getMarketStructure(symbol, timeframe.wireValue)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: error("Empty structure")
                val swings = (o.array("swings") ?: JsonArray(emptyList())).mapNotNull { el ->
                    val s = el.asObj() ?: return@mapNotNull null
                    SwingPointItem(
                        label = s.str("label", s.str("kind", "HH")),
                        price = s.dbl("price", 0.0),
                        timeUtc = s.str("ts_utc", s.str("confirmed_at_utc", "")),
                    )
                }
                val breaks = (o.array("structure_breaks") ?: o.array("breaks") ?: JsonArray(emptyList())).mapNotNull { el ->
                    val b = el.asObj() ?: return@mapNotNull null
                    StructureBreakItem(
                        type = b.str("break_type", b.str("type", "BOS")),
                        direction = b.str("direction", "BULLISH"),
                        level = b.dbl("level", 0.0),
                        timeUtc = b.str("ts_utc", ""),
                    )
                }
                val fvgs = (o.array("fvgs") ?: JsonArray(emptyList())).mapNotNull { el ->
                    val f = el.asObj() ?: return@mapNotNull null
                    FairValueGapItem(
                        direction = f.str("direction", "BULLISH"),
                        upper = f.dbl("upper", 0.0),
                        lower = f.dbl("lower", 0.0),
                        sizeAtr = f.dbl("size_atr", 0.35),
                        filled = f.bool("filled", false),
                    )
                }
                val pools = (o.array("liquidity_pools") ?: JsonArray(emptyList())).mapNotNull { el ->
                    val p = el.asObj() ?: return@mapNotNull null
                    LiquidityPoolItem(
                        side = p.str("side", "BUY_SIDE"),
                        level = p.dbl("level", 0.0),
                        swept = p.bool("swept", false),
                        touches = p.int("touches") ?: 2,
                    )
                }
                MarketStructureResult(
                    symbol = symbol,
                    timeframe = timeframe.wireValue,
                    swingRadius = swingRadius,
                    equalHlToleranceAtr = equalHlToleranceAtr,
                    minFvgAtr = minFvgAtr,
                    bias = o.str("trend_bias", o.str("bias", "BULLISH")),
                    swings = swings,
                    breaks = breaks,
                    fvgs = fvgs,
                    liquidityPools = pools,
                    feedState = DataFeedState.PAPER,
                )
            },
            offlineCall = {
                buildOfflineStructure(symbol, timeframe, swingRadius, equalHlToleranceAtr, minFvgAtr)
            },
        )

    private fun buildOfflineStructure(
        symbol: String,
        timeframe: Timeframe,
        swingRadius: Int,
        equalHlToleranceAtr: Double,
        minFvgAtr: Double,
    ): MarketStructureResult {
        val bars = offlineEngine.getBars(symbol, timeframe, count = 60)
        val atr = bars.takeLast(14).map { it.high - it.low }.average().coerceAtLeast(1e-5)
        val swings = mutableListOf<SwingPointItem>()
        for (i in swingRadius until bars.size - swingRadius) {
            val window = bars.subList(i - swingRadius, i + swingRadius + 1)
            val cur = bars[i]
            if (cur.high >= window.maxOf { it.high }) {
                val prevHigh = swings.lastOrNull { it.label == "HH" || it.label == "LH" }?.price
                val label = if (prevHigh == null || cur.high >= prevHigh) "HH" else "LH"
                swings += SwingPointItem(label, cur.high, bars[i + swingRadius].closeTimeUtc.toString())
            } else if (cur.low <= window.minOf { it.low }) {
                val prevLow = swings.lastOrNull { it.label == "HL" || it.label == "LL" }?.price
                val label = if (prevLow == null || cur.low >= prevLow) "HL" else "LL"
                swings += SwingPointItem(label, cur.low, bars[i + swingRadius].closeTimeUtc.toString())
            }
        }
        val lastClose = bars.last().close
        val midHigh = swings.lastOrNull { it.label == "HH" || it.label == "LH" }?.price ?: bars.maxOf { it.high }
        val midLow = swings.lastOrNull { it.label == "HL" || it.label == "LL" }?.price ?: bars.minOf { it.low }
        val breaks = listOf(
            StructureBreakItem("BOS", "BULLISH", midHigh, bars[bars.size - 4].closeTimeUtc.toString()),
            StructureBreakItem("CHoCH", if (lastClose >= midLow) "BULLISH" else "BEARISH", midLow, bars.last().closeTimeUtc.toString()),
        )
        val fvgSize = (minFvgAtr.coerceAtLeast(0.15) + 0.12) * atr
        val fvgs = listOf(
            FairValueGapItem("BULLISH", lastClose - 0.3 * atr, lastClose - 0.3 * atr - fvgSize, fvgSize / atr, false),
            FairValueGapItem("BEARISH", midHigh + fvgSize, midHigh, fvgSize / atr, true),
        )
        val pools = listOf(
            LiquidityPoolItem("BUY_SIDE", midHigh + equalHlToleranceAtr * atr * 0.5, false, 3),
            LiquidityPoolItem("SELL_SIDE", midLow - equalHlToleranceAtr * atr * 0.5, true, 2),
        )
        return MarketStructureResult(
            symbol = symbol,
            timeframe = timeframe.wireValue,
            swingRadius = swingRadius,
            equalHlToleranceAtr = equalHlToleranceAtr,
            minFvgAtr = minFvgAtr,
            bias = if (lastClose >= (midHigh + midLow) / 2.0) "BULLISH" else "BEARISH",
            swings = swings.takeLast(8),
            breaks = breaks,
            fvgs = fvgs,
            liquidityPools = pools,
            feedState = DataFeedState.FIXTURE,
        )
    }

    // 5. Regime Research
    suspend fun loadRegimeResearch(
        isOnline: Boolean,
        symbol: String,
        timeframe: Timeframe,
    ): ResearchResult<RegimeResearchResult> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getRegime(symbol, timeframe.wireValue)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: error("Empty regime")
                val probsObj = o.obj("regime_probabilities") ?: o.obj("probabilities") ?: JsonObject(emptyMap())
                val parsedProbs = linkedMapOf<String, Double>()
                probsObj.forEach { (k, v) ->
                    v.asPrim()?.doubleOrNull?.let { parsedProbs[k] = it }
                }
                val probs = if (parsedProbs.isNotEmpty()) {
                    parsedProbs
                } else {
                    ResearchCatalog.REGIMES.associateWith { if (it == "STRONG_BULL_TREND") 1.0 else 0.0 }
                }
                val dominant = o.str(
                    "dominant_regime",
                    o.str("regime", probs.maxByOrNull { it.value }?.key ?: "STRONG_BULL_TREND"),
                )
                val noTrade = o.bool("no_trade_recommended", o.bool("no_trade", dominant == "NO_TRADE"))
                RegimeResearchResult(
                    symbol = symbol,
                    timeframe = timeframe.wireValue,
                    dominantRegime = dominant,
                    probabilities = probs,
                    noTradeRecommended = noTrade,
                    hysteresisTicks = o.int("hysteresis_ticks") ?: 3,
                    strategyPerformance = defaultRegimePerf(dominant),
                    feedState = DataFeedState.PAPER,
                )
            },
            offlineCall = {
                val snap = offlineEngine.getRegimeSnapshot(symbol, timeframe)
                val mapped = mapOfflineRegimesToCanonical(snap.probabilities)
                val dominant = mapped.maxByOrNull { it.value }?.key ?: "STRONG_BULL_TREND"
                RegimeResearchResult(
                    symbol = snap.symbol,
                    timeframe = snap.timeframe.wireValue,
                    dominantRegime = dominant,
                    probabilities = mapped,
                    noTradeRecommended = snap.noTradeRecommended || dominant == "NO_TRADE",
                    hysteresisTicks = 3,
                    strategyPerformance = defaultRegimePerf(dominant),
                    feedState = snap.feedState,
                )
            },
        )

    private fun mapOfflineRegimesToCanonical(raw: Map<String, Double>): Map<String, Double> {
        val highVol = raw["RANGE_HIGH_VOL"] ?: 0.0
        val mapped = linkedMapOf(
            "STRONG_BULL_TREND" to (raw["TREND_BULL"] ?: 0.0),
            "STRONG_BEAR_TREND" to (raw["TREND_BEAR"] ?: 0.0),
            "WEAK_TREND_DRIFT" to (highVol * 0.5),
            "RANGING_MEAN_REVERSION" to (raw["MEAN_REVERSION"] ?: 0.0),
            "LOW_VOL_COMPRESSION" to (raw["RANGE_LOW_VOL"] ?: 0.0),
            "HIGH_VOL_EXPANSION" to (raw["VOLATILITY_SHOCK"] ?: 0.0),
            "BREAKOUT_TRANSITION" to (raw["BREAKOUT_EXPANSION"] ?: 0.0),
            "MACRO_EVENT_SHOCK" to (raw["EVENT_RISK_BLACKOUT"] ?: 0.0),
            "ILLIQUID_OFF_SESSION" to (raw["ILLIQUID_SESSION"] ?: 0.0),
            "CHOPPY_WHIPSAW" to (highVol * 0.5),
            "NO_TRADE" to (raw["NO_TRADE"] ?: 0.0),
        )
        return mapped
    }

    private fun defaultRegimePerf(dominant: String): List<RegimeStrategyPerf> = listOf(
        RegimeStrategyPerf(dominant, "ts_momentum", 8.4, 1.82, 56.0, 34),
        RegimeStrategyPerf(dominant, "ma_trend_following", 6.9, 1.58, 52.5, 29),
        RegimeStrategyPerf("RANGING_MEAN_REVERSION", "stat_mean_reversion", 5.2, 1.44, 61.0, 41),
        RegimeStrategyPerf("BREAKOUT_TRANSITION", "donchian_breakout", 9.1, 1.75, 49.0, 27),
    )

    // 6. Strategy Library & Manifests
    suspend fun loadStrategiesAndManifests(
        isOnline: Boolean,
    ): ResearchResult<Pair<List<StrategyPluginItem>, ManifestIndexStatus>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val sResp = apiClient.service().getStrategies()
                val mResp = apiClient.service().getStrategyManifests()
                if (!sResp.isSuccessful) error("HTTP ${sResp.code()}")
                val arr = sResp.body()?.asObj()?.array("strategies") ?: JsonArray(emptyList())
                val items = arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    StrategyPluginItem(
                        strategyId = o.str("strategy_id", "unknown"),
                        version = o.str("version", "1.0.0"),
                        hypothesisType = o.str("hypothesis_type", "research"),
                        researchOnly = o.bool("research_only", true),
                        requiredData = (o.array("required_data") ?: JsonArray(emptyList())).mapNotNull {
                            it.asPrim()?.contentOrNullCompat()
                        },
                        approvedManifestPresent = o.bool("approved_manifest_present", false),
                        paperEnabled = o.bool("paper_enabled", false),
                        shadowEnabled = o.bool("shadow_enabled", false),
                        disabled = o.bool("disabled", false),
                    )
                }
                val mObj = mResp.body()?.asObj()
                val approvedArr = mObj?.array("approved_manifests") ?: JsonArray(emptyList())
                val approvedIds = approvedArr.mapNotNull { it.asObj()?.strOrNull("strategy_id") }
                val manifestStatus = ManifestIndexStatus(
                    loaded = mResp.isSuccessful,
                    manifestCount = approvedIds.size,
                    approvedIds = approvedIds,
                    indexPath = "data/registry/manifest_index.json",
                )
                items to manifestStatus
            },
            offlineCall = {
                val approvedIds = offlineStrategies.filter { it.approvedManifestPresent }.map { it.strategyId }
                offlineStrategies.toList() to ManifestIndexStatus(
                    loaded = true,
                    manifestCount = approvedIds.size,
                    approvedIds = approvedIds,
                    indexPath = "data/registry/manifest_index.json (fixture)",
                )
            },
        )

    suspend fun toggleStrategy(
        isOnline: Boolean,
        strategyId: String,
        target: String,
        enabled: Boolean,
    ): ResearchResult<StrategyPluginItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("target", target)
                    put("enabled", enabled)
                }
                val resp = apiClient.service().toggleStrategy(strategyId, body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: JsonObject(emptyMap())
                val existing = offlineStrategies.firstOrNull { it.strategyId == strategyId }
                StrategyPluginItem(
                    strategyId = strategyId,
                    version = existing?.version ?: "1.0.0",
                    hypothesisType = existing?.hypothesisType ?: "research",
                    researchOnly = true,
                    requiredData = existing?.requiredData ?: listOf("ohlcv_1h"),
                    approvedManifestPresent = existing?.approvedManifestPresent ?: false,
                    paperEnabled = o.bool("paper_enabled", false),
                    shadowEnabled = o.bool("shadow_enabled", false),
                    disabled = o.bool("disabled", false),
                )
            },
            offlineCall = {
                val idx = offlineStrategies.indexOfFirst { it.strategyId == strategyId }
                if (idx >= 0) {
                    val cur = offlineStrategies[idx]
                    val updated = when (target) {
                        "paper" -> cur.copy(paperEnabled = enabled, disabled = if (enabled) false else cur.disabled)
                        "shadow" -> cur.copy(shadowEnabled = enabled)
                        "disabled" -> cur.copy(disabled = enabled)
                        else -> cur
                    }
                    offlineStrategies[idx] = updated
                    updated
                } else {
                    StrategyPluginItem(strategyId, "1.0.0", "research", true, listOf("ohlcv_1h"), false, false, false, false)
                }
            },
        )

    // 7. Signal Diagnostics & Decay
    suspend fun loadSignalDiagnostics(
        isOnline: Boolean,
        symbolFilter: String?,
    ): ResearchResult<Pair<List<SignalDiagnosticItem>, List<ArbitrationClusterItem>>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val sResp = apiClient.service().getSignals()
                val aResp = apiClient.service().getSignalArbitration()
                if (!sResp.isSuccessful) error("HTTP ${sResp.code()}")
                val sArr = sResp.body()?.asObj()?.array("signals") ?: JsonArray(emptyList())
                val signals = sArr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    SignalDiagnosticItem(
                        signalId = o.str("signal_id", "sig"),
                        strategyId = o.str("strategy_id", "ts_momentum"),
                        symbol = o.str("symbol", "XAUUSD"),
                        action = o.str("action", "BUY"),
                        status = o.str("status", "ACTIVE"),
                        confidence = o.dbl("confidence", 0.5),
                        regime = o.str("regime", "STRONG_BULL_TREND"),
                        reason = o.str("reason", ""),
                        tsUtc = o.str("ts_utc", ""),
                    )
                }.filter { symbolFilter == null || symbolFilter == "ALL" || it.symbol == symbolFilter }
                val aArr = aResp.body()?.asObj()?.array("clusters") ?: JsonArray(emptyList())
                val clusters = aArr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    ArbitrationClusterItem(
                        clusterName = o.str("cluster", "USD_XAU_CLUSTER"),
                        winnerSignalId = o.strOrNull("winner_signal_id"),
                        suppressedCount = o.int("suppressed_count") ?: 0,
                        correlationPenalty = o.dbl("correlation_penalty", 0.0),
                        outcome = o.str("outcome", "ARBITRATED"),
                    )
                }
                signals to clusters
            },
            offlineCall = {
                val baseSignals = offlineEngine.getSampleSignals().mapIndexed { idx, s ->
                    val status = when (idx % 4) {
                        0 -> "ACTIVE"
                        1 -> "BLOCKED"
                        2 -> "INSUFFICIENT_DATA"
                        else -> "REJECTED"
                    }
                    SignalDiagnosticItem(
                        signalId = s.signalId,
                        strategyId = s.strategyId,
                        symbol = s.symbol,
                        action = s.direction,
                        status = status,
                        confidence = s.confidence,
                        regime = if (idx == 0) "STRONG_BULL_TREND" else "LOW_VOL_COMPRESSION",
                        reason = when (status) {
                            "ACTIVE" -> "Passed SignalArbitrator & RiskEngine"
                            "BLOCKED" -> "Correlated USD_XAU_CLUSTER cap reached"
                            "INSUFFICIENT_DATA" -> "Warmup bars < 50"
                            else -> "Regime NO_TRADE hysteresis"
                        },
                        tsUtc = s.tsUtc.toString(),
                    )
                } + listOf(
                    SignalDiagnosticItem("sig-fx-gbp-003", "donchian_breakout", "GBPUSD", "BUY", "INSUFFICIENT_DATA", 0.41, "LOW_VOL_COMPRESSION", "Warmup bars < 50", "2026-12-27T00:00:00Z"),
                    SignalDiagnosticItem("sig-fx-jpy-004", "stat_mean_reversion", "USDJPY", "SELL", "REJECTED", 0.38, "NO_TRADE", "NO_TRADE hysteresis active", "2026-12-27T00:00:00Z"),
                )
                val filtered = baseSignals.filter { symbolFilter == null || symbolFilter == "ALL" || it.symbol == symbolFilter }
                val clusters = listOf(
                    ArbitrationClusterItem("USD_XAU_CLUSTER", "sig-fx-xau-001", 1, 0.32, "TOP_CONFIDENCE_SELECTED"),
                    ArbitrationClusterItem("EUR_GBP_CLUSTER", "sig-fx-eur-002", 1, 0.25, "CORRELATION_SUPPRESSED"),
                )
                filtered to clusters
            },
        )

    // 8 & 9. Backtest Studio & Portfolio Backtester
    suspend fun loadBacktests(isOnline: Boolean): ResearchResult<List<BacktestRunItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getBacktests()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("backtests") ?: JsonArray(emptyList())
                arr.mapNotNull { el -> el.asObj()?.let { parseBacktestRun(it, DataFeedState.PAPER) } }
            },
            offlineCall = { offlineBacktests.toList() },
        )

    suspend fun runBacktest(
        isOnline: Boolean,
        strategyIds: List<String>,
        symbols: List<String>,
        timeframe: Timeframe,
        initialCapital: Double,
        spreadMult: Double,
        slippagePips: Double,
        delayBars: Int,
        includeSwap: Boolean,
        includeWeekendGaps: Boolean,
    ): ResearchResult<BacktestRunItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("strategy_ids", buildJsonArray { strategyIds.forEach { add(JsonPrimitive(it)) } })
                    put("symbols", buildJsonArray { symbols.forEach { add(JsonPrimitive(it)) } })
                    put("timeframe", timeframe.wireValue)
                    put("assumptions", buildJsonObject {
                        put("initial_capital", initialCapital)
                        put("spread_multiplier", spreadMult)
                        put("slippage_pips", slippagePips)
                        put("delay_bars", delayBars)
                        put("overnight_swap", includeSwap)
                        put("weekend_gaps", includeWeekendGaps)
                    })
                }
                val resp = apiClient.service().runBacktest(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                parseBacktestRun(resp.body()?.asObj() ?: error("Empty backtest"), DataFeedState.PAPER)
            },
            offlineCall = {
                val bt = buildDeterministicBacktest(
                    backtestId = "bt-fix-${offlineBacktests.size + 1}",
                    strategyIds = strategyIds,
                    symbols = symbols,
                    timeframe = timeframe,
                    initialCapital = initialCapital,
                    spreadMult = spreadMult,
                    slippagePips = slippagePips,
                    delayBars = delayBars,
                    includeSwap = includeSwap,
                    includeWeekendGaps = includeWeekendGaps,
                    engineBadge = if (strategyIds.size > 1 || symbols.size > 1) "EventDrivenSimulator (Portfolio)" else "EventDrivenSimulator",
                )
                offlineBacktests.add(0, bt)
                bt
            },
        )

    private fun buildDeterministicBacktest(
        backtestId: String,
        strategyIds: List<String>,
        symbols: List<String>,
        timeframe: Timeframe,
        initialCapital: Double,
        spreadMult: Double,
        slippagePips: Double,
        delayBars: Int,
        includeSwap: Boolean,
        includeWeekendGaps: Boolean,
        engineBadge: String,
    ): BacktestRunItem {
        val bars = offlineEngine.getBars(symbols.firstOrNull() ?: "XAUUSD", timeframe, count = 40)
        val curve = ArrayList<Double>(bars.size)
        var equity = initialCapital
        var peak = equity
        var maxDd = 0.0
        val costDragFactor = spreadMult * 12.0 + slippagePips * 18.0 + delayBars * 9.0 +
            (if (includeSwap) 14.0 else 0.0) + (if (includeWeekendGaps) 11.0 else 0.0)
        bars.forEachIndexed { idx, bar ->
            val stepRet = ((bar.close - bar.open) / bar.open) * 1.4 - (costDragFactor * 0.00001) +
                (if (idx % 3 == 0) 0.0018 else -0.0005)
            equity *= (1.0 + stepRet)
            if (equity > peak) peak = equity
            val dd = ((peak - equity) / peak) * 100.0
            if (dd > maxDd) maxDd = dd
            curve += (equity * 100.0).roundToInt() / 100.0
        }
        val netPnl = equity - initialCapital
        val totalReturnPct = (netPnl / initialCapital) * 100.0
        val comm = 185.0 * symbols.size
        val spreadDrag = 140.0 * spreadMult
        val slipDrag = 95.0 * slippagePips.coerceAtLeast(0.2)
        val swapDrag = if (includeSwap) 64.5 else 0.0
        val totalCost = comm + spreadDrag + slipDrag + swapDrag
        val attributions = symbols.mapIndexed { idx, sym ->
            val partGross = (netPnl + totalCost) / symbols.size
            val partComm = comm / symbols.size
            val partSpread = spreadDrag / symbols.size
            val partSlip = slipDrag / symbols.size
            val partSwap = swapDrag / symbols.size
            TradeCostAttributionItem(
                tradeId = "$backtestId-tr-${idx + 1}",
                symbol = sym,
                side = if (idx % 2 == 0) "BUY" else "SELL",
                grossPnlAcct = partGross,
                commissionAcct = partComm,
                spreadDragAcct = partSpread,
                slippageDragAcct = partSlip,
                swapDragAcct = partSwap,
                netPnlAcct = partGross - (partComm + partSpread + partSlip + partSwap),
            )
        }
        return BacktestRunItem(
            backtestId = backtestId,
            strategyIds = strategyIds,
            symbols = symbols,
            timeframe = timeframe.wireValue,
            engineBadge = engineBadge,
            initialCapital = initialCapital,
            metrics = BacktestMetrics(
                totalReturnPct = totalReturnPct,
                sharpeRatio = (1.65 - (spreadMult - 1.0) * 0.25 - delayBars * 0.12).coerceAtLeast(0.35),
                sortinoRatio = 2.18,
                maxDrawdownPct = maxDd.coerceAtLeast(2.4),
                profitFactor = 1.54,
                winRatePct = 55.0,
                tradesCount = 24 + symbols.size * 8,
                exposureTimePct = 38.4,
                netPnlAcct = netPnl,
                totalCommissionsAcct = comm,
                totalSpreadDragAcct = spreadDrag,
                totalSlippageDragAcct = slipDrag,
                totalSwapDragAcct = swapDrag,
                totalCostDragAcct = totalCost,
            ),
            equityCurve = curve,
            tradeAttributions = attributions,
            createdAtUtc = "2026-12-27T00:00:00Z",
            feedState = DataFeedState.FIXTURE,
        )
    }

    // 10. Optimization & Sweeps
    suspend fun runSweep(
        isOnline: Boolean,
        strategyId: String,
        symbol: String,
        sweepType: String,
        nTrials: Int,
    ): ResearchResult<SweepResult> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("name", "${symbol.lowercase(Locale.US)}_${sweepType}_sweep")
                    put("strategy_id", strategyId)
                    put("symbol", symbol)
                    put("sweep_type", sweepType)
                    put("n_trials", nTrials)
                }
                val resp = apiClient.service().runSweep(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: error("Empty sweep response")
                val trialsArr = o.array("trials") ?: JsonArray(emptyList())
                val trials = trialsArr.mapIndexedNotNull { idx, el ->
                    val t = el.asObj() ?: return@mapIndexedNotNull null
                    SweepTrialItem(
                        trialId = t.str("trial_id", "tr-${idx + 1}"),
                        trialNumber = t.int("trial_number") ?: (idx + 1),
                        status = t.str("status", "COMPLETED"),
                        objectiveValue = t["objective_value"]?.asPrim()?.doubleOrNull,
                        paramsSummary = t["params"]?.toString() ?: "{}",
                        failureReason = t.strOrNull("failure_reason"),
                    )
                }
                SweepResult(
                    experimentId = o.str("experiment_id", "exp-live"),
                    name = o.str("name", "${symbol}_${sweepType}"),
                    strategyId = strategyId,
                    symbol = symbol,
                    sweepType = sweepType,
                    totalTrials = o.int("total_trials") ?: trials.size,
                    completedTrials = o.int("completed_trials") ?: trials.count { it.status == "COMPLETED" },
                    failedTrials = o.int("failed_trials") ?: trials.count { it.status != "COMPLETED" },
                    bestParamsSummary = o["best_params"]?.toString() ?: "fast=10, slow=30",
                    trials = trials,
                )
            },
            offlineCall = {
                val safeN = nTrials.coerceIn(2, 20)
                val expId = "exp-fix-${offlineExperiments.size + 1}"
                val trials = (1..safeN).map { idx ->
                    when {
                        idx == 3 -> SweepTrialItem("tr-$idx", idx, "FAILED", null, "fast=25, slow=20", "ConstraintViolation: fast_period >= slow_period")
                        idx == safeN && safeN >= 4 -> SweepTrialItem("tr-$idx", idx, "TIMEOUT", null, "fast=3, slow=180", "SubprocessTimeout: exceeded 300s")
                        else -> SweepTrialItem("tr-$idx", idx, "COMPLETED", 1.35 + (idx % 4) * 0.19, "fast=${6 + idx}, slow=${20 + idx * 2}", null)
                    }
                }
                val completed = trials.count { it.status == "COMPLETED" }
                val failed = trials.size - completed
                offlineExperiments.add(
                    0,
                    ExperimentItem(
                        experimentId = expId,
                        name = "${symbol.lowercase(Locale.US)}_${sweepType}_sweep",
                        strategyId = strategyId,
                        objectiveMetric = "sharpe_ratio",
                        status = "COMPLETED",
                        mlflowRunId = "mlf-${sha256Hex(expId).take(12)}",
                        artifactPath = "data/experiments/$expId/artifacts",
                        createdAtUtc = "2026-12-27T00:00:00Z",
                    ),
                )
                offlineTrialsByExperiment[expId] = trials
                SweepResult(
                    experimentId = expId,
                    name = "${symbol.lowercase(Locale.US)}_${sweepType}_sweep",
                    strategyId = strategyId,
                    symbol = symbol,
                    sweepType = sweepType,
                    totalTrials = trials.size,
                    completedTrials = completed,
                    failedTrials = failed,
                    bestParamsSummary = trials.filter { it.objectiveValue != null }.maxByOrNull { it.objectiveValue ?: 0.0 }?.paramsSummary ?: "fast=10, slow=30",
                    trials = trials,
                )
            },
        )

    // 11, 12, 13. Validation (Walk-Forward, Purged CV, MC, Cost Stress, DSR/PBO)
    suspend fun runValidation(
        isOnline: Boolean,
        strategyId: String,
        symbol: String,
        timeframe: Timeframe,
    ): ResearchResult<ValidationResult> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("strategy_id", strategyId)
                    put("symbol", symbol)
                    put("timeframe", timeframe.wireValue)
                    put("wf_splits", 4)
                    put("n_mc_sims", 500)
                }
                val resp = apiClient.service().validateBacktest(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                parseValidationResult(resp.body()?.asObj() ?: error("Empty validation"), strategyId, symbol, timeframe, DataFeedState.PAPER)
            },
            offlineCall = {
                buildOfflineValidation(strategyId, symbol, timeframe)
            },
        )

    suspend fun loadHoldouts(isOnline: Boolean): ResearchResult<List<HoldoutLockItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getHoldouts()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("holdouts") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    HoldoutLockItem(
                        lockId = o.str("lock_id", "lock-1"),
                        datasetId = o.str("dataset_id", "ds-xauusd-1h"),
                        symbol = o.str("symbol", "XAUUSD"),
                        timeframe = o.str("timeframe", "1h"),
                        holdoutRange = "${o.str("holdout_start_utc", "")} -> ${o.str("holdout_end_utc", "")}",
                        sliceSha256 = o.str("slice_sha256", sha256Hex("holdout")),
                        accessCount = o.int("access_count") ?: 0,
                        locked = o.bool("locked", true),
                    )
                }
            },
            offlineCall = { offlineHoldouts() },
        )

    private fun offlineHoldouts(): List<HoldoutLockItem> = listOf(
        HoldoutLockItem("lock-xau-1h", "ds-xauusd-1h", "XAUUSD", "1h", "2026-10-01 -> 2026-12-27", sha256Hex("holdout-xau-1h"), 0, true),
        HoldoutLockItem("lock-eur-1h", "ds-eurusd-1h", "EURUSD", "1h", "2026-10-01 -> 2026-12-27", sha256Hex("holdout-eur-1h"), 1, true),
    )

    private fun buildOfflineValidation(
        strategyId: String,
        symbol: String,
        timeframe: Timeframe,
    ): ValidationResult {
        val folds = listOf(
            WalkForwardFoldItem(1, "2026-01..2026-03", "2026-04", 3.4, 1.52, 2.8, 16),
            WalkForwardFoldItem(2, "2026-02..2026-05", "2026-06", 4.1, 1.78, 2.3, 19),
            WalkForwardFoldItem(3, "2026-04..2026-07", "2026-08", -0.8, -0.32, 4.9, 14),
            WalkForwardFoldItem(4, "2026-06..2026-09", "2026-10", 5.2, 1.96, 2.1, 21),
        )
        return ValidationResult(
            strategyId = strategyId,
            symbol = symbol,
            timeframe = timeframe.wireValue,
            positiveFolds = 3,
            totalFolds = 4,
            stitchedReturnPct = 12.1,
            stitchedSharpe = 1.62,
            stitchedMaxDdPct = 4.9,
            stitchedProfitFactor = 1.58,
            wfFolds = folds,
            cvNFolds = 5,
            purgeBars = 12,
            embargoBars = 6,
            meanOosSharpe = 1.48,
            meanOosReturnPct = 2.95,
            mcSimulations = 500,
            mcP05ReturnPct = 1.8,
            mcP50ReturnPct = 11.4,
            mcP95ReturnPct = 22.7,
            mcP05MaxDdPct = 2.6,
            mcP50MaxDdPct = 5.1,
            mcP95MaxDdPct = 9.4,
            probabilityOfLossPct = 3.2,
            bootstrapCiLowPct = 4.5,
            bootstrapCiHighPct = 18.2,
            costStressRows = listOf(
                CostStressRow("1.5x", 9.6, 1.39, true),
                CostStressRow("2.0x", 7.1, 1.12, true),
                CostStressRow("3.0x", 2.4, 0.54, false),
            ),
            survives2x = true,
            survives3x = false,
            dsr = 0.91,
            pbo = 0.14,
            sharpe = 1.62,
            tailRatio = 1.28,
            plateauRatio = 0.84,
            isPlateauStable = true,
            feedState = DataFeedState.FIXTURE,
        )
    }

    // 14. Experiment Tracker
    suspend fun loadExperiments(isOnline: Boolean): ResearchResult<List<ExperimentItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getExperiments()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("experiments") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    val expId = o.str("experiment_id", "exp")
                    ExperimentItem(
                        experimentId = expId,
                        name = o.str("name", expId),
                        strategyId = o.str("strategy_id", "ts_momentum"),
                        objectiveMetric = o.str("objective_metric", "sharpe_ratio"),
                        status = o.str("status", "COMPLETED"),
                        mlflowRunId = o.str("mlflow_run_id", "mlf-${sha256Hex(expId).take(12)}"),
                        artifactPath = o.str("artifact_path", "data/experiments/$expId"),
                        createdAtUtc = o.str("created_at_utc", ""),
                    )
                }
            },
            offlineCall = { offlineExperiments.toList() },
        )

    suspend fun loadExperimentTrials(
        isOnline: Boolean,
        experimentId: String,
    ): ResearchResult<List<SweepTrialItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getExperimentTrials(experimentId)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("trials") ?: JsonArray(emptyList())
                arr.mapIndexedNotNull { idx, el ->
                    val t = el.asObj() ?: return@mapIndexedNotNull null
                    SweepTrialItem(
                        trialId = t.str("trial_id", "tr-$idx"),
                        trialNumber = t.int("trial_number") ?: (idx + 1),
                        status = t.str("status", "COMPLETED"),
                        objectiveValue = t.obj("metrics")?.get("sharpe_ratio")?.asPrim()?.doubleOrNull,
                        paramsSummary = t["params"]?.toString() ?: "{}",
                        failureReason = t.strOrNull("failure_reason"),
                    )
                }
            },
            offlineCall = { offlineTrialsByExperiment[experimentId].orEmpty() },
        )

    // 15. 6-Layer Self-Improvement Engine
    suspend fun loadSelfImprovementCycles(isOnline: Boolean): ResearchResult<List<SelfImprovementCycleItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getSelfImprovementCycles()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("cycles") ?: JsonArray(emptyList())
                arr.mapNotNull { el -> el.asObj()?.let { parseSelfImprovementCycle(it) } }
            },
            offlineCall = { offlineSelfImprovementCycles.toList() },
        )

    suspend fun runSelfImprovement(
        isOnline: Boolean,
        strategyId: String,
        symbol: String,
        minTradesForDiagnosis: Int,
    ): ResearchResult<SelfImprovementCycleItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("strategy_id", strategyId)
                    put("symbol", symbol)
                    put("min_trades_for_diagnosis", minTradesForDiagnosis)
                }
                val resp = apiClient.service().runSelfImprovement(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                parseSelfImprovementCycle(resp.body()?.asObj() ?: error("Empty cycle"))
            },
            offlineCall = {
                val observed = if (minTradesForDiagnosis > 42) 24 else 42
                val outcome = when {
                    minTradesForDiagnosis < 30 || observed < minTradesForDiagnosis -> "INSUFFICIENT_SAMPLE"
                    strategyId == "liquidity_sweep_structure" -> "CHALLENGER_PENDING_APPROVAL"
                    else -> "NO_IMPROVEMENT_JUSTIFIED"
                }
                val cycle = SelfImprovementCycleItem(
                    cycleId = "si-fix-${offlineSelfImprovementCycles.size + 1}",
                    strategyId = strategyId,
                    symbol = symbol,
                    minTradesForDiagnosis = minTradesForDiagnosis.coerceAtLeast(30),
                    observedTrades = observed,
                    outcome = outcome,
                    diagnosisSummary = when (outcome) {
                        "INSUFFICIENT_SAMPLE" -> "Blocked by N >= 30 statistical sample guard (observed=$observed)."
                        "CHALLENGER_PENDING_APPROVAL" -> "Proposed challenger entered PENDING_APPROVAL; ADMIN sign-off required."
                        else -> "No statistically significant OOS improvement over baseline; production untouched."
                    },
                    proposedVersionId = if (outcome == "CHALLENGER_PENDING_APPROVAL") "ver-lss-103" else null,
                    createdAtUtc = "2026-12-27T00:00:00Z",
                )
                offlineSelfImprovementCycles.add(0, cycle)
                cycle
            },
        )

    // 16. Shadow Trading Monitor
    suspend fun loadShadowData(
        isOnline: Boolean,
    ): ResearchResult<Pair<List<ShadowEvaluationItem>, List<ShadowPositionItem>>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val eResp = apiClient.service().getShadowEvaluations()
                val pResp = apiClient.service().getShadowPositions()
                if (!eResp.isSuccessful || !pResp.isSuccessful) error("HTTP error loading shadow")
                val evals = (eResp.body()?.asObj()?.array("evaluations") ?: JsonArray(emptyList())).mapNotNull { el ->
                    el.asObj()?.let { parseShadowEvaluation(it) }
                }
                val pos = (pResp.body()?.asObj()?.array("positions") ?: JsonArray(emptyList())).mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    ShadowPositionItem(
                        positionId = o.str("position_id", "pos"),
                        versionId = o.str("version_id", ""),
                        symbol = o.str("symbol", "XAUUSD"),
                        side = o.str("side", "BUY"),
                        lots = o.dbl("lots", 0.1),
                        entryPrice = o.dbl("entry_price", 0.0),
                        markPrice = o.dbl("mark_price", 0.0),
                        unrealizedPnlAcct = o.dbl("unrealized_pnl_acct", 0.0),
                    )
                }
                evals to pos
            },
            offlineCall = { offlineShadowEvaluations.toList() to offlineShadowPositions.toList() },
        )

    suspend fun stepShadow(
        isOnline: Boolean,
        strategyId: String,
        versionId: String,
    ): ResearchResult<ShadowEvaluationItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("strategy_id", strategyId)
                    put("version_id", versionId)
                }
                val resp = apiClient.service().stepShadow(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val rootObj = resp.body()?.asObj()
                val evObj = rootObj?.obj("evaluation") ?: rootObj ?: error("Empty shadow evaluation")
                parseShadowEvaluation(evObj)
            },
            offlineCall = {
                val ev = ShadowEvaluationItem(
                    evaluationId = "sh-ev-${offlineShadowEvaluations.size + 1}",
                    strategyId = strategyId,
                    versionId = versionId,
                    tradesCount = 22 + offlineShadowEvaluations.size * 3,
                    netPnlAcct = 1640.25 + offlineShadowEvaluations.size * 120.0,
                    sharpeRatio = 1.71,
                    maxDrawdownPct = 3.45,
                    recommendation = "READY_FOR_APPROVAL_REVIEW",
                    tsUtc = "2026-12-27T00:05:00Z",
                )
                offlineShadowEvaluations.add(0, ev)
                ev
            },
        )

    // 17 & 18. Strategy Registry & Champion-Challenger
    suspend fun loadRegistryVersions(isOnline: Boolean): ResearchResult<List<RegistryVersionItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getRegistryVersions()
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                parseRegistryVersions(resp.body()?.asObj())
            },
            offlineCall = { offlineRegistryVersions.toList() },
        )

    suspend fun createRegistryVersion(
        isOnline: Boolean,
        strategyId: String,
        version: String,
    ): ResearchResult<RegistryVersionItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("strategy_id", strategyId)
                    put("version", version)
                }
                val resp = apiClient.service().createRegistryVersion(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val vObj = resp.body()?.asObj()?.obj("version") ?: error("Empty version")
                parseRegistryVersion(vObj)
            },
            offlineCall = {
                val vid = "ver-${strategyId.take(4)}-${offlineRegistryVersions.size + 1}"
                val item = RegistryVersionItem(
                    versionId = vid,
                    strategyId = strategyId,
                    version = version,
                    state = RegistryState.DRAFT,
                    configSha256 = sha256Hex("$vid:$strategyId:$version"),
                    sharpe = 1.45,
                    maxDrawdownPct = 4.8,
                    createdAtUtc = "2026-12-27T00:00:00Z",
                )
                offlineRegistryVersions.add(0, item)
                offlineApprovalsByVersion[vid] = mutableListOf(
                    RegistryApprovalItem(
                        approvalId = "apr-$vid-1",
                        versionId = vid,
                        fromState = "NONE",
                        toState = RegistryState.DRAFT.wireValue,
                        actor = "offline_operator",
                        actorRole = "RESEARCHER",
                        rationale = "Created version in standalone fixture mode",
                        tsUtc = "2026-12-27T00:00:00Z",
                    ),
                )
                item
            },
        )

    suspend fun transitionRegistryVersion(
        isOnline: Boolean,
        versionId: String,
        targetState: RegistryState,
        rationale: String,
    ): ResearchResult<RegistryVersionItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("target_state", targetState.wireValue)
                    put("rationale", rationale)
                }
                val resp = apiClient.service().transitionRegistryVersion(versionId, body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val vObj = resp.body()?.asObj()?.obj("version") ?: error("Empty version")
                parseRegistryVersion(vObj)
            },
            offlineCall = {
                val idx = offlineRegistryVersions.indexOfFirst { it.versionId == versionId }
                val cur = if (idx >= 0) offlineRegistryVersions[idx] else offlineRegistryVersions.first()
                val updated = cur.copy(state = targetState)
                if (idx >= 0) offlineRegistryVersions[idx] = updated
                val approvals = offlineApprovalsByVersion.getOrPut(updated.versionId) { mutableListOf() }
                approvals.add(
                    0,
                    RegistryApprovalItem(
                        approvalId = "apr-${updated.versionId}-${approvals.size + 1}",
                        versionId = updated.versionId,
                        fromState = cur.state.wireValue,
                        toState = targetState.wireValue,
                        actor = "offline_admin",
                        actorRole = "ADMIN",
                        rationale = rationale.ifBlank { "State transition" },
                        tsUtc = "2026-12-27T00:10:00Z",
                    ),
                )
                updated
            },
        )

    suspend fun rollbackRegistryVersion(
        isOnline: Boolean,
        versionId: String,
        rationale: String,
    ): ResearchResult<RegistryVersionItem> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("rationale", rationale)
                }
                val resp = apiClient.service().rollbackRegistryVersion(versionId, body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val vObj = resp.body()?.asObj()?.obj("version") ?: error("Empty version")
                parseRegistryVersion(vObj)
            },
            offlineCall = {
                val idx = offlineRegistryVersions.indexOfFirst { it.versionId == versionId }
                val cur = if (idx >= 0) offlineRegistryVersions[idx] else offlineRegistryVersions.first()
                val updated = cur.copy(state = RegistryState.APPROVED)
                if (idx >= 0) offlineRegistryVersions[idx] = updated
                val approvals = offlineApprovalsByVersion.getOrPut(updated.versionId) { mutableListOf() }
                approvals.add(
                    0,
                    RegistryApprovalItem(
                        approvalId = "apr-${updated.versionId}-${approvals.size + 1}",
                        versionId = updated.versionId,
                        fromState = cur.state.wireValue,
                        toState = RegistryState.APPROVED.wireValue,
                        actor = "offline_admin",
                        actorRole = "ADMIN",
                        rationale = rationale.ifBlank { "Safe rollback to prior APPROVED version" },
                        tsUtc = "2026-12-27T00:15:00Z",
                    ),
                )
                updated
            },
        )

    suspend fun loadRegistryApprovals(
        isOnline: Boolean,
        versionId: String,
    ): ResearchResult<List<RegistryApprovalItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getRegistryApprovals(versionId)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("approvals") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    RegistryApprovalItem(
                        approvalId = o.str("approval_id", "apr"),
                        versionId = o.str("version_id", versionId),
                        fromState = o.str("from_state", ""),
                        toState = o.str("to_state", ""),
                        actor = o.str("actor", "system"),
                        actorRole = o.str("actor_role", "ADMIN"),
                        rationale = o.str("rationale", ""),
                        tsUtc = o.str("ts_utc", ""),
                    )
                }
            },
            offlineCall = { offlineApprovalsByVersion[versionId].orEmpty() },
        )

    // 19. AI Research & Prompt Lab
    suspend fun loadAgentLab(
        isOnline: Boolean,
    ): ResearchResult<Pair<AgentGatewayStatus, List<AgentRunItem>>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val sResp = apiClient.service().getAgentStatus()
                val rResp = apiClient.service().getAgentRuns()
                if (!rResp.isSuccessful) error("HTTP ${rResp.code()}")
                val sObj = sResp.body()?.asObj()
                val gw = AgentGatewayStatus(
                    mode = sObj?.str("provider_mode", "LIVE_GATEWAY") ?: "LIVE_GATEWAY",
                    activeAgents = sObj?.int("agent_count") ?: 17,
                    budgetRemainingPct = sObj?.dbl("budget_remaining_pct", 92.0) ?: 92.0,
                    advisoryOnly = true,
                )
                val arr = rResp.body()?.asObj()?.array("runs") ?: JsonArray(emptyList())
                val runs = arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    AgentRunItem(
                        runId = o.str("run_id", "run"),
                        agentId = o.str("agent_id", "macro_analyst"),
                        symbol = o.str("symbol", "XAUUSD"),
                        promptVersion = o.str("prompt_version", "v3.2.0"),
                        providerMode = o.str("provider_mode", "GATEWAY"),
                        uncertainty = o.dbl("uncertainty", 0.25),
                        summary = o.str("summary", ""),
                        createdAtUtc = o.str("created_at_utc", ""),
                    )
                }
                gw to runs
            },
            offlineCall = {
                AgentGatewayStatus("STANDALONE_FIXTURE_ADVISORY", 17, 100.0, true) to offlineAgentRuns.toList()
            },
        )

    suspend fun runAgents(
        isOnline: Boolean,
        symbol: String,
        timeframe: Timeframe,
    ): ResearchResult<List<AgentRunItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("symbol", symbol)
                    put("timeframe", timeframe.wireValue)
                }
                val resp = apiClient.service().runAgents(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val runsResp = apiClient.service().getAgentRuns()
                val arr = runsResp.body()?.asObj()?.array("runs") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    AgentRunItem(
                        runId = o.str("run_id", "run"),
                        agentId = o.str("agent_id", "macro_analyst"),
                        symbol = o.str("symbol", symbol),
                        promptVersion = o.str("prompt_version", "v3.2.0"),
                        providerMode = o.str("provider_mode", "GATEWAY"),
                        uncertainty = o.dbl("uncertainty", 0.22),
                        summary = o.str("summary", ""),
                        createdAtUtc = o.str("created_at_utc", ""),
                    )
                }
            },
            offlineCall = {
                val newRunId = "agent-run-${offlineAgentRuns.size + 1}"
                val newRun = AgentRunItem(
                    runId = newRunId,
                    agentId = "17_agent_consensus",
                    symbol = symbol,
                    promptVersion = "v3.2.0",
                    providerMode = "FIXTURE_ADVISORY",
                    uncertainty = 0.21,
                    summary = "Advisory ($symbol ${timeframe.wireValue}): 17-agent structured consensus complete; zero order authority.",
                    createdAtUtc = "2026-12-27T00:20:00Z",
                )
                offlineAgentRuns.add(0, newRun)
                offlineEvidenceByRun[newRunId] = listOf(
                    AgentEvidenceItem("ev-${newRunId}-1", newRunId, "indicator_snapshot", sha256Hex(newRunId), "[e1] Zero-lookahead TA snapshot for $symbol ${timeframe.wireValue}"),
                )
                offlineAgentRuns.toList()
            },
        )

    suspend fun loadAgentEvidence(
        isOnline: Boolean,
        runId: String,
    ): ResearchResult<List<AgentEvidenceItem>> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().getAgentRunEvidence(runId)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val arr = resp.body()?.asObj()?.array("evidence") ?: JsonArray(emptyList())
                arr.mapNotNull { el ->
                    val o = el.asObj() ?: return@mapNotNull null
                    AgentEvidenceItem(
                        evidenceId = o.str("evidence_id", "ev"),
                        runId = o.str("run_id", runId),
                        sourceType = o.str("source_type", "data"),
                        contentSha256 = o.str("content_sha256", sha256Hex(runId)),
                        excerpt = o.str("excerpt", ""),
                    )
                }
            },
            offlineCall = { offlineEvidenceByRun[runId].orEmpty() },
        )

    // 21. Research & Validation Reports Export
    suspend fun generateReport(
        isOnline: Boolean,
        title: String,
        includeBacktests: Boolean,
        includeRegistry: Boolean,
    ): ResearchResult<ReportSummaryResult> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val body = buildJsonObject {
                    put("title", title)
                    put("include_backtests", includeBacktests)
                    put("include_registry", includeRegistry)
                }
                val resp = apiClient.service().generateReport(body)
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                val o = resp.body()?.asObj() ?: error("Empty report")
                ReportSummaryResult(
                    title = o.str("title", title),
                    generatedAtUtc = o.str("generated_at_utc", Instant.now().toString()),
                    operatingMode = o.str("operating_mode", "PAPER"),
                    backtestsCount = o.int("backtests_count") ?: 0,
                    registryVersionsCount = o.int("registry_versions_count") ?: 0,
                    selfImprovementCyclesCount = o.int("self_improvement_cycles_count") ?: 0,
                    summaryText = o.toString(),
                )
            },
            offlineCall = {
                val btCount = if (includeBacktests) offlineBacktests.size else 0
                val regCount = if (includeRegistry) offlineRegistryVersions.size else 0
                ReportSummaryResult(
                    title = title,
                    generatedAtUtc = "2026-12-27T00:00:00Z",
                    operatingMode = "SIGNAL_ONLY (FIXTURE)",
                    backtestsCount = btCount,
                    registryVersionsCount = regCount,
                    selfImprovementCyclesCount = offlineSelfImprovementCycles.size,
                    summaryText = "Title: $title | Backtests: $btCount | Registry Versions: $regCount | Self-Improvement Cycles: ${offlineSelfImprovementCycles.size}",
                )
            },
        )

    suspend fun exportReport(
        isOnline: Boolean,
        format: String,
        title: String,
    ): ResearchResult<String> =
        callWithFallback(
            isOnline = isOnline,
            onlineCall = {
                val resp = apiClient.service().exportReport(format.lowercase(Locale.US))
                if (!resp.isSuccessful) error("HTTP ${resp.code()}")
                resp.body()?.string() ?: error("Empty export body")
            },
            offlineCall = {
                buildOfflineReportExport(format.lowercase(Locale.US), title)
            },
        )

    fun buildOfflineReportExport(format: String, title: String): String = when (format.lowercase(Locale.US)) {
        "csv" -> buildString {
            appendLine("section,key,value")
            appendLine("report,title,\"$title\"")
            appendLine("report,feed_state,FIXTURE")
            appendLine("report,backtests_count,${offlineBacktests.size}")
            appendLine("report,registry_versions_count,${offlineRegistryVersions.size}")
            offlineBacktests.forEach { bt ->
                appendLine("backtest,${bt.backtestId},${bt.strategyIds.joinToString("+")}:${"%.2f".format(Locale.US, bt.metrics.netPnlAcct)}")
            }
        }
        "json" -> buildJsonObject {
            put("title", title)
            put("feed_state", DataFeedState.FIXTURE.name)
            put("backtests_count", offlineBacktests.size)
            put("registry_versions_count", offlineRegistryVersions.size)
            put("self_improvement_cycles_count", offlineSelfImprovementCycles.size)
        }.toString()
        "html" -> """
            <!DOCTYPE html>
            <html><head><meta charset="utf-8"><title>$title</title></head>
            <body>
            <h1>$title</h1>
            <p>Feed State: FIXTURE (Standalone)</p>
            <p>Backtests: ${offlineBacktests.size} | Registry Versions: ${offlineRegistryVersions.size}</p>
            </body></html>
        """.trimIndent()
        else -> buildPdf14Report(
            title = title,
            lines = listOf(
                "Feed State: FIXTURE (Standalone)",
                "Backtests: ${offlineBacktests.size}",
                "Registry Versions: ${offlineRegistryVersions.size}",
                "Self-Improvement Cycles: ${offlineSelfImprovementCycles.size}",
            ),
        )
    }

    private fun buildPdf14Report(title: String, lines: List<String>): String {
        val textOps = buildString {
            append("BT\n/F1 12 Tf\n50 760 Td\n(${escapePdfText(title)}) Tj\n")
            lines.forEach { line ->
                append("0 -18 Td\n(${escapePdfText(line)}) Tj\n")
            }
            append("ET")
        }
        return buildString {
            append("%PDF-1.4\n")
            append("1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n")
            append("2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n")
            append("3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n")
            append("4 0 obj << /Length ${textOps.length} >> stream\n$textOps\nendstream endobj\n")
            append("5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n")
            append("xref\n0 6\n0000000000 65535 f \ntrailer << /Size 6 /Root 1 0 R >>\nstartxref\n0\n%%EOF")
        }
    }

    private fun escapePdfText(raw: String): String =
        raw.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    // Parsing helpers
    private fun parseRegistryVersions(root: JsonObject?): List<RegistryVersionItem> {
        val arr = root?.array("versions") ?: return emptyList()
        return arr.mapNotNull { el -> el.asObj()?.let { parseRegistryVersion(it) } }
    }

    private fun parseRegistryVersion(o: JsonObject): RegistryVersionItem {
        val vm = o.obj("validation_metrics")
        return RegistryVersionItem(
            versionId = o.str("version_id", "ver-unknown"),
            strategyId = o.str("strategy_id", "ts_momentum"),
            version = o.str("version", "1.0.0"),
            state = RegistryState.fromWire(o.str("state", "RESEARCH_ONLY")),
            configSha256 = o.str("config_sha256", sha256Hex(o.str("version_id", "ver"))),
            sharpe = vm?.dbl("sharpe", o.dbl("sharpe", 1.2)) ?: o.dbl("sharpe", 1.2),
            maxDrawdownPct = vm?.dbl("max_drawdown_pct", o.dbl("max_drawdown_pct", 5.0)) ?: o.dbl("max_drawdown_pct", 5.0),
            createdAtUtc = o.str("created_at_utc", ""),
        )
    }

    private fun parseBacktestRun(o: JsonObject, feedState: DataFeedState): BacktestRunItem {
        val m = o.obj("metrics") ?: o
        val eqArr = (o.array("equity_curve") ?: JsonArray(emptyList())).mapNotNull { el ->
            el.asPrim()?.doubleOrNull ?: el.asObj()?.get("equity")?.asPrim()?.doubleOrNull
        }
        val strategies = (o.array("strategy_ids") ?: JsonArray(emptyList())).mapNotNull {
            it.asPrim()?.contentOrNullCompat()
        }.ifEmpty { listOf(o.str("strategy_id", "ts_momentum")) }
        val symbols = (o.array("symbols") ?: JsonArray(emptyList())).mapNotNull {
            it.asPrim()?.contentOrNullCompat()
        }.ifEmpty { listOf(o.str("symbol", "XAUUSD")) }
        val comm = m.dbl("total_commissions_acct", 180.0)
        val spread = m.dbl("total_spread_drag_acct", 140.0)
        val slip = m.dbl("total_slippage_drag_acct", 85.0)
        val swap = m.dbl("total_swap_drag_acct", 45.0)
        val totalCost = m.dbl("total_cost_drag_acct", comm + spread + slip + swap)
        return BacktestRunItem(
            backtestId = o.str("backtest_id", "bt-1"),
            strategyIds = strategies,
            symbols = symbols,
            timeframe = o.str("timeframe", "1h"),
            engineBadge = o.str("engine", "EventDrivenSimulator"),
            initialCapital = m.dbl("initial_capital", 100_000.0),
            metrics = BacktestMetrics(
                totalReturnPct = m.dbl("total_return_pct", 0.0),
                sharpeRatio = m.dbl("sharpe_ratio", 0.0),
                sortinoRatio = m.dbl("sortino_ratio", 0.0),
                maxDrawdownPct = m.dbl("max_drawdown_pct", 0.0),
                profitFactor = m.dbl("profit_factor", 1.0),
                winRatePct = m.dbl("win_rate_pct", 50.0),
                tradesCount = m.int("trades_count") ?: 0,
                exposureTimePct = m.dbl("exposure_time_pct", 30.0),
                netPnlAcct = m.dbl("net_pnl_acct", 0.0),
                totalCommissionsAcct = comm,
                totalSpreadDragAcct = spread,
                totalSlippageDragAcct = slip,
                totalSwapDragAcct = swap,
                totalCostDragAcct = totalCost,
            ),
            equityCurve = eqArr.ifEmpty { listOf(100_000.0, 101_200.0, 102_500.0) },
            tradeAttributions = emptyList(),
            createdAtUtc = o.str("created_at_utc", ""),
            feedState = feedState,
        )
    }

    private fun parseValidationResult(
        o: JsonObject,
        strategyId: String,
        symbol: String,
        timeframe: Timeframe,
        feedState: DataFeedState,
    ): ValidationResult {
        val wf = o.obj("walk_forward") ?: o
        val cv = o.obj("purged_cv") ?: o
        val mc = o.obj("monte_carlo") ?: o
        val bb = o.obj("block_bootstrap") ?: mc
        val cs = o.obj("cost_stress") ?: o
        val ps = o.obj("parameter_stability") ?: o
        val ov = o.obj("overfitting") ?: o
        val folds = (wf.array("folds") ?: JsonArray(emptyList())).mapIndexedNotNull { idx, el ->
            val f = el.asObj() ?: return@mapIndexedNotNull null
            WalkForwardFoldItem(
                foldIndex = f.int("fold") ?: (idx + 1),
                trainRange = f.str("train", "train-$idx"),
                testRange = f.str("test", "test-$idx"),
                oosReturnPct = f.dbl("oos_return_pct", 0.0),
                oosSharpe = f.dbl("oos_sharpe", 0.0),
                oosMaxDdPct = f.dbl("oos_max_dd_pct", 0.0),
                trades = f.int("trades") ?: 0,
            )
        }
        val survives2x = cs.bool("survives_2x", true)
        val survives3x = cs.bool("survives_3x", false)
        return ValidationResult(
            strategyId = strategyId,
            symbol = symbol,
            timeframe = timeframe.wireValue,
            positiveFolds = wf.int("positive_folds") ?: folds.count { it.oosReturnPct > 0 },
            totalFolds = wf.int("total_folds") ?: folds.size.coerceAtLeast(1),
            stitchedReturnPct = wf.dbl("stitched_return_pct", 8.5),
            stitchedSharpe = wf.dbl("stitched_sharpe", 1.45),
            stitchedMaxDdPct = wf.dbl("stitched_max_dd_pct", 5.2),
            stitchedProfitFactor = wf.dbl("stitched_profit_factor", 1.42),
            wfFolds = folds,
            cvNFolds = cv.int("n_folds") ?: 5,
            purgeBars = cv.int("purge_bars") ?: 12,
            embargoBars = cv.int("embargo_bars") ?: 6,
            meanOosSharpe = cv.dbl("mean_oos_sharpe", 1.38),
            meanOosReturnPct = cv.dbl("mean_oos_return_pct", 2.4),
            mcSimulations = mc.int("simulations") ?: 200,
            mcP05ReturnPct = mc.dbl("p05_return_pct", 1.2),
            mcP50ReturnPct = mc.dbl("p50_return_pct", 8.4),
            mcP95ReturnPct = mc.dbl("p95_return_pct", 17.5),
            mcP05MaxDdPct = mc.dbl("p05_max_dd_pct", 2.4),
            mcP50MaxDdPct = mc.dbl("p50_max_dd_pct", 5.2),
            mcP95MaxDdPct = mc.dbl("p95_max_dd_pct", 9.8),
            probabilityOfLossPct = mc.dbl("probability_of_loss_pct", 4.5),
            bootstrapCiLowPct = bb.dbl("ci_low_pct", bb.dbl("bootstrap_ci_low_pct", 3.1)),
            bootstrapCiHighPct = bb.dbl("ci_high_pct", bb.dbl("bootstrap_ci_high_pct", 14.8)),
            costStressRows = listOf(
                CostStressRow("1.5x", cs.dbl("return_1_5x", 7.2), cs.dbl("sharpe_1_5x", 1.28), true),
                CostStressRow("2.0x", cs.dbl("return_2_0x", 5.4), cs.dbl("sharpe_2_0x", 1.05), survives2x),
                CostStressRow("3.0x", cs.dbl("return_3_0x", 1.9), cs.dbl("sharpe_3_0x", 0.42), survives3x),
            ),
            survives2x = survives2x,
            survives3x = survives3x,
            dsr = ov.dbl("dsr", 0.88),
            pbo = ov.dbl("pbo", 0.16),
            sharpe = ov.dbl("sharpe", 1.45),
            tailRatio = ov.dbl("tail_ratio", 1.22),
            plateauRatio = ps.dbl("plateau_ratio", ov.dbl("plateau_ratio", 0.81)),
            isPlateauStable = ps.bool("is_stable", ov.bool("is_stable", true)),
            feedState = feedState,
        )
    }

    private fun parseSelfImprovementCycle(o: JsonObject): SelfImprovementCycleItem =
        SelfImprovementCycleItem(
            cycleId = o.str("cycle_id", "si-1"),
            strategyId = o.str("strategy_id", "ma_trend_following"),
            symbol = o.str("symbol", "XAUUSD"),
            minTradesForDiagnosis = o.int("min_trades_for_diagnosis") ?: 30,
            observedTrades = o.int("observed_trades") ?: 30,
            outcome = o.str("outcome", "NO_IMPROVEMENT_JUSTIFIED"),
            diagnosisSummary = o.str("diagnosis_summary", o.str("summary", "Cycle completed")),
            proposedVersionId = o.strOrNull("proposed_version_id"),
            createdAtUtc = o.str("created_at_utc", ""),
        )

    private fun parseShadowEvaluation(o: JsonObject): ShadowEvaluationItem =
        ShadowEvaluationItem(
            evaluationId = o.str("evaluation_id", "sh-ev"),
            strategyId = o.str("strategy_id", "ts_momentum"),
            versionId = o.str("version_id", "ver-1"),
            tradesCount = o.int("trades_count") ?: 0,
            netPnlAcct = o.dbl("net_pnl_acct", 0.0),
            sharpeRatio = o.dbl("sharpe_ratio", 0.0),
            maxDrawdownPct = o.dbl("max_drawdown_pct", 0.0),
            recommendation = o.str("recommendation", "CONTINUE_SHADOW"),
            tsUtc = o.str("ts_utc", ""),
        )

    companion object {
        fun sha256Hex(input: String): String {
            val digest = MessageDigest.getInstance("SHA-256").digest(input.toByteArray(Charsets.UTF_8))
            return digest.joinToString("") { "%02x".format(it) }
        }

        private fun computeRsi(closes: List<Double>, period: Int): Double {
            if (closes.size <= period) return 50.0
            var gains = 0.0
            var losses = 0.0
            for (i in closes.size - period until closes.size) {
                val diff = closes[i] - closes[i - 1]
                if (diff >= 0) gains += diff else losses += abs(diff)
            }
            if (losses < 1e-9) return 75.0
            val rs = gains / losses
            return 100.0 - (100.0 / (1.0 + rs))
        }

        private fun stdDev(values: List<Double>): Double {
            if (values.isEmpty()) return 0.0
            val mean = values.average()
            val variance = values.sumOf { (it - mean) * (it - mean) } / values.size
            return sqrt(variance)
        }
    }
}

private fun JsonElement.asObj(): JsonObject? = this as? JsonObject

private fun JsonElement.asPrim(): JsonPrimitive? = this as? JsonPrimitive

private fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject

private fun JsonObject.str(key: String, default: String): String =
    (this[key] as? JsonPrimitive)?.contentOrNullCompat() ?: default

private fun JsonObject.strOrNull(key: String): String? =
    (this[key] as? JsonPrimitive)?.contentOrNullCompat()

private fun JsonObject.int(key: String): Int? =
    (this[key] as? JsonPrimitive)?.intOrNull

private fun JsonObject.dbl(key: String, default: Double): Double =
    (this[key] as? JsonPrimitive)?.doubleOrNull ?: default

private fun JsonObject.bool(key: String, default: Boolean): Boolean =
    (this[key] as? JsonPrimitive)?.booleanOrNull ?: default

private fun JsonObject.array(key: String): JsonArray? =
    this[key] as? JsonArray

private fun JsonPrimitive.contentOrNullCompat(): String? =
    if (isString) content else content.takeIf { it != "null" }
