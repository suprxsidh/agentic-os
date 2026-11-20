package kai.phone

import com.google.gson.Gson
import com.google.gson.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SessionMessagesTest {
    private val g = Gson()
    private fun json(m: Map<String, Any?>) = g.toJson(m)

    @Test fun shapes() {
        assertEquals("""{"type":"sessions"}""", json(SessionMessages.sessions()))
        assertEquals("""{"type":"tail","pane":7,"n":60}""", json(SessionMessages.tail(7, 500)))
        assertEquals("""{"type":"say","pane":7,"text":"hi"}""", json(SessionMessages.sayText(7, " hi ")!!))
        assertEquals("""{"type":"say","pane":7,"key":"Esc","tap":true}""", json(SessionMessages.sayKey(7, "Esc")!!))
        assertEquals("""{"type":"say","pane":7,"key":"Up","tap":true}""", json(SessionMessages.sayKey(7, "Up")!!))
        assertEquals("""{"type":"say","pane":7,"key":"Down","tap":true}""", json(SessionMessages.sayKey(7, "Down")!!))
        assertNull(SessionMessages.sayText(7, "  "))
        assertNull(SessionMessages.sayKey(7, "y"))
    }

    @Test fun parse() {
        val m = g.fromJson("""{"type":"sessions_reply","ok":true,"sessions":[
            {"pane_id":3,"title":"t","folder":"f","state":"waiting","last":"l","is_work":true}]}""", JsonObject::class.java)
        val r = SessionMessages.parseSessions(m).single()
        assertEquals(3, r.pane); assertEquals("waiting", r.state); assertEquals(true, r.isWork)
    }
}
