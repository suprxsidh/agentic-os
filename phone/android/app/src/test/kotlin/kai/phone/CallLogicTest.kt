package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallLogicTest {
    private val t0 = 1_000_000L

    @Test fun ringIsOpenFor30Seconds() {
        val r = CallLogic.Ring(t0)
        assertTrue(r.open(t0))
        assertTrue(r.open(t0 + 29_999))
        assertFalse(r.open(t0 + 30_000))
        assertEquals(30_000L, r.leftMs(t0))
        assertEquals(0L, r.leftMs(t0 + 40_000))
    }

    @Test fun declineAndAnswerSetTheOutcomeOnce() {
        val r = CallLogic.Ring(t0)
        assertTrue(r.finish(CallLogic.Outcome.DECLINED, t0 + 5_000))
        assertEquals(CallLogic.Outcome.DECLINED, r.outcome)
        assertFalse(r.finish(CallLogic.Outcome.ANSWERED, t0 + 6_000))
        assertEquals(CallLogic.Outcome.DECLINED, r.outcome)
        assertFalse(r.open(t0 + 6_000))
    }

    @Test fun lateTapCountsAsMissed() {
        val r = CallLogic.Ring(t0)
        assertFalse(r.finish(CallLogic.Outcome.ANSWERED, t0 + 31_000))
        assertEquals(CallLogic.Outcome.MISSED, r.outcome)
    }

    @Test fun expireMakesMissedOnlyAfter30Seconds() {
        val r = CallLogic.Ring(t0)
        assertFalse(r.expire(t0 + 10_000))
        assertNull(r.outcome)
        assertTrue(r.expire(t0 + 30_000))
        assertEquals(CallLogic.Outcome.MISSED, r.outcome)
        assertFalse(r.expire(t0 + 31_000))
    }

    @Test fun expireDoesNotOverrideAnAnswer() {
        val r = CallLogic.Ring(t0)
        r.finish(CallLogic.Outcome.ANSWERED, t0 + 2_000)
        assertFalse(r.expire(t0 + 60_000))
        assertEquals(CallLogic.Outcome.ANSWERED, r.outcome)
    }

    @Test fun secondRingWhileOneIsOpenIsIgnored() {
        val r = CallLogic.Ring(t0)
        assertFalse(CallLogic.shouldStartRing(r, t0 + 1_000))
        assertTrue(CallLogic.shouldStartRing(r, t0 + 30_000))
        assertTrue(CallLogic.shouldStartRing(null, t0))
        r.finish(CallLogic.Outcome.DECLINED, t0 + 1_000)
        assertTrue(CallLogic.shouldStartRing(r, t0 + 2_000))
    }

    @Test fun onlyMissedLeavesAKaiTriedNotification() {
        assertEquals("Kai tried to call", CallLogic.recordText(CallLogic.Outcome.MISSED))
        assertNull(CallLogic.recordText(CallLogic.Outcome.DECLINED))
        assertNull(CallLogic.recordText(CallLogic.Outcome.ANSWERED))
    }
}
