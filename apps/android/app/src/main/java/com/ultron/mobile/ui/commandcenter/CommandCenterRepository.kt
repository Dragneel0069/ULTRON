package com.ultron.mobile.ui.commandcenter

import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.domain.UniverseValidator
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.OfflineSignal
import com.ultron.mobile.offline.StandaloneOfflineEngine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.time.Instant
import java.time.temporal.ChronoUnit
import java.util.UUID

class CommandCenterRepository(
    private val apiClient: UltronApiClient = UltronApiClient(),
    private val offlineEngine: StandaloneOfflineEngine = StandaloneOfflineEngine(),
    private val httpClient: OkHttpClient = UltronApiClient.defaultOkHttpClient(),
) {
    private val json = UltronApiClient.defaultJson

    private val _uiState = MutableStateFlow(buildInitialOfflineState("XAUUSD", Timeframe.H1))
    val uiState: StateFlow<CommandCenterUiState> = _uiState.asStateFlow()

    private fun buildInitialOfflineState(symbol: String, timeframe: Timeframe): CommandCenterUiState {
        val feed = DataFeedState.FIXTURE
        val bars = offlineEngine.getBars(symbol, timeframe, count = 40, feedState = feed).map {
            CandleBar(
                symbol = it.symbol,
                timeframe = it.timeframe,
                openTimeUtc = it.openTimeUtc,
                closeTimeUtc = it.closeTimeUtc,
                open = it.open,
                high = it.high,
                low = it.low,
                close = it.close,
                volume = it.volume,
                feedState = it.feedState,
            )
        }
        val latest = bars.last()
        val swingHigh = bars.maxOf { it.high }
        val swingLow = bars.minOf { it.low }
        val now = latest.closeTimeUtc

        val initialPositions = listOf(
            PositionItem(
                positionId = "pos-fix-001",
                symbol = "XAUUSD",
                side = "BUY",
                status = "OPEN",
                lots = 0.20,
                entryPrice = 2641.20,
                currentPrice = 2645.50,
                stopLoss = 2632.00,
                takeProfit = 2665.00,
                unrealizedPnl = 86.00,
                realizedPnl = 0.0,
                openedAtUtc = now.minus(3, ChronoUnit.HOURS),
            ),
        )
        val initialOrders = listOf(
            OrderItem(
                orderId = "ord-fix-001",
                clientOrderId = "cid-fix-001",
                symbol = "XAUUSD",
                side = "BUY",
                orderType = "MARKET",
                status = "FILLED",
                requestedLots = 0.20,
                filledLots = 0.20,
                requestedPrice = 2641.20,
                avgFillPrice = 2641.20,
                stopLoss = 2632.00,
                takeProfit = 2665.00,
                reason = "Offline fixture fill",
                createdAtUtc = now.minus(3, ChronoUnit.HOURS),
                feedState = DataFeedState.FIXTURE,
            ),
        )
        val initialJournal = listOf(
            JournalEntryItem(
                entryId = "jrn-fix-001",
                symbol = "XAUUSD",
                category = "TRADE_NOTE",
                title = "London Open Bullish BOS",
                body = "Observed clean break of structure above 2640 with DXY pullback.",
                tags = listOf("XAUUSD", "BOS", "London"),
                realizedPnl = 240.0,
                author = "operator",
                createdAtUtc = now.minus(6, ChronoUnit.HOURS),
            ),
        )
        val initialEquity = (0 until 15).map { idx ->
            val eq = 99_500.0 + idx * 65.0 + if (idx % 3 == 0) 40.0 else -15.0
            EquityPoint(
                tsUtc = now.minus((15 - idx).toLong(), ChronoUnit.DAYS),
                equity = eq,
                balance = 100_000.0 + idx * 50.0,
                drawdownPct = if (eq < 100_000.0) ((100_000.0 - eq) / 100_000.0) * 100.0 else 0.0,
            )
        }

        return CommandCenterUiState(
            symbol = symbol,
            timeframe = timeframe,
            portfolio = offlineEngine.getPortfolioSnapshot(feed),
            latestTick = offlineEngine.getLatestTick(symbol, feed),
            bars = bars,
            structure = MarketStructureSnapshot(
                symbol = symbol,
                timeframe = timeframe,
                trendBias = if (latest.close >= bars.first().open) "BULLISH" else "BEARISH",
                swingHigh = swingHigh,
                swingLow = swingLow,
                bosCount = 2,
                chochCount = 1,
                fvgCount = 3,
                liquiditySweepPrice = swingLow,
                feedState = feed,
                tsUtc = now,
            ),
            replayState = ReplayState(
                active = false,
                paused = true,
                cursorIndex = bars.size,
                totalBars = bars.size,
                speedMultiplier = 1.0,
                feedState = DataFeedState.REPLAY,
            ),
            indicators = IndicatorSnapshot(
                symbol = symbol,
                timeframe = timeframe,
                rsi14 = 58.4,
                ema20 = latest.close * 0.999,
                ema50 = latest.close * 0.997,
                atr14 = (swingHigh - swingLow) / 4.0,
                macdHistogram = 0.42,
                adx14 = 26.8,
                feedState = feed,
                tsUtc = now,
            ),
            fxGoldIntel = FxGoldIntelSnapshot(
                symbol = symbol,
                dxyCorrelation = if (symbol == "XAUUSD") -0.78 else -0.64,
                realYieldImpact = "Supportive (real yields easing)",
                sessionName = "LONDON_NY_OVERLAP",
                carryBias = if (symbol == "USDJPY") "POSITIVE_CARRY" else "NEUTRAL",
                volatilityPercentile = 62.0,
                feedState = feed,
            ),
            regime = offlineEngine.getRegimeSnapshot(symbol, timeframe, feed),
            agentRuns = listOf(
                AgentRunSummary(
                    runId = "run-fix-001",
                    agentId = "macro_gold_strategist",
                    symbol = symbol,
                    summary = "Bullish bias supported by [e1] lower real yields and [e2] H1 structure break.",
                    providerMode = "OFFLINE_DETERMINISTIC",
                    uncertainty = 0.24,
                    evidenceIds = listOf("e1", "e2"),
                    bullThesis = "Real yields softening + H1 BOS above resistance [e1].",
                    bearThesis = "Upcoming US CPI blackout window could trigger mean reversion [e2].",
                    createdAtUtc = now,
                ),
            ),
            agentEvidence = listOf(
                AgentEvidenceItem(
                    evidenceId = "e1",
                    runId = "run-fix-001",
                    sourceType = "MARKET_STRUCTURE",
                    excerpt = "$symbol H1 confirmed swing high break with 2 BOS events.",
                    contentSha256 = "sha256-e1-fixture",
                ),
                AgentEvidenceItem(
                    evidenceId = "e2",
                    runId = "run-fix-001",
                    sourceType = "MACRO_CALENDAR",
                    excerpt = "US Core CPI scheduled within 4h; risk blackout advisory.",
                    contentSha256 = "sha256-e2-fixture",
                ),
            ),
            llmGateway = LlmGatewayStatus(),
            signals = offlineEngine.getSampleSignals(feed),
            arbitrationClusters = listOf(
                ArbitrationCluster(
                    clusterName = "USD_XAU_CLUSTER",
                    netDirection = "LONG_GOLD_SHORT_USD",
                    conflictCount = 0,
                    winnerSignalId = "sig-fx-xau-001",
                    symbols = listOf("XAUUSD", "EURUSD"),
                ),
            ),
            orders = initialOrders,
            selectedOrderEvents = listOf(
                OrderEventItem("evt-1", "ord-fix-001", null, "CREATED", "Intent created", now.minus(3, ChronoUnit.HOURS)),
                OrderEventItem("evt-2", "ord-fix-001", "CREATED", "PERSISTED_INTENT", "Persisted before broker I/O", now.minus(3, ChronoUnit.HOURS)),
                OrderEventItem("evt-3", "ord-fix-001", "PERSISTED_INTENT", "FILLED", "Paper fill complete", now.minus(3, ChronoUnit.HOURS)),
            ),
            positions = initialPositions,
            riskLimits = RiskLimitsSnapshot(),
            riskExposure = RiskExposureSnapshot(
                equity = 100_425.50,
                totalExposurePct = 2.63,
                currencyExposure = mapOf("XAU" to 2.63, "USD" to -2.63),
                usdXauClusterPct = 2.63,
                openPositionsCount = 1,
            ),
            riskDecisions = listOf(
                RiskDecisionItem(
                    decisionId = "rdec-fix-001",
                    symbol = "XAUUSD",
                    approved = true,
                    approvedLots = 0.20,
                    estimatedRiskPct = 0.72,
                    vetoReasons = emptyList(),
                    decidedAtUtc = now.minus(3, ChronoUnit.HOURS),
                ),
            ),
            calendarEvents = offlineEngine.getCalendarEvents(feed),
            blackouts = listOf(
                CalendarBlackoutItem(
                    blackoutId = "blk-usd-cpi",
                    currency = "USD",
                    title = "US Core CPI Blackout Window",
                    startUtc = now.plus(3, ChronoUnit.HOURS),
                    endUtc = now.plus(5, ChronoUnit.HOURS),
                    active = false,
                ),
            ),
            macroSeries = listOf(
                MacroSeriesItem("CPIAUCSL", "US Core CPI MoM", "USD", "0.3%", "0.3%", now.minus(2, ChronoUnit.HOURS)),
                MacroSeriesItem("DFII10", "US 10Y Real Yield", "USD", "1.84%", "1.91%", now.minus(4, ChronoUnit.HOURS)),
            ),
            journalEntries = initialJournal,
            equityCurve = initialEquity,
            performanceMetrics = PerformanceMetrics(
                totalReturnPct = 1.66,
                winRatePct = 62.5,
                profitFactor = 1.85,
                sharpeRatio = 1.42,
                maxDrawdownPct = 1.12,
                totalTrades = 16,
                netPnl = 1_665.50,
            ),
            systemHealth = SystemHealthSnapshot(
                liveStatus = "ok",
                readyStatus = "standalone_fixture",
                coreDb = false,
                labDb = false,
                operatingMode = OperatingMode.PAPER,
                enableLiveAutomatic = false,
                killSwitchActive = false,
                wsSubscribers = mapOf("market" to 0, "signals" to 0, "orders" to 0, "system" to 0),
                prometheusPreview = "# STANDALONE FIXTURE\nultron_kill_switch_active 0\nultron_open_positions 1",
                adapterCapabilities = listOf("PaperBroker (ONLINE)", "SimulatedBroker (REPLAY)", "OANDA v20 (OFFLINE)", "MT5 Bridge (OFFLINE)"),
            ),
        )
    }

    suspend fun refreshAll(
        backendStatus: BackendStatus,
        symbol: String = _uiState.value.symbol,
        timeframe: Timeframe = _uiState.value.timeframe,
    ) {
        UniverseValidator.parseAndValidatePair(symbol)
        if (backendStatus != BackendStatus.CONNECTED) {
            val offline = buildInitialOfflineState(symbol, timeframe).copy(
                journalEntries = _uiState.value.journalEntries,
                operatingMode = _uiState.value.operatingMode,
                riskLimits = _uiState.value.riskLimits,
                replayState = _uiState.value.replayState,
            )
            _uiState.value = offline
            return
        }

        _uiState.value = _uiState.value.copy(isBusy = true, symbol = symbol, timeframe = timeframe, lastErrorMessage = null)
        val svc = apiClient.service()
        var current = _uiState.value

        runCatching {
            val barsResp = svc.getMarketBars(symbol, timeframe.wireValue, 60)
            if (barsResp.isSuccessful && barsResp.body() is JsonObject) {
                val obj = barsResp.body()!!.jsonObject
                val arr = obj["bars"]?.jsonArray ?: JsonArray(emptyList())
                val parsedBars = arr.mapNotNull { el ->
                    val b = el as? JsonObject ?: return@mapNotNull null
                    val openT = b["open_time_utc"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                    val closeT = b["close_time_utc"]?.jsonPrimitive?.contentOrNull ?: openT
                    val feedStr = b["feed_state"]?.jsonPrimitive?.contentOrNull ?: "PAPER"
                    val feed = runCatching { DataFeedState.valueOf(feedStr.uppercase()) }.getOrDefault(DataFeedState.PAPER)
                    CandleBar(
                        symbol = symbol,
                        timeframe = timeframe,
                        openTimeUtc = Instant.parse(openT),
                        closeTimeUtc = Instant.parse(closeT),
                        open = b["open"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        high = b["high"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        low = b["low"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        close = b["close"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        volume = b["volume"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        feedState = feed,
                    )
                }
                if (parsedBars.isNotEmpty()) {
                    current = current.copy(bars = parsedBars)
                }
            }
        }

        runCatching {
            val posResp = svc.getPositions()
            if (posResp.isSuccessful && posResp.body() is JsonObject) {
                val arr = posResp.body()!!.jsonObject["positions"]?.jsonArray ?: JsonArray(emptyList())
                val parsed = arr.mapNotNull { el ->
                    val p = el as? JsonObject ?: return@mapNotNull null
                    PositionItem(
                        positionId = p["position_id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                        symbol = p["symbol"]?.jsonPrimitive?.contentOrNull ?: symbol,
                        side = p["side"]?.jsonPrimitive?.contentOrNull ?: "BUY",
                        status = p["status"]?.jsonPrimitive?.contentOrNull ?: "OPEN",
                        lots = p["lots"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        entryPrice = p["entry_price"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        currentPrice = p["current_price"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        stopLoss = p["stop_loss"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        takeProfit = p["take_profit"]?.jsonPrimitive?.doubleOrNull,
                        unrealizedPnl = p["unrealized_pnl_acct"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        realizedPnl = p["realized_pnl_acct"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        openedAtUtc = runCatching { Instant.parse(p["opened_at_utc"]?.jsonPrimitive?.contentOrNull) }.getOrDefault(Instant.now()),
                    )
                }
                current = current.copy(positions = parsed)
            }
        }

        runCatching {
            val ordResp = svc.getOrders()
            if (ordResp.isSuccessful && ordResp.body() is JsonObject) {
                val arr = ordResp.body()!!.jsonObject["orders"]?.jsonArray ?: JsonArray(emptyList())
                val parsed = arr.mapNotNull { el ->
                    val o = el as? JsonObject ?: return@mapNotNull null
                    OrderItem(
                        orderId = o["order_id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                        clientOrderId = o["client_order_id"]?.jsonPrimitive?.contentOrNull ?: "",
                        symbol = o["symbol"]?.jsonPrimitive?.contentOrNull ?: symbol,
                        side = o["side"]?.jsonPrimitive?.contentOrNull ?: "BUY",
                        orderType = o["order_type"]?.jsonPrimitive?.contentOrNull ?: "MARKET",
                        status = o["status"]?.jsonPrimitive?.contentOrNull ?: "CREATED",
                        requestedLots = o["requested_lots"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        filledLots = o["filled_lots"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        requestedPrice = o["requested_price"]?.jsonPrimitive?.doubleOrNull,
                        avgFillPrice = o["avg_fill_price"]?.jsonPrimitive?.doubleOrNull,
                        stopLoss = o["stop_loss"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        takeProfit = o["take_profit"]?.jsonPrimitive?.doubleOrNull,
                        reason = o["reason"]?.jsonPrimitive?.contentOrNull ?: "",
                        createdAtUtc = runCatching { Instant.parse(o["created_at_utc"]?.jsonPrimitive?.contentOrNull) }.getOrDefault(Instant.now()),
                        feedState = DataFeedState.PAPER,
                    )
                }
                current = current.copy(orders = parsed)
            }
        }

        runCatching {
            val jrnResp = svc.getJournalEntries()
            if (jrnResp.isSuccessful && jrnResp.body() is JsonObject) {
                val arr = jrnResp.body()!!.jsonObject["entries"]?.jsonArray ?: JsonArray(emptyList())
                val parsed = arr.mapNotNull { el -> parseJournalEntry(el as? JsonObject) }
                current = current.copy(journalEntries = parsed)
            }
        }

        runCatching {
            val healthResp = svc.getSystemHealth()
            if (healthResp.isSuccessful && healthResp.body() != null) {
                val h = healthResp.body()!!
                val mode = runCatching { OperatingMode.valueOf(h.operatingMode) }.getOrDefault(OperatingMode.PAPER)
                current = current.copy(
                    operatingMode = mode,
                    enableLiveAutomatic = false, // Hard client-side guard
                    riskLimits = current.riskLimits.copy(killSwitchActive = h.killSwitchActive, operatingMode = mode),
                    systemHealth = current.systemHealth.copy(
                        liveStatus = h.status,
                        readyStatus = h.status,
                        operatingMode = mode,
                        enableLiveAutomatic = false,
                        killSwitchActive = h.killSwitchActive,
                        wsSubscribers = h.wsSubscribers,
                    ),
                )
            }
        }

        runCatching {
            val metricsResp = svc.getPrometheusMetrics()
            if (metricsResp.isSuccessful && metricsResp.body() != null) {
                val txt = metricsResp.body()!!.string().lines().take(20).joinToString("\n")
                current = current.copy(systemHealth = current.systemHealth.copy(prometheusPreview = txt))
            }
        }

        _uiState.value = current.copy(isBusy = false, lastActionMessage = "Synced with backend ($symbol ${timeframe.wireValue})")
    }

    // --- Replay Controls ---
    suspend fun controlReplay(action: String, speed: Double? = null, seekIndex: Int? = null, backendStatus: BackendStatus) {
        val current = _uiState.value
        val total = current.bars.size.coerceAtLeast(1)
        val nextReplay = when (action.lowercase()) {
            "step" -> current.replayState.copy(
                active = true,
                paused = true,
                cursorIndex = (current.replayState.cursorIndex + 1).coerceAtMost(total),
                totalBars = total,
                feedState = DataFeedState.REPLAY,
            )
            "pause" -> current.replayState.copy(active = true, paused = true, totalBars = total, feedState = DataFeedState.REPLAY)
            "resume" -> current.replayState.copy(active = true, paused = false, totalBars = total, feedState = DataFeedState.REPLAY)
            "reset" -> current.replayState.copy(active = true, paused = true, cursorIndex = 10.coerceAtMost(total), totalBars = total, feedState = DataFeedState.REPLAY)
            "speed" -> current.replayState.copy(speedMultiplier = (speed ?: 1.0).coerceIn(0.25, 16.0), feedState = DataFeedState.REPLAY)
            "seek" -> current.replayState.copy(active = true, cursorIndex = (seekIndex ?: 1).coerceIn(1, total), totalBars = total, feedState = DataFeedState.REPLAY)
            else -> current.replayState
        }

        if (backendStatus == BackendStatus.CONNECTED) {
            runCatching {
                val payload = buildJsonObject {
                    put("action", action)
                    speed?.let { put("speed", it) }
                    seekIndex?.let { put("cursor_index", it) }
                }
                if (action.lowercase() == "step") {
                    apiClient.service().stepReplay(payload)
                } else {
                    apiClient.service().controlReplay(payload)
                }
            }
        }

        _uiState.value = current.copy(
            replayState = nextReplay,
            lastActionMessage = "Replay $action (cursor ${nextReplay.cursorIndex}/$total, ${nextReplay.speedMultiplier}x) [REPLAY]",
        )
    }

    // --- 17-Agent Workflow ---
    suspend fun runAiWorkflow(symbol: String, timeframe: Timeframe, backendStatus: BackendStatus) {
        UniverseValidator.parseAndValidatePair(symbol)
        if (backendStatus == BackendStatus.CONNECTED) {
            runCatching {
                val resp = apiClient.service().runAgents(
                    buildJsonObject {
                        put("symbol", symbol)
                        put("timeframe", timeframe.wireValue)
                    }
                )
                if (resp.isSuccessful && resp.body() is JsonObject) {
                    val obj = resp.body()!!.jsonObject
                    val runId = obj["run_id"]?.jsonPrimitive?.contentOrNull ?: "run-${UUID.randomUUID().toString().take(8)}"
                    val summary = obj["summary"]?.jsonPrimitive?.contentOrNull ?: "17-agent advisory workflow completed."
                    val newRun = AgentRunSummary(
                        runId = runId,
                        agentId = "orchestrator_17_agents",
                        symbol = symbol,
                        summary = summary,
                        providerMode = obj["provider_mode"]?.jsonPrimitive?.contentOrNull ?: "BACKEND",
                        uncertainty = obj["uncertainty"]?.jsonPrimitive?.doubleOrNull ?: 0.25,
                        evidenceIds = listOf("e1"),
                        bullThesis = "Backend bull thesis for $symbol",
                        bearThesis = "Backend bear thesis for $symbol",
                        createdAtUtc = Instant.now(),
                    )
                    _uiState.value = _uiState.value.copy(
                        agentRuns = listOf(newRun) + _uiState.value.agentRuns,
                        lastActionMessage = "17-Agent analysis completed for $symbol",
                    )
                    return
                }
            }
        }
        val offlineRun = AgentRunSummary(
            runId = "run-off-${UUID.randomUUID().toString().take(6)}",
            agentId = "orchestrator_17_agents",
            symbol = symbol,
            summary = "Offline 17-agent consensus for $symbol (${timeframe.wireValue}): Cautious bullish [e1] with macro blackout watch [e2].",
            providerMode = "OFFLINE_DETERMINISTIC",
            uncertainty = 0.28,
            evidenceIds = listOf("e1", "e2"),
            bullThesis = "$symbol holding above EMA20 with positive momentum [e1].",
            bearThesis = "Event-risk blackout window ahead [e2].",
            createdAtUtc = Instant.now(),
        )
        _uiState.value = _uiState.value.copy(
            agentRuns = listOf(offlineRun) + _uiState.value.agentRuns,
            lastActionMessage = "17-Agent analysis completed (Offline Deterministic)",
        )
    }

    // --- Signals ---
    suspend fun evaluateSignals(symbol: String, backendStatus: BackendStatus) {
        UniverseValidator.parseAndValidatePair(symbol)
        if (backendStatus == BackendStatus.CONNECTED) {
            runCatching {
                apiClient.service().evaluateSignals(buildJsonObject { put("symbol", symbol) })
            }
        }
        val newSig = OfflineSignal(
            signalId = "sig-eval-${UUID.randomUUID().toString().take(6)}",
            symbol = symbol,
            strategyId = "evaluated_structure_v1",
            direction = "BUY",
            confidence = 0.71,
            entryPrice = _uiState.value.latestTick?.ask ?: 2645.50,
            stopLoss = (_uiState.value.latestTick?.ask ?: 2645.50) * 0.996,
            takeProfit = (_uiState.value.latestTick?.ask ?: 2645.50) * 1.008,
            tsUtc = Instant.now(),
            feedState = DataFeedState.FIXTURE,
        )
        _uiState.value = _uiState.value.copy(
            signals = listOf(newSig) + _uiState.value.signals,
            lastActionMessage = "Evaluated signals for $symbol",
        )
    }

    // --- Orders & Positions ---
    suspend fun submitManualOrder(
        symbol: String,
        side: String,
        lots: Double,
        stopLoss: Double,
        takeProfit: Double?,
        backendStatus: BackendStatus,
    ): Boolean {
        if (!(stopLoss > 0.0)) {
            _uiState.value = _uiState.value.copy(
                lastErrorMessage = "Mandatory Stop Loss (> 0) required on all manual orders.",
            )
            return false
        }
        if (!(lots > 0.0)) {
            _uiState.value = _uiState.value.copy(lastErrorMessage = "Lots must be > 0.")
            return false
        }
        if (_uiState.value.riskLimits.killSwitchActive) {
            _uiState.value = _uiState.value.copy(lastErrorMessage = "Order vetoed: Emergency Kill Switch is ACTIVE.")
            return false
        }
        UniverseValidator.parseAndValidatePair(symbol)

        if (backendStatus == BackendStatus.CONNECTED) {
            val res = runCatching {
                val payload = buildJsonObject {
                    put("symbol", symbol)
                    put("side", side.uppercase())
                    put("order_type", "MARKET")
                    put("requested_lots", lots)
                    put("stop_loss", stopLoss)
                    takeProfit?.let { put("take_profit", it) }
                    _uiState.value.confirmToken?.let { put("confirmation_token", it) }
                }
                apiClient.service().createOrder(payload)
            }
            if (res.isFailure) {
                val err = res.exceptionOrNull()
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Backend order submission failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                )
                return false
            }
            val resp = res.getOrNull()
            if (resp != null && resp.isSuccessful) {
                refreshAll(backendStatus, symbol, _uiState.value.timeframe)
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = null,
                    lastActionMessage = "Submitted manual $side $lots $symbol",
                )
                return true
            } else {
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Order rejected by backend: HTTP ${resp?.code() ?: "unknown"}",
                )
                return false
            }
        }

        val now = Instant.now()
        val entryPx = _uiState.value.latestTick?.ask ?: 2645.50
        val ordId = "ord-loc-${UUID.randomUUID().toString().take(6)}"
        val newOrder = OrderItem(
            orderId = ordId,
            clientOrderId = "cid-$ordId",
            symbol = symbol,
            side = side.uppercase(),
            orderType = "MARKET",
            status = "FILLED",
            requestedLots = lots,
            filledLots = lots,
            requestedPrice = entryPx,
            avgFillPrice = entryPx,
            stopLoss = stopLoss,
            takeProfit = takeProfit,
            reason = "Manual paper order",
            createdAtUtc = now,
            feedState = DataFeedState.FIXTURE,
        )
        val newPos = PositionItem(
            positionId = "pos-loc-${UUID.randomUUID().toString().take(6)}",
            symbol = symbol,
            side = side.uppercase(),
            status = "OPEN",
            lots = lots,
            entryPrice = entryPx,
            currentPrice = entryPx,
            stopLoss = stopLoss,
            takeProfit = takeProfit,
            unrealizedPnl = 0.0,
            realizedPnl = 0.0,
            openedAtUtc = now,
        )
        _uiState.value = _uiState.value.copy(
            orders = listOf(newOrder) + _uiState.value.orders,
            positions = listOf(newPos) + _uiState.value.positions,
            lastErrorMessage = null,
            lastActionMessage = "Paper order filled: $side $lots $symbol (SL: $stopLoss)",
        )
        return true
    }

    suspend fun closePosition(positionId: String, exitPrice: Double?, backendStatus: BackendStatus): Boolean {
        if (backendStatus == BackendStatus.CONNECTED) {
            val res = runCatching {
                withContext(Dispatchers.IO) {
                    val url = "${apiClient.baseUrl()}api/v1/positions/$positionId/close"
                    val bodyStr = buildJsonObject {
                        exitPrice?.let { put("exit_price", it) }
                    }.toString()
                    val req = Request.Builder()
                        .url(url)
                        .post(bodyStr.toRequestBody("application/json".toMediaType()))
                        .build()
                    httpClient.newCall(req).execute().use { resp ->
                        resp.isSuccessful to resp.code
                    }
                }
            }
            if (res.isFailure) {
                val err = res.exceptionOrNull()
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Close position failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                )
                return false
            }
            val (ok, code) = res.getOrThrow()
            if (!ok) {
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Close position rejected by backend: HTTP $code",
                )
                return false
            }
        }
        _uiState.value = _uiState.value.copy(
            positions = _uiState.value.positions.map {
                if (it.positionId == positionId) it.copy(status = "CLOSED") else it
            },
            lastErrorMessage = null,
            lastActionMessage = "Position $positionId closed",
        )
        return true
    }

    suspend fun cancelOrder(orderId: String, backendStatus: BackendStatus): Boolean {
        if (backendStatus == BackendStatus.CONNECTED) {
            val res = runCatching { apiClient.service().cancelOrder(orderId) }
            if (res.isFailure) {
                val err = res.exceptionOrNull()
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Cancel order failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                )
                return false
            }
            val resp = res.getOrNull()
            if (resp == null || !resp.isSuccessful) {
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Cancel order rejected by backend: HTTP ${resp?.code() ?: "unknown"}",
                )
                return false
            }
        }
        _uiState.value = _uiState.value.copy(
            orders = _uiState.value.orders.map {
                if (it.orderId == orderId) it.copy(status = "CANCELLED") else it
            },
            lastErrorMessage = null,
            lastActionMessage = "Order $orderId cancelled",
        )
        return true
    }

    suspend fun reconcileOrder(orderId: String, backendStatus: BackendStatus): Boolean {
        if (backendStatus == BackendStatus.CONNECTED) {
            val res = runCatching { apiClient.service().reconcileOrder(orderId) }
            if (res.isFailure) {
                val err = res.exceptionOrNull()
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Reconcile order failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                )
                return false
            }
            val resp = res.getOrNull()
            if (resp == null || !resp.isSuccessful) {
                _uiState.value = _uiState.value.copy(
                    lastErrorMessage = "Reconcile order rejected by backend: HTTP ${resp?.code() ?: "unknown"}",
                )
                return false
            }
        }
        _uiState.value = _uiState.value.copy(
            orders = _uiState.value.orders.map {
                if (it.orderId == orderId) it.copy(status = "RECONCILED") else it
            },
            lastErrorMessage = null,
            lastActionMessage = "Order $orderId reconciled",
        )
        return true
    }

    // --- Risk & Kill Switch ---
    suspend fun toggleKillSwitch(
        active: Boolean,
        reason: String = "Manual operator trigger",
        backendStatus: BackendStatus,
        requireFlat: Boolean = true,
    ): Boolean {
        if (backendStatus == BackendStatus.CONNECTED) {
            if (active) {
                val res = runCatching {
                    apiClient.service().toggleKillSwitch(
                        buildJsonObject {
                            put("active", true)
                            put("reason", reason)
                            put("require_flat", requireFlat)
                        }
                    )
                }
                if (res.isFailure) {
                    val err = res.exceptionOrNull()
                    _uiState.value = _uiState.value.copy(
                        lastErrorMessage = "Kill switch trigger failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                    )
                    return false
                }
                val resp = res.getOrNull()
                if (resp == null || !resp.isSuccessful) {
                    _uiState.value = _uiState.value.copy(
                        lastErrorMessage = "Kill switch trigger rejected by backend: HTTP ${resp?.code() ?: "unknown"}",
                    )
                    return false
                }
            } else {
                val res = runCatching {
                    withContext(Dispatchers.IO) {
                        val url = "${apiClient.baseUrl()}api/v1/risk/kill-switch/reset?require_flat=$requireFlat"
                        val req = Request.Builder()
                            .url(url)
                            .post(ByteArray(0).toRequestBody(null))
                            .build()
                        httpClient.newCall(req).execute().use { resp ->
                            resp.isSuccessful to resp.code
                        }
                    }
                }
                if (res.isFailure) {
                    val err = res.exceptionOrNull()
                    _uiState.value = _uiState.value.copy(
                        lastErrorMessage = "Kill switch reset failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                    )
                    return false
                }
                val (ok, code) = res.getOrThrow()
                if (!ok) {
                    _uiState.value = _uiState.value.copy(
                        lastErrorMessage = "Kill switch reset rejected by backend: HTTP $code",
                    )
                    return false
                }
            }
        }
        val nextMode = if (active) OperatingMode.SIGNAL_ONLY else _uiState.value.operatingMode
        _uiState.value = _uiState.value.copy(
            riskLimits = _uiState.value.riskLimits.copy(
                killSwitchActive = active,
                killSwitchReason = if (active) reason else "",
                operatingMode = nextMode,
            ),
            operatingMode = nextMode,
            systemHealth = _uiState.value.systemHealth.copy(
                killSwitchActive = active,
                operatingMode = nextMode,
            ),
            lastErrorMessage = null,
            lastActionMessage = if (active) {
                "KILL SWITCH ACTIVE — Auto-downgraded to SIGNAL_ONLY"
            } else {
                "Kill switch reset"
            },
        )
        return true
    }

    // --- Journal CRUD & Export ---
    suspend fun createJournalEntry(
        symbol: String,
        category: String,
        title: String,
        body: String,
        tags: List<String>,
        realizedPnl: Double?,
        backendStatus: BackendStatus,
    ) {
        if (title.isBlank() || body.isBlank()) return
        if (backendStatus == BackendStatus.CONNECTED) {
            val resp = runCatching {
                apiClient.service().createJournalEntry(
                    buildJsonObject {
                        put("symbol", symbol.uppercase())
                        put("category", category.uppercase())
                        put("title", title.trim())
                        put("body", body.trim())
                        putJsonArray("tags") { tags.forEach { add(JsonPrimitive(it)) } }
                        realizedPnl?.let { put("realized_pnl_acct", it) }
                    }
                )
            }.getOrNull()
            if (resp != null && resp.isSuccessful && resp.body() is JsonObject) {
                parseJournalEntry(resp.body()!!.jsonObject)?.let { parsed ->
                    _uiState.value = _uiState.value.copy(
                        journalEntries = listOf(parsed) + _uiState.value.journalEntries,
                        lastActionMessage = "Journal entry created",
                    )
                    return
                }
            }
        }
        val entry = JournalEntryItem(
            entryId = "jrn-${UUID.randomUUID().toString().take(8)}",
            symbol = symbol.uppercase(),
            category = category.uppercase(),
            title = title.trim(),
            body = body.trim(),
            tags = tags,
            realizedPnl = realizedPnl,
            author = "operator",
            createdAtUtc = Instant.now(),
        )
        _uiState.value = _uiState.value.copy(
            journalEntries = listOf(entry) + _uiState.value.journalEntries,
            lastActionMessage = "Journal entry saved locally",
        )
    }

    suspend fun deleteJournalEntry(entryId: String, backendStatus: BackendStatus) {
        if (backendStatus == BackendStatus.CONNECTED) {
            runCatching { apiClient.service().deleteJournalEntry(entryId) }
        }
        _uiState.value = _uiState.value.copy(
            journalEntries = _uiState.value.journalEntries.filterNot { it.entryId == entryId },
            lastActionMessage = "Journal entry $entryId deleted",
        )
    }

    suspend fun exportJournal(format: String, backendStatus: BackendStatus): String {
        val cleanFormat = if (format.lowercase() == "csv") "csv" else "json"
        if (backendStatus == BackendStatus.CONNECTED) {
            val resp = runCatching { apiClient.service().exportJournal(cleanFormat) }.getOrNull()
            if (resp != null && resp.isSuccessful && resp.body() != null) {
                val content = resp.body()!!.string()
                _uiState.value = _uiState.value.copy(
                    journalExportPreview = content,
                    lastActionMessage = "Exported journal ($cleanFormat) from backend",
                )
                return content
            }
        }
        val entries = _uiState.value.journalEntries
        val content = if (cleanFormat == "csv") {
            buildString {
                appendLine("entry_id,symbol,category,title,realized_pnl,created_at_utc")
                entries.forEach { e ->
                    appendLine("${e.entryId},${e.symbol},${e.category},\"${e.title.replace("\"", "\"\"")}\",${e.realizedPnl ?: ""},${e.createdAtUtc}")
                }
            }
        } else {
            val arr = entries.map { e ->
                buildJsonObject {
                    put("entry_id", e.entryId)
                    put("symbol", e.symbol)
                    put("category", e.category)
                    put("title", e.title)
                    put("body", e.body)
                    e.realizedPnl?.let { put("realized_pnl_acct", it) }
                    put("created_at_utc", e.createdAtUtc.toString())
                }
            }
            JsonArray(arr).toString()
        }
        _uiState.value = _uiState.value.copy(
            journalExportPreview = content,
            lastActionMessage = "Exported ${entries.size} journal entries as ${cleanFormat.uppercase()}",
        )
        return content
    }

    // --- Operating Mode & 30s Confirm Token ---
    suspend fun requestModeConfirmToken(backendStatus: BackendStatus): String {
        if (backendStatus == BackendStatus.CONNECTED) {
            val token = runCatching {
                withContext(Dispatchers.IO) {
                    val url = "${apiClient.baseUrl()}api/v1/settings/mode/confirm-token"
                    val req = Request.Builder()
                        .url(url)
                        .post(ByteArray(0).toRequestBody(null))
                        .build()
                    httpClient.newCall(req).execute().use { resp ->
                        if (resp.isSuccessful) {
                            val bodyStr = resp.body?.string().orEmpty()
                            val obj = json.parseToJsonElement(bodyStr).jsonObject
                            obj["token"]?.jsonPrimitive?.contentOrNull
                                ?: obj["confirmation_token"]?.jsonPrimitive?.contentOrNull
                        } else {
                            null
                        }
                    }
                }
            }.getOrNull()
            if (!token.isNullOrBlank()) {
                val exp = Instant.now().plusSeconds(30)
                _uiState.value = _uiState.value.copy(
                    confirmToken = token,
                    confirmTokenExpiresAtUtc = exp,
                    lastActionMessage = "30s SEMI_AUTOMATIC confirm token issued",
                )
                return token
            }
        }
        val localToken = "tok-${UUID.randomUUID().toString().take(10)}"
        val exp = Instant.now().plusSeconds(30)
        _uiState.value = _uiState.value.copy(
            confirmToken = localToken,
            confirmTokenExpiresAtUtc = exp,
            lastActionMessage = "30s confirm token issued (valid 30s)",
        )
        return localToken
    }

    suspend fun transitionOperatingMode(
        targetMode: OperatingMode,
        reason: String,
        backendStatus: BackendStatus,
    ): Boolean {
        val current = _uiState.value
        // Hard client-side guard: ULTRON_ENABLE_LIVE_AUTOMATIC=false
        if (targetMode == OperatingMode.LIVE_AUTOMATIC) {
            _uiState.value = current.copy(
                lastErrorMessage = "BLOCKED: ULTRON_ENABLE_LIVE_AUTOMATIC=false — LIVE_AUTOMATIC is disabled by safety policy.",
            )
            return false
        }
        if (current.riskLimits.killSwitchActive && targetMode != OperatingMode.SIGNAL_ONLY && targetMode != OperatingMode.RESEARCH) {
            _uiState.value = current.copy(
                lastErrorMessage = "BLOCKED: Kill Switch active — only SIGNAL_ONLY or RESEARCH allowed.",
            )
            return false
        }
        if (targetMode == OperatingMode.SEMI_AUTOMATIC) {
            val exp = current.confirmTokenExpiresAtUtc
            if (current.confirmToken.isNullOrBlank() || exp == null || Instant.now().isAfter(exp)) {
                _uiState.value = current.copy(
                    lastErrorMessage = "SEMI_AUTOMATIC requires a valid 30s confirmation token. Issue token first.",
                )
                return false
            }
        }

        if (backendStatus == BackendStatus.CONNECTED) {
            val res = runCatching {
                apiClient.service().changeOperatingMode(
                    buildJsonObject {
                        put("target_mode", targetMode.name)
                        put("reason", reason.ifBlank { "Android operator transition" })
                        current.confirmToken?.let { put("confirmation_token", it) }
                    }
                )
            }
            if (res.isFailure) {
                val err = res.exceptionOrNull()
                _uiState.value = current.copy(
                    lastErrorMessage = "Mode transition failed: ${err?.message ?: err?.javaClass?.simpleName ?: "unknown error"}",
                )
                return false
            }
            val resp = res.getOrNull()
            if (resp == null || !resp.isSuccessful) {
                _uiState.value = current.copy(
                    lastErrorMessage = "Mode transition rejected (HTTP ${resp?.code() ?: "unknown"})",
                )
                return false
            }
        }

        val audit = ModeAuditItem(
            fromMode = current.operatingMode.name,
            toMode = targetMode.name,
            actor = "operator",
            reason = reason.ifBlank { "Operator transition" },
            tsUtc = Instant.now(),
        )
        _uiState.value = current.copy(
            operatingMode = targetMode,
            riskLimits = current.riskLimits.copy(operatingMode = targetMode),
            systemHealth = current.systemHealth.copy(operatingMode = targetMode),
            confirmToken = if (targetMode == OperatingMode.SEMI_AUTOMATIC) null else current.confirmToken,
            confirmTokenExpiresAtUtc = if (targetMode == OperatingMode.SEMI_AUTOMATIC) null else current.confirmTokenExpiresAtUtc,
            modeAuditHistory = listOf(audit) + current.modeAuditHistory,
            lastErrorMessage = null,
            lastActionMessage = "Operating mode transitioned to ${targetMode.name}",
        )
        return true
    }

    private fun parseJournalEntry(obj: JsonObject?): JournalEntryItem? {
        if (obj == null) return null
        val id = obj["entry_id"]?.jsonPrimitive?.contentOrNull ?: return null
        val tags = (obj["tags"] as? JsonArray)?.mapNotNull { it.jsonPrimitive.contentOrNull } ?: emptyList()
        return JournalEntryItem(
            entryId = id,
            symbol = obj["symbol"]?.jsonPrimitive?.contentOrNull ?: "",
            category = obj["category"]?.jsonPrimitive?.contentOrNull ?: "TRADE_NOTE",
            title = obj["title"]?.jsonPrimitive?.contentOrNull ?: "",
            body = obj["body"]?.jsonPrimitive?.contentOrNull ?: "",
            tags = tags,
            realizedPnl = obj["realized_pnl_acct"]?.jsonPrimitive?.doubleOrNull,
            author = obj["author"]?.jsonPrimitive?.contentOrNull ?: "operator",
            createdAtUtc = runCatching { Instant.parse(obj["created_at_utc"]?.jsonPrimitive?.contentOrNull) }.getOrDefault(Instant.now()),
        )
    }
}
