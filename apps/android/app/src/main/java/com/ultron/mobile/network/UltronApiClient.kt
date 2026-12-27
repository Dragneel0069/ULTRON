package com.ultron.mobile.network

import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import java.util.concurrent.TimeUnit

class UltronApiClient(
    initialBaseUrl: String = DEFAULT_BASE_URL,
    private val okHttpClient: OkHttpClient = defaultOkHttpClient(),
) {
    @Volatile
    private var currentBaseUrl: String = normalizeBaseUrl(initialBaseUrl)

    @Volatile
    private var cachedService: UltronApiService = buildService(currentBaseUrl)

    val json: Json = defaultJson

    fun baseUrl(): String = currentBaseUrl

    fun service(): UltronApiService = cachedService

    @Synchronized
    fun updateBaseUrl(newBaseUrl: String): UltronApiService {
        val normalized = normalizeBaseUrl(newBaseUrl)
        if (normalized != currentBaseUrl) {
            currentBaseUrl = normalized
            cachedService = buildService(normalized)
        }
        return cachedService
    }

    private fun buildService(baseUrl: String): UltronApiService {
        val contentType = "application/json".toMediaType()
        return Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(okHttpClient)
            .addConverterFactory(defaultJson.asConverterFactory(contentType))
            .build()
            .create(UltronApiService::class.java)
    }

    companion object {
        const val DEFAULT_BASE_URL: String = "http://10.0.2.2:8000/"

        val defaultJson: Json = Json {
            ignoreUnknownKeys = true
            isLenient = true
            encodeDefaults = true
        }

        fun defaultOkHttpClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .build()

        fun normalizeBaseUrl(url: String): String {
            val trimmed = url.trim()
            require(trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
                "Base URL must start with http:// or https://"
            }
            return if (trimmed.endsWith("/")) trimmed else "$trimmed/"
        }
    }
}
