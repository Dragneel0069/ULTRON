package com.ultron.mobile.ui.broker

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import com.ultron.mobile.data.BackendStatus
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.BrokerConnectionRequest
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronRed
import kotlinx.coroutines.delay

@Composable
fun BrokerLoginScreen(
    brokerState: BrokerUiState,
    backendStatus: BackendStatus,
    baseUrl: String,
    onRefreshStatus: () -> Unit,
    onConnectPaper: () -> Unit,
    onConnectSimulated: () -> Unit,
    onConnectOanda: (env: String, accountId: String, apiToken: String) -> Unit,
    onConnectMt5: (bridgeUrl: String, bridgeToken: String, bridgeHmacSecret: String, login: String, server: String) -> Unit,
    onTestConnection: (BrokerConnectionRequest) -> Unit,
    onDisconnect: () -> Unit,
    onSaveOandaLocal: (env: String, accountId: String, apiToken: String) -> Unit,
    onSaveMt5Local: (bridgeUrl: String, bridgeToken: String, bridgeHmacSecret: String, login: String, server: String) -> Unit,
    onClearLocalCredentials: () -> Unit,
    onDiscoverMt5Terminals: () -> Unit,
    onFetchMt5MarketWatch: () -> Unit,
    onFetchMt5Chart: (symbol: String, timeframe: Timeframe) -> Unit,
    onOpenServerSettings: () -> Unit,
) {
    var selectedTab by remember { mutableStateOf(BrokerType.PAPER) }

    var oandaEnv by remember(brokerState.savedOanda) { mutableStateOf(brokerState.savedOanda.env) }
    var oandaAccountId by remember(brokerState.savedOanda) { mutableStateOf(brokerState.savedOanda.accountId) }
    var oandaToken by remember(brokerState.savedOanda) { mutableStateOf(brokerState.savedOanda.apiToken) }
    var showOandaToken by remember { mutableStateOf(false) }

    var mt5Url by remember(brokerState.savedMt5) {
        mutableStateOf(brokerState.savedMt5.bridgeUrl.ifBlank { "http://10.0.2.2:8765" })
    }
    var mt5Token by remember(brokerState.savedMt5) { mutableStateOf(brokerState.savedMt5.bridgeToken) }
    var mt5Hmac by remember(brokerState.savedMt5) { mutableStateOf(brokerState.savedMt5.bridgeHmacSecret) }
    var mt5Login by remember(brokerState.savedMt5) { mutableStateOf(brokerState.savedMt5.login) }
    var mt5Server by remember(brokerState.savedMt5) { mutableStateOf(brokerState.savedMt5.server) }
    var showMt5Token by remember { mutableStateOf(false) }
    var showMt5Hmac by remember { mutableStateOf(false) }

    // 15s heartbeat polling when MT5 is active or selected and backend is connected
    LaunchedEffect(backendStatus, brokerState.activeBroker, selectedTab) {
        if (backendStatus == BackendStatus.CONNECTED &&
            (brokerState.activeBroker == "mt5" || selectedTab == BrokerType.MT5)
        ) {
            while (true) {
                delay(15_000L)
                onRefreshStatus()
            }
        }
    }

    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text(
                text = "Separate Broker Login",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
            )
            Text(
                text = "ULTRON launches directly into all features without login. Use this dedicated screen only to connect OANDA v20, Windows MT5 Bridge, or switch Paper/Simulated brokers.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }

        if (brokerState.reconciliationRequired) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = UltronRed.copy(alpha = 0.2f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(
                            text = "RECONCILIATION REQUIRED",
                            color = UltronRed,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            text = "Uncertain order outcome detected on broker. Resolve via Positions & Orders -> Reconcile before resuming automated execution.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }

        item {
            val stateColor = when (brokerState.state) {
                "ONLINE" -> UltronEmerald
                "BLOCKED" -> UltronRed
                else -> UltronAmber
            }
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Active: ${brokerState.activeBroker.uppercase()}",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold,
                        )
                        Surface(
                            color = stateColor.copy(alpha = 0.2f),
                            shape = MaterialTheme.shapes.small,
                        ) {
                            Text(
                                text = brokerState.state,
                                color = stateColor,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                            )
                        }
                    }
                    Text("Backend: ${backendStatus.name} ($baseUrl)", style = MaterialTheme.typography.bodySmall)
                    Text(
                        "Account: ${brokerState.accountId ?: "-"} | Env: ${brokerState.environment ?: "-"}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(brokerState.statusMessage, style = MaterialTheme.typography.bodySmall)
                    brokerState.testResultMessage?.let { testMsg ->
                        Text(
                            text = "Last Test: $testMsg",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (brokerState.testReachable == true) UltronEmerald else UltronAmber,
                        )
                    }
                    brokerState.lastHeartbeatUtc?.let { hb ->
                        Text(
                            text = "Heartbeat (15s): $hb",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = onRefreshStatus, enabled = !brokerState.isBusy) {
                            Text("Refresh")
                        }
                        OutlinedButton(onClick = onDisconnect, enabled = !brokerState.isBusy) {
                            Text("Disconnect")
                        }
                        OutlinedButton(onClick = onOpenServerSettings) {
                            Text("Backend URL")
                        }
                    }
                }
            }
        }

        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                BrokerType.entries.forEach { type ->
                    FilterChip(
                        selected = selectedTab == type,
                        onClick = { selectedTab = type },
                        label = { Text(type.name) },
                    )
                }
            }
        }

        when (selectedTab) {
            BrokerType.PAPER, BrokerType.SIMULATED -> {
                item {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("Built-in Paper & Simulated Brokers", fontWeight = FontWeight.Bold)
                            Text(
                                "Zero-credential execution modes. PaperBroker simulates live-like fills; SimulatedBroker replays historical bars.",
                                style = MaterialTheme.typography.bodySmall,
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(onClick = onConnectPaper, enabled = !brokerState.isBusy) {
                                    Text("Connect PaperBroker")
                                }
                                OutlinedButton(onClick = onConnectSimulated, enabled = !brokerState.isBusy) {
                                    Text("Connect SimulatedBroker")
                                }
                            }
                        }
                    }
                }
            }

            BrokerType.OANDA -> {
                item {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("OANDA v20 Credentials", fontWeight = FontWeight.Bold)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf("practice", "live").forEach { env ->
                                    FilterChip(
                                        selected = oandaEnv == env,
                                        onClick = { oandaEnv = env },
                                        label = { Text(env.uppercase()) },
                                    )
                                }
                            }
                            OutlinedTextField(
                                value = oandaAccountId,
                                onValueChange = { oandaAccountId = it },
                                label = { Text("OANDA Account ID") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = oandaToken,
                                onValueChange = { oandaToken = it },
                                label = { Text("OANDA API Token (encrypted locally)") },
                                singleLine = true,
                                visualTransformation = if (showOandaToken) VisualTransformation.None else PasswordVisualTransformation(),
                                trailingIcon = {
                                    IconButton(onClick = { showOandaToken = !showOandaToken }) {
                                        Icon(
                                            if (showOandaToken) Icons.Default.VisibilityOff else Icons.Default.Visibility,
                                            contentDescription = "Toggle OANDA token visibility",
                                        )
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Text(
                                "Stored Token: ${BrokerCredentialStore.redactSecret(brokerState.savedOanda.apiToken)}",
                                style = MaterialTheme.typography.labelSmall,
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    onClick = { onConnectOanda(oandaEnv, oandaAccountId, oandaToken) },
                                    enabled = !brokerState.isBusy && oandaAccountId.isNotBlank() && oandaToken.isNotBlank(),
                                ) {
                                    Text("Connect")
                                }
                                OutlinedButton(
                                    onClick = {
                                        onTestConnection(
                                            BrokerConnectionRequest(
                                                brokerType = "oanda",
                                                oandaEnv = oandaEnv,
                                                oandaAccountId = oandaAccountId.trim(),
                                                oandaApiToken = oandaToken.trim(),
                                            )
                                        )
                                    },
                                    enabled = !brokerState.isBusy,
                                ) {
                                    Text("Test")
                                }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { onSaveOandaLocal(oandaEnv, oandaAccountId, oandaToken) }) {
                                    Text("Save Encrypted")
                                }
                                OutlinedButton(onClick = onClearLocalCredentials) {
                                    Text("Clear Saved")
                                }
                            }
                        }
                    }
                }
            }

            BrokerType.MT5 -> {
                item {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("Windows MT5 Bridge", fontWeight = FontWeight.Bold)
                            OutlinedTextField(
                                value = mt5Url,
                                onValueChange = { mt5Url = it },
                                label = { Text("Bridge URL (e.g. http://192.168.1.50:8765)") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = mt5Token,
                                onValueChange = { mt5Token = it },
                                label = { Text("Bridge Bearer Token") },
                                singleLine = true,
                                visualTransformation = if (showMt5Token) VisualTransformation.None else PasswordVisualTransformation(),
                                trailingIcon = {
                                    IconButton(onClick = { showMt5Token = !showMt5Token }) {
                                        Icon(
                                            if (showMt5Token) Icons.Default.VisibilityOff else Icons.Default.Visibility,
                                            contentDescription = "Toggle MT5 token visibility",
                                        )
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            OutlinedTextField(
                                value = mt5Hmac,
                                onValueChange = { mt5Hmac = it },
                                label = { Text("HMAC Secret") },
                                singleLine = true,
                                visualTransformation = if (showMt5Hmac) VisualTransformation.None else PasswordVisualTransformation(),
                                trailingIcon = {
                                    IconButton(onClick = { showMt5Hmac = !showMt5Hmac }) {
                                        Icon(
                                            if (showMt5Hmac) Icons.Default.VisibilityOff else Icons.Default.Visibility,
                                            contentDescription = "Toggle MT5 HMAC visibility",
                                        )
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedTextField(
                                    value = mt5Login,
                                    onValueChange = { mt5Login = it },
                                    label = { Text("MT5 Login (opt)") },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                )
                                OutlinedTextField(
                                    value = mt5Server,
                                    onValueChange = { mt5Server = it },
                                    label = { Text("MT5 Server (opt)") },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            Text(
                                "Stored Token: ${BrokerCredentialStore.redactSecret(brokerState.savedMt5.bridgeToken)} | " +
                                    "HMAC: ${BrokerCredentialStore.redactSecret(brokerState.savedMt5.bridgeHmacSecret)}",
                                style = MaterialTheme.typography.labelSmall,
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    onClick = { onConnectMt5(mt5Url, mt5Token, mt5Hmac, mt5Login, mt5Server) },
                                    enabled = !brokerState.isBusy && mt5Url.isNotBlank() && mt5Token.isNotBlank(),
                                ) {
                                    Text("Connect")
                                }
                                OutlinedButton(
                                    onClick = {
                                        onTestConnection(
                                            BrokerConnectionRequest(
                                                brokerType = "mt5",
                                                mt5BridgeUrl = mt5Url.trim(),
                                                mt5BridgeToken = mt5Token.trim(),
                                                mt5BridgeHmacSecret = mt5Hmac.trim().ifBlank { null },
                                                mt5Login = mt5Login.trim().ifBlank { null },
                                                mt5Server = mt5Server.trim().ifBlank { null },
                                            )
                                        )
                                    },
                                    enabled = !brokerState.isBusy,
                                ) {
                                    Text("Test")
                                }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { onSaveMt5Local(mt5Url, mt5Token, mt5Hmac, mt5Login, mt5Server) }) {
                                    Text("Save Encrypted")
                                }
                                OutlinedButton(onClick = onClearLocalCredentials) {
                                    Text("Clear Saved")
                                }
                            }
                            Spacer(modifier = Modifier.height(4.dp))
                            Text("Read-Only MT5 Demo Discovery", fontWeight = FontWeight.SemiBold)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = onDiscoverMt5Terminals) {
                                    Text("Terminals")
                                }
                                OutlinedButton(onClick = onFetchMt5MarketWatch) {
                                    Text("Market Watch")
                                }
                                OutlinedButton(onClick = { onFetchMt5Chart("XAUUSD", Timeframe.H1) }) {
                                    Text("XAUUSD Chart")
                                }
                            }
                        }
                    }
                }

                if (brokerState.mt5Terminals.isNotEmpty()) {
                    item {
                        Text("Discovered MT5 Terminals (${brokerState.mt5Terminals.size})", fontWeight = FontWeight.Bold)
                    }
                    items(brokerState.mt5Terminals) { term ->
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(10.dp)) {
                                Text("${term.name} (${term.company})", fontWeight = FontWeight.SemiBold)
                                Text("Server: ${term.server} | Login: ${term.login} | Connected: ${term.connected}", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }

                if (brokerState.mt5MarketWatch.isNotEmpty()) {
                    item {
                        Text("MT5 Market Watch (FX + XAUUSD Intersection)", fontWeight = FontWeight.Bold)
                    }
                    items(brokerState.mt5MarketWatch) { item ->
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Text(item.symbol, fontWeight = FontWeight.SemiBold)
                                Text("Bid: ${item.bid} | Ask: ${item.ask} | Spr: ${item.spreadPips}p", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }

                if (brokerState.mt5ChartBars.isNotEmpty()) {
                    item {
                        Text("MT5 Chart Preview (${brokerState.mt5ChartBars.size} bars)", fontWeight = FontWeight.Bold)
                    }
                    items(brokerState.mt5ChartBars.takeLast(5).reversed()) { bar ->
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(10.dp)) {
                                Text("${bar.symbol} • ${bar.openTimeUtc} [${bar.feedState.name}]", style = MaterialTheme.typography.labelSmall)
                                Text("O: ${bar.open} H: ${bar.high} L: ${bar.low} C: ${bar.close}", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
            }
        }
    }
}
