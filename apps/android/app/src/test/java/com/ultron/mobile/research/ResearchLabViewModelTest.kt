package com.ultron.mobile.research

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.ui.research.RegistryState
import com.ultron.mobile.ui.research.ResearchCategory
import com.ultron.mobile.ui.research.ResearchLabRepository
import com.ultron.mobile.ui.research.ResearchLabViewModel
import com.ultron.mobile.ui.research.ResearchTab
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ResearchLabViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private lateinit var server: MockWebServer
    private lateinit var vm: ResearchLabViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(testDispatcher)
        server = MockWebServer()
        server.start()
        val apiClient = UltronApiClient(initialBaseUrl = server.url("/").toString())
        val offlineEngine = StandaloneOfflineEngine()
        val repo = ResearchLabRepository(apiClient, offlineEngine)
        vm = ResearchLabViewModel(repo)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
        server.shutdown()
    }

    @Test
    fun `switching across all 21 tabs populates state in offline mode`() = runTest {
        ResearchTab.entries.forEach { tab ->
            vm.selectTab(tab)
            assertEquals(tab, vm.uiState.value.activeTab)
            assertFalse(vm.uiState.value.isLoading)
        }
        assertNotNull(vm.uiState.value.overview)
        assertTrue(vm.uiState.value.datasets.isNotEmpty())
        assertNotNull(vm.uiState.value.indicators)
        assertNotNull(vm.uiState.value.marketStructure)
        assertNotNull(vm.uiState.value.regimeResearch)
        assertEquals(10, vm.uiState.value.strategies.size)
        assertTrue(vm.uiState.value.signals.isNotEmpty())
        assertTrue(vm.uiState.value.backtests.isNotEmpty())
        assertNotNull(vm.uiState.value.validation)
        assertTrue(vm.uiState.value.holdouts.isNotEmpty())
        assertTrue(vm.uiState.value.experiments.isNotEmpty())
        assertTrue(vm.uiState.value.selfImprovementCycles.isNotEmpty())
        assertTrue(vm.uiState.value.shadowEvaluations.isNotEmpty())
        assertEquals(12, vm.uiState.value.registryVersions.size)
        assertNotNull(vm.uiState.value.agentGatewayStatus)
        assertTrue(vm.uiState.value.agentRuns.isNotEmpty())
        assertNotNull(vm.uiState.value.reportSummary)
    }

    @Test
    fun `category filter narrows visible tabs and updates activeTab`() = runTest {
        vm.selectCategory(ResearchCategory.GOVERNANCE_REPORTS)
        val visible = vm.visibleTabsFor()
        assertEquals(4, visible.size)
        assertTrue(vm.uiState.value.activeTab in visible)
    }

    @Test
    fun `runBacktest and runPortfolioBacktest append runs with cost attribution`() = runTest {
        vm.selectTab(ResearchTab.BACKTEST_STUDIO)
        val initialCount = vm.uiState.value.backtests.size

        vm.runBacktest(
            strategyId = "ts_momentum",
            symbol = "XAUUSD",
            timeframe = Timeframe.H1,
            initialCapital = 100_000.0,
            spreadMult = 1.5,
            slippagePips = 0.8,
            delayBars = 1,
            includeSwap = true,
            includeWeekendGaps = true,
        )
        assertEquals(initialCount + 1, vm.uiState.value.backtests.size)
        val latest = vm.uiState.value.selectedBacktest
        assertNotNull(latest)
        assertTrue(latest!!.metrics.totalCostDragAcct > 0.0)
        assertTrue(latest.equityCurve.size >= 10)

        vm.togglePortfolioSymbol("GBPUSD")
        vm.runPortfolioBacktest()
        assertNotNull(vm.uiState.value.portfolioBacktest)
        assertTrue(vm.uiState.value.portfolioBacktest!!.symbols.contains("GBPUSD"))
    }

    @Test
    fun `runSweep and stepShadow and runAgents update ViewModel state`() = runTest {
        vm.runSweep("ma_trend_following", "XAUUSD", "grid", 4)
        assertNotNull(vm.uiState.value.sweepResult)
        assertEquals(4, vm.uiState.value.sweepResult!!.totalTrials)

        vm.stepShadow("ts_momentum", "ver-dbk-102")
        assertTrue(vm.uiState.value.shadowEvaluations.any { it.recommendation == "READY_FOR_APPROVAL_REVIEW" })

        vm.runAgents("EURUSD", Timeframe.H4)
        assertTrue(vm.uiState.value.agentRuns.any { it.symbol == "EURUSD" })
        assertTrue(vm.uiState.value.agentEvidence.isNotEmpty())
    }

    @Test
    fun `action fallback updates sourceLabel and feedState to FIXTURE on HTTP 500`() {
        server.enqueue(MockResponse().setBody("""{"backtests":[]}"""))
        vm.setOnline(true)
        vm.selectTab(ResearchTab.BACKTEST_STUDIO)
        awaitCondition { !vm.uiState.value.isLoading && vm.uiState.value.sourceLabel == "CONNECTED" }
        assertEquals("CONNECTED", vm.uiState.value.sourceLabel)
        assertEquals(DataFeedState.PAPER, vm.uiState.value.feedState)

        server.enqueue(MockResponse().setResponseCode(500))
        vm.runBacktest("ts_momentum", "XAUUSD", Timeframe.H1, 100_000.0, 1.0, 0.5, 0, true, true)
        awaitCondition { !vm.uiState.value.isLoading && vm.uiState.value.sourceLabel == "STANDALONE (FIXTURE)" }
        assertEquals("STANDALONE (FIXTURE)", vm.uiState.value.sourceLabel)
        assertEquals(DataFeedState.FIXTURE, vm.uiState.value.feedState)
    }

    @Test
    fun `OPTIMIZATION_SWEEPS refreshes when isOnline toggles`() {
        vm.setOnline(false)
        vm.selectTab(ResearchTab.OPTIMIZATION_SWEEPS)
        assertEquals("STANDALONE (FIXTURE)", vm.uiState.value.sourceLabel)
        assertNotNull(vm.uiState.value.sweepResult)

        server.enqueue(
            MockResponse().setBody(
                """{"experiment_id":"exp-online-1","name":"xauusd_optuna_sweep","total_trials":2,"completed_trials":2,"failed_trials":0,"trials":[{"trial_id":"t1","trial_number":1,"status":"COMPLETED","objective_value":2.1}]}""",
            ),
        )
        vm.setOnline(true)
        vm.loadTab(ResearchTab.OPTIMIZATION_SWEEPS)
        awaitCondition { !vm.uiState.value.isLoading && vm.uiState.value.sweepResult?.experimentId == "exp-online-1" }
        assertEquals("CONNECTED", vm.uiState.value.sourceLabel)
        assertEquals(DataFeedState.PAPER, vm.uiState.value.feedState)
        assertEquals("exp-online-1", vm.uiState.value.sweepResult?.experimentId)
    }

    private fun awaitCondition(timeoutMs: Long = 2000L, predicate: () -> Boolean) {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (!predicate() && System.currentTimeMillis() < deadline) {
            Thread.sleep(10)
        }
    }

    @Test
    fun `registry filter transition rollback and PDF export work in ViewModel`() = runTest {
        vm.selectTab(ResearchTab.STRATEGY_REGISTRY)
        vm.setRegistryFilter(RegistryState.PENDING_APPROVAL.wireValue)
        assertEquals("PENDING_APPROVAL", vm.uiState.value.registryStateFilter)

        vm.createRegistryVersion("ts_momentum", "3.0.0")
        val created = vm.uiState.value.registryVersions.first()
        assertEquals(RegistryState.DRAFT, created.state)

        vm.transitionRegistryVersion(created.versionId, RegistryState.APPROVED, "Approve 3.0.0")
        assertEquals(RegistryState.APPROVED, vm.uiState.value.registryVersions.first { it.versionId == created.versionId }.state)

        vm.exportReport("pdf", "ULTRON Verification PDF")
        assertEquals("pdf", vm.uiState.value.exportedReportFormat)
        assertTrue(vm.uiState.value.exportedReportContent.startsWith("%PDF-1.4"))
    }
}
