package kai.protocol

import com.google.gson.JsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** U4: the phone reads the Mac's running line (stage, step, minutes) from a "progress" message. */
class RunningLineTest {
    private fun progress(build: JsonObject.() -> Unit): Received {
        val msg = JsonObject().apply { addProperty("type", "progress"); build() }
        return Received(1, "progress", null, msg)
    }

    @Test fun fullLineReadsAllFields() {
        val r = progress {
            addProperty("running", true); addProperty("label", "fix it"); addProperty("stage", "Code")
            addProperty("step", 2); addProperty("steps", 6); addProperty("mins", 4); addProperty("left", 3)
        }.running!!
        assertEquals(RunningLine("fix it", "Code", 2, 6, 4, 3), r)
        assertEquals("Code, about 3 min left", r.text)
        assertEquals("Code", RunningLine("x", "Code", 2, 6, 4, 0).text)
        assertEquals("Code", RunningLine("x", "Code", 2, 6, 992, null).text)
    }

    @Test fun lineWithoutUsualOrStepsIsShort() {
        val r = progress { addProperty("running", true); addProperty("stage", "Plan"); addProperty("mins", 0) }.running!!
        assertNull(r.left)
        assertEquals("Plan", r.text)
    }

    @Test fun notRunningGivesNull() {
        assertNull(progress { addProperty("running", false) }.running)
    }

    @Test fun missingStageGivesNull() {
        assertNull(progress { addProperty("running", true) }.running)
    }

    @Test fun otherTypeGivesNull() {
        val msg = JsonObject().apply { addProperty("type", "reply"); addProperty("running", true); addProperty("stage", "Code") }
        assertNull(Received(1, "reply", null, msg).running)
    }

    @Test fun negativeNumbersAreClamped() {
        val r = progress { addProperty("running", true); addProperty("stage", "Test"); addProperty("mins", -5); addProperty("left", -2) }.running!!
        assertEquals(0, r.mins); assertEquals(0, r.left)
    }
}
