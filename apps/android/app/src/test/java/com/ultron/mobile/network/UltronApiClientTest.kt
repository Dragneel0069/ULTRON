package com.ultron.mobile.network

import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class UltronApiClientTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `parses system health and broker endpoints while ignoring unknown keys`() = runTest {
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """
                {
                  "status": "ok",
                  "operating_mode": "PAPER",
                  "enable_live_automatic": false,
                  "display_timezone": "UTC",
                  "kill_switch_active": false,
                  "unknown_extra_field": 123,
                  "ws_subscribers": {"market": 1}
                }
                """.trimIndent()
            )
        )
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """
                {
                  "active_broker": "paper",
                  "state": "ONLINE",
                  "account_id": "paper-01",
                  "environment": "paper",
                  "reconciliation_required": false
                }
                """.trimIndent()
            )
        )

        val client = UltronApiClient(server.url("/").toString())
        val healthResp = client.service().getSystemHealth()
        assertTrue(healthResp.isSuccessful)
        assertEquals("PAPER", healthResp.body()?.operatingMode)
        assertEquals(1, healthResp.body()?.wsSubscribers?.get("market"))

        val brokerResp = client.service().getBrokerStatus()
        assertTrue(brokerResp.isSuccessful)
        assertEquals("paper", brokerResp.body()?.activeBroker)
        assertEquals("ONLINE", brokerResp.body()?.state)

        val req1 = server.takeRequest()
        assertEquals("/api/v1/health", req1.path)
        val req2 = server.takeRequest()
        assertEquals("/api/v1/broker/status", req2.path)
    }

    @Test
    fun `connectBroker posts BrokerConnectionRequest to expected path`() = runTest {
        server.enqueue(
            MockResponse().setResponseCode(200).setBody(
                """{"active_broker":"oanda","state":"ONLINE","account_id":"101-001","environment":"practice"}"""
            )
        )
        val client = UltronApiClient(server.url("/").toString())
        val resp = client.service().connectBroker(
            BrokerConnectionRequest(
                brokerType = "oanda",
                oandaAccountId = "101-001",
                oandaEnv = "practice",
            )
        )
        assertTrue(resp.isSuccessful)
        assertEquals("oanda", resp.body()?.activeBroker)
        val req = server.takeRequest()
        assertEquals("POST", req.method)
        assertEquals("/api/v1/broker/connect", req.path)
    }
}
