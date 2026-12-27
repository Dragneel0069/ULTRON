package com.ultron.mobile.broker

import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.BrokerConnectionRequest
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.security.InMemoryCredentialBackend
import com.ultron.mobile.ui.broker.BrokerRepository
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class BrokerRepositoryTest {

    private lateinit var server: MockWebServer
    private lateinit var apiClient: UltronApiClient
    private lateinit var credStore: BrokerCredentialStore
    private lateinit var repo: BrokerRepository

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        apiClient = UltronApiClient(initialBaseUrl = server.url("/").toString())
        credStore = BrokerCredentialStore(InMemoryCredentialBackend())
        repo = BrokerRepository(apiClient = apiClient, credentialStore = credStore)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `connectOanda saves encrypted credentials and parses ONLINE status`() = runTest {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "active_broker": "oanda",
                      "state": "ONLINE",
                      "account_id": "101-004-12345",
                      "environment": "practice",
                      "details": {"api_token": "raw-should-be-redacted"},
                      "reconciliation_required": false
                    }
                    """.trimIndent()
                )
        )

        val state = repo.connectOanda(
            env = "practice",
            accountId = "101-004-12345",
            apiToken = "oanda-secret-token-xyz",
            saveLocally = true,
        )

        assertEquals("oanda", state.activeBroker)
        assertEquals("ONLINE", state.state)
        assertEquals("101-004-12345", state.accountId)
        assertFalse(state.reconciliationRequired)
        assertTrue(credStore.hasOandaCredentials())
        assertFalse(state.details["api_token"].orEmpty().contains("raw-should-be-redacted"))
    }

    @Test
    fun `refreshStatus returns BLOCKED on HTTP 401 without crashing`() = runTest {
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"Unauthorized"}"""))

        val state = repo.refreshStatus()
        assertEquals("BLOCKED", state.state)
    }

    @Test
    fun `testConnection returns reachable result and disconnect reverts to paper`() = runTest {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"reachable":true,"state":"ONLINE","message":"OANDA practice OK"}""")
        )
        val tested = repo.testConnection(
            BrokerConnectionRequest(brokerType = "oanda", oandaEnv = "practice", oandaAccountId = "acc-1", oandaApiToken = "tok-1")
        )
        assertEquals(true, tested.testReachable)
        assertTrue(tested.testResultMessage.orEmpty().contains("OANDA practice OK"))

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"active_broker":"paper","state":"ONLINE","account_id":"paper-default","environment":"paper","reconciliation_required":false}""")
        )
        val disconnected = repo.disconnect()
        assertEquals("paper", disconnected.activeBroker)
        assertEquals("ONLINE", disconnected.state)
    }

    @Test
    fun `MT5 discovery filters Market Watch to closed-scope FX and XAUUSD only`() = runTest {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "terminals": [
                        {"terminal_id":"t1","name":"MT5 Demo","company":"MetaQuotes","server":"MetaQuotes-Demo","login":"5001","connected":true}
                      ]
                    }
                    """.trimIndent()
                )
        )
        val terminals = repo.discoverMt5Terminals()
        assertEquals(1, terminals.size)
        assertEquals("MetaQuotes-Demo", terminals.first().server)

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "symbols": [
                        {"symbol":"XAUUSD","bid":2645.1,"ask":2645.5,"spread_pips":4.0},
                        {"symbol":"BTCUSD","bid":95000.0,"ask":95050.0,"spread_pips":50.0},
                        {"symbol":"EURUSD","bid":1.0840,"ask":1.0842,"spread_pips":2.0}
                      ]
                    }
                    """.trimIndent()
                )
        )
        val watch = repo.fetchMt5MarketWatch()
        assertEquals(2, watch.size)
        assertEquals(listOf("XAUUSD", "EURUSD"), watch.map { it.symbol })

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "bars": [
                        {"open_time_utc":"2026-12-27T08:00:00Z","close_time_utc":"2026-12-27T09:00:00Z","open":2640.0,"high":2648.0,"low":2638.0,"close":2645.5,"volume":120.0,"feed_state":"DELAYED"}
                      ]
                    }
                    """.trimIndent()
                )
        )
        val chart = repo.fetchMt5Chart("XAUUSD", Timeframe.H1)
        assertEquals(1, chart.size)
        assertEquals(2645.5, chart.first().close, 1e-6)
    }

    @Test
    fun `MT5 discovery and chart fall back to id-label-mode and epoch time`() = runTest {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "terminals": [
                        {"id":"mt5-bridge","label":"5001","mode":"bridge","connected":true}
                      ]
                    }
                    """.trimIndent()
                )
        )
        val terminals = repo.discoverMt5Terminals()
        assertEquals(1, terminals.size)
        assertEquals("mt5-bridge", terminals.first().terminalId)
        assertEquals("5001", terminals.first().name)
        assertEquals("bridge", terminals.first().server)
        assertTrue(terminals.first().connected)

        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                      "bars": [
                        {"time":1766822400,"open":2640.0,"high":2648.0,"low":2638.0,"close":2645.5}
                      ]
                    }
                    """.trimIndent()
                )
        )
        val chart = repo.fetchMt5Chart("XAUUSD", Timeframe.H1)
        assertEquals(1, chart.size)
        assertEquals("2025-12-27T08:00:00Z", chart.first().openTimeUtc.toString())
        assertEquals(2645.5, chart.first().close, 1e-6)
    }
}
