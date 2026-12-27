package com.ultron.mobile.security

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

interface CredentialStorageBackend {
    fun getString(key: String, defaultValue: String? = null): String?
    fun putString(key: String, value: String?)
    fun remove(key: String)
    fun clear()
    fun contains(key: String): Boolean
}

class InMemoryCredentialBackend : CredentialStorageBackend {
    private val map = linkedMapOf<String, String>()

    @Synchronized
    override fun getString(key: String, defaultValue: String?): String? =
        map[key] ?: defaultValue

    @Synchronized
    override fun putString(key: String, value: String?) {
        if (value == null) {
            map.remove(key)
        } else {
            map[key] = value
        }
    }

    @Synchronized
    override fun remove(key: String) {
        map.remove(key)
    }

    @Synchronized
    override fun clear() {
        map.clear()
    }

    @Synchronized
    override fun contains(key: String): Boolean = map.containsKey(key)
}

class EncryptedPrefsCredentialBackend(
    context: Context,
    fileName: String = DEFAULT_PREFS_FILE,
) : CredentialStorageBackend {

    private val prefs: SharedPreferences by lazy {
        val appContext = context.applicationContext
        val masterKey = MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            appContext,
            fileName,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    override fun getString(key: String, defaultValue: String?): String? =
        prefs.getString(key, defaultValue)

    override fun putString(key: String, value: String?) {
        prefs.edit().apply {
            if (value == null) remove(key) else putString(key, value)
        }.apply()
    }

    override fun remove(key: String) {
        prefs.edit().remove(key).apply()
    }

    override fun clear() {
        prefs.edit().clear().apply()
    }

    override fun contains(key: String): Boolean = prefs.contains(key)

    companion object {
        const val DEFAULT_PREFS_FILE = "ultron_broker_credentials_encrypted"
    }
}

data class OandaCredentials(
    val env: String = "practice",
    val accountId: String = "",
    val apiToken: String = "",
) {
    override fun toString(): String =
        "OandaCredentials(env=$env, accountId=$accountId, apiToken=${BrokerCredentialStore.redactSecret(apiToken)})"
}

data class Mt5Credentials(
    val bridgeUrl: String = "",
    val bridgeToken: String = "",
    val bridgeHmacSecret: String = "",
    val login: String = "",
    val server: String = "",
) {
    override fun toString(): String =
        "Mt5Credentials(bridgeUrl=$bridgeUrl, bridgeToken=${BrokerCredentialStore.redactSecret(bridgeToken)}, " +
            "bridgeHmacSecret=${BrokerCredentialStore.redactSecret(bridgeHmacSecret)}, login=$login, server=$server)"
}

class BrokerCredentialStore(
    private val backend: CredentialStorageBackend = InMemoryCredentialBackend(),
) {
    fun saveOandaCredentials(env: String, accountId: String, apiToken: String) {
        val cleanEnv = if (env.lowercase() == "live") "live" else "practice"
        backend.putString(KEY_OANDA_ENV, cleanEnv)
        backend.putString(KEY_OANDA_ACCOUNT_ID, accountId.trim())
        backend.putString(KEY_OANDA_API_TOKEN, apiToken.trim())
    }

    fun loadOandaCredentials(): OandaCredentials {
        return OandaCredentials(
            env = backend.getString(KEY_OANDA_ENV, "practice") ?: "practice",
            accountId = backend.getString(KEY_OANDA_ACCOUNT_ID, "") ?: "",
            apiToken = backend.getString(KEY_OANDA_API_TOKEN, "") ?: "",
        )
    }

    fun clearOandaCredentials() {
        backend.remove(KEY_OANDA_ENV)
        backend.remove(KEY_OANDA_ACCOUNT_ID)
        backend.remove(KEY_OANDA_API_TOKEN)
    }

    fun saveMt5Credentials(
        bridgeUrl: String,
        bridgeToken: String,
        bridgeHmacSecret: String,
        login: String = "",
        server: String = "",
    ) {
        backend.putString(KEY_MT5_BRIDGE_URL, bridgeUrl.trim())
        backend.putString(KEY_MT5_BRIDGE_TOKEN, bridgeToken.trim())
        backend.putString(KEY_MT5_BRIDGE_HMAC_SECRET, bridgeHmacSecret.trim())
        backend.putString(KEY_MT5_LOGIN, login.trim())
        backend.putString(KEY_MT5_SERVER, server.trim())
    }

    fun loadMt5Credentials(): Mt5Credentials {
        return Mt5Credentials(
            bridgeUrl = backend.getString(KEY_MT5_BRIDGE_URL, "") ?: "",
            bridgeToken = backend.getString(KEY_MT5_BRIDGE_TOKEN, "") ?: "",
            bridgeHmacSecret = backend.getString(KEY_MT5_BRIDGE_HMAC_SECRET, "") ?: "",
            login = backend.getString(KEY_MT5_LOGIN, "") ?: "",
            server = backend.getString(KEY_MT5_SERVER, "") ?: "",
        )
    }

    fun clearMt5Credentials() {
        backend.remove(KEY_MT5_BRIDGE_URL)
        backend.remove(KEY_MT5_BRIDGE_TOKEN)
        backend.remove(KEY_MT5_BRIDGE_HMAC_SECRET)
        backend.remove(KEY_MT5_LOGIN)
        backend.remove(KEY_MT5_SERVER)
    }

    fun hasOandaCredentials(): Boolean =
        !backend.getString(KEY_OANDA_ACCOUNT_ID).isNullOrBlank() &&
            !backend.getString(KEY_OANDA_API_TOKEN).isNullOrBlank()

    fun hasMt5Credentials(): Boolean =
        !backend.getString(KEY_MT5_BRIDGE_URL).isNullOrBlank() &&
            !backend.getString(KEY_MT5_BRIDGE_TOKEN).isNullOrBlank()

    fun clearAll() {
        backend.clear()
    }

    override fun toString(): String {
        val oanda = loadOandaCredentials()
        val mt5 = loadMt5Credentials()
        return "BrokerCredentialStore(oanda=$oanda, mt5=$mt5)"
    }

    companion object {
        const val KEY_OANDA_ENV = "oanda_env"
        const val KEY_OANDA_ACCOUNT_ID = "oanda_account_id"
        const val KEY_OANDA_API_TOKEN = "oanda_api_token"
        const val KEY_MT5_BRIDGE_URL = "mt5_bridge_url"
        const val KEY_MT5_BRIDGE_TOKEN = "mt5_bridge_token"
        const val KEY_MT5_BRIDGE_HMAC_SECRET = "mt5_bridge_hmac_secret"
        const val KEY_MT5_LOGIN = "mt5_login"
        const val KEY_MT5_SERVER = "mt5_server"

        fun redactSecret(secret: String?): String {
            if (secret.isNullOrBlank()) return "<empty>"
            val trimmed = secret.trim()
            if (trimmed.length <= 6) return "******"
            return "${trimmed.take(2)}***${trimmed.takeLast(2)}"
        }

        fun createEncrypted(context: Context): BrokerCredentialStore =
            BrokerCredentialStore(EncryptedPrefsCredentialBackend(context))
    }
}
