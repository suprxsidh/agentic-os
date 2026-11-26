package kai.phone

import java.util.concurrent.CancellationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TapGuardTest {
    @Test fun cancellationIsNeverShown() {
        val e = CancellationException("StandaloneCoroutine was cancelled")
        assertTrue(Errors.isCancel(e))
        assertNull(Errors.text("Poll error", e))
    }

    @Test fun realErrorsAreShown() {
        assertEquals("Send failed: boom", Errors.text("Send failed", RuntimeException("boom")))
        assertEquals("Send failed: RuntimeException", Errors.text("Send failed", RuntimeException()))
    }

    @Test fun firstTapSendsSecondSaysAlreadySentOnce() {
        val g = TapGuard()
        assertEquals(TapGuard.Verdict.SEND, g.check("c1"))
        g.sent("c1")
        assertEquals(TapGuard.Verdict.ALREADY_SENT, g.check("c1"))
        assertEquals(TapGuard.Verdict.IGNORE, g.check("c1"))
        assertEquals(TapGuard.Verdict.SEND, g.check("c2"))
    }

    @Test fun cancelledTapLeavesCardTappable() {
        val g = TapGuard()
        assertEquals(TapGuard.Verdict.SEND, g.check("c1"))  // tap started, never marked sent
        assertEquals(TapGuard.Verdict.SEND, g.check("c1"))
    }

    @Test fun releasedCardCanBeTappedAgain() {
        val g = TapGuard()
        g.sent("c1"); g.check("c1"); g.release("c1")
        assertEquals(TapGuard.Verdict.SEND, g.check("c1"))
    }
}
