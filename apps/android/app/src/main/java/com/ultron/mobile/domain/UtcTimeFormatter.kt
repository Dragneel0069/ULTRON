package com.ultron.mobile.domain

import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

enum class DisplayTimezone(val zoneId: ZoneId, val label: String) {
    UTC(ZoneOffset.UTC, "UTC"),
    IST(ZoneId.of("Asia/Kolkata"), "IST"),
}

object UtcTimeFormatter {
    private val displayFormatter: DateTimeFormatter =
        DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")

    fun nowUtc(): Instant = Instant.now()

    fun nowUtcIso(): String = DateTimeFormatter.ISO_INSTANT.format(nowUtc())

    fun parseUtc(isoString: String): Instant {
        val trimmed = isoString.trim()
        return runCatching { Instant.parse(trimmed) }.getOrElse {
            OffsetDateTime.parse(trimmed).toInstant()
        }
    }

    fun format(instant: Instant, timezone: DisplayTimezone): String {
        val zoned = instant.atZone(timezone.zoneId)
        return "${displayFormatter.format(zoned)} ${timezone.label}"
    }

    fun formatIso(isoString: String, timezone: DisplayTimezone): String {
        val instant = parseUtc(isoString)
        return format(instant, timezone)
    }
}
