package com.ultron.mobile.commandcenter

import com.ultron.mobile.data.BackendConfigStore
import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.network.UltronWebSocketManager
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.security.InMemoryCredentialBackend
import com.ultron.mobile.ui.UltronViewModel
import com.ultron.mobile.ui.broker.BrokerRepository
import com.ultron.mobile.ui.commandcenter.CommandCenterRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class UltronViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private lateinit var server: MockWebServer
    private lateinit var wsManager: UltronWebSocketManager

    @Before
    fun setUp() {
        Dispatchers.setMain(testDispatcher)
        server = MockWebServer()
        server.start()
        wsManager = UltronWebSocketManager()
    }

    @After
    fun tearDown() {
        wsManager.disconnectAll()
        server.shutdown()
        Dispatchers.resetMain()
    }

    private fun createViewModel(): UltronViewModel {
        val baseUrl = server.url("/").toString()
        val apiClient = UltronApiClient(initialBaseUrl = baseUrl)
        val configStore = BackendConfigStore(apiClient = apiClient, initialUrl = baseUrl)
        val offlineEngine = StandaloneOfflineEngine()
        val credStore = BrokerCredentialStore(InMemoryCredentialBackend())
        val brokerRepo = BrokerRepository(apiClient, credStore)
        val ccRepo = CommandCenterRepository(apiClient, offlineEngine)
        return UltronViewModel(
            apiClient = apiClient,
            configStore = configStore,
            webSocketManager = wsManager,
            offlineEngine = offlineEngine,
            credentialStore = credStore,
            brokerRepository = brokerRepo,
            commandCenterRepository = ccRepo,
            autoProbeOnInit = false,
        )
    }

    @Test
    fun `probeBackend switches to STANDALONE_FIXTURE on 401 and toggles timezone`() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"Unauthorized"}"""))

        val vm = createViewModel()
        vm.probeBackend(server.url("/").toString())
        withTimeout(5_000) {
            vm.lastProbeMessage.first { it.contains("401") }
        }

        assertEquals(BackendStatus.STANDALONE_FIXTURE, vm.backendStatus.value)
        assertEquals(DataFeedState.FIXTURE, vm.feedState.value)

        assertEquals(DisplayTimezone.UTC, vm.displayTimezone.value)
        vm.toggleTimezone()
        assertEquals(DisplayTimezone.IST, vm.displayTimezone.value)
    }

    @Test
    fun `probeBackend connects when health ready returns 200`() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"status":"ok","core_db":true,"lab_db":true}"""))
        repeat(12) { server.enqueue(MockResponse().setResponseCode(404)) }

        val vm = createViewModel()
        vm.probeBackend(server.url("/").toString())
        withTimeout(5_000) {
            vm.backendStatus.first { it == BackendStatus.CONNECTED }
            vm.feedState.first { it == DataFeedState.PAPER }
        }

        assertEquals(BackendStatus.CONNECTED, vm.backendStatus.value)
        assertEquals(DataFeedState.PAPER, vm.feedState.value)
    }

    @Test
    fun `kill switch and LIVE_AUTOMATIC guard work through UltronViewModel`() = runBlocking {
        val vm = createViewModel()

        vm.transitionOperatingMode(OperatingMode.LIVE_AUTOMATIC, "blocked test")
        withTimeout(5_000) {
            vm.commandCenterState.first { it.lastErrorMessage?.contains("ULTRON_ENABLE_LIVE_AUTOMATIC=false") == true }
        }
        assertEquals(OperatingMode.PAPER, vm.operatingMode.value)
        assertTrue(vm.commandCenterState.value.lastErrorMessage.orEmpty().contains("ULTRON_ENABLE_LIVE_AUTOMATIC=false"))

        vm.toggleKillSwitch(true, "VM test halt")
        withTimeout(5_000) {
            vm.operatingMode.first { it == OperatingMode.SIGNAL_ONLY }
        }
        assertEquals(OperatingMode.SIGNAL_ONLY, vm.operatingMode.value)
        assertTrue(vm.commandCenterState.value.riskLimits.killSwitchActive)
    }
}
