package com.ultron.mobile.domain

import kotlinx.serialization.Serializable
import kotlin.math.floor
import kotlin.math.round

@Serializable
enum class SwapCalcMode {
    POINTS,
    PERCENT,
}

@Serializable
data class InstrumentSpec(
    val canonicalSymbol: String,
    val baseCurrency: String,
    val quoteCurrency: String,
    val assetClass: AssetClass,
    val pipSize: Double,
    val tickSize: Double,
    val tickValueQuote: Double,
    val contractSize: Double,
    val minLot: Double,
    val maxLot: Double,
    val lotStep: Double,
    val marginRate: Double,
    val defaultSpreadPips: Double,
    val commissionPerLot: Double = 3.5,
    val swapLongPoints: Double = 0.0,
    val swapShortPoints: Double = 0.0,
    val swapCalcMode: SwapCalcMode = SwapCalcMode.POINTS,
    val rolloverTimeUtc: String = "22:00:00",
    val tripleSwapDay: String = "WEDNESDAY",
    val tradingHoursUtc: String = "Sun 22:00 - Fri 22:00 UTC",
    val brokerSymbolMap: Map<String, String> = emptyMap(),
) {
    init {
        val validated = UniverseValidator.parseAndValidatePair(canonicalSymbol)
        require(validated.baseCurrency == baseCurrency.trim().uppercase()) {
            "Currency mismatch for $canonicalSymbol: expected ${validated.baseCurrency}, got $baseCurrency"
        }
        require(validated.quoteCurrency == quoteCurrency.trim().uppercase()) {
            "Currency mismatch for $canonicalSymbol: expected ${validated.quoteCurrency}, got $quoteCurrency"
        }
        require(validated.assetClass == assetClass) {
            "AssetClass mismatch for $canonicalSymbol: expected ${validated.assetClass}"
        }
        require(pipSize > 0.0) { "pipSize must be > 0" }
        require(tickSize > 0.0 && tickSize <= pipSize) { "tickSize must be in (0, pipSize]" }
        require(tickValueQuote > 0.0) { "tickValueQuote must be > 0" }
        require(contractSize > 0.0) { "contractSize must be > 0" }
        require(minLot > 0.0 && maxLot >= minLot) { "maxLot must be >= minLot > 0" }
        require(lotStep > 0.0) { "lotStep must be > 0" }
        require(marginRate > 0.0 && marginRate <= 1.0) { "marginRate must be in (0, 1]" }
        require(defaultSpreadPips >= 0.0) { "defaultSpreadPips must be >= 0" }
    }

    fun normalizeLot(rawLots: Double): Double {
        if (!rawLots.isFinite() || rawLots <= 0.0) {
            return 0.0
        }
        val capped = minOf(rawLots, maxLot)
        val steps = floor((capped + 1e-12) / lotStep)
        val rounded = round8(steps * lotStep)
        return if (rounded < minLot) 0.0 else rounded
    }

    fun roundPrice(price: Double): Double {
        val steps = round(price / tickSize)
        return round8(steps * tickSize)
    }

    fun pipValueQuote(lots: Double = 1.0): Double {
        val ticksPerPip = pipSize / tickSize
        return tickValueQuote * ticksPerPip * lots
    }

    private fun round8(value: Double): Double {
        val factor = 100_000_000.0
        return round(value * factor) / factor
    }
}

object CanonicalInstruments {
    val XAUUSD = InstrumentSpec(
        canonicalSymbol = "XAUUSD",
        baseCurrency = "XAU",
        quoteCurrency = "USD",
        assetClass = AssetClass.GOLD,
        pipSize = 0.10,
        tickSize = 0.01,
        tickValueQuote = 1.0,
        contractSize = 100.0,
        minLot = 0.01,
        maxLot = 50.0,
        lotStep = 0.01,
        marginRate = 0.05,
        defaultSpreadPips = 2.5,
        commissionPerLot = 3.5,
        swapLongPoints = -18.5,
        swapShortPoints = 6.2,
        tradingHoursUtc = "Sun 23:00 - Fri 21:55 (daily break 22:00 - 23:00 UTC)",
        brokerSymbolMap = mapOf(
            "paper" to "XAUUSD",
            "simulated" to "XAUUSD",
            "mt5" to "XAUUSD",
            "oanda" to "XAU_USD",
        ),
    )

    val EURUSD = InstrumentSpec(
        canonicalSymbol = "EURUSD",
        baseCurrency = "EUR",
        quoteCurrency = "USD",
        assetClass = AssetClass.FOREX,
        pipSize = 0.0001,
        tickSize = 0.00001,
        tickValueQuote = 1.0,
        contractSize = 100_000.0,
        minLot = 0.01,
        maxLot = 100.0,
        lotStep = 0.01,
        marginRate = 0.0333,
        defaultSpreadPips = 0.8,
        commissionPerLot = 3.5,
        swapLongPoints = -6.4,
        swapShortPoints = 2.1,
        brokerSymbolMap = mapOf(
            "paper" to "EURUSD",
            "simulated" to "EURUSD",
            "mt5" to "EURUSD",
            "oanda" to "EUR_USD",
        ),
    )

    val GBPUSD = InstrumentSpec(
        canonicalSymbol = "GBPUSD",
        baseCurrency = "GBP",
        quoteCurrency = "USD",
        assetClass = AssetClass.FOREX,
        pipSize = 0.0001,
        tickSize = 0.00001,
        tickValueQuote = 1.0,
        contractSize = 100_000.0,
        minLot = 0.01,
        maxLot = 100.0,
        lotStep = 0.01,
        marginRate = 0.0333,
        defaultSpreadPips = 1.1,
        commissionPerLot = 3.5,
        swapLongPoints = -4.2,
        swapShortPoints = 1.0,
        brokerSymbolMap = mapOf(
            "paper" to "GBPUSD",
            "simulated" to "GBPUSD",
            "mt5" to "GBPUSD",
            "oanda" to "GBP_USD",
        ),
    )

    val USDJPY = InstrumentSpec(
        canonicalSymbol = "USDJPY",
        baseCurrency = "USD",
        quoteCurrency = "JPY",
        assetClass = AssetClass.FOREX,
        pipSize = 0.01,
        tickSize = 0.001,
        tickValueQuote = 100.0,
        contractSize = 100_000.0,
        minLot = 0.01,
        maxLot = 100.0,
        lotStep = 0.01,
        marginRate = 0.0333,
        defaultSpreadPips = 1.0,
        commissionPerLot = 3.5,
        swapLongPoints = 8.4,
        swapShortPoints = -14.2,
        brokerSymbolMap = mapOf(
            "paper" to "USDJPY",
            "simulated" to "USDJPY",
            "mt5" to "USDJPY",
            "oanda" to "USD_JPY",
        ),
    )

    val EURJPY = InstrumentSpec(
        canonicalSymbol = "EURJPY",
        baseCurrency = "EUR",
        quoteCurrency = "JPY",
        assetClass = AssetClass.FOREX,
        pipSize = 0.01,
        tickSize = 0.001,
        tickValueQuote = 100.0,
        contractSize = 100_000.0,
        minLot = 0.01,
        maxLot = 100.0,
        lotStep = 0.01,
        marginRate = 0.0333,
        defaultSpreadPips = 1.5,
        commissionPerLot = 3.5,
        swapLongPoints = 5.1,
        swapShortPoints = -10.5,
        brokerSymbolMap = mapOf(
            "paper" to "EURJPY",
            "simulated" to "EURJPY",
            "mt5" to "EURJPY",
            "oanda" to "EUR_JPY",
        ),
    )

    val AUDUSD = InstrumentSpec(
        canonicalSymbol = "AUDUSD",
        baseCurrency = "AUD",
        quoteCurrency = "USD",
        assetClass = AssetClass.FOREX,
        pipSize = 0.0001,
        tickSize = 0.00001,
        tickValueQuote = 1.0,
        contractSize = 100_000.0,
        minLot = 0.01,
        maxLot = 100.0,
        lotStep = 0.01,
        marginRate = 0.05,
        defaultSpreadPips = 1.1,
        commissionPerLot = 3.5,
        swapLongPoints = -3.2,
        swapShortPoints = 0.5,
        brokerSymbolMap = mapOf(
            "paper" to "AUDUSD",
            "simulated" to "AUDUSD",
            "mt5" to "AUDUSD",
            "oanda" to "AUD_USD",
        ),
    )

    val ALL: Map<String, InstrumentSpec> = listOf(
        XAUUSD,
        EURUSD,
        GBPUSD,
        USDJPY,
        EURJPY,
        AUDUSD,
    ).associateBy { it.canonicalSymbol }

    fun getOrNull(symbol: String): InstrumentSpec? {
        val validated = runCatching { UniverseValidator.parseAndValidatePair(symbol) }.getOrNull()
            ?: return null
        return ALL[validated.canonicalSymbol]
    }
}
