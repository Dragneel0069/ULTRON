package com.ultron.mobile.domain

import kotlinx.serialization.Serializable

@Serializable
enum class OperatingMode {
    RESEARCH,
    BACKTEST,
    HISTORICAL_REPLAY,
    PAPER,
    SHADOW,
    SIGNAL_ONLY,
    SEMI_AUTOMATIC,
    LIVE_AUTOMATIC,
}
