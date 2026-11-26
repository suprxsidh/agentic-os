package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneKeysTest {
    @Test fun namesMatchTheMacAllowlist() {
        val mac = setOf("enter", "esc", "esc_esc", "tab", "shift_tab", "up", "down", "right", "left",
            "ctrl_c", "ctrl_d", "ctrl_l", "ctrl_r", "ctrl_o", "ctrl_b", "ctrl_t", "ctrl_g", "ctrl_j",
            "send_now", "alt_p", "alt_t")
        assertEquals(mac, PhoneKeys.NAMES.toSet())
        assertEquals(PhoneKeys.NAMES.size, PhoneKeys.NAMES.toSet().size)   // no duplicates
    }

    @Test fun mostUsefulComeFirst() {
        assertEquals(listOf("enter", "esc", "shift_tab", "ctrl_c", "ctrl_j", "tab"), PhoneKeys.NAMES.take(6))
    }

    @Test fun dangerousKeysAreLabelled() {
        assertTrue(PhoneKeys.ALL.first { it.name == "ctrl_c" }.label.contains("stop"))
        assertTrue(PhoneKeys.ALL.first { it.name == "ctrl_d" }.label.contains("exit"))
    }

    @Test fun messageShapeAndUnknownName() {
        assertEquals(mapOf("type" to "key", "pane" to 7, "key" to "esc"), PhoneKeys.message(7, "esc"))
        assertNull(PhoneKeys.message(7, "ctrl_z"))
        assertNull(PhoneKeys.message(7, "Enter"))
    }

    @Test fun debounceBlocksSameKeyInside300ms() {
        val d = KeyDebounce()
        assertTrue(d.allow("enter", 1000))
        assertFalse(d.allow("enter", 1299))
        assertTrue(d.allow("enter", 1300))
        assertFalse(d.allow("enter", 1400))
    }

    @Test fun debounceDoesNotBlockOtherKeys() {
        val d = KeyDebounce()
        assertTrue(d.allow("esc", 0))
        assertTrue(d.allow("enter", 10))
    }
}
