package com.ultron.mobile.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalance
import androidx.compose.material.icons.filled.CandlestickChart
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Science
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.VerifiedUser
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewmodel.compose.viewModel
import com.ultron.mobile.data.BackendConfigStore
import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.UniverseValidator
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.ui.broker.BrokerLoginScreen
import com.ultron.mobile.ui.commandcenter.CommandCenterHubScreen
import com.ultron.mobile.ui.commandcenter.CommandCenterSection
import com.ultron.mobile.ui.research.ResearchLabRoot
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronGold
import com.ultron.mobile.ui.theme.UltronRed
import com.ultron.mobile.ui.theme.UltronTheme

enum class UltronDestination(val label: String, val icon: ImageVector) {
    COMMAND_CENTER("Command", Icons.Default.Dashboard),
    RESEARCH_LAB("Research", Icons.Default.Science),
    LIVE_DATA("Live Data", Icons.Default.CandlestickChart),
    TESTING("Testing", Icons.Default.VerifiedUser),
    BROKER_LOGIN("Broker", Icons.Default.AccountBalance),
}

@Composable
private fun rememberUltronViewModel(): UltronViewModel {
    val context = LocalContext.current.applicationContext
    val factory = remember(context) {
        object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                return UltronViewModel(
                    credentialStore = BrokerCredentialStore.createEncrypted(context),
                ) as T
            }
        }
    }
    return viewModel(factory = factory)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun UltronApp(vm: UltronViewModel = rememberUltronViewModel()) {
    UltronTheme {
        val backendStatus by vm.backendStatus.collectAsState()
        val baseUrl by vm.baseUrl.collectAsState()
        val lastProbeMessage by vm.lastProbeMessage.collectAsState()
        val feedState by vm.feedState.collectAsState()
        val operatingMode by vm.operatingMode.collectAsState()
        val timezone by vm.displayTimezone.collectAsState()
        val selectedSymbol by vm.selectedSymbol.collectAsState()
        val isProbing by vm.isProbing.collectAsState()
        val wsStates by vm.wsStates.collectAsState()
        val brokerState by vm.brokerState.collectAsState()
        val commandCenterState by vm.commandCenterState.collectAsState()

        var currentDestination by remember { mutableStateOf(UltronDestination.COMMAND_CENTER) }
        var showServerDialog by remember { mutableStateOf(false) }

        Scaffold(
            topBar = {
                Column {
                    TopAppBar(
                        title = {
                            Text(
                                text = "ULTRON",
                                fontWeight = FontWeight.Bold,
                                color = UltronGold,
                            )
                        },
                        actions = {
                            TextButton(onClick = { vm.toggleTimezone() }) {
                                Text(timezone.label)
                            }
                            IconButton(onClick = { showServerDialog = true }) {
                                Icon(Icons.Default.Settings, contentDescription = "Server URL Settings")
                            }
                        },
                    )
                    StatusBanner(
                        backendStatus = backendStatus,
                        feedState = feedState,
                        operatingMode = operatingMode,
                        timezone = timezone,
                    )
                }
            },
            bottomBar = {
                NavigationBar {
                    UltronDestination.entries.forEach { dest ->
                        NavigationBarItem(
                            selected = currentDestination == dest,
                            onClick = { currentDestination = dest },
                            icon = { Icon(dest.icon, contentDescription = dest.label) },
                            label = { Text(dest.label) },
                        )
                    }
                }
            },
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .padding(horizontal = 16.dp, vertical = 8.dp),
            ) {
                when (currentDestination) {
                    UltronDestination.COMMAND_CENTER, UltronDestination.LIVE_DATA -> CommandCenterHubScreen(
                        state = commandCenterState,
                        supportedSymbols = vm.supportedSymbols(),
                        timezone = timezone,
                        baseUrl = baseUrl,
                        wsStates = wsStates,
                        mt5ChartBars = brokerState.mt5ChartBars,
                        initialSection = if (currentDestination == UltronDestination.LIVE_DATA) {
                            CommandCenterSection.LIVE_CHARTS
                        } else {
                            CommandCenterSection.OVERVIEW
                        },
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onSelectTimeframe = { vm.selectTimeframe(it) },
                        onToggleTimezone = { vm.toggleTimezone() },
                        onRefresh = { vm.refreshCommandCenter() },
                        onOpenServerSettings = { showServerDialog = true },
                        onReplayControl = { action, speed, seek -> vm.controlReplay(action, speed, seek) },
                        onRunAiWorkflow = { vm.runAiWorkflow() },
                        onEvaluateSignals = { vm.evaluateSignals() },
                        onSubmitManualOrder = { sym, side, lots, sl, tp -> vm.submitManualOrder(sym, side, lots, sl, tp) },
                        onClosePosition = { posId, exitPx -> vm.closePosition(posId, exitPx) },
                        onCancelOrder = { ordId -> vm.cancelOrder(ordId) },
                        onReconcileOrder = { ordId -> vm.reconcileOrder(ordId) },
                        onToggleKillSwitch = { active, reason -> vm.toggleKillSwitch(active, reason) },
                        onCreateJournalEntry = { sym, cat, title, body, tags, pnl ->
                            vm.createJournalEntry(sym, cat, title, body, tags, pnl)
                        },
                        onDeleteJournalEntry = { id -> vm.deleteJournalEntry(id) },
                        onExportJournal = { fmt -> vm.exportJournal(fmt) },
                        onRequestConfirmToken = { vm.requestModeConfirmToken() },
                        onTransitionMode = { mode, reason -> vm.transitionOperatingMode(mode, reason) },
                    )
                    UltronDestination.RESEARCH_LAB -> ResearchLabRoot(
                        apiClient = vm.apiClient,
                        offlineEngine = vm.offlineEngine,
                        isOnline = backendStatus == BackendStatus.CONNECTED,
                    )
                    UltronDestination.TESTING -> TestingScreen()
                    UltronDestination.BROKER_LOGIN -> BrokerLoginScreen(
                        brokerState = brokerState,
                        backendStatus = backendStatus,
                        baseUrl = baseUrl,
                        onRefreshStatus = { vm.refreshBrokerStatus() },
                        onConnectPaper = { vm.connectPaperBroker() },
                        onConnectSimulated = { vm.connectSimulatedBroker() },
                        onConnectOanda = { env, acc, tok -> vm.connectOandaBroker(env, acc, tok) },
                        onConnectMt5 = { url, tok, hmac, login, srv -> vm.connectMt5Broker(url, tok, hmac, login, srv) },
                        onTestConnection = { req -> vm.testBrokerConnection(req) },
                        onDisconnect = { vm.disconnectBroker() },
                        onSaveOandaLocal = { env, acc, tok -> vm.saveOandaLocal(env, acc, tok) },
                        onSaveMt5Local = { url, tok, hmac, login, srv -> vm.saveMt5Local(url, tok, hmac, login, srv) },
                        onClearLocalCredentials = { vm.clearLocalBrokerCredentials() },
                        onDiscoverMt5Terminals = { vm.discoverMt5Terminals() },
                        onFetchMt5MarketWatch = { vm.fetchMt5MarketWatch() },
                        onFetchMt5Chart = { sym, tf -> vm.fetchMt5Chart(sym, tf) },
                        onOpenServerSettings = { showServerDialog = true },
                    )
                }
            }
        }

        if (showServerDialog) {
            ServerConfigDialog(
                currentUrl = baseUrl,
                lastMessage = lastProbeMessage,
                isProbing = isProbing,
                onDismiss = { showServerDialog = false },
                onProbe = { url -> vm.probeBackend(url) },
            )
        }
    }
}

@Composable
private fun StatusBanner(
    backendStatus: BackendStatus,
    feedState: DataFeedState,
    operatingMode: OperatingMode,
    timezone: DisplayTimezone,
) {
    val bannerColor = when (backendStatus) {
        BackendStatus.CONNECTED -> UltronEmerald.copy(alpha = 0.18f)
        BackendStatus.STANDALONE_FIXTURE -> UltronAmber.copy(alpha = 0.18f)
    }
    val statusText = when (backendStatus) {
        BackendStatus.CONNECTED -> "BACKEND: CONNECTED"
        BackendStatus.STANDALONE_FIXTURE -> "BACKEND: STANDALONE (FIXTURE)"
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(bannerColor)
            .padding(horizontal = 12.dp, vertical = 6.dp)
            .horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = statusText,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = FontWeight.Bold,
        )
        BadgePill(label = "FEED: ${feedState.name}")
        BadgePill(label = "MODE: ${operatingMode.name}")
        BadgePill(label = "TZ: ${timezone.label}")
    }
}

@Composable
private fun BadgePill(label: String) {
    Surface(
        shape = MaterialTheme.shapes.small,
        color = MaterialTheme.colorScheme.surfaceVariant,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
        )
    }
}

@Composable
private fun TestingScreen() {
    var symbolInput by remember { mutableStateOf("XAUUSD") }
    var validationResult by remember { mutableStateOf("Enter a symbol to validate against the closed-scope FX + XAUUSD universe.") }
    var isValid by remember { mutableStateOf(true) }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Closed-Scope Universe Validator", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        OutlinedTextField(
            value = symbolInput,
            onValueChange = { symbolInput = it },
            label = { Text("Instrument Symbol (e.g. XAUUSD, EURUSD, BTCUSD)") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                onClick = {
                    val res = runCatching { UniverseValidator.parseAndValidatePair(symbolInput) }
                    res.onSuccess { pair ->
                        isValid = true
                        validationResult = "VALID: ${pair.canonicalSymbol} (${pair.assetClass}: ${pair.baseCurrency}/${pair.quoteCurrency})"
                    }.onFailure { err ->
                        isValid = false
                        validationResult = "REJECTED: ${err.message}"
                    }
                },
            ) {
                Text("Validate")
            }
            AssistChip(onClick = { symbolInput = "XAUUSD" }, label = { Text("XAUUSD") })
            AssistChip(onClick = { symbolInput = "BTCUSD" }, label = { Text("BTCUSD") })
            AssistChip(onClick = { symbolInput = "XAGUSD" }, label = { Text("XAGUSD") })
        }
        Card(
            colors = CardDefaults.cardColors(
                containerColor = if (isValid) UltronEmerald.copy(alpha = 0.15f) else UltronRed.copy(alpha = 0.15f),
            ),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(
                text = validationResult,
                modifier = Modifier.padding(16.dp),
            )
        }
    }
}

@Composable
private fun ServerConfigDialog(
    currentUrl: String,
    lastMessage: String,
    isProbing: Boolean,
    onDismiss: () -> Unit,
    onProbe: (String) -> Unit,
) {
    var urlText by remember(currentUrl) { mutableStateOf(currentUrl) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Backend Server URL") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = urlText,
                    onValueChange = { urlText = it },
                    label = { Text("Base URL") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    BackendConfigStore.PRESETS.forEach { (label, presetUrl) ->
                        AssistChip(
                            onClick = { urlText = presetUrl },
                            label = { Text(label) },
                        )
                    }
                }
                Text(
                    text = if (isProbing) "Probing /api/v1/health/ready..." else lastMessage,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        },
        confirmButton = {
            Button(
                onClick = { onProbe(urlText) },
                enabled = !isProbing,
            ) {
                Text("Probe /health/ready")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Close")
            }
        },
    )
}
