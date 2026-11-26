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
        assertNull(reply("build_merge").card)
        assertNull(reply("build_start", id = "").card)
        assertNull(reply("build_start", text = "").card)
    }
}
