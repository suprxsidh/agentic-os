package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class VoiceLogTest {
    @Test fun linesCarryCountsNotWords() {
        assertEquals("listen_start", VoiceLog.listenStart())
        assertEquals("partial chars=5", VoiceLog.partial("hello"))
        assertEquals("partial chars=0", VoiceLog.partial(null))
        assertEquals("final chars=11 alts=3", VoiceLog.final("hello world", 3))
        assertEquals("error code=7", VoiceLog.error(7))
        assertEquals("end reason=final", VoiceLog.end("final"))
    }

    @Test fun noLineContainsTheSpokenText() {
        val said = "my secret phrase"
        val lines = listOf(VoiceLog.partial(said), VoiceLog.final(said, 1))
        assertEquals(emptyList<String>(),lines.filter { "secret" in it })
    }
}
