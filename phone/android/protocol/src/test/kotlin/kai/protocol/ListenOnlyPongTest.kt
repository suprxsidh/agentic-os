package kai.protocol

import com.google.gson.JsonObject
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The Mac says "listen_only": true on a pong while voice test mode is on. Anything else means off. */
class ListenOnlyPongTest {
    private fun pong(build: JsonObject.() -> Unit): Received =
        Received(1, "pong", null, JsonObject().apply { addProperty("type", "pong"); build() })

    @Test fun trueMeansOn() = assertTrue(pong { addProperty("listen_only", true) }.listenOnly)
    @Test fun missingMeansOff() = assertFalse(pong { }.listenOnly)
    @Test fun falseOrJunkMeansOff() {
        assertFalse(pong { addProperty("listen_only", false) }.listenOnly)
        assertFalse(pong { addProperty("listen_only", "yes") }.listenOnly)
    }
}
