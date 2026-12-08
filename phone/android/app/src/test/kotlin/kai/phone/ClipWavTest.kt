package kai.phone

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClipWavTest {
    private fun tmp(): File = File(kotlin.io.path.createTempDirectory("clip").toFile(), "a.wav")

    @Test fun headerIs44BytesAndDescribes16kMono16Bit() {
        val h = ByteBuffer.wrap(WavWriter.header(6400, 16000)).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(44, h.capacity())
        assertEquals("RIFF", String(h.array(), 0, 4))
        assertEquals(36 + 6400, h.getInt(4))
        assertEquals("WAVEfmt ", String(h.array(), 8, 8))
        assertEquals(1, h.getShort(20).toInt())      // PCM
        assertEquals(1, h.getShort(22).toInt())      // mono
        assertEquals(16000, h.getInt(24))
        assertEquals(32000, h.getInt(28))            // byte rate
        assertEquals(16, h.getShort(34).toInt())
        assertEquals("data", String(h.array(), 36, 4))
        assertEquals(6400, h.getInt(40))
    }

    @Test fun closeFillsInTheSizes() {
        val f = tmp()
        val w = WavWriter(f)
        w.write(ByteArray(1000) { 1 }); w.write(ByteArray(500) { 2 }, 100, 200)
        w.close()
        val b = ByteBuffer.wrap(f.readBytes()).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(44 + 1200, b.capacity())
        assertEquals(1200, b.getInt(40))
        assertEquals(36 + 1200, b.getInt(4))
        assertEquals(1200L, w.bytes)
    }

    @Test fun writesAfterCloseAreIgnoredAndCloseTwiceIsSafe() {
        val f = tmp()
        val w = WavWriter(f)
        w.write(ByteArray(10)); w.close(); w.write(ByteArray(10)); w.close()
        assertEquals(54L, f.length())
    }

    @Test fun emptyClipIsJustTheHeader() {
        val f = tmp()
        WavWriter(f).close()
        assertEquals(44L, f.length())
    }

    @Test fun listenOnlyCountsOnlyWhileFreshAndOn() {
        val s = ListenOnlyState(ttlSeconds = 150)
        assertFalse(s.active(1000))                // never heard
        s.update(true, 1000)
        assertTrue(s.active(1100))
        assertTrue(s.active(1150))
        assertFalse(s.active(1151))                // Mac went quiet: stop recording
        s.update(false, 1200)
        assertFalse(s.active(1201))                // flag off
    }

    @Test fun clockGoingBackwardsIsNotActive() {
        val s = ListenOnlyState(ttlSeconds = 150)
        s.update(true, 1000)
        assertFalse(s.active(900))
    }

    @Test fun timelineLineHasTimesAndHowItEnded() {
        var t = 5000L
        val tl = ClipTimeline { t }
        t = 5300; tl.speechBegan()
        t = 6800; tl.speechEnded()
        t = 7100; tl.finish("final")
        t = 9000; tl.finish("later")               // second finish ignored
        assertEquals(
            "clip file=a.wav audio_ms=2000 bytes=64000 source=pipe speech_begin_ms=300 end_of_speech_ms=1800 stop_ms=- done_ms=2100 ended=final",
            tl.line("a.wav", 64000, "pipe"))
    }

    @Test fun timelineWithNoMarksShowsDashes() {
        val tl = ClipTimeline { 0L }
        assertEquals("clip file=x.wav audio_ms=0 bytes=0 source=pipe speech_begin_ms=- end_of_speech_ms=- stop_ms=- done_ms=- ended=open",
            tl.line("x.wav", 0, "pipe"))
    }
}
