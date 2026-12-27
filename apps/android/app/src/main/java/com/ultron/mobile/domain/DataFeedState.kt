package com.ultron.mobile.domain

import kotlinx.serialization.Serializable

@Serializable
enum class DataFeedState {
    LIVE,
    DELAYED,
    REPLAY,
    PAPER,
    FIXTURE,
    OFFLINE,
}
