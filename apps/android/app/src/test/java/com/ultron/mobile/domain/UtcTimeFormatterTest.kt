package com.ultron.mobile.domain

import org.junit.Assert.assertEquals
import org.junit.Test

class UtcTimeFormatterTest {

    @Test
    fun `formats UTC instant in both UTC and Asia Kolkata IST`() {
        val iso = "2026-12-27T09:30:00Z"
        val instant = UtcTimeFormatter.parseUtc(iso)
        assertEquals("2026-12-27 09:30:00 UTC", UtcTimeFormatter.format(instant, DisplayTimezone.UTC))
        assertEquals("2026-12-27 15:00:00 IST", UtcTimeFormatter.format(instant, DisplayTimezone.IST))
    }

    @Test
    fun `parses offset timestamps to UTC instant`() {
        val formatted = UtcTimeFormatter.formatIso("2026-12-27T09:30:00+00:00", DisplayTimezone.IST)
        assertEquals("2026-12-27 15:00:00 IST", formatted)
    }
}
