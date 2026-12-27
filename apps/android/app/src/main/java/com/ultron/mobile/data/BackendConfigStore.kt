package com.ultron.mobile.data

import com.ultron.mobile.network.ReadyResponse
import com.ultron.mobile.network.UltronApiClient
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class BackendStatus {
    CONNECTED,
    STANDALONE_FIXTURE,
}

data class BackendProbeResult(
    val status: BackendStatus,
    val baseUrl: String,
    val message: String,
    val readyResponse: ReadyResponse? = null,
)

class BackendConfigStore(
    private val apiClient: UltronApiClient = UltronApiClient(),
    initialUrl: String = PRESET_EMULATOR,
) {
    private val _baseUrl = MutableStateFlow(UltronApiClient.normalizeBaseUrl(initialUrl))
    val baseUrl: StateFlow<String> = _baseUrl.asStateFlow()

    private val _backendStatus = MutableStateFlow(BackendStatus.STANDALONE_FIXTURE)
    val backendStatus: StateFlow<BackendStatus> = _backendStatus.asStateFlow()

    private val _lastProbeMessage = MutableStateFlow("Standalone offline fixture mode active")
    val lastProbeMessage: StateFlow<String> = _lastProbeMessage.asStateFlow()

    fun setBaseUrl(url: String): String {
        val normalized = UltronApiClient.normalizeBaseUrl(url)
        _baseUrl.value = normalized
        apiClient.updateBaseUrl(normalized)
        return normalized
    }

    suspend fun probeBackend(url: String = _baseUrl.value): BackendProbeResult {
        val normalized = runCatching { setBaseUrl(url) }.getOrElse { err ->
            _backendStatus.value = BackendStatus.STANDALONE_FIXTURE
            val msg = "Invalid URL: ${err.message ?: "unknown error"}"
            _lastProbeMessage.value = msg
            return BackendProbeResult(
                status = BackendStatus.STANDALONE_FIXTURE,
                baseUrl = _baseUrl.value,
                message = msg,
            )
        }

        return try {
            val response = apiClient.service().getHealthReady()
            if (response.isSuccessful) {
                val body = response.body()
                _backendStatus.value = BackendStatus.CONNECTED
                val msg = "Backend ready (${body?.status ?: "ok"})"
                _lastProbeMessage.value = msg
                BackendProbeResult(
                    status = BackendStatus.CONNECTED,
                    baseUrl = normalized,
                    message = msg,
                    readyResponse = body,
                )
            } else {
                // HTTP 401 or 5xx falls back cleanly to STANDALONE_FIXTURE with zero login wall
                _backendStatus.value = BackendStatus.STANDALONE_FIXTURE
                val msg = "HTTP ${response.code()} — running in standalone fixture mode"
                _lastProbeMessage.value = msg
                BackendProbeResult(
                    status = BackendStatus.STANDALONE_FIXTURE,
                    baseUrl = normalized,
                    message = msg,
                )
            }
        } catch (ex: Exception) {
            _backendStatus.value = BackendStatus.STANDALONE_FIXTURE
            val msg = "Backend unreachable (${ex.javaClass.simpleName}) — standalone fixture mode"
            _lastProbeMessage.value = msg
            BackendProbeResult(
                status = BackendStatus.STANDALONE_FIXTURE,
                baseUrl = normalized,
                message = msg,
            )
        }
    }

    companion object {
        const val PRESET_EMULATOR: String = "http://10.0.2.2:8000/"
        const val PRESET_LOCALHOST: String = "http://127.0.0.1:8000/"

        val PRESETS: List<Pair<String, String>> = listOf(
            "Android Emulator" to PRESET_EMULATOR,
            "Localhost (ADB)" to PRESET_LOCALHOST,
        )
    }
}
