package com.ultron.mobile.network

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

@Serializable
data class LiveHealthResponse(
    val status: String,
    val service: String = "ultron-api",
    @SerialName("ts_utc") val tsUtc: String,
)

@Serializable
data class ReadyResponse(
    val status: String,
    @SerialName("core_db") val coreDb: Boolean = false,
    @SerialName("lab_db") val labDb: Boolean = false,
    @SerialName("ts_utc") val tsUtc: String = "",
)

@Serializable
data class SystemHealthResponse(
    val status: String,
    @SerialName("operating_mode") val operatingMode: String = "PAPER",
    @SerialName("enable_live_automatic") val enableLiveAutomatic: Boolean = false,
    @SerialName("display_timezone") val displayTimezone: String = "UTC",
    @SerialName("kill_switch_active") val killSwitchActive: Boolean = false,
    @SerialName("ts_utc") val tsUtc: String = "",
    val broker: JsonObject? = null,
    @SerialName("approved_manifests") val approvedManifests: JsonObject? = null,
    @SerialName("ws_subscribers") val wsSubscribers: Map<String, Int> = emptyMap(),
)

@Serializable
data class BrokerConnectionRequest(
    @SerialName("broker_type") val brokerType: String,
    @SerialName("oanda_api_token") val oandaApiToken: String? = null,
    @SerialName("oanda_account_id") val oandaAccountId: String? = null,
    @SerialName("oanda_env") val oandaEnv: String? = null,
    @SerialName("mt5_bridge_url") val mt5BridgeUrl: String? = null,
    @SerialName("mt5_bridge_token") val mt5BridgeToken: String? = null,
    @SerialName("mt5_bridge_hmac_secret") val mt5BridgeHmacSecret: String? = null,
    @SerialName("mt5_login") val mt5Login: String? = null,
    @SerialName("mt5_server") val mt5Server: String? = null,
)

@Serializable
data class BrokerConnectionStatus(
    @SerialName("active_broker") val activeBroker: String,
    val state: String,
    @SerialName("account_id") val accountId: String? = null,
    val environment: String? = null,
    val details: JsonObject = JsonObject(emptyMap()),
    @SerialName("reconciliation_required") val reconciliationRequired: Boolean = false,
)

@Serializable
data class BrokerTestResponse(
    val reachable: Boolean,
    val state: String,
    val message: String,
    @SerialName("account_snapshot") val accountSnapshot: JsonObject? = null,
)

@Serializable
data class InstrumentSummaryDto(
    @SerialName("canonical_symbol") val canonicalSymbol: String,
    @SerialName("base_currency") val baseCurrency: String,
    @SerialName("quote_currency") val quoteCurrency: String,
    @SerialName("asset_class") val assetClass: String,
    @SerialName("pip_size") val pipSize: Double,
    @SerialName("tick_size") val tickSize: Double,
)

@Serializable
data class GenericApiPayload(
    val data: JsonElement? = null,
)
