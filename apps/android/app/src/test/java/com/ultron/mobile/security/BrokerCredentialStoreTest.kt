package com.ultron.mobile.security

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BrokerCredentialStoreTest {

    @Test
    fun `saves loads and redacts OANDA credentials without exposing raw secret in toString`() {
        val store = BrokerCredentialStore(InMemoryCredentialBackend())
        store.saveOandaCredentials(
            env = "live",
            accountId = "101-004-9999999-001",
            apiToken = "super-secret-oanda-token-1234",
        )

        assertTrue(store.hasOandaCredentials())
        val loaded = store.loadOandaCredentials()
        assertEquals("live", loaded.env)
        assertEquals("101-004-9999999-001", loaded.accountId)
        assertEquals("super-secret-oanda-token-1234", loaded.apiToken)

        val safeStr = store.toString()
        assertFalse(safeStr.contains("super-secret-oanda-token-1234"))
        assertTrue(safeStr.contains("su***34"))
    }

    @Test
    fun `saves loads and clears MT5 credentials without exposing raw token or hmac in toString`() {
        val store = BrokerCredentialStore(InMemoryCredentialBackend())
        store.saveMt5Credentials(
            bridgeUrl = "http://192.168.1.25:8765",
            bridgeToken = "mt5-bearer-secret-9876",
            bridgeHmacSecret = "mt5-hmac-key-abcd",
            login = "5001234",
            server = "MetaQuotes-Demo",
        )

        assertTrue(store.hasMt5Credentials())
        val loaded = store.loadMt5Credentials()
        assertEquals("http://192.168.1.25:8765", loaded.bridgeUrl)
        assertEquals("5001234", loaded.login)
        assertEquals("MetaQuotes-Demo", loaded.server)

        val safeStr = store.toString()
        assertFalse(safeStr.contains("mt5-bearer-secret-9876"))
        assertFalse(safeStr.contains("mt5-hmac-key-abcd"))

        store.clearAll()
        assertFalse(store.hasMt5Credentials())
        assertEquals("", store.loadMt5Credentials().bridgeToken)
    }

    @Test
    fun `redactSecret handles empty short and long values`() {
        assertEquals("<empty>", BrokerCredentialStore.redactSecret(null))
        assertEquals("<empty>", BrokerCredentialStore.redactSecret("   "))
        assertEquals("******", BrokerCredentialStore.redactSecret("abc123"))
        assertEquals("ab***yz", BrokerCredentialStore.redactSecret("abcdefgxyz"))
    }
}
