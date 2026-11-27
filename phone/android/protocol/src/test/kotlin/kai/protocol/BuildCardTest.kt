package kai.protocol

import com.google.gson.JsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** A5: the phone reads build cards (Start or Drop, Ready or Not yet) next to the WhatsApp card. */
class BuildCardTest {
    private fun reply(kind: String, to: String = "anime", text: String = "add dark mode", id: String = "ab12cd34"): Received {
        val card = JsonObject().apply { addProperty("kind", kind); addProperty("to", to); addProperty("text", text); addProperty("id", id) }
        val msg = JsonObject().apply { addProperty("type", "reply"); add("confirm", card) }
        return Received(1, "reply", null, msg)
    }

    @Test fun whatsappCardKeepsSendAndCancel() {
        val c = reply("whatsapp", "Zed").card!!
        assertEquals("Send", c.yesLabel); assertEquals("Cancel", c.noLabel); assertEquals("WhatsApp to Zed", c.title)
    }

    @Test fun startCardHasStartAndDrop() {
        val c = reply("build_start").card!!
        assertEquals("Start", c.yesLabel); assertEquals("Drop", c.noLabel); assertEquals("Build plan for anime", c.title)
        assertEquals("ab12cd34", c.id)
    }

    @Test fun readyCardHasReadyAndNotYet() {
        val c = reply("build_ready").card!!
        assertEquals("Ready", c.yesLabel); assertEquals("Not yet", c.noLabel); assertEquals("Build done: anime", c.title)
    }

    @Test fun unknownKindOrEmptyFieldsGiveNoCard() {
        assertNull(reply("nonsense_kind").card)
        assertNull(reply("build_start", id = "").card)
        assertNull(reply("build_start", text = "").card)
    }

    @Test fun commandCardHasApproveAndDeny() {
        val c = reply("build_command", text = "Run: node tools/gen-icons.js webapp/icons\nWhy: icons").card!!
        assertEquals("Approve", c.yesLabel); assertEquals("Deny", c.noLabel)
        assertEquals("Build wants to run a command: anime", c.title); assertEquals(true, c.hasButtons)
    }

    @Test fun questionAndInfoCardsHaveNoButtons() {
        val q = reply("build_question", text = "Wood or steel?").card!!
        assertEquals(false, q.hasButtons); assertEquals("Build question: anime", q.title)
        val i = reply("build_info", text = "Build failed.").card!!
        assertEquals(false, i.hasButtons); assertEquals("Build update: anime", i.title)
    }

    @Test fun oldCardsStillHaveButtons() {
        assertEquals(true, reply("build_start").card!!.hasButtons)
        assertEquals(true, reply("build_ready").card!!.hasButtons)
        assertEquals(true, reply("whatsapp").card!!.hasButtons)
    }

    @Test fun newKindsParseWithTableLabels() {
        val rows = listOf(
            listOf("build_failed", "Dismiss", "Keep", "Build failed: anime"),
            listOf("build_merge", "Merge", "Not now", "Merge into main: anime"),
            listOf("apk_build", "Build", "Skip", "Build app on Mac: anime"),
            listOf("apk_install", "Install", "Skip", "Install on phone: anime"),
        )
        for ((k, y, n, t) in rows) {
            val c = reply(k).card!!
            assertEquals(y, c.yesLabel); assertEquals(n, c.noLabel); assertEquals(t, c.title); assertEquals(true, c.hasButtons)
        }
    }
}
