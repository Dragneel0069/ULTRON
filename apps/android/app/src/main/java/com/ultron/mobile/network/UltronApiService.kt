package com.ultron.mobile.network

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

interface UltronApiService {

    // Health & Observability
    @GET("api/v1/health/live")
    suspend fun getHealthLive(): Response<LiveHealthResponse>

    @GET("api/v1/health/ready")
    suspend fun getHealthReady(): Response<ReadyResponse>

    @GET("api/v1/health")
    suspend fun getSystemHealth(): Response<SystemHealthResponse>

    @GET("metrics")
    suspend fun getPrometheusMetrics(): Response<ResponseBody>

    // Auth (optional; zero-login guest mode does not require calling login)
    @POST("api/v1/auth/login")
    suspend fun login(@Body body: JsonObject): Response<JsonElement>

    @POST("api/v1/auth/logout")
    suspend fun logout(): Response<JsonElement>

    @GET("api/v1/auth/me")
    suspend fun getAuthMe(): Response<JsonElement>

    @GET("api/v1/auth/sessions")
    suspend fun getAuthSessions(): Response<JsonElement>

    // Market Data & Replay
    @GET("api/v1/market/instruments")
    suspend fun getMarketInstruments(): Response<JsonElement>

    @GET("api/v1/market/bars")
    suspend fun getMarketBars(
        @Query("symbol") symbol: String,
        @Query("timeframe") timeframe: String = "1h",
        @Query("limit") limit: Int = 100,
    ): Response<JsonElement>

    @GET("api/v1/market/ticks")
    suspend fun getMarketTicks(
        @Query("symbol") symbol: String,
        @Query("limit") limit: Int = 50,
    ): Response<JsonElement>

    @GET("api/v1/market/feed-status")
    suspend fun getFeedStatus(): Response<JsonElement>

    @POST("api/v1/market/replay/step")
    suspend fun stepReplay(@Body body: JsonObject): Response<JsonElement>

    @POST("api/v1/market/replay/control")
    suspend fun controlReplay(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/market/datasets")
    suspend fun getDatasets(): Response<JsonElement>

    @GET("api/v1/market/datasets/{datasetId}/quality")
    suspend fun getDatasetQuality(@Path("datasetId") datasetId: String): Response<JsonElement>

    // Quantitative Intelligence & Regime
    @GET("api/v1/intelligence/indicators")
    suspend fun getIndicators(
        @Query("symbol") symbol: String,
        @Query("timeframe") timeframe: String = "1h",
    ): Response<JsonElement>

    @GET("api/v1/intelligence/structure")
    suspend fun getMarketStructure(
        @Query("symbol") symbol: String,
        @Query("timeframe") timeframe: String = "1h",
    ): Response<JsonElement>

    @GET("api/v1/intelligence/forex")
    suspend fun getForexIntelligence(@Query("symbol") symbol: String): Response<JsonElement>

    @GET("api/v1/intelligence/gold")
    suspend fun getGoldIntelligence(@Query("symbol") symbol: String = "XAUUSD"): Response<JsonElement>

    @GET("api/v1/intelligence/regime")
    suspend fun getRegime(
        @Query("symbol") symbol: String,
        @Query("timeframe") timeframe: String = "1h",
    ): Response<JsonElement>

    // 17-Agent Workflow & LLM Gateway
    @POST("api/v1/agents/run")
    suspend fun runAgents(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/agents/runs")
    suspend fun getAgentRuns(): Response<JsonElement>

    @GET("api/v1/agents/runs/{runId}/evidence")
    suspend fun getAgentRunEvidence(@Path("runId") runId: String): Response<JsonElement>

    @GET("api/v1/agents/status")
    suspend fun getAgentStatus(): Response<JsonElement>

    // Strategies
    @GET("api/v1/strategies")
    suspend fun getStrategies(): Response<JsonElement>

    @GET("api/v1/strategies/manifests")
    suspend fun getStrategyManifests(): Response<JsonElement>

    @POST("api/v1/strategies/{strategyId}/toggle")
    suspend fun toggleStrategy(
        @Path("strategyId") strategyId: String,
        @Body body: JsonObject,
    ): Response<JsonElement>

    // Signals
    @GET("api/v1/signals")
    suspend fun getSignals(): Response<JsonElement>

    @POST("api/v1/signals/evaluate")
    suspend fun evaluateSignals(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/signals/arbitration")
    suspend fun getSignalArbitration(): Response<JsonElement>

    // Risk & Kill Switch
    @GET("api/v1/risk/limits")
    suspend fun getRiskLimits(): Response<JsonElement>

    @GET("api/v1/risk/exposure")
    suspend fun getRiskExposure(): Response<JsonElement>

    @GET("api/v1/risk/drawdown")
    suspend fun getRiskDrawdown(): Response<JsonElement>

    @GET("api/v1/risk/decisions")
    suspend fun getRiskDecisions(): Response<JsonElement>

    @POST("api/v1/risk/kill-switch/toggle")
    suspend fun toggleKillSwitch(@Body body: JsonObject): Response<JsonElement>

    @POST("api/v1/risk/kill-switch/reset")
    suspend fun resetKillSwitch(@Body body: JsonObject): Response<JsonElement>

    // Orders & Positions
    @GET("api/v1/orders")
    suspend fun getOrders(): Response<JsonElement>

    @POST("api/v1/orders")
    suspend fun createOrder(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/orders/{orderId}/events")
    suspend fun getOrderEvents(@Path("orderId") orderId: String): Response<JsonElement>

    @POST("api/v1/orders/{orderId}/cancel")
    suspend fun cancelOrder(@Path("orderId") orderId: String): Response<JsonElement>

    @POST("api/v1/orders/{orderId}/reconcile")
    suspend fun reconcileOrder(@Path("orderId") orderId: String): Response<JsonElement>

    @GET("api/v1/positions")
    suspend fun getPositions(): Response<JsonElement>

    @POST("api/v1/positions/{positionId}/close")
    suspend fun closePosition(@Path("positionId") positionId: String): Response<JsonElement>

    // Portfolio
    @GET("api/v1/portfolio")
    suspend fun getPortfolio(): Response<JsonElement>

    @GET("api/v1/portfolio/equity-curve")
    suspend fun getEquityCurve(): Response<JsonElement>

    @GET("api/v1/portfolio/exposure")
    suspend fun getPortfolioExposure(): Response<JsonElement>

    // Trade Journal
    @GET("api/v1/journal")
    suspend fun getJournalEntries(): Response<JsonElement>

    @POST("api/v1/journal")
    suspend fun createJournalEntry(@Body body: JsonObject): Response<JsonElement>

    @PATCH("api/v1/journal/{entryId}")
    suspend fun updateJournalEntry(
        @Path("entryId") entryId: String,
        @Body body: JsonObject,
    ): Response<JsonElement>

    @DELETE("api/v1/journal/{entryId}")
    suspend fun deleteJournalEntry(@Path("entryId") entryId: String): Response<JsonElement>

    @GET("api/v1/journal/export")
    suspend fun exportJournal(@Query("format") format: String = "json"): Response<ResponseBody>

    // Backtests & Validation
    @GET("api/v1/backtests")
    suspend fun getBacktests(): Response<JsonElement>

    @POST("api/v1/backtests")
    suspend fun runBacktest(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/backtests/holdouts")
    suspend fun getHoldouts(): Response<JsonElement>

    @GET("api/v1/backtests/{backtestId}")
    suspend fun getBacktest(@Path("backtestId") backtestId: String): Response<JsonElement>

    @POST("api/v1/backtests/validate")
    suspend fun validateBacktest(@Body body: JsonObject): Response<JsonElement>

    // Experiments & Self-Improvement
    @POST("api/v1/experiments/sweep")
    suspend fun runSweep(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/experiments")
    suspend fun getExperiments(): Response<JsonElement>

    @GET("api/v1/experiments/{experimentId}/trials")
    suspend fun getExperimentTrials(@Path("experimentId") experimentId: String): Response<JsonElement>

    @POST("api/v1/experiments/self-improvement/run")
    suspend fun runSelfImprovement(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/experiments/self-improvement/cycles")
    suspend fun getSelfImprovementCycles(): Response<JsonElement>

    // Shadow Trading
    @GET("api/v1/shadow/positions")
    suspend fun getShadowPositions(): Response<JsonElement>

    @GET("api/v1/shadow/evaluations")
    suspend fun getShadowEvaluations(): Response<JsonElement>

    @POST("api/v1/shadow/step")
    suspend fun stepShadow(@Body body: JsonObject): Response<JsonElement>

    // Strategy Registry
    @GET("api/v1/registry/strategies")
    suspend fun getRegistryStrategies(): Response<JsonElement>

    @GET("api/v1/registry/versions")
    suspend fun getRegistryVersions(): Response<JsonElement>

    @POST("api/v1/registry/versions")
    suspend fun createRegistryVersion(@Body body: JsonObject): Response<JsonElement>

    @POST("api/v1/registry/versions/{versionId}/transition")
    suspend fun transitionRegistryVersion(
        @Path("versionId") versionId: String,
        @Body body: JsonObject,
    ): Response<JsonElement>

    @POST("api/v1/registry/versions/{versionId}/rollback")
    suspend fun rollbackRegistryVersion(
        @Path("versionId") versionId: String,
        @Body body: JsonObject,
    ): Response<JsonElement>

    @GET("api/v1/registry/versions/{versionId}/approvals")
    suspend fun getRegistryApprovals(@Path("versionId") versionId: String): Response<JsonElement>

    // Calendar & Macro
    @GET("api/v1/calendar/events")
    suspend fun getCalendarEvents(): Response<JsonElement>

    @GET("api/v1/calendar/blackouts")
    suspend fun getCalendarBlackouts(): Response<JsonElement>

    @GET("api/v1/calendar/macro")
    suspend fun getMacroSeries(): Response<JsonElement>

    // Reports
    @POST("api/v1/reports/generate")
    suspend fun generateReport(@Body body: JsonObject): Response<JsonElement>

    @GET("api/v1/reports/export")
    suspend fun exportReport(@Query("format") format: String = "json"): Response<ResponseBody>

    // Settings & Operating Mode
    @GET("api/v1/settings")
    suspend fun getSettings(): Response<JsonElement>

    @POST("api/v1/settings/mode/confirm-token")
    suspend fun requestModeConfirmToken(@Body body: JsonObject): Response<JsonElement>

    @POST("api/v1/settings/mode")
    suspend fun changeOperatingMode(@Body body: JsonObject): Response<JsonElement>

    @PATCH("api/v1/settings/preferences")
    suspend fun updatePreferences(@Body body: JsonObject): Response<JsonElement>

    // Broker Connection & MT5 Discovery
    @GET("api/v1/broker/status")
    suspend fun getBrokerStatus(): Response<BrokerConnectionStatus>

    @POST("api/v1/broker/connect")
    suspend fun connectBroker(@Body request: BrokerConnectionRequest): Response<BrokerConnectionStatus>

    @POST("api/v1/broker/test")
    suspend fun testBroker(@Body request: BrokerConnectionRequest): Response<BrokerTestResponse>

    @POST("api/v1/broker/disconnect")
    suspend fun disconnectBroker(): Response<BrokerConnectionStatus>

    @GET("api/v1/broker/mt5/terminals")
    suspend fun getMt5Terminals(): Response<JsonElement>

    @GET("api/v1/broker/mt5/market-watch")
    suspend fun getMt5MarketWatch(): Response<JsonElement>

    @GET("api/v1/broker/mt5/chart")
    suspend fun getMt5Chart(
        @Query("symbol") symbol: String,
        @Query("timeframe") timeframe: String = "1h",
    ): Response<JsonElement>

    // APK Download
    @GET("api/v1/downloads/android.apk")
    suspend fun downloadAndroidApk(): Response<ResponseBody>
}
