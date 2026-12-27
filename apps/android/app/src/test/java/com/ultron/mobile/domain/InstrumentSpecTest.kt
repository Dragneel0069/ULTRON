package com.ultron.mobile.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class InstrumentSpecTest {

    @Test
    fun `canonical instruments match universe yaml specifications`() {
        val xau = CanonicalInstruments.XAUUSD
        assertEquals(0.10, xau.pipSize, 1e-9)
        assertEquals(0.01, xau.tickSize, 1e-9)
        assertEquals(100.0, xau.contractSize, 1e-9)
        assertEquals(0.05, xau.marginRate, 1e-9)
        assertEquals("XAU_USD", xau.brokerSymbolMap["oanda"])

        val jpy = CanonicalInstruments.USDJPY
        assertEquals(0.01, jpy.pipSize, 1e-9)
        assertEquals(0.001, jpy.tickSize, 1e-9)
        assertEquals(100.0, jpy.tickValueQuote, 1e-9)
    }

    @Test
    fun `normalizeLot floors to lotStep, caps at maxLot, and rejects below minLot`() {
        val spec = CanonicalInstruments.XAUUSD
        assertEquals(0.0, spec.normalizeLot(-1.0), 1e-9)
        assertEquals(0.0, spec.normalizeLot(Double.NaN), 1e-9)
        assertEquals(0.0, spec.normalizeLot(0.005), 1e-9)
        assertEquals(0.12, spec.normalizeLot(0.129), 1e-9)
        assertEquals(50.0, spec.normalizeLot(99.0), 1e-9)
    }

    @Test
    fun `roundPrice and pipValueQuote compute exact contract math`() {
        val eurusd = CanonicalInstruments.EURUSD
        assertEquals(1.08425, eurusd.roundPrice(1.084254), 1e-8)
        assertEquals(10.0, eurusd.pipValueQuote(1.0), 1e-6)

        val usdjpy = CanonicalInstruments.USDJPY
        assertEquals(1000.0, usdjpy.pipValueQuote(1.0), 1e-6)

        val xauusd = CanonicalInstruments.XAUUSD
        assertEquals(10.0, xauusd.pipValueQuote(1.0), 1e-6)
    }

    @Test
    fun `getOrNull resolves valid separators and returns null for excluded symbols`() {
        assertNotNull(CanonicalInstruments.getOrNull("XAU/USD"))
        assertNull(CanonicalInstruments.getOrNull("BTCUSD"))
    }
}
