package com.ultron.mobile.domain

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
enum class Timeframe(val wireValue: String) {
    @SerialName("TICK")
    TICK("TICK"),

    @SerialName("1m")
    M1("1m"),

    @SerialName("5m")
    M5("5m"),

    @SerialName("15m")
    M15("15m"),

    @SerialName("30m")
    M30("30m"),

    @SerialName("1h")
    H1("1h"),

    @SerialName("4h")
    H4("4h"),

    @SerialName("1d")
    D1("1d"),

    @SerialName("1w")
    W1("1w"),

    @SerialName("1M")
    MN1("1M");

    companion object {
        fun fromWire(value: String): Timeframe =
            entries.firstOrNull { it.wireValue == value || it.name.equals(value, ignoreCase = true) }
                ?: throw IllegalArgumentException("Unsupported timeframe: $value")
    }
}
