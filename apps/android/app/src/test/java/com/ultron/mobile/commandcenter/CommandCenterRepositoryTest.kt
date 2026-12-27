package com.ultron.mobile.commandcenter

import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.ui.commandcenter.CommandCenterRepository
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

class CommandCenterRepositoryTest {

    private lateinit var server: MockWebServer
    private lateinit var apiClient: UltronApiClient
    private lateinit var repo: CommandCenterRepository

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        apiClient = UltronApiClient(initialBaseUrl = server.url("/").toString())
        repo = CommandCenterRepository(
            apiClient = apiClient,
            offlineEngine = StandaloneOfflineEngine(),
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `submitManualOrder rejects missing or non-positive stop loss`() = runTest {
        val rejected = repo.submitManualOrder(
            symbol = "XAUUSD",
            side = "BUY",
            lots = 0.10,
            stopLoss = 0.0,
            takeProfit = 2670.0,
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertFalse(rejected)
        assertTrue(repo.uiState.value.lastErrorMessage.orEmpty().contains("Stop Loss"))

        val accepted = repo.submitManualOrder(
            symbol = "XAUUSD",
            side = "BUY",
            lots = 0.10,
            stopLoss = 2630.0,
            takeProfit = 2670.0,
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertTrue(accepted)
        assertEquals("FILLED", repo.uiState.value.orders.first().status)
    }

    @Test
    fun `ULTRON_ENABLE_LIVE_AUTOMATIC=false blocks LIVE_AUTOMATIC transition`() = runTest {
        val ok = repo.transitionOperatingMode(
            targetMode = OperatingMode.LIVE_AUTOMATIC,
            reason = "Attempt live automatic",
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertFalse(ok)
        assertEquals(OperatingMode.PAPER, repo.uiState.value.operatingMode)
        assertTrue(repo.uiState.value.lastErrorMessage.orEmpty().contains("ULTRON_ENABLE_LIVE_AUTOMATIC=false"))
    }

    @Test
    fun `SEMI_AUTOMATIC requires 30s confirm token and succeeds once issued`() = runTest {
        val withoutToken = repo.transitionOperatingMode(
            targetMode = OperatingMode.SEMI_AUTOMATIC,
            reason = "No token yet",
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertFalse(withoutToken)

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"token":"tok-backend-30s","purpose":"SEMI_AUTOMATIC"}""")
        )
        val token = repo.requestModeConfirmToken(BackendStatus.CONNECTED)
        assertEquals("tok-backend-30s", token)

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"operating_mode":"SEMI_AUTOMATIC"}""")
        )
        val withToken = repo.transitionOperatingMode(
            targetMode = OperatingMode.SEMI_AUTOMATIC,
            reason = "Operator confirmed",
            backendStatus = BackendStatus.CONNECTED,
        )
        assertTrue(withToken)
        assertEquals(OperatingMode.SEMI_AUTOMATIC, repo.uiState.value.operatingMode)
    }

    @Test
    fun `kill switch auto-downgrades to SIGNAL_ONLY and resets cleanly`() = runTest {
        repo.toggleKillSwitch(active = true, reason = "Emergency test", backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertTrue(repo.uiState.value.riskLimits.killSwitchActive)
        assertEquals(OperatingMode.SIGNAL_ONLY, repo.uiState.value.operatingMode)

        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"active":false}"""))
        val resetOk = repo.toggleKillSwitch(active = false, reason = "Reset", backendStatus = BackendStatus.CONNECTED)
        assertTrue(resetOk)
        assertFalse(repo.uiState.value.riskLimits.killSwitchActive)
        val req = server.takeRequest()
        assertTrue(req.path.orEmpty().contains("/api/v1/risk/kill-switch/reset?require_flat=true"))
    }

    @Test
    fun `closePosition sends exit_price JSON body and marks position CLOSED`() = runTest {
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"position_id":"pos-fix-001","exit_price":2648.0}"""))
        repo.closePosition("pos-fix-001", 2648.0, BackendStatus.CONNECTED)

        val req = server.takeRequest()
        assertEquals("/api/v1/positions/pos-fix-001/close", req.path)
        assertTrue(req.body.readUtf8().contains("2648.0"))
        assertEquals("CLOSED", repo.uiState.value.positions.first { it.positionId == "pos-fix-001" }.status)
    }

    @Test
    fun `journal CRUD and CSV JSON export work in offline mode`() = runTest {
        val initialCount = repo.uiState.value.journalEntries.size
        repo.createJournalEntry(
            symbol = "EURUSD",
            category = "TRADE_NOTE",
            title = "NY Reversal",
            body = "Clean liquidity sweep below Asian low",
            tags = listOf("EURUSD", "NY"),
            realizedPnl = 150.0,
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertEquals(initialCount + 1, repo.uiState.value.journalEntries.size)

        val csv = repo.exportJournal("csv", BackendStatus.STANDALONE_FIXTURE)
        assertTrue(csv.contains("entry_id,symbol,category"))
        assertTrue(csv.contains("NY Reversal"))

        val json = repo.exportJournal("json", BackendStatus.STANDALONE_FIXTURE)
        assertTrue(json.contains("\"NY Reversal\""))

        val createdId = repo.uiState.value.journalEntries.first().entryId
        repo.deleteJournalEntry(createdId, BackendStatus.STANDALONE_FIXTURE)
        assertEquals(initialCount, repo.uiState.value.journalEntries.size)
    }

    @Test
    fun `replay controls update cursor speed and preserve REPLAY feedState`() = runTest {
        repo.controlReplay("reset", backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertTrue(repo.uiState.value.replayState.active)
        assertEquals(DataFeedState.REPLAY, repo.uiState.value.replayState.feedState)

        val startCursor = repo.uiState.value.replayState.cursorIndex
        repo.controlReplay("step", backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertEquals(startCursor + 1, repo.uiState.value.replayState.cursorIndex)

        repo.controlReplay("speed", speed = 2.0, backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertEquals(2.0, repo.uiState.value.replayState.speedMultiplier, 1e-6)

        repo.controlReplay("resume", backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertFalse(repo.uiState.value.replayState.paused)
        assertNotNull(repo.uiState.value.lastActionMessage)
    }

    @Test
    fun `submitManualOrder rejects NaN stopLoss and does not fabricate order on CONNECTED HTTP 409`() = runTest {
        val nanRejected = repo.submitManualOrder(
            symbol = "XAUUSD",
            side = "BUY",
            lots = 0.10,
            stopLoss = Double.NaN,
            takeProfit = 2670.0,
            backendStatus = BackendStatus.STANDALONE_FIXTURE,
        )
        assertFalse(nanRejected)

        val initialOrderCount = repo.uiState.value.orders.size
        val initialPosCount = repo.uiState.value.positions.size
        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"detail":"Risk veto"}"""))

        val ok = repo.submitManualOrder(
            symbol = "XAUUSD",
            side = "BUY",
            lots = 0.10,
            stopLoss = 2630.0,
            takeProfit = 2670.0,
            backendStatus = BackendStatus.CONNECTED,
        )
        assertFalse(ok)
        assertEquals(initialOrderCount, repo.uiState.value.orders.size)
        assertEquals(initialPosCount, repo.uiState.value.positions.size)
        assertTrue(repo.uiState.value.lastErrorMessage.orEmpty().contains("409"))
    }

    @Test
    fun `kill switch reset HTTP 409 keeps killSwitchActive true when CONNECTED`() = runTest {
        repo.toggleKillSwitch(active = true, reason = "Emergency", backendStatus = BackendStatus.STANDALONE_FIXTURE)
        assertTrue(repo.uiState.value.riskLimits.killSwitchActive)

        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"detail":"Open positions exist"}"""))
        val resetOk = repo.toggleKillSwitch(active = false, reason = "Try reset", backendStatus = BackendStatus.CONNECTED)
        assertFalse(resetOk)
        assertTrue(repo.uiState.value.riskLimits.killSwitchActive)
        assertEquals(OperatingMode.SIGNAL_ONLY, repo.uiState.value.operatingMode)
        assertTrue(repo.uiState.value.lastErrorMessage.orEmpty().contains("409"))
    }

    @Test
    fun `closePosition cancelOrder and transitionOperatingMode do not mutate local state on HTTP error or network failure`() = runTest {
        server.enqueue(MockResponse().setResponseCode(400).setBody("""{"detail":"Non-paper broker"}"""))
        val closeOk = repo.closePosition("pos-fix-001", 2648.0, BackendStatus.CONNECTED)
        assertFalse(closeOk)
        assertEquals("OPEN", repo.uiState.value.positions.first { it.positionId == "pos-fix-001" }.status)

        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"detail":"Cannot cancel filled order"}"""))
        val cancelOk = repo.cancelOrder("ord-fix-001", BackendStatus.CONNECTED)
        assertFalse(cancelOk)
        assertEquals("FILLED", repo.uiState.value.orders.first { it.orderId == "ord-fix-001" }.status)

        // Issue token, then simulate network failure (shutdown server) during transitionOperatingMode
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"token":"tok-single-use"}"""))
        repo.requestModeConfirmToken(BackendStatus.CONNECTED)
        server.shutdown()

        val modeOk = repo.transitionOperatingMode(
            targetMode = OperatingMode.SEMI_AUTOMATIC,
            reason = "Network down test",
            backendStatus = BackendStatus.CONNECTED,
        )
        assertFalse(modeOk)
        assertEquals(OperatingMode.PAPER, repo.uiState.value.operatingMode)
        assertTrue(repo.uiState.value.lastErrorMessage.orEmpty().contains("failed"))
    }

    @Test
    fun `successful SEMI_AUTOMATIC transition clears single-use confirmToken`() = runTest {
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"token":"tok-once"}"""))
        repo.requestModeConfirmToken(BackendStatus.CONNECTED)
        assertNotNull(repo.uiState.value.confirmToken)

        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"operating_mode":"SEMI_AUTOMATIC"}"""))
        val ok = repo.transitionOperatingMode(
            targetMode = OperatingMode.SEMI_AUTOMATIC,
            reason = "Single use check",
            backendStatus = BackendStatus.CONNECTED,
        )
        assertTrue(ok)
        assertEquals(null, repo.uiState.value.confirmToken)
        assertEquals(null, repo.uiState.value.confirmTokenExpiresAtUtc)
    }
}
