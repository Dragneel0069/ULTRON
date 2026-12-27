package com.ultron.mobile.data

import com.ultron.mobile.network.UltronApiClient
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Before
import org.junit.Test

class BackendConfigStoreTest {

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
    fun `probeBackend returns CONNECTED on HTTP 200 ready response`() = runTest {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"status":"ready","core_db":true,"lab_db":true,"ts_utc":"2026-12-27T09:00:00Z"}""")
        )
        val store = BackendConfigStore(UltronApiClient())
        val url = server.url("/").toString()

        val result = store.probeBackend(url)
        assertEquals(BackendStatus.CONNECTED, result.status)
        assertEquals(BackendStatus.CONNECTED, store.backendStatus.value)
        assertNotNull(result.readyResponse)
        assertEquals("ready", result.readyResponse?.status)
    }

    @Test
    fun `probeBackend falls back to STANDALONE_FIXTURE on HTTP 401 without login wall`() = runTest {
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"Unauthorized"}"""))
        val store = BackendConfigStore(UltronApiClient())
        val url = server.url("/").toString()

        val result = store.probeBackend(url)
        assertEquals(BackendStatus.STANDALONE_FIXTURE, result.status)
        assertEquals(BackendStatus.STANDALONE_FIXTURE, store.backendStatus.value)
    }

    @Test
    fun `probeBackend falls back to STANDALONE_FIXTURE when unreachable`() = runTest {
        val url = server.url("/").toString()
        server.shutdown()

        val store = BackendConfigStore(UltronApiClient())
        val result = store.probeBackend(url)
        assertEquals(BackendStatus.STANDALONE_FIXTURE, result.status)
        assertEquals(BackendStatus.STANDALONE_FIXTURE, store.backendStatus.value)
    }
}
