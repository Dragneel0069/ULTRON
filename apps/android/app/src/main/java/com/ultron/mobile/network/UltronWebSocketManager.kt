package com.ultron.mobile.network

import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

enum class WsChannel(val path: String) {
    MARKET("/ws/market"),
    SIGNALS("/ws/signals"),
    ORDERS("/ws/orders"),
    SYSTEM("/ws/system"),
}

enum class WsConnectionState {
    DISCONNECTED,
    CONNECTING,
    CONNECTED,
    ERROR,
}

@Serializable
data class WsEnvelope(
    val type: String,
    val seq: Long,
    @SerialName("ts_utc") val tsUtc: String,
    val data: JsonObject = JsonObject(emptyMap()),
)

data class WsChannelEvent(
    val channel: WsChannel,
    val envelope: WsEnvelope,
)

class UltronWebSocketManager(
    private val okHttpClient: OkHttpClient = UltronApiClient.defaultOkHttpClient(),
    private val json: Json = UltronApiClient.defaultJson,
) {
    private val sockets = mutableMapOf<WsChannel, WebSocket>()

    private val _events = MutableSharedFlow<WsChannelEvent>(extraBufferCapacity = 64)
    val events: SharedFlow<WsChannelEvent> = _events.asSharedFlow()

    private val _connectionStates = MutableStateFlow(
        WsChannel.entries.associateWith { WsConnectionState.DISCONNECTED }
    )
    val connectionStates: StateFlow<Map<WsChannel, WsConnectionState>> = _connectionStates.asStateFlow()

    @Synchronized
    fun connect(baseUrl: String, channel: WsChannel) {
        sockets.remove(channel)?.close(1000, "Reconnecting")
        updateState(channel, WsConnectionState.CONNECTING)

        val wsUrl = toWebSocketUrl(baseUrl, channel.path)
        val request = Request.Builder().url(wsUrl).build()

        val ws = okHttpClient.newWebSocket(
            request,
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    synchronized(this@UltronWebSocketManager) {
                        if (sockets[channel] !== webSocket) return
                        updateState(channel, WsConnectionState.CONNECTED)
                    }
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    synchronized(this@UltronWebSocketManager) {
                        if (sockets[channel] !== webSocket) return
                    }
                    val envelope = runCatching {
                        json.decodeFromString(WsEnvelope.serializer(), text)
                    }.getOrNull() ?: return
                    _events.tryEmit(WsChannelEvent(channel = channel, envelope = envelope))
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    synchronized(this@UltronWebSocketManager) {
                        if (sockets[channel] !== webSocket) return
                        updateState(channel, WsConnectionState.DISCONNECTED)
                    }
                    webSocket.close(code, reason)
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    synchronized(this@UltronWebSocketManager) {
                        if (sockets[channel] !== webSocket) return
                        sockets.remove(channel)
                        updateState(channel, WsConnectionState.DISCONNECTED)
                    }
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    synchronized(this@UltronWebSocketManager) {
                        if (sockets[channel] !== webSocket) return
                        sockets.remove(channel)
                        updateState(channel, WsConnectionState.ERROR)
                    }
                }
            },
        )
        sockets[channel] = ws
    }

    fun connectAll(baseUrl: String) {
        WsChannel.entries.forEach { connect(baseUrl, it) }
    }

    @Synchronized
    fun disconnect(channel: WsChannel) {
        sockets.remove(channel)?.close(1000, "Client disconnect")
        updateState(channel, WsConnectionState.DISCONNECTED)
    }

    @Synchronized
    fun disconnectAll() {
        WsChannel.entries.forEach { disconnect(it) }
    }

    private fun updateState(channel: WsChannel, state: WsConnectionState) {
        _connectionStates.value = _connectionStates.value.toMutableMap().apply {
            this[channel] = state
        }
    }

    companion object {
        fun toWebSocketUrl(httpBaseUrl: String, channelPath: String): String {
            val normalized = UltronApiClient.normalizeBaseUrl(httpBaseUrl).removeSuffix("/")
            val wsBase = when {
                normalized.startsWith("https://") -> "wss://${normalized.removePrefix("https://")}"
                normalized.startsWith("http://") -> "ws://${normalized.removePrefix("http://")}"
                else -> normalized
            }
            val cleanPath = if (channelPath.startsWith("/")) channelPath else "/$channelPath"
            return "$wsBase$cleanPath"
        }
    }
}
