package kai.protocol

import com.google.gson.JsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** N7: the phone reads reminder cards (Done, Snooze, Not needed). */
class NudgeCardTest {
    private fun reply(kind: String, to: String = "Reminder", text: String = "Book the flights. 3 days left.", id: String = "n1a2b3c4"): Received {
        val card = JsonObject().apply { addProperty("kind", kind); addProperty("to", to); addProperty("text", text); addProperty("id", id) }
        val msg = JsonObject().apply { addProperty("type", "reply"); add("confirm", card) }
        return Received(1, "reply", null, msg)
    }

    @Test fun nudgeCardHasDoneSnoozeAndNotNeeded() {
        val c = reply("nudge").card!!
        assertEquals("Done", c.yesLabel); assertEquals("Snooze", c.noLabel); assertEquals("Not needed", c.dropLabel)
        assertEquals("Reminder", c.title); assertEquals(true, c.hasButtons); assertEquals("n1a2b3c4", c.id)
    }

    @Test fun overdueCardHasSameButtonsAndOwnTitle() {
        val c = reply("nudge_overdue").card!!
        assertEquals("Done", c.yesLabel); assertEquals("Snooze", c.noLabel); assertEquals("Not needed", c.dropLabel)
        assertEquals("Reminder overdue", c.title); assertEquals(true, c.hasButtons)
    }

    @Test fun otherCardsHaveNoThirdAnswer() {
        for (k in listOf("whatsapp", "build_start", "build_ready", "build_command", "build_failed", "build_merge", "apk_build", "apk_install")) {
            assertNull(reply(k).card!!.dropLabel, k)
        }
    }

    @Test fun otherCardLabelsAreUnchanged() {
        val w = reply("whatsapp", "Zed").card!!
        assertEquals("Send", w.yesLabel); assertEquals("Cancel", w.noLabel)
        val s = reply("build_start").card!!
        assertEquals("Start", s.yesLabel); assertEquals("Drop", s.noLabel)
    }

    @Test fun nudgeCardWithEmptyFieldGivesNoCard() {
        assertNull(reply("nudge", id = "").card)
        assertNull(reply("nudge", text = "").card)
        assertNull(reply("nudge_overdue", to = "").card)
    }
}
