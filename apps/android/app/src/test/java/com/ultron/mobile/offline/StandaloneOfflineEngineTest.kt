package com.ultron.mobile.offline

import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StandaloneOfflineEngineTest {

    private val engine = StandaloneOfflineEngine()

    @Test
    fun `never labels offline fixture or replay data as LIVE`() {
        val bars = engine.getBars("XAUUSD", Timeframe.H1, count = 10, feedState = DataFeedState.LIVE)
        assertEquals(10, bars.size)
        assertTrue(bars.all { it.feedState == DataFeedState.FIXTURE })

        val replayBars = engine.getBars("EURUSD", Timeframe.M15, count = 5, feedState = DataFeedState.REPLAY)
        assertTrue(replayBars.all { it.feedState == DataFeedState.REPLAY })

        val tick = engine.getLatestTick("GBPUSD", feedState = DataFeedState.LIVE)
        assertEquals(DataFeedState.FIXTURE, tick.feedState)
        assertTrue(tick.ask > tick.bid)

        val portfolio = engine.getPortfolioSnapshot(DataFeedState.LIVE)
        assertEquals(DataFeedState.FIXTURE, portfolio.feedState)
    }

    @Test
    fun `regime snapshot has 10 regimes summing to 1_0`() {
        val regime = engine.getRegimeSnapshot("XAUUSD", Timeframe.H1)
        assertEquals(10, regime.probabilities.size)
        assertEquals(1.0, regime.probabilities.values.sum(), 1e-6)
        assertEquals(DataFeedState.FIXTURE, regime.feedState)
    }

    @Test
    fun `signals and calendar events are populated and explicitly badged FIXTURE`() {
        val signals = engine.getSampleSignals()
        assertTrue(signals.isNotEmpty())
        assertTrue(signals.all { it.feedState == DataFeedState.FIXTURE })

        val events = engine.getCalendarEvents()
        assertTrue(events.isNotEmpty())
        assertTrue(events.all { it.feedState == DataFeedState.FIXTURE })
    }
}
