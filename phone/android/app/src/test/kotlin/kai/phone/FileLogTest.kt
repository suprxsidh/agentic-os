package kai.phone

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FileLogTest {
    private fun tmp(): File = kotlin.io.path.createTempDirectory("kailog").toFile()

    @Test fun threeLinesAreWrittenInOrder() {
        val f = File(tmp(), "kai-phone.log")
        var t = 100L
        val w = FileLogWriter(f, clock = { t++ })
        w.line("A", "one"); w.line("B", "two"); w.line("C", "three")
        w.flush()
        assertEquals(listOf("100 A one", "101 B two", "102 C three"), f.readLines())
    }

    @Test fun newlinesInTextStayOneLine() {
        val f = File(tmp(), "kai-phone.log")
        val w = FileLogWriter(f, clock = { 1L })
        w.line("T", "a\nb\rc")
        w.flush()
        assertEquals(listOf("1 T a b c"), f.readLines())
    }

    @Test fun rotatesAtTheSizeLimitAndReplacesTheOldFile() {
        val dir = tmp()
        val f = File(dir, "kai-phone.log")
        val w = FileLogWriter(f, maxBytes = 50, clock = { 1L })
        repeat(5) { w.line("T", "x".repeat(20)) }   // each line 26 bytes
        w.flush()
        val old = File(dir, "kai-phone.log.1")
        assertTrue(old.exists())
        assertTrue(f.exists())
        assertTrue(f.length() < 50 + 30)
        // a second rotation replaces .1 rather than failing
        repeat(5) { w.line("U", "y".repeat(20)) }
        w.flush()
        assertTrue(old.readText().contains(" U ") || old.readText().contains(" T "))
        assertTrue(f.readText().contains(" U "))
    }

    @Test fun badPathDoesNotThrow() {
        val blocker = File(tmp(), "afile").apply { writeText("x") }
        val w = FileLogWriter(File(blocker, "sub/kai-phone.log"))   // parent is a file: cannot be created
        w.line("T", "dropped")
        w.flush()
        assertFalse(File(blocker, "sub/kai-phone.log").exists())
    }

    @Test fun logBeforeInitDoesNotThrow() {
        FileLog.line("T", "no writer yet")
    }
}
