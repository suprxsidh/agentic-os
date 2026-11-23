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
}
