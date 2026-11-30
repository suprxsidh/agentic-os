package kai.phone

import java.time.ZoneId
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LocalAnswerTest {
    private val zone = ZoneId.of("UTC")
    // Monday, 30 November 2026, 15:07 UTC
    private val now = ZonedDateTime.of(2026, 11, 30, 15, 7, 0, 0, zone).toInstant().toEpochMilli()

    private fun ans(t: String, pct: Int? = 78) = LocalAnswer.answer(t, now, zone, pct)

    @Test fun timePhrasesMatch() {
        for (p in listOf("time", "What time is it?", "what time it", "whats time", "What's the time", "current time", "tell me the time", "tell me time", "  TIME!  "))
            assertEquals(p, "It is 3:07 PM.", ans(p))
    }

    @Test fun datePhrasesMatch() {
        for (p in listOf("date", "what's the date", "whats date", "what day is it", "what day it", "today's date", "what is today"))
            assertEquals(p, "Monday, 30 November.", ans(p))
    }

    @Test fun batteryPhrasesMatch() {
        for (p in listOf("battery", "battery level", "how much battery", "what's my battery"))
            assertEquals(p, "Battery is 78 percent.", ans(p))
    }

    @Test fun otherTextReturnsNull() {
        for (p in listOf("set timer time", "what time my flight", "remind me about date", "open battery saver",
            "what is the time of the next meeting today please", "", "   ", "hello", "time zone"))
            assertNull(p, ans(p))
    }

    @Test fun moreThanSixWordsIsNull() {
        assertNull(ans("tell me the current time right now please"))
    }

    @Test fun batteryNullGoesToMac() {
        assertNull(ans("battery", null))
        assertNull(ans("how much battery", null))
    }

    @Test fun timeAndDateNeedNoBattery() {
        assertEquals("It is 3:07 PM.", ans("time", null))
    }

    @Test fun zoneIsApplied() {
        val tokyo = LocalAnswer.answer("time", now, ZoneId.of("Asia/Tokyo"), null)
        assertEquals("It is 12:07 AM.", tokyo)
        assertEquals("Tuesday, 1 December.", LocalAnswer.answer("date", now, ZoneId.of("Asia/Tokyo"), null))
    }

    @Test fun kindIsReported() {
        assertEquals(LocalAnswer.Kind.BATTERY, LocalAnswer.resolve("battery", now, zone, 5)?.kind)
        assertEquals(LocalAnswer.Kind.TIME, LocalAnswer.kindOf("time"))
        assertNull(LocalAnswer.kindOf("what time my flight"))
    }

    @Test fun batteryPercentHelper() {
        assertEquals(78, LocalAnswer.batteryPct(78, 100))
        assertEquals(50, LocalAnswer.batteryPct(127, 254))
        assertNull(LocalAnswer.batteryPct(-1, 100))
        assertNull(LocalAnswer.batteryPct(50, 0))
        assertNull(LocalAnswer.batteryPct(150, 100))
    }
}
