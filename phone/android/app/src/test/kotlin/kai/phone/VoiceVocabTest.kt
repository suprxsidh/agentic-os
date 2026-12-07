package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceVocabTest {
    private val hints = VoiceVocab.HINTS

    @Test fun sizeIsCapped() = assertTrue(hints.size in 1..VoiceVocab.MAX)

    @Test fun noBlankEntries() = assertEquals(emptyList<String>(), hints.filter { it.isBlank() || it != it.trim() })

    @Test fun noDuplicatesIgnoringCase() =
        assertEquals(hints.size, hints.map { it.lowercase() }.toSet().size)

    @Test fun noEmailOrPhoneLooking() {
        val email = Regex("\\S+@\\S+")
        assertEquals(emptyList<String>(), hints.filter { email.containsMatchIn(it) || it.count(Char::isDigit) >= 5 })
    }

    @Test fun biasLineHasNoWords() {
        assertEquals("bias=on count=48 sdk=37 lang=en", VoiceLog.bias(true, 48, 37, "en"))
        assertEquals("bias=off count=0 sdk=30 lang=en", VoiceLog.bias(false, 0, 30, "en"))
    }
}
