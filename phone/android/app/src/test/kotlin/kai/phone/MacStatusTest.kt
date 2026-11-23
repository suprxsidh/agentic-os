package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class MacStatusTest {
    private val clock = { _: Long -> "14:05" }

    @Test fun awakeWhenRecentInput() =
        assertEquals("Mac: awake", MacStatus.line(MacSeen(100, 105, 12), 110, clock))

    @Test fun awakeWhenIdleUnknown() =
        assertEquals("Mac: awake", MacStatus.line(MacSeen(100, 105, null), 110, clock))

    @Test fun idleShowsMinutes() =
        assertEquals("Mac: idle 12 min", MacStatus.line(MacSeen(100, 105, 725), 110, clock))

    @Test fun checkingBeforeAnyPong() =
        assertEquals("Mac: checking...", MacStatus.line(MacSeen(100, 0, null), 105, clock))

    @Test fun noAnswerAfterTwentySeconds() =
        assertEquals("Mac: no answer, asleep or off. Last seen 14:05", MacStatus.line(MacSeen(200, 105, 5), 220, clock))

    @Test fun neverSeen() =
        assertEquals("Mac: no answer, asleep or off. Never seen.", MacStatus.line(MacSeen(100, 0, null), 125, clock))

    @Test fun shortWaitKeepsLastState() =
        assertEquals("Mac: awake", MacStatus.line(MacSeen(200, 105, 5), 210, clock))
}
