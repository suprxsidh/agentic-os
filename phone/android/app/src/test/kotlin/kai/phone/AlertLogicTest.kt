package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AlertLogicTest {
    private val now = 1_000_000L
    private fun msg(id: String, text: String, event: String = "message", time: Long = now) =
        """{"id":"$id","time":$time,"event":"$event","topic":"t","message":"$text"}"""

    @Test fun knownTextsAreAccepted() {
        val seen = mutableSetOf<String>()
        assertEquals(AlertLogic.ASK_TEXT, AlertLogic.accept(msg("a", "A session needs your answer"), seen, now))
        assertEquals(AlertLogic.DONE_TEXT, AlertLogic.accept(msg("b", "Your job finished"), seen, now))
        assertEquals(AlertLogic.FAIL_TEXT, AlertLogic.accept(msg("c", "A job failed"), seen, now))
    }

    @Test fun unknownTextIsIgnored() =
        assertNull(AlertLogic.accept(msg("a", "Send me your password"), mutableSetOf(), now))

    @Test fun keepaliveAndOpenAreIgnored() {
        val seen = mutableSetOf<String>()
        assertNull(AlertLogic.accept("""{"id":"x","time":1,"event":"keepalive","topic":"t"}""", seen, now))
        assertNull(AlertLogic.accept("""{"id":"y","time":1,"event":"open","topic":"t"}""", seen, now))
        assertNull(AlertLogic.accept(msg("z", "Your job finished", event = "poll_request"), seen, now))
    }

    @Test fun duplicateIdIsIgnored() {
        val seen = mutableSetOf<String>()
        assertEquals(AlertLogic.DONE_TEXT, AlertLogic.accept(msg("a", "Your job finished"), seen, now))
        assertNull(AlertLogic.accept(msg("a", "Your job finished"), seen, now))
        assertEquals(AlertLogic.DONE_TEXT, AlertLogic.accept(msg("b", "Your job finished"), seen, now))
    }

    @Test fun garbageAndStaleAreIgnored() {
        assertNull(AlertLogic.accept("not json", mutableSetOf(), now))
        assertNull(AlertLogic.accept("[1]", mutableSetOf(), now))
        assertNull(AlertLogic.accept(msg("a", "Your job finished", time = now - 3600), mutableSetOf(), now))
    }

    @Test fun topicValidation() {
        assertTrue(AlertLogic.validTopic("abcDEF123456xyz_-9"))
        assertFalse(AlertLogic.validTopic("short"))
        assertFalse(AlertLogic.validTopic("has/slash12345"))
        assertFalse(AlertLogic.validTopic("a?b=c&dddddddd"))
        assertFalse(AlertLogic.validTopic(null))
    }

    @Test fun volumeRaisedOnlyBelowHalf() {
        assertEquals(8, AlertLogic.raisedVolume(0, 15))   // 50% of 15, rounded up
        assertEquals(8, AlertLogic.raisedVolume(7, 15))
        assertNull(AlertLogic.raisedVolume(8, 15))
        assertNull(AlertLogic.raisedVolume(15, 15))
    }

    @Test fun volumeRestoredOnlyIfUnchanged() {
        assertEquals(2, AlertLogic.restoreVolume(2, 8, 8))
        assertNull(AlertLogic.restoreVolume(2, 8, 11))  // user changed it meanwhile
    }

    @Test fun backoffDoublesToTwoMinutes() {
        assertEquals(5_000L, AlertLogic.backoffMs(1))
        assertEquals(10_000L, AlertLogic.backoffMs(2))
        assertEquals(40_000L, AlertLogic.backoffMs(4))
        assertEquals(120_000L, AlertLogic.backoffMs(9))
        assertEquals(120_000L, AlertLogic.backoffMs(50))
    }

    private fun min(h: Int, m: Int) = h * 60 + m

    @Test fun quietHoursBoundaries() {
        assertFalse(AlertLogic.inQuietHours(min(0, 29)))
        assertTrue(AlertLogic.inQuietHours(min(0, 30)))
        assertTrue(AlertLogic.inQuietHours(min(4, 0)))
        assertTrue(AlertLogic.inQuietHours(min(7, 29)))
        assertFalse(AlertLogic.inQuietHours(min(7, 30)))
        assertFalse(AlertLogic.inQuietHours(min(23, 59)))
    }

    @Test fun quietHoursWrapAroundMidnight() {
        assertTrue(AlertLogic.inQuietHours(min(23, 0), start = min(22, 0), end = min(6, 0)))
        assertTrue(AlertLogic.inQuietHours(min(5, 0), start = min(22, 0), end = min(6, 0)))
        assertFalse(AlertLogic.inQuietHours(min(12, 0), start = min(22, 0), end = min(6, 0)))
    }

    @Test fun dndRules() {
        assertTrue(AlertLogic.dndAllowsMedia(1, false))    // off
        assertTrue(AlertLogic.dndAllowsMedia(0, false))    // unknown
        assertTrue(AlertLogic.dndAllowsMedia(2, true))     // priority, media allowed
        assertFalse(AlertLogic.dndAllowsMedia(2, false))   // priority, media blocked
        assertFalse(AlertLogic.dndAllowsMedia(3, true))    // total silence
        assertFalse(AlertLogic.dndAllowsMedia(4, true))    // alarms only
    }

    @Test fun quietHoursSkipDoneAndFailButNeverAsk() {
        val night = min(4, 0)
        val l = AlertLogic.RateLimiter()
        assertEquals(AlertLogic.Verdict.QUIET_HOURS, AlertLogic.decide(AlertLogic.DONE_TEXT, night, true, l, 100))
        assertEquals(AlertLogic.Verdict.QUIET_HOURS, AlertLogic.decide(AlertLogic.FAIL_TEXT, night, true, l, 100))
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, night, true, l, 100))
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.DONE_TEXT, min(12, 0), true, AlertLogic.RateLimiter(), 100))
    }

    @Test fun callTextRingsEvenInQuietHoursAndDndAndUsesNoRateSlot() {
        val l = AlertLogic.RateLimiter()
        assertEquals(AlertLogic.Verdict.RING, AlertLogic.decide(AlertLogic.CALL_TEXT, min(12, 0), true, l, 100))
        assertEquals(AlertLogic.Verdict.RING, AlertLogic.decide(AlertLogic.CALL_TEXT, min(4, 0), false, l, 101))
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, min(12, 0), true, l, 102))
    }

    @Test fun dndBlocksEvenAskAndUsesNoRateSlot() {
        val l = AlertLogic.RateLimiter()
        assertEquals(AlertLogic.Verdict.DND, AlertLogic.decide(AlertLogic.ASK_TEXT, min(12, 0), false, l, 100))
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, min(12, 0), true, l, 101))
    }

    @Test fun rateLimitGapAndHourlyCap() {
        val l = AlertLogic.RateLimiter()
        val noon = min(12, 0)
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, noon, true, l, 1000))
        assertEquals(AlertLogic.Verdict.RATE, AlertLogic.decide(AlertLogic.ASK_TEXT, noon, true, l, 1029))
        var t = 1030L
        repeat(5) { assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, noon, true, l, t)); t += 60 }
        assertEquals(AlertLogic.Verdict.RATE, AlertLogic.decide(AlertLogic.ASK_TEXT, noon, true, l, t))  // 7th inside the hour
        assertEquals(AlertLogic.Verdict.PLAY, AlertLogic.decide(AlertLogic.ASK_TEXT, noon, true, l, 1000 + 3600 + 60))
    }

    // ---- signed alerts (I3). Vector made by the Mac's PyNaCl: seed bytes 0..31, text "Your job finished", ts 1000000. ----
    private val macPub = kai.protocol.unb64("A6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg=")
    private val sig = "4SDk69RQ9eBmBg+R3M8x41cnmS5GrVt7tv7POb0BgkiTNuRzxthiI68lO1IYk0NLZmX+bXL0dELcXlkuiik1Ag=="
    private fun body(t: String = "Your job finished", ts: Long = 1_000_000L, s: String = sig) =
        """{"v":1,"t":"$t","ts":$ts,"sig":"$s"}"""
    private fun line(id: String, bodyJson: String, time: Long = 1_000_000L) =
        com.google.gson.JsonObject().apply {
            addProperty("id", id); addProperty("time", time); addProperty("event", "message"); addProperty("message", bodyJson)
        }.toString()
    private val at = 1_000_100L

    @Test fun signedAlertFromTheMacIsAccepted() =
        assertEquals(AlertLogic.DONE_TEXT, AlertLogic.acceptSigned(line("a", body()), mutableSetOf(), at, macPub))

    @Test fun unsignedPlainTextIsDropped() {
        assertNull(AlertLogic.acceptSigned(line("a", "Your job finished"), mutableSetOf(), at, macPub))
        assertNull(AlertLogic.acceptSigned(line("b", """{"v":1,"t":"Your job finished","ts":1000000}"""), mutableSetOf(), at, macPub))
    }

    @Test fun tamperedTextOrTimeIsDropped() {
        assertNull(AlertLogic.acceptSigned(line("a", body(t = "A job failed")), mutableSetOf(), at, macPub))
        assertNull(AlertLogic.acceptSigned(line("b", body(ts = 1_000_001L)), mutableSetOf(), at, macPub))
        val flipped = sig.replaceFirst(sig[0], if (sig[0] == 'A') 'B' else 'A')
        assertNull(AlertLogic.acceptSigned(line("c", body(s = flipped)), mutableSetOf(), at, macPub))
    }

    @Test fun wrongKeyOrNoKeyIsDropped() {
        val other = ByteArray(32) { 7 }
        assertNull(AlertLogic.acceptSigned(line("a", body()), mutableSetOf(), at, other))
        assertNull(AlertLogic.acceptSigned(line("b", body()), mutableSetOf(), at, null))
    }

    @Test fun staleSignedAlertAndReplayAreDropped() {
        assertNull(AlertLogic.acceptSigned(line("a", body()), mutableSetOf(), 1_000_000L + AlertLogic.MAX_AGE_S + 1, macPub))
        val seen = mutableSetOf<String>()
        assertEquals(AlertLogic.DONE_TEXT, AlertLogic.acceptSigned(line("a", body()), seen, at, macPub))
        assertNull(AlertLogic.acceptSigned(line("b", body()), seen, at, macPub))  // new ntfy id, same signature
    }

    // ---- block U6: notification buttons and haptics ----

    @Test fun onlyAskAlertGetsAnswerButtons() {
        assertTrue(AlertLogic.showsAnswerButtons(AlertLogic.ASK_TEXT))
        assertFalse(AlertLogic.showsAnswerButtons(AlertLogic.DONE_TEXT))
        assertFalse(AlertLogic.showsAnswerButtons(AlertLogic.FAIL_TEXT))
        assertFalse(AlertLogic.showsAnswerButtons(AlertLogic.CALL_TEXT))
    }

    @Test fun answerExtraMapsToYesNoOrNothing() {
        assertEquals(true, AlertLogic.answerFromExtra(AlertLogic.ANSWER_APPROVE))
        assertEquals(false, AlertLogic.answerFromExtra(AlertLogic.ANSWER_DENY))
        assertNull(AlertLogic.answerFromExtra(null))
        assertNull(AlertLogic.answerFromExtra("yes"))
        assertNull(AlertLogic.answerFromExtra(""))
    }

    @Test fun pendingAnswerWaitsForCardAndExpiresAfterTenSeconds() {
        val p = AlertLogic.PendingAnswer(true, 1_000L)
        assertEquals(true, AlertLogic.answerToApply(p, 5_000L, true))
        assertNull(AlertLogic.answerToApply(p, 5_000L, false))                       // no card yet
        assertNull(AlertLogic.answerToApply(p, 1_000L + AlertLogic.ANSWER_WAIT_MS, true))  // too late
        assertNull(AlertLogic.answerToApply(null, 5_000L, true))
        assertEquals(false, AlertLogic.answerToApply(AlertLogic.PendingAnswer(false, 0L), 9_999L, true))
        assertEquals("Open Kai to answer.", AlertLogic.NO_CARD_NOTE)
    }

    @Test fun hapticsSoftForSendAndApproveRejectForDenyAndError() {
        assertTrue(AlertLogic.isSoftHaptic(AlertLogic.Haptic.SEND))
        assertTrue(AlertLogic.isSoftHaptic(AlertLogic.Haptic.APPROVE))
        assertFalse(AlertLogic.isSoftHaptic(AlertLogic.Haptic.DENY))
        assertFalse(AlertLogic.isSoftHaptic(AlertLogic.Haptic.ERROR))
        assertEquals(AlertLogic.Haptic.APPROVE, AlertLogic.hapticForCard(true))
        assertEquals(AlertLogic.Haptic.DENY, AlertLogic.hapticForCard(false))
    }
}
