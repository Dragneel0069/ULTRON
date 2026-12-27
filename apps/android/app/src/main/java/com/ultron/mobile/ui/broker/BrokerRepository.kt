package com.ultron.mobile.ui.broker

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.domain.UniverseValidator
import com.ultron.mobile.network.BrokerConnectionRequest
import com.ultron.mobile.network.BrokerConnectionStatus
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.security.BrokerCredentialStore
import com.ultron.mobile.security.Mt5Credentials
import com.ultron.mobile.security.OandaCredentials
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import java.time.Instant

enum class BrokerType(val wireValue: String, val displayName: String) {
    PAPER("paper", "PaperBroker (Built-in)"),
    SIMULATED("simulated", "SimulatedBroker (Replay)"),
    OANDA("oanda", "OANDA v20"),
    MT5("mt5", "Windows MT5 Bridge"),
}

data class Mt5TerminalInfo(
    val terminalId: String,
    val name: String,
    val company: String,
    val server: String,
    val login: String,
    val connected: Boolean,
)

data class Mt5MarketWatchItem(
    val symbol: String,
    val bid: Double,
    val ask: Double,
    val spreadPips: Double,
)

data class Mt5ChartBar(
    val symbol: String,
    val timeframe: Timeframe,
    val openTimeUtc: Instant,
    val closeTimeUtc: Instant,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
    val feedState: DataFeedState,
)

data class BrokerUiState(
    val activeBroker: String = "paper",
    val state: String = "OFFLINE", // ONLINE | OFFLINE | BLOCKED
    val accountId: String? = "paper-default",
    val environment: String? = "paper",
    val reconciliationRequired: Boolean = false,
    val details: Map<String, String> = emptyMap(),
    val statusMessage: String = "PaperBroker ready (offline fallback)",
    val testResultMessage: String? = null,
    val testReachable: Boolean? = null,
    val isBusy: Boolean = false,
    val lastHeartbeatUtc: String? = null,
    val mt5Terminals: List<Mt5TerminalInfo> = emptyList(),
    val mt5MarketWatch: List<Mt5MarketWatchItem> = emptyList(),
    val mt5ChartBars: List<Mt5ChartBar> = emptyList(),
    val savedOanda: OandaCredentials = OandaCredentials(),
    val savedMt5: Mt5Credentials = Mt5Credentials(),
)

class BrokerRepository(
    private val apiClient: UltronApiClient = UltronApiClient(),
    private val credentialStore: BrokerCredentialStore = BrokerCredentialStore(),
) {
    private val _uiState = MutableStateFlow(
        BrokerUiState(
            savedOanda = credentialStore.loadOandaCredentials(),
            savedMt5 = credentialStore.loadMt5Credentials(),
        )
    )
    val uiState: StateFlow<BrokerUiState> = _uiState.asStateFlow()

    suspend fun refreshStatus(): BrokerUiState {
        _uiState.value = _uiState.value.copy(isBusy = true)
        return try {
            val resp = apiClient.service().getBrokerStatus()
            if (resp.isSuccessful && resp.body() != null) {
                val body = resp.body()!!
                applyStatus(body, "Broker status synced (${body.activeBroker}: ${body.state})")
            } else if (resp.code() == 401 || resp.code() == 403) {
                _uiState.value.copy(
                    state = "BLOCKED",
                    isBusy = false,
                    statusMessage = "HTTP ${resp.code()} — broker endpoint blocked; using local Paper fallback",
                ).also { _uiState.value = it }
            } else {
                _uiState.value.copy(
                    state = "OFFLINE",
                    isBusy = false,
                    statusMessage = "HTTP ${resp.code()} — backend broker status unavailable",
                ).also { _uiState.value = it }
            }
        } catch (ex: Exception) {
            _uiState.value.copy(
                state = "OFFLINE",
                isBusy = false,
                statusMessage = "Backend unreachable (${ex.javaClass.simpleName}) — OFFLINE",
            ).also { _uiState.value = it }
        }
    }

    suspend fun connectPaper(): BrokerUiState =
        connect(BrokerConnectionRequest(brokerType = BrokerType.PAPER.wireValue))

    suspend fun connectSimulated(): BrokerUiState =
        connect(BrokerConnectionRequest(brokerType = BrokerType.SIMULATED.wireValue))

    suspend fun connectOanda(
        env: String,
        accountId: String,
        apiToken: String,
        saveLocally: Boolean = true,
    ): BrokerUiState {
        if (saveLocally) {
            credentialStore.saveOandaCredentials(env = env, accountId = accountId, apiToken = apiToken)
        }
        val cleanEnv = if (env.lowercase() == "live") "live" else "practice"
        val req = BrokerConnectionRequest(
            brokerType = BrokerType.OANDA.wireValue,
            oandaApiToken = apiToken.trim(),
            oandaAccountId = accountId.trim(),
            oandaEnv = cleanEnv,
        )
        return connect(req)
    }

    suspend fun connectMt5(
        bridgeUrl: String,
        bridgeToken: String,
        bridgeHmacSecret: String,
        login: String = "",
        server: String = "",
        saveLocally: Boolean = true,
    ): BrokerUiState {
        if (saveLocally) {
            credentialStore.saveMt5Credentials(
                bridgeUrl = bridgeUrl,
                bridgeToken = bridgeToken,
                bridgeHmacSecret = bridgeHmacSecret,
                login = login,
                server = server,
            )
        }
        val req = BrokerConnectionRequest(
            brokerType = BrokerType.MT5.wireValue,
            mt5BridgeUrl = bridgeUrl.trim(),
            mt5BridgeToken = bridgeToken.trim(),
            mt5BridgeHmacSecret = bridgeHmacSecret.trim().ifBlank { null },
            mt5Login = login.trim().ifBlank { null },
            mt5Server = server.trim().ifBlank { null },
        )
        return connect(req)
    }

    suspend fun connect(request: BrokerConnectionRequest): BrokerUiState {
        _uiState.value = _uiState.value.copy(
            isBusy = true,
            savedOanda = credentialStore.loadOandaCredentials(),
            savedMt5 = credentialStore.loadMt5Credentials(),
        )
        return try {
            val resp = apiClient.service().connectBroker(request)
            if (resp.isSuccessful && resp.body() != null) {
                val body = resp.body()!!
                applyStatus(body, "Connected ${body.activeBroker} (${body.state})")
            } else if (resp.code() == 401 || resp.code() == 403) {
                _uiState.value.copy(
                    state = "BLOCKED",
                    isBusy = false,
                    statusMessage = "HTTP ${resp.code()} — broker connection blocked",
                ).also { _uiState.value = it }
            } else {
                _uiState.value.copy(
                    state = "OFFLINE",
                    isBusy = false,
                    statusMessage = "Broker connect failed (HTTP ${resp.code()})",
                ).also { _uiState.value = it }
            }
        } catch (ex: Exception) {
            val fallbackBroker = if (request.brokerType == "paper" || request.brokerType == "simulated") {
                request.brokerType
            } else {
                _uiState.value.activeBroker
            }
            _uiState.value.copy(
                activeBroker = fallbackBroker,
                state = "OFFLINE",
                isBusy = false,
                statusMessage = "Backend unreachable (${ex.javaClass.simpleName}) — OFFLINE",
            ).also { _uiState.value = it }
        }
    }

    suspend fun testConnection(request: BrokerConnectionRequest): BrokerUiState {
        _uiState.value = _uiState.value.copy(isBusy = true)
        return try {
            val resp = apiClient.service().testBroker(request)
            if (resp.isSuccessful && resp.body() != null) {
                val body = resp.body()!!
                _uiState.value.copy(
                    isBusy = false,
                    testReachable = body.reachable,
                    testResultMessage = "[${body.state}] ${body.message}",
                    lastHeartbeatUtc = Instant.now().toString(),
                ).also { _uiState.value = it }
            } else if (resp.code() == 401 || resp.code() == 403) {
                _uiState.value.copy(
                    isBusy = false,
                    testReachable = false,
                    testResultMessage = "[BLOCKED] HTTP ${resp.code()}",
                ).also { _uiState.value = it }
            } else {
                _uiState.value.copy(
                    isBusy = false,
                    testReachable = false,
                    testResultMessage = "[OFFLINE] HTTP ${resp.code()}",
                ).also { _uiState.value = it }
            }
        } catch (ex: Exception) {
            _uiState.value.copy(
                isBusy = false,
                testReachable = false,
                testResultMessage = "[OFFLINE] ${ex.javaClass.simpleName}",
            ).also { _uiState.value = it }
        }
    }

    suspend fun disconnect(): BrokerUiState {
        _uiState.value = _uiState.value.copy(isBusy = true)
        return try {
            val resp = apiClient.service().disconnectBroker()
            if (resp.isSuccessful && resp.body() != null) {
                applyStatus(resp.body()!!, "Disconnected external broker — reverted to PaperBroker")
            } else {
                _uiState.value.copy(
                    activeBroker = "paper",
                    state = "OFFLINE",
                    isBusy = false,
                    statusMessage = "Disconnected locally (HTTP ${resp.code()})",
                ).also { _uiState.value = it }
            }
        } catch (ex: Exception) {
            _uiState.value.copy(
                activeBroker = "paper",
                state = "OFFLINE",
                isBusy = false,
                statusMessage = "Backend unreachable — reverted to local PaperBroker",
            ).also { _uiState.value = it }
        }
    }

    suspend fun discoverMt5Terminals(): List<Mt5TerminalInfo> {
        return try {
            val resp = apiClient.service().getMt5Terminals()
            if (resp.isSuccessful && resp.body() is JsonObject) {
                val obj = resp.body()!!.jsonObject
                val arr = obj["terminals"] as? JsonArray ?: JsonArray(emptyList())
                val parsed = arr.mapNotNull { el ->
                    val item = el as? JsonObject ?: return@mapNotNull null
                    Mt5TerminalInfo(
                        terminalId = item["terminal_id"]?.jsonPrimitive?.contentOrNull
                            ?: item["id"]?.jsonPrimitive?.contentOrNull
                            ?: "mt5-term",
                        name = item["name"]?.jsonPrimitive?.contentOrNull
                            ?: item["label"]?.jsonPrimitive?.contentOrNull
                            ?: "MetaTrader 5",
                        company = item["company"]?.jsonPrimitive?.contentOrNull ?: "Demo",
                        server = item["server"]?.jsonPrimitive?.contentOrNull
                            ?: item["mode"]?.jsonPrimitive?.contentOrNull
                            ?: "",
                        login = item["login"]?.jsonPrimitive?.contentOrNull ?: "",
                        connected = item["connected"]?.jsonPrimitive?.booleanOrNull ?: false,
                    )
                }
                _uiState.value = _uiState.value.copy(
                    mt5Terminals = parsed,
                    lastHeartbeatUtc = Instant.now().toString(),
                    statusMessage = "Discovered ${parsed.size} MT5 terminal(s)",
                )
                parsed
            } else {
                _uiState.value = _uiState.value.copy(
                    statusMessage = "MT5 terminal discovery unavailable (HTTP ${resp.code()})",
                )
                emptyList()
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    suspend fun fetchMt5MarketWatch(): List<Mt5MarketWatchItem> {
        return try {
            val resp = apiClient.service().getMt5MarketWatch()
            if (resp.isSuccessful && resp.body() is JsonObject) {
                val obj = resp.body()!!.jsonObject
                val arr = (obj["symbols"] ?: obj["items"]) as? JsonArray ?: JsonArray(emptyList())
                val parsed = arr.mapNotNull { el ->
                    val item = el as? JsonObject ?: return@mapNotNull null
                    val rawSym = item["canonical_symbol"]?.jsonPrimitive?.contentOrNull
                        ?: item["symbol"]?.jsonPrimitive?.contentOrNull
                        ?: return@mapNotNull null
                    // Enforce closed-scope FX + XAUUSD intersection
                    val validated = runCatching { UniverseValidator.parseAndValidatePair(rawSym) }.getOrNull()
                        ?: return@mapNotNull null
                    Mt5MarketWatchItem(
                        symbol = validated.canonicalSymbol,
                        bid = item["bid"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        ask = item["ask"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                        spreadPips = item["spread_pips"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                    )
                }
                _uiState.value = _uiState.value.copy(
                    mt5MarketWatch = parsed,
                    lastHeartbeatUtc = Instant.now().toString(),
                )
                parsed
            } else {
                emptyList()
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    suspend fun fetchMt5Chart(symbol: String, timeframe: Timeframe = Timeframe.H1): List<Mt5ChartBar> {
        return try {
            val resp = apiClient.service().getMt5Chart(symbol = symbol, timeframe = timeframe.name)
            if (resp.isSuccessful && resp.body() is JsonObject) {
                val obj = resp.body()!!.jsonObject
                val arr = obj["bars"]?.jsonArray ?: JsonArray(emptyList())
                val bars = arr.mapNotNull { el ->
                    val b = el as? JsonObject ?: return@mapNotNull null
                    val openTime = b["open_time_utc"]?.jsonPrimitive?.contentOrNull
                        ?: b["time"]?.jsonPrimitive?.let { prim ->
                            val epoch = prim.longOrNull ?: prim.doubleOrNull?.toLong()
                            if (epoch != null) {
                                val instant = if (epoch > 10_000_000_000L) {
                                    Instant.ofEpochMilli(epoch)
                                } else {
                                    Instant.ofEpochSecond(epoch)
                                }
                                instant.toString()
                            } else {
                                prim.contentOrNull
                            }
                        }
                        ?: return@mapNotNull null
                    val closeTime = b["close_time_utc"]?.jsonPrimitive?.contentOrNull ?: openTime
                    val rawFeed = b["feed_state"]?.jsonPrimitive?.contentOrNull ?: "DELAYED"
                    val feed = runCatching { DataFeedState.valueOf(rawFeed.uppercase()) }.getOrDefault(DataFeedState.DELAYED)
                    runCatching {
                        Mt5ChartBar(
                            symbol = symbol,
                            timeframe = timeframe,
                            openTimeUtc = Instant.parse(openTime),
                            closeTimeUtc = Instant.parse(closeTime),
                            open = b["open"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                            high = b["high"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                            low = b["low"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                            close = b["close"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                            volume = b["volume"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
                            feedState = feed,
                        )
                    }.getOrNull()
                }
                _uiState.value = _uiState.value.copy(
                    mt5ChartBars = bars,
                    lastHeartbeatUtc = Instant.now().toString(),
                )
                bars
            } else {
                emptyList()
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun saveOandaCredentialsLocally(env: String, accountId: String, apiToken: String) {
        credentialStore.saveOandaCredentials(env, accountId, apiToken)
        _uiState.value = _uiState.value.copy(
            savedOanda = credentialStore.loadOandaCredentials(),
            statusMessage = "Saved OANDA credentials to encrypted store",
        )
    }

    fun saveMt5CredentialsLocally(
        bridgeUrl: String,
        bridgeToken: String,
        bridgeHmacSecret: String,
        login: String,
        server: String,
    ) {
        credentialStore.saveMt5Credentials(bridgeUrl, bridgeToken, bridgeHmacSecret, login, server)
        _uiState.value = _uiState.value.copy(
            savedMt5 = credentialStore.loadMt5Credentials(),
            statusMessage = "Saved MT5 Bridge credentials to encrypted store",
        )
    }

    fun clearLocalCredentials() {
        credentialStore.clearAll()
        _uiState.value = _uiState.value.copy(
            savedOanda = credentialStore.loadOandaCredentials(),
            savedMt5 = credentialStore.loadMt5Credentials(),
            statusMessage = "Cleared local encrypted broker credentials",
        )
    }

    private fun applyStatus(status: BrokerConnectionStatus, message: String): BrokerUiState {
        val safeDetails = status.details.entries.associate { (k, v) ->
            val raw = (v as? JsonPrimitive)?.contentOrNull ?: v.toString()
            val safeVal = if (k.contains("token", ignoreCase = true) || k.contains("secret", ignoreCase = true)) {
                BrokerCredentialStore.redactSecret(raw)
            } else {
                raw
            }
            k to safeVal
        }
        return _uiState.value.copy(
            activeBroker = status.activeBroker,
            state = status.state,
            accountId = status.accountId,
            environment = status.environment,
            reconciliationRequired = status.reconciliationRequired,
            details = safeDetails,
            statusMessage = message,
            isBusy = false,
            lastHeartbeatUtc = Instant.now().toString(),
            savedOanda = credentialStore.loadOandaCredentials(),
            savedMt5 = credentialStore.loadMt5Credentials(),
        ).also { _uiState.value = it }
    }
}
