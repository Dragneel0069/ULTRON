package com.ultron.mobile.research

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.ui.research.RegistryState
import com.ultron.mobile.ui.research.ResearchCatalog
import com.ultron.mobile.ui.research.ResearchLabRepository
import com.ultron.mobile.ui.research.ResearchTab
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class ResearchLabRepositoryTest {

    private lateinit var server: MockWebServer
    private lateinit var apiClient: UltronApiClient
    private lateinit var offlineEngine: StandaloneOfflineEngine
    private lateinit var repo: ResearchLabRepository

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        apiClient = UltronApiClient(initialBaseUrl = server.url("/").toString())
        offlineEngine = StandaloneOfflineEngine()
        repo = ResearchLabRepository(apiClient, offlineEngine)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `all 21 workflows 12 registry states 10 backend strategies and 11 regimes are defined`() {
        assertEquals(21, ResearchTab.entries.size)
        assertEquals(12, RegistryState.entries.size)
        assertEquals(
            listOf(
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
            ),
            ResearchCatalog.STRATEGIES,
        )
        assertEquals(
            listOf(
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
            ),
            ResearchCatalog.REGIMES,
        )
    }

    @Test
    fun `offline overview returns fixture data and never LIVE`() = runTest {
        val res = repo.loadOverview(isOnline = false)
        assertFalse(res.isLiveBackend)
        assertEquals(DataFeedState.FIXTURE, res.feedState)
        assertEquals("STANDALONE (FIXTURE)", res.sourceLabel)
        assertTrue(res.data.backtestRunsCount >= 2)
        assertEquals(12, res.data.registryVersionsCount)
        assertTrue(res.data.lockedHoldoutsCount >= 2)
    }

    @Test
    fun `online overview parses backend responses`() = runTest {
        server.enqueue(MockResponse().setBody("""{"backtests": [], "count": 7}"""))
        server.enqueue(MockResponse().setBody("""{"experiments": [], "count": 4}"""))
        server.enqueue(
            MockResponse().setBody(
                """{"versions": [{"version_id": "ver-1", "strategy_id": "ts_momentum", "version": "1.0.0", "state": "LIVE_CHAMPION", "config_sha256": "${"a".repeat(64)}"}], "count": 1}""",
            ),
        )
        server.enqueue(MockResponse().setBody("""{"holdouts": [], "count": 3}"""))

        val res = repo.loadOverview(isOnline = true)
        assertTrue(res.isLiveBackend)
        assertEquals("CONNECTED", res.sourceLabel)
        assertEquals(7, res.data.backtestRunsCount)
        assertEquals(4, res.data.experimentsCount)
        assertEquals(1, res.data.registryVersionsCount)
        assertEquals(3, res.data.lockedHoldoutsCount)
        assertEquals(RegistryState.LIVE_CHAMPION, res.data.registrySnapshot.first().state)
    }

    @Test
    fun `http 500 falls back cleanly to standalone fixture`() = runTest {
        server.enqueue(MockResponse().setResponseCode(500))
        val res = repo.loadDatasets(isOnline = true)
        assertFalse(res.isLiveBackend)
        assertEquals(DataFeedState.FIXTURE, res.feedState)
        assertTrue(res.data.isNotEmpty())
        assertNotNull(res.errorMessage)
    }

    @Test
    fun `offline dataset quality and bar preview are valid`() = runTest {
        val dsRes = repo.loadDatasets(isOnline = false)
        val first = dsRes.data.first()
        assertEquals(64, first.sha256.length)
        val qRes = repo.loadDatasetQuality(isOnline = false, dataset = first)
        assertEquals("PASSED", qRes.data.first.status)
        assertEquals(0, qRes.data.first.missingBars)
        assertTrue(qRes.data.second.isNotEmpty())
        assertTrue(qRes.data.second.all { it.feedState == DataFeedState.FIXTURE })
    }

    @Test
    fun `offline indicators and market structure compute deterministically`() = runTest {
        val ind = repo.loadIndicators(isOnline = false, symbol = "XAUUSD", timeframe = Timeframe.H1)
        assertEquals("XAUUSD", ind.data.symbol)
        assertTrue(ind.data.ema20 > 0.0)
        assertTrue(ind.data.atr14 > 0.0)

        val ms = repo.loadMarketStructure(
            isOnline = false,
            symbol = "XAUUSD",
            timeframe = Timeframe.H1,
            swingRadius = 3,
            equalHlToleranceAtr = 0.25,
            minFvgAtr = 0.15,
        )
        assertEquals(3, ms.data.swingRadius)
        assertTrue(ms.data.swings.isNotEmpty())
        assertTrue(ms.data.breaks.isNotEmpty())
        assertTrue(ms.data.fvgs.isNotEmpty())
        assertTrue(ms.data.liquidityPools.isNotEmpty())
    }

    @Test
    fun `offline regime probabilities sum to 1_0 across 11 canonical regimes`() = runTest {
        val res = repo.loadRegimeResearch(isOnline = false, symbol = "EURUSD", timeframe = Timeframe.H1)
        assertEquals(11, res.data.probabilities.size)
        assertEquals(ResearchCatalog.REGIMES.toSet(), res.data.probabilities.keys)
        assertEquals(1.0, res.data.probabilities.values.sum(), 1e-6)
        assertTrue(res.data.strategyPerformance.isNotEmpty())
    }

    @Test
    fun `online regime preserves backend regime_probabilities keys`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"dominant_regime":"STRONG_BULL_TREND","regime_probabilities":{"STRONG_BULL_TREND":0.72,"WEAK_TREND_DRIFT":0.18,"NO_TRADE":0.10},"no_trade_recommended":false}""",
            ),
        )
        val res = repo.loadRegimeResearch(isOnline = true, symbol = "XAUUSD", timeframe = Timeframe.H1)
        assertTrue(res.isLiveBackend)
        assertEquals(0.72, res.data.probabilities["STRONG_BULL_TREND"] ?: 0.0, 1e-6)
        assertEquals(0.18, res.data.probabilities["WEAK_TREND_DRIFT"] ?: 0.0, 1e-6)
        assertEquals(0.10, res.data.probabilities["NO_TRADE"] ?: 0.0, 1e-6)
    }

    @Test
    fun `offline strategy toggle updates paper shadow disabled flags`() = runTest {
        val before = repo.loadStrategiesAndManifests(isOnline = false).data
        assertEquals(10, before.first.size)
        assertTrue(before.second.loaded)

        val toggled = repo.toggleStrategy(isOnline = false, strategyId = "donchian_breakout", target = "paper", enabled = true)
        assertTrue(toggled.data.paperEnabled)
    }

    @Test
    fun `offline sweep includes both COMPLETED and FAILED or TIMEOUT trials`() = runTest {
        val res = repo.runSweep(
            isOnline = false,
            strategyId = "ma_trend_following",
            symbol = "XAUUSD",
            sweepType = "optuna",
            nTrials = 5,
        )
        assertEquals(5, res.data.totalTrials)
        assertTrue(res.data.completedTrials > 0)
        assertTrue(res.data.failedTrials > 0)
        assertTrue(res.data.trials.any { it.status == "FAILED" && !it.failureReason.isNullOrBlank() })
        assertTrue(res.data.trials.any { it.status == "TIMEOUT" && !it.failureReason.isNullOrBlank() })
    }

    @Test
    fun `offline self improvement enforces N_gte_30 guard and never auto promotes`() = runTest {
        val insuf = repo.runSelfImprovement(
            isOnline = false,
            strategyId = "ma_trend_following",
            symbol = "XAUUSD",
            minTradesForDiagnosis = 20,
        )
        assertEquals("INSUFFICIENT_SAMPLE", insuf.data.outcome)

        val pending = repo.runSelfImprovement(
            isOnline = false,
            strategyId = "liquidity_sweep_structure",
            symbol = "XAUUSD",
            minTradesForDiagnosis = 30,
        )
        assertEquals("CHALLENGER_PENDING_APPROVAL", pending.data.outcome)
    }

    @Test
    fun `object shaped equity_curve and JsonNull fields parse safely without throwing`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"backtests":[{"backtest_id":"bt-obj-1","strategy_ids":["ts_momentum"],"symbols":["XAUUSD"],"timeframe":"1h","metrics":{"total_return_pct":4.2,"sharpe_ratio":1.35},"equity_curve":[{"equity":100000.0},{"equity":100500.0},null]}]}""",
            ),
        )
        val btRes = repo.loadBacktests(isOnline = true)
        assertTrue(btRes.isLiveBackend)
        assertEquals(listOf(100000.0, 100500.0), btRes.data.first().equityCurve)

        server.enqueue(MockResponse().setBody("""{"quality_report":null,"passed":true}"""))
        server.enqueue(MockResponse().setBody("""{"bars":[]}"""))
        val ds = repo.loadDatasets(isOnline = false).data.first()
        val qRes = repo.loadDatasetQuality(isOnline = true, dataset = ds)
        assertTrue(qRes.isLiveBackend)
        assertEquals("PASSED", qRes.data.first.status)

        server.enqueue(
            MockResponse().setBody(
                """{"walk_forward":null,"purged_cv":null,"monte_carlo":null,"block_bootstrap":null,"cost_stress":null,"parameter_stability":null,"overfitting":null}""",
            ),
        )
        val valRes = repo.runValidation(isOnline = true, strategyId = "ts_momentum", symbol = "XAUUSD", timeframe = Timeframe.H1)
        assertTrue(valRes.isLiveBackend)
    }

    @Test
    fun `offline registry create transition rollback and approvals work with 64-char sha256`() = runTest {
        val created = repo.createRegistryVersion(isOnline = false, strategyId = "ts_momentum", version = "2.0.0")
        assertEquals(RegistryState.DRAFT, created.data.state)
        assertEquals(64, created.data.configSha256.length)

        val transitioned = repo.transitionRegistryVersion(
            isOnline = false,
            versionId = created.data.versionId,
            targetState = RegistryState.PENDING_APPROVAL,
            rationale = "Ready for review",
        )
        assertEquals(RegistryState.PENDING_APPROVAL, transitioned.data.state)

        val rolledBack = repo.rollbackRegistryVersion(
            isOnline = false,
            versionId = created.data.versionId,
            rationale = "Rollback test",
        )
        assertEquals(RegistryState.APPROVED, rolledBack.data.state)

        val approvals = repo.loadRegistryApprovals(isOnline = false, versionId = created.data.versionId)
        assertEquals(3, approvals.data.size)
    }

    @Test
    fun `offline report export produces valid CSV JSON HTML and PDF 1_4`() = runTest {
        val csv = repo.exportReport(isOnline = false, format = "csv", title = "ULTRON Report")
        assertTrue(csv.data.contains("section,key,value"))

        val json = repo.exportReport(isOnline = false, format = "json", title = "ULTRON Report")
        assertTrue(json.data.contains("\"feed_state\":\"FIXTURE\""))

        val html = repo.exportReport(isOnline = false, format = "html", title = "ULTRON Report")
        assertTrue(html.data.contains("<html>"))

        val pdf = repo.exportReport(isOnline = false, format = "pdf", title = "ULTRON Report")
        assertTrue(pdf.data.startsWith("%PDF-1.4"))
        assertTrue(pdf.data.contains("%%EOF"))
    }
}
