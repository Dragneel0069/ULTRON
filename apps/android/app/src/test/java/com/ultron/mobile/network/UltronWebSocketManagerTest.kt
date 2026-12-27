package com.ultron.mobile.network

import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test

class UltronWebSocketManagerTest {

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
    fun `toWebSocketUrl converts http and https schemes cleanly`() {
        assertEquals(
            "ws://10.0.2.2:8000/ws/market",
            UltronWebSocketManager.toWebSocketUrl("http://10.0.2.2:8000/", "/ws/market")
        )
        assertEquals(
            "wss://ultron.example.com/ws/signals",
            UltronWebSocketManager.toWebSocketUrl("https://ultron.example.com", "ws/signals")
        )
    }

    @Test
    fun `connects to MockWebServer and emits parsed WsEnvelope`() = runBlocking {
        server.enqueue(
            MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    webSocket.send(
                        """{"type":"market.connected","seq":1,"ts_utc":"2026-12-27T09:00:00Z","data":{"channel":"market"}}"""
                    )
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(code, reason)
                }
            })
        )

        val manager = UltronWebSocketManager()
        val eventDeferred = async(start = CoroutineStart.UNDISPATCHED) {
            withTimeout(10_000) {
                manager.events.first()
            }
        }
        manager.connect(server.url("/").toString(), WsChannel.MARKET)

        val event = eventDeferred.await()
        assertEquals(WsChannel.MARKET, event.channel)
        assertEquals("market.connected", event.envelope.type)
        assertEquals(1L, event.envelope.seq)
        manager.disconnectAll()
    }
}
