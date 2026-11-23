package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AnsiTest {
    @Test fun plainLineIsOneRun() {
        assertEquals(listOf(Ansi.Run("hello")), Ansi.parse("hello"))
    }

    @Test fun colourBoldDimReverseAndReset() {
        val r = Ansi.parse("\u001B[1;31mred\u001B[0m ok \u001B[2mdim\u001B[7mrev\u001B[0m")
        assertEquals(Ansi.Run("red", fg = Ansi.PALETTE[1], bold = true), r[0])
        assertEquals(Ansi.Run(" ok "), r[1])
        assertEquals(Ansi.Run("dim", dim = true), r[2])
        assertEquals(Ansi.Run("rev", dim = true, reverse = true), r[3])
    }

    @Test fun extendedColoursAndStrayCodes() {
        val r = Ansi.parse("\u001B[38;5;196ma\u001B[48;2;1;2;3mb\u001B[2Kc")
        assertEquals(0xFF0000, r[0].fg)
        assertEquals(0x010203, r[1].bg)
        assertEquals("c", r[2].text)  // erase-line code is dropped, text kept
        assertTrue(r.none { it.text.contains('\u001B') })
    }

    @Test fun colonTrueColourWithEmptyColourSpaceField() {
        // wezterm writes 38:2::R:G:B (note the empty field).
        val r = Ansi.parse("\u001B[38:2::208:204:240mhi\u001B[39m")
        assertEquals(0xD0CCF0, r[0].fg)
    }
}
