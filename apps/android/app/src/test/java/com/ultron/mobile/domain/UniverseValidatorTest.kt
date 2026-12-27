package com.ultron.mobile.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class UniverseValidatorTest {

    @Test
    fun `accepts XAUUSD and valid FX pairs with separators`() {
        val xau = UniverseValidator.parseAndValidatePair("xau/usd")
        assertEquals("XAU", xau.baseCurrency)
        assertEquals("USD", xau.quoteCurrency)
        assertEquals(AssetClass.GOLD, xau.assetClass)
        assertEquals("XAUUSD", xau.canonicalSymbol)

        val eur = UniverseValidator.parseAndValidatePair("eur_usd")
        assertEquals("EUR", eur.baseCurrency)
        assertEquals("USD", eur.quoteCurrency)
        assertEquals(AssetClass.FOREX, eur.assetClass)
        assertEquals("EURUSD", eur.canonicalSymbol)

        val jpy = UniverseValidator.parseAndValidatePair("USD-JPY")
        assertEquals("USDJPY", jpy.canonicalSymbol)
        assertEquals(AssetClass.FOREX, jpy.assetClass)

        val inr = UniverseValidator.parseAndValidatePair("USDINR")
        assertEquals("USDINR", inr.canonicalSymbol)
    }

    @Test
    fun `rejects crypto, non-gold metals, equities, indices, oil, bonds, and options`() {
        val rejected = listOf(
            "",
            "   ",
            "BTCUSD",
            "ETHUSDT",
            "SOLUSD",
            "XAGUSD",
            "XPTUSD",
            "XPDUSD",
            "WTI",
            "BRENT",
            "US30",
            "US500",
            "NAS100",
            "NIFTY",
            "AAPL",
            "TSLA",
            "USDUSD",
            "USDXAU",
            "EURUSD260320C1100",
            "EURUSDFUT",
            "INVALID123",
        )
        for (sym in rejected) {
            assertThrows("Expected rejection for '$sym'", UniverseValidationException::class.java) {
                UniverseValidator.parseAndValidatePair(sym)
            }
        }
    }
}
