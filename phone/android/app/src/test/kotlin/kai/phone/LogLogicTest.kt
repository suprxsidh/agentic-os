package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class LogLogicTest {
    @Test fun hisOwnLineIsYou() = assertEquals(LogKind.YOU, LogLogic.kind("#3 You: hello"))
    @Test fun kaiReplyIsDone() = assertEquals(LogKind.DONE, LogLogic.kind("#4 Kai: ok"))
    @Test fun kaiFailedIsFailed() = assertEquals(LogKind.FAILED, LogLogic.kind("#5 Kai (failed): no"))
    @Test fun buildFailedIsFailed() = assertEquals(LogKind.FAILED, LogLogic.kind("#6 build_failed (signature ok)"))
    @Test fun buildReadyIsDone() = assertEquals(LogKind.DONE, LogLogic.kind("#7 build_ready (signature ok)"))
    @Test fun buildStartWaits() = assertEquals(LogKind.WAITING, LogLogic.kind("#8 build_start (signature ok)"))
    @Test fun buildCommandWaits() = assertEquals(LogKind.WAITING, LogLogic.kind("#9 build_command (signature ok)"))
    @Test fun pongIsInfo() = assertEquals(LogKind.INFO, LogLogic.kind("#1 pong (signature ok)"))
    @Test fun runningIsBlue() = assertEquals(LogKind.RUNNING, LogLogic.kind("#2 build_running x"))

    @Test fun textDropsNumber() = assertEquals("Kai: ok", LogLogic.text("#4 Kai: ok"))

    @Test fun everyKindHasOwnIconAndColour() {
        val kinds = LogKind.values()
        assertEquals(kinds.size, kinds.map { it.icon }.toSet().size)
        assertEquals(kinds.size, kinds.map { LogLogic.colour(it) }.toSet().size)
        assertNotEquals("", LogKind.FAILED.word)
    }
}
