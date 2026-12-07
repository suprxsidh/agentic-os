package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotSame
import org.junit.Test

class TerminalLogicTest {
    // Fixture from the 2026-12-07 screenshot: an old tail, then a newer tail with different later lines.
    private val stale = listOf("11. Is an alarm set for six fifteen", "12. Was the meeting at three or at half past four")
    private val newer = listOf("11. Is an alarm set for six fifteen", "12. Was the meeting at three or at half past four",
        "3. **Also running now.** A test agent runs the dry run", "you: show me the latest")

    @Test fun viewEqualsNewestSnapshot() {
        TerminalLogic.snapshot(stale)
        val view = TerminalLogic.snapshot(newer)
        assertEquals(newer, view)
    }

    @Test fun shorterSnapshotDropsOldLines() = assertEquals(stale, TerminalLogic.snapshot(stale))

    @Test fun emptySnapshotClearsView() = assertEquals(emptyList<String>(), TerminalLogic.snapshot(emptyList()))

    @Test fun snapshotIsACopy() {
        val m = newer.toMutableList()
        val v = TerminalLogic.snapshot(m)
        m.add("x")
        assertEquals(newer, v)
        assertNotSame(m, v)
    }
}
