package com.ultron.mobile.offline

import com.ultron.mobile.domain.CanonicalInstruments
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.InstrumentSpec
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.domain.UniverseValidator
import java.time.Instant
import java.time.temporal.ChronoUnit
import kotlin.math.abs
import kotlin.math.round
import kotlin.math.sin

data class OfflineBar(
    val symbol: String,
    val timeframe: Timeframe,
    val openTimeUtc: Instant,
    val closeTimeUtc: Instant,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
) {
    init {
        UniverseValidator.parseAndValidatePair(symbol)
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline bars must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

data class OfflineTick(
    val symbol: String,
    val tsUtc: Instant,
    val bid: Double,
    val ask: Double,
    val spreadPips: Double,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
) {
    init {
        UniverseValidator.parseAndValidatePair(symbol)
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline ticks must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

data class OfflineSignal(
    val signalId: String,
    val symbol: String,
    val strategyId: String,
    val direction: String,
    val confidence: Double,
    val entryPrice: Double,
    val stopLoss: Double,
    val takeProfit: Double,
    val tsUtc: Instant,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
) {
    init {
        UniverseValidator.parseAndValidatePair(symbol)
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline signals must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

data class OfflineRegimeSnapshot(
    val symbol: String,
    val timeframe: Timeframe,
    val dominantRegime: String,
    val probabilities: Map<String, Double>,
    val noTradeRecommended: Boolean,
    val tsUtc: Instant,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
) {
    init {
        UniverseValidator.parseAndValidatePair(symbol)
        require(probabilities.size == 10) { "Expected 10 regimes, got ${probabilities.size}" }
        val total = probabilities.values.sum()
        require(abs(total - 1.0) <= 1e-6) { "Regime probabilities must sum to 1.0, got $total" }
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline regime snapshot must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

data class OfflinePortfolioSnapshot(
    val accountId: String,
    val currency: String,
    val balance: Double,
    val equity: Double,
    val marginUsed: Double,
    val freeMargin: Double,
    val unrealizedPnl: Double,
    val realizedPnl: Double,
    val operatingMode: OperatingMode,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
    val tsUtc: Instant,
) {
    init {
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline portfolio snapshot must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

data class OfflineCalendarEvent(
    val eventId: String,
    val currency: String,
    val title: String,
    val impact: String,
    val availableAtUtc: Instant,
    val eventTimeUtc: Instant,
    val actual: String?,
    val forecast: String?,
    val previous: String?,
    val feedState: DataFeedState = DataFeedState.FIXTURE,
) {
    init {
        require(feedState == DataFeedState.FIXTURE || feedState == DataFeedState.REPLAY) {
            "Offline calendar event must be badged FIXTURE or REPLAY, never $feedState"
        }
    }
}

class StandaloneOfflineEngine {
    private val baseAnchorUtc: Instant = Instant.parse("2026-12-27T00:00:00Z")

    private val basePrices: Map<String, Double> = mapOf(
        "XAUUSD" to 2645.50,
        "EURUSD" to 1.08420,
        "GBPUSD" to 1.26840,
        "USDJPY" to 154.320,
        "EURJPY" to 167.310,
        "AUDUSD" to 0.65420,
    )

    private val regimeNames: List<String> = listOf(
        "TREND_BULL",
        "TREND_BEAR",
        "RANGE_LOW_VOL",
        "RANGE_HIGH_VOL",
        "BREAKOUT_EXPANSION",
        "MEAN_REVERSION",
        "VOLATILITY_SHOCK",
        "ILLIQUID_SESSION",
        "EVENT_RISK_BLACKOUT",
        "NO_TRADE",
    )

    fun supportedInstruments(): List<InstrumentSpec> = CanonicalInstruments.ALL.values.toList()

    fun getBars(
        symbol: String,
        timeframe: Timeframe = Timeframe.H1,
        count: Int = 50,
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): List<OfflineBar> {
        val validated = UniverseValidator.parseAndValidatePair(symbol)
        val spec = CanonicalInstruments.ALL[validated.canonicalSymbol]
            ?: error("No canonical fixture spec for ${validated.canonicalSymbol}")
        val anchorPrice = basePrices[spec.canonicalSymbol]
            ?: error("No anchor price for ${spec.canonicalSymbol}")
        val stepMinutes = timeframeMinutes(timeframe)
        val safeCount = count.coerceIn(1, 500)
        val bars = ArrayList<OfflineBar>(safeCount)

        var prevClose = anchorPrice
        for (i in 0 until safeCount) {
            val openTime = baseAnchorUtc.minus((safeCount - i).toLong() * stepMinutes, ChronoUnit.MINUTES)
            val closeTime = openTime.plus(stepMinutes, ChronoUnit.MINUTES)
            val wave = sin((i + 1) * 0.45) * 4.0 * spec.pipSize
            val drift = ((i % 5) - 2) * 0.8 * spec.pipSize
            val open = spec.roundPrice(prevClose)
            val close = spec.roundPrice(open + wave + drift)
            val high = spec.roundPrice(maxOf(open, close) + 2.2 * spec.pipSize)
            val low = spec.roundPrice(minOf(open, close) - 2.0 * spec.pipSize)
            val volume = 120.0 + (i % 12) * 18.5
            bars.add(
                OfflineBar(
                    symbol = spec.canonicalSymbol,
                    timeframe = timeframe,
                    openTimeUtc = openTime,
                    closeTimeUtc = closeTime,
                    open = open,
                    high = high,
                    low = low,
                    close = close,
                    volume = volume,
                    feedState = sanitizeOfflineFeedState(feedState),
                )
            )
            prevClose = close
        }
        return bars
    }

    fun getLatestTick(
        symbol: String,
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): OfflineTick {
        val validated = UniverseValidator.parseAndValidatePair(symbol)
        val spec = CanonicalInstruments.ALL[validated.canonicalSymbol]
            ?: error("No canonical fixture spec for ${validated.canonicalSymbol}")
        val latestBar = getBars(spec.canonicalSymbol, Timeframe.M15, count = 1, feedState = feedState).last()
        val halfSpread = (spec.defaultSpreadPips * spec.pipSize) / 2.0
        val bid = spec.roundPrice(latestBar.close - halfSpread)
        val ask = spec.roundPrice(latestBar.close + halfSpread)
        return OfflineTick(
            symbol = spec.canonicalSymbol,
            tsUtc = latestBar.closeTimeUtc,
            bid = bid,
            ask = ask,
            spreadPips = spec.defaultSpreadPips,
            feedState = sanitizeOfflineFeedState(feedState),
        )
    }

    fun getSampleSignals(
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): List<OfflineSignal> {
        val safeFeed = sanitizeOfflineFeedState(feedState)
        return listOf(
            OfflineSignal(
                signalId = "sig-fx-xau-001",
                symbol = "XAUUSD",
                strategyId = "trend_structure_v1",
                direction = "BUY",
                confidence = 0.74,
                entryPrice = 2645.50,
                stopLoss = 2634.00,
                takeProfit = 2668.50,
                tsUtc = baseAnchorUtc,
                feedState = safeFeed,
            ),
            OfflineSignal(
                signalId = "sig-fx-eur-002",
                symbol = "EURUSD",
                strategyId = "session_breakout_v1",
                direction = "SELL",
                confidence = 0.66,
                entryPrice = 1.08420,
                stopLoss = 1.08720,
                takeProfit = 1.07820,
                tsUtc = baseAnchorUtc.minus(15, ChronoUnit.MINUTES),
                feedState = safeFeed,
            ),
            OfflineSignal(
                signalId = "sig-fx-jpy-003",
                symbol = "USDJPY",
                strategyId = "carry_momentum_v1",
                direction = "BUY",
                confidence = 0.69,
                entryPrice = 154.320,
                stopLoss = 153.720,
                takeProfit = 155.520,
                tsUtc = baseAnchorUtc.minus(30, ChronoUnit.MINUTES),
                feedState = safeFeed,
            ),
        )
    }

    fun getRegimeSnapshot(
        symbol: String,
        timeframe: Timeframe = Timeframe.H1,
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): OfflineRegimeSnapshot {
        val validated = UniverseValidator.parseAndValidatePair(symbol)
        val rawWeights = when (validated.canonicalSymbol) {
            "XAUUSD" -> listOf(0.42, 0.08, 0.10, 0.12, 0.14, 0.05, 0.04, 0.02, 0.02, 0.01)
            "EURUSD" -> listOf(0.14, 0.12, 0.36, 0.10, 0.08, 0.12, 0.03, 0.02, 0.02, 0.01)
            "GBPUSD" -> listOf(0.18, 0.28, 0.14, 0.12, 0.10, 0.08, 0.05, 0.02, 0.02, 0.01)
            else -> listOf(0.24, 0.16, 0.20, 0.12, 0.10, 0.08, 0.04, 0.03, 0.02, 0.01)
        }
        val probabilities = regimeNames.zip(rawWeights).toMap()
        val dominant = probabilities.maxBy { it.value }.key
        return OfflineRegimeSnapshot(
            symbol = validated.canonicalSymbol,
            timeframe = timeframe,
            dominantRegime = dominant,
            probabilities = probabilities,
            noTradeRecommended = dominant == "NO_TRADE" || dominant == "EVENT_RISK_BLACKOUT",
            tsUtc = baseAnchorUtc,
            feedState = sanitizeOfflineFeedState(feedState),
        )
    }

    fun getPortfolioSnapshot(
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): OfflinePortfolioSnapshot {
        return OfflinePortfolioSnapshot(
            accountId = "standalone-fixture-01",
            currency = "USD",
            balance = 100_000.00,
            equity = 100_425.50,
            marginUsed = 2_645.50,
            freeMargin = 97_780.00,
            unrealizedPnl = 425.50,
            realizedPnl = 1_240.00,
            operatingMode = OperatingMode.PAPER,
            feedState = sanitizeOfflineFeedState(feedState),
            tsUtc = baseAnchorUtc,
        )
    }

    fun getCalendarEvents(
        feedState: DataFeedState = DataFeedState.FIXTURE,
    ): List<OfflineCalendarEvent> {
        val safeFeed = sanitizeOfflineFeedState(feedState)
        return listOf(
            OfflineCalendarEvent(
                eventId = "cal-usd-cpi-001",
                currency = "USD",
                title = "US Core CPI (MoM)",
                impact = "HIGH",
                availableAtUtc = baseAnchorUtc.minus(2, ChronoUnit.HOURS),
                eventTimeUtc = baseAnchorUtc.plus(4, ChronoUnit.HOURS),
                actual = null,
                forecast = "0.3%",
                previous = "0.3%",
                feedState = safeFeed,
            ),
            OfflineCalendarEvent(
                eventId = "cal-eur-pmi-002",
                currency = "EUR",
                title = "Eurozone Manufacturing PMI",
                impact = "MEDIUM",
                availableAtUtc = baseAnchorUtc.minus(6, ChronoUnit.HOURS),
                eventTimeUtc = baseAnchorUtc.minus(1, ChronoUnit.HOURS),
                actual = "46.8",
                forecast = "46.5",
                previous = "46.2",
                feedState = safeFeed,
            ),
            OfflineCalendarEvent(
                eventId = "cal-jpy-boj-003",
                currency = "JPY",
                title = "BoJ Policy Rate Decision",
                impact = "HIGH",
                availableAtUtc = baseAnchorUtc.minus(12, ChronoUnit.HOURS),
                eventTimeUtc = baseAnchorUtc.plus(10, ChronoUnit.HOURS),
                actual = null,
                forecast = "0.25%",
                previous = "0.25%",
                feedState = safeFeed,
            ),
        )
    }

    private fun sanitizeOfflineFeedState(requested: DataFeedState): DataFeedState =
        when (requested) {
            DataFeedState.REPLAY -> DataFeedState.REPLAY
            else -> DataFeedState.FIXTURE
        }

    private fun timeframeMinutes(timeframe: Timeframe): Long = when (timeframe) {
        Timeframe.TICK -> 1L
        Timeframe.M1 -> 1L
        Timeframe.M5 -> 5L
        Timeframe.M15 -> 15L
        Timeframe.M30 -> 30L
        Timeframe.H1 -> 60L
        Timeframe.H4 -> 240L
        Timeframe.D1 -> 1_440L
        Timeframe.W1 -> 10_080L
        Timeframe.MN1 -> 43_200L
    }
}
