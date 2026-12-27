package com.ultron.mobile.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.ultron.mobile.data.BackendConfigStore
import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.BrokerConnectionRequest
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.network.UltronWebSocketManager
import com.ultron.mobile.network.WsChannel
import com.ultron.mobile.network.WsConnectionState
import com.ultron.mobile.offline.OfflineBar
import com.ultron.mobile.offline.OfflineCalendarEvent
import com.ultron.mobile.offline.OfflinePortfolioSnapshot
import com.ultron.mobile.offline.OfflineRegimeSnapshot
import com.ultron.mobile.offline.OfflineSignal
import com.ultron.mobile.offline.OfflineTick
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.ui.broker.BrokerRepository
import com.ultron.mobile.ui.broker.BrokerUiState
import com.ultron.mobile.ui.commandcenter.CommandCenterRepository
import com.ultron.mobile.ui.commandcenter.CommandCenterUiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class UltronViewModel(
    val apiClient: UltronApiClient = UltronApiClient(),
    private val configStore: BackendConfigStore = BackendConfigStore(apiClient),
    private val webSocketManager: UltronWebSocketManager = UltronWebSocketManager(),
    val offlineEngine: StandaloneOfflineEngine = StandaloneOfflineEngine(),
    private val credentialStore: BrokerCredentialStore = BrokerCredentialStore(),
    private val brokerRepository: BrokerRepository = BrokerRepository(apiClient, credentialStore),
    private val commandCenterRepository: CommandCenterRepository = CommandCenterRepository(apiClient, offlineEngine),
    autoProbeOnInit: Boolean = true,
) : ViewModel() {

    val baseUrl: StateFlow<String> = configStore.baseUrl
    val backendStatus: StateFlow<BackendStatus> = configStore.backendStatus
    val lastProbeMessage: StateFlow<String> = configStore.lastProbeMessage
    val wsStates: StateFlow<Map<WsChannel, WsConnectionState>> = webSocketManager.connectionStates

    val brokerState: StateFlow<BrokerUiState> = brokerRepository.uiState
    val commandCenterState: StateFlow<CommandCenterUiState> = commandCenterRepository.uiState

    private val _feedState = MutableStateFlow(DataFeedState.FIXTURE)
    val feedState: StateFlow<DataFeedState> = _feedState.asStateFlow()

    private val _operatingMode = MutableStateFlow(OperatingMode.PAPER)
    val operatingMode: StateFlow<OperatingMode> = _operatingMode.asStateFlow()

    private val _displayTimezone = MutableStateFlow(DisplayTimezone.UTC)
    val displayTimezone: StateFlow<DisplayTimezone> = _displayTimezone.asStateFlow()

    private val _selectedSymbol = MutableStateFlow("XAUUSD")
    val selectedSymbol: StateFlow<String> = _selectedSymbol.asStateFlow()

    private val _isProbing = MutableStateFlow(false)
    val isProbing: StateFlow<Boolean> = _isProbing.asStateFlow()

    init {
        if (autoProbeOnInit) {
            probeBackend(configStore.baseUrl.value)
        }
    }

    fun probeBackend(url: String) {
        viewModelScope.launch {
            _isProbing.value = true
            val result = configStore.probeBackend(url)
            _feedState.value = when (result.status) {
                BackendStatus.CONNECTED -> DataFeedState.PAPER
                BackendStatus.STANDALONE_FIXTURE -> DataFeedState.FIXTURE
            }
            if (result.status == BackendStatus.CONNECTED) {
                webSocketManager.connectAll(result.baseUrl)
                brokerRepository.refreshStatus()
                commandCenterRepository.refreshAll(
                    backendStatus = result.status,
                    symbol = _selectedSymbol.value,
                    timeframe = commandCenterState.value.timeframe,
                )
            } else {
                webSocketManager.disconnectAll()
                commandCenterRepository.refreshAll(
                    backendStatus = result.status,
                    symbol = _selectedSymbol.value,
                    timeframe = commandCenterState.value.timeframe,
                )
            }
            _operatingMode.value = commandCenterState.value.operatingMode
            _isProbing.value = false
        }
    }

    fun toggleTimezone() {
        _displayTimezone.value = when (_displayTimezone.value) {
            DisplayTimezone.UTC -> DisplayTimezone.IST
            DisplayTimezone.IST -> DisplayTimezone.UTC
        }
    }

    fun selectSymbol(symbol: String) {
        _selectedSymbol.value = symbol
        viewModelScope.launch {
            commandCenterRepository.refreshAll(
                backendStatus = backendStatus.value,
                symbol = symbol,
                timeframe = commandCenterState.value.timeframe,
            )
        }
    }

    fun selectTimeframe(timeframe: Timeframe) {
        viewModelScope.launch {
            commandCenterRepository.refreshAll(
                backendStatus = backendStatus.value,
                symbol = _selectedSymbol.value,
                timeframe = timeframe,
            )
        }
    }

    fun refreshCommandCenter() {
        viewModelScope.launch {
            commandCenterRepository.refreshAll(
                backendStatus = backendStatus.value,
                symbol = _selectedSymbol.value,
                timeframe = commandCenterState.value.timeframe,
            )
            _operatingMode.value = commandCenterState.value.operatingMode
        }
    }

    // --- Command Center Actions ---
    fun controlReplay(action: String, speed: Double? = null, seekIndex: Int? = null) {
        viewModelScope.launch {
            commandCenterRepository.controlReplay(action, speed, seekIndex, backendStatus.value)
        }
    }

    fun runAiWorkflow() {
        viewModelScope.launch {
            commandCenterRepository.runAiWorkflow(
                symbol = _selectedSymbol.value,
                timeframe = commandCenterState.value.timeframe,
                backendStatus = backendStatus.value,
            )
        }
    }

    fun evaluateSignals() {
        viewModelScope.launch {
            commandCenterRepository.evaluateSignals(_selectedSymbol.value, backendStatus.value)
        }
    }

    fun submitManualOrder(symbol: String, side: String, lots: Double, sl: Double, tp: Double?) {
        viewModelScope.launch {
            commandCenterRepository.submitManualOrder(symbol, side, lots, sl, tp, backendStatus.value)
        }
    }

    fun closePosition(positionId: String, exitPrice: Double?) {
        viewModelScope.launch {
            commandCenterRepository.closePosition(positionId, exitPrice, backendStatus.value)
        }
    }

    fun cancelOrder(orderId: String) {
        viewModelScope.launch {
            commandCenterRepository.cancelOrder(orderId, backendStatus.value)
        }
    }

    fun reconcileOrder(orderId: String) {
        viewModelScope.launch {
            commandCenterRepository.reconcileOrder(orderId, backendStatus.value)
        }
    }

    fun toggleKillSwitch(active: Boolean, reason: String) {
        viewModelScope.launch {
            commandCenterRepository.toggleKillSwitch(active, reason, backendStatus.value)
            _operatingMode.value = commandCenterState.value.operatingMode
        }
    }

    fun createJournalEntry(symbol: String, category: String, title: String, body: String, tags: List<String>, pnl: Double?) {
        viewModelScope.launch {
            commandCenterRepository.createJournalEntry(symbol, category, title, body, tags, pnl, backendStatus.value)
        }
    }

    fun deleteJournalEntry(entryId: String) {
        viewModelScope.launch {
            commandCenterRepository.deleteJournalEntry(entryId, backendStatus.value)
        }
    }

    fun exportJournal(format: String) {
        viewModelScope.launch {
            commandCenterRepository.exportJournal(format, backendStatus.value)
        }
    }

    fun requestModeConfirmToken() {
        viewModelScope.launch {
            commandCenterRepository.requestModeConfirmToken(backendStatus.value)
        }
    }

    fun transitionOperatingMode(targetMode: OperatingMode, reason: String) {
        viewModelScope.launch {
            commandCenterRepository.transitionOperatingMode(targetMode, reason, backendStatus.value)
            _operatingMode.value = commandCenterState.value.operatingMode
        }
    }

    // --- Broker Login Actions ---
    fun refreshBrokerStatus() {
        viewModelScope.launch { brokerRepository.refreshStatus() }
    }

    fun connectPaperBroker() {
        viewModelScope.launch { brokerRepository.connectPaper() }
    }

    fun connectSimulatedBroker() {
        viewModelScope.launch { brokerRepository.connectSimulated() }
    }

    fun connectOandaBroker(env: String, accountId: String, apiToken: String) {
        viewModelScope.launch { brokerRepository.connectOanda(env, accountId, apiToken) }
    }

    fun connectMt5Broker(bridgeUrl: String, bridgeToken: String, bridgeHmacSecret: String, login: String, server: String) {
        viewModelScope.launch { brokerRepository.connectMt5(bridgeUrl, bridgeToken, bridgeHmacSecret, login, server) }
    }

    fun testBrokerConnection(request: BrokerConnectionRequest) {
        viewModelScope.launch { brokerRepository.testConnection(request) }
    }

    fun disconnectBroker() {
        viewModelScope.launch { brokerRepository.disconnect() }
    }

    fun saveOandaLocal(env: String, accountId: String, apiToken: String) {
        brokerRepository.saveOandaCredentialsLocally(env, accountId, apiToken)
    }

    fun saveMt5Local(bridgeUrl: String, bridgeToken: String, bridgeHmacSecret: String, login: String, server: String) {
        brokerRepository.saveMt5CredentialsLocally(bridgeUrl, bridgeToken, bridgeHmacSecret, login, server)
    }

    fun clearLocalBrokerCredentials() {
        brokerRepository.clearLocalCredentials()
    }

    fun discoverMt5Terminals() {
        viewModelScope.launch { brokerRepository.discoverMt5Terminals() }
    }

    fun fetchMt5MarketWatch() {
        viewModelScope.launch { brokerRepository.fetchMt5MarketWatch() }
    }

    fun fetchMt5Chart(symbol: String, timeframe: Timeframe) {
        viewModelScope.launch { brokerRepository.fetchMt5Chart(symbol, timeframe) }
    }

    // --- M2 compatibility helpers ---
    fun supportedSymbols(): List<String> = offlineEngine.supportedInstruments().map { it.canonicalSymbol }

    fun currentPortfolio(): OfflinePortfolioSnapshot = offlineEngine.getPortfolioSnapshot(_feedState.value)

    fun currentSignals(): List<OfflineSignal> = offlineEngine.getSampleSignals(_feedState.value)

    fun currentBars(symbol: String = _selectedSymbol.value): List<OfflineBar> =
        offlineEngine.getBars(symbol, Timeframe.H1, count = 12, feedState = _feedState.value)

    fun currentTick(symbol: String = _selectedSymbol.value): OfflineTick =
        offlineEngine.getLatestTick(symbol, feedState = _feedState.value)

    fun currentRegime(symbol: String = _selectedSymbol.value): OfflineRegimeSnapshot =
        offlineEngine.getRegimeSnapshot(symbol, Timeframe.H1, feedState = _feedState.value)

    fun currentCalendar(): List<OfflineCalendarEvent> =
        offlineEngine.getCalendarEvents(feedState = _feedState.value)

    override fun onCleared() {
        super.onCleared()
        webSocketManager.disconnectAll()
    }
}
