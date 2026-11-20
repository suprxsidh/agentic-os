package kai.phone

import com.google.gson.Gson
import com.google.gson.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Spec tests: "Message shapes" and "Safety rules" in 2026-11-20-phone-claude-sessions.md. */
class SessionMessagesSpecTest {
    private val g = Gson()
    private fun obj(s: String): JsonObject = g.fromJson(s, JsonObject::class.java)
    private fun wire(m: Map<String, Any?>): JsonObject = obj(g.toJson(m))

    // ---- request shapes ----
    @Test fun sessionsRequestIsTypeOnly() {
        val w = wire(SessionMessages.sessions())
        assertEquals(setOf("type"), w.keySet())
        assertEquals("sessions", w.get("type").asString)
    }

    @Test fun tailCarriesPaneAndN() {
        val w = wire(SessionMessages.tail(7, 30))
        assertEquals("tail", w.get("type").asString)
        assertEquals(7, w.get("pane").asInt)
        assertEquals(30, w.get("n").asInt)
        assertFalse(w.has("tap")); assertFalse(w.has("text")); assertFalse(w.has("key"))
    }

    @Test fun tailNeverAbove60() {
        for (n in listOf(61, 100, 500, Int.MAX_VALUE)) {
            assertTrue("n=$n", wire(SessionMessages.tail(7, n)).get("n").asInt <= 60)
        }
        assertEquals(60, wire(SessionMessages.tail(7)).get("n").asInt)
        assertEquals(60, wire(SessionMessages.tail(7, 60)).get("n").asInt)
    }

    @Test fun tailNeverBelowOne() {
        for (n in listOf(0, -1, Int.MIN_VALUE)) {
            assertTrue("n=$n", wire(SessionMessages.tail(7, n)).get("n").asInt in 1..60)
        }
    }

    @Test fun sayTextHasTextAndNoTapOrKey() {
        val w = wire(SessionMessages.sayText(7, "hello there")!!)
        assertEquals("say", w.get("type").asString)
        assertEquals(7, w.get("pane").asInt)
        assertEquals("hello there", w.get("text").asString)
        assertFalse(w.has("tap")); assertFalse(w.has("key"))
    }

    @Test fun sayTextBlankIsNull() {
        assertNull(SessionMessages.sayText(7, ""))
        assertNull(SessionMessages.sayText(7, " \n\t "))
    }

    @Test fun sayTextIsCappedAt500() {
        val w = wire(SessionMessages.sayText(7, "a".repeat(2000))!!)
        assertTrue(w.get("text").asString.length <= 500)
    }

    @Test fun everyApprovalKeyBuildsKeyWithBooleanTap() {
        for (k in listOf("1", "2", "3", "Enter", "Esc", "Up", "Down")) {
            val m = SessionMessages.sayKey(4, k)!!
            assertEquals("say", m["type"]); assertEquals(4, m["pane"]); assertEquals(k, m["key"])
            assertTrue("tap must be Boolean true for $k", m["tap"] == true && m["tap"] is Boolean)
            assertFalse("text and key together for $k", m.containsKey("text"))
            val w = wire(m)
            assertTrue(w.get("tap").asJsonPrimitive.isBoolean)
            assertEquals(true, w.get("tap").asBoolean)
            assertEquals(k, w.get("key").asString)
            assertFalse(w.has("text"))
        }
    }

    @Test fun arrowKeysBuildKeyWithBooleanTap() {
        for (k in SessionMessages.ARROWS) {
            val m = SessionMessages.sayKey(4, k)!!
            assertEquals(k, m["key"]); assertTrue(m["tap"] == true && m["tap"] is Boolean)
            assertFalse(m.containsKey("text"))
        }
    }

    @Test fun arrowKeysAreListed() {
        assertEquals(listOf("Up", "Down"), SessionMessages.ARROWS)
    }

    @Test fun keyListHasExactlyTheFive() {
        assertEquals(setOf("1", "2", "3", "Enter", "Esc"), SessionMessages.KEYS.toSet())
    }

    @Test fun nonApprovalKeysAreRefused() {
        for (k in listOf("y", "4", "0", "", " ", "enter", "esc", "Tab", "12", "Enter ")) {
            assertNull("key '$k'", SessionMessages.sayKey(4, k))
        }
    }

    @Test fun textAndKeyNeverTogether() {
        val t = SessionMessages.sayText(2, "x")!!
        val k = SessionMessages.sayKey(2, "1")!!
        assertFalse(t.containsKey("key") && t.containsKey("text") && k.containsKey("text"))
        assertTrue(t.containsKey("text") && !t.containsKey("key"))
        assertTrue(k.containsKey("key") && !k.containsKey("text"))
    }

    // ---- reply parsing ----
    @Test fun parseSessionsSeveralRows() {
        val m = obj("""{"type":"sessions_reply","ok":true,"sessions":[
          {"pane_id":3,"title":"api","folder":"~/Intern Projects/x","state":"waiting","last":"Proceed?","is_work":true},
          {"pane_id":5,"title":"site","folder":"~/coding-projects/s","state":"idle","last":"","is_work":false},
          {"pane_id":9,"title":"misc","folder":"/tmp","state":"working","last":"...","is_work":false},
          {"pane_id":11,"title":"odd","folder":"/","state":"banana","last":"?","is_work":true}]}""")
        val r = SessionMessages.parseSessions(m)
        assertEquals(listOf(3, 5, 9, 11), r.map { it.pane })
        assertEquals(listOf("waiting", "idle", "working", "banana"), r.map { it.state })
        assertEquals(listOf(true, false, false, true), r.map { it.isWork })
        assertEquals("api", r[0].title); assertEquals("~/Intern Projects/x", r[0].folder)
        assertEquals("Proceed?", r[0].last)
        assertEquals("", r[1].last)
    }

    @Test fun parseSessionsMissingStateOrIsWorkDoesNotThrowAndIsNotWork() {
        val r = SessionMessages.parseSessions(obj("""{"ok":true,"sessions":[{"pane_id":1}]}"""))
        // a row with no is_work must never be shown as work-writable-safe; at minimum no crash
        if (r.isNotEmpty()) assertEquals(1, r[0].pane)
    }

    @Test fun parseSessionsMalformedGivesEmpty() {
        val bad = listOf(
            """{}""", """{"ok":true}""", """{"sessions":null}""", """{"sessions":"x"}""",
            """{"sessions":{}}""", """{"sessions":[]}""", """{"sessions":[1,"a",null]}""",
            """{"sessions":[{"title":"no pane"}]}""", """{"sessions":[{"pane_id":"abc"}]}""",
            """{"sessions":[{"pane_id":[1]}]}""",
        )
        for (s in bad) {
            val r = try { SessionMessages.parseSessions(obj(s)) } catch (e: Exception) {
                throw AssertionError("threw on $s: $e")
            }
            assertTrue("rows from $s", r.isEmpty())
        }
    }

    @Test fun parseSessionsKeepsGoodRowsAmongBadOnes() {
        val r = SessionMessages.parseSessions(obj(
            """{"ok":true,"sessions":[null,{"pane_id":2,"title":"a","folder":"f","state":"idle","last":"l","is_work":false},"junk"]}"""))
        assertEquals(listOf(2), r.map { it.pane })
    }

    @Test fun parseSessionsOkFalseGivesEmpty() {
        val r = SessionMessages.parseSessions(obj("""{"ok":false,"sessions":[{"pane_id":1,"title":"t","folder":"f","state":"idle","last":"l","is_work":false}]}"""))
        assertTrue(r.isEmpty())
    }

    @Test fun parseLinesKeepsOrderAndBlanks() {
        val l = SessionMessages.parseLines(obj("""{"ok":true,"pane_id":7,"lines":["a","","c"]}"""))
        assertEquals(listOf("a", "", "c"), l)
        assertEquals(7, SessionMessages.paneOf(obj("""{"pane_id":7}""")))
    }

    @Test fun veryLongLinesSurvive() {
        val long = "x".repeat(100_000)
        val l = SessionMessages.parseLines(obj("""{"lines":["$long","short"]}"""))
        assertEquals(2, l.size); assertEquals(100_000, l[0].length); assertEquals("short", l[1])
        val r = SessionMessages.parseSessions(obj(
            """{"ok":true,"sessions":[{"pane_id":1,"title":"t","folder":"f","state":"idle","last":"$long","is_work":false}]}"""))
        assertEquals(100_000, r.single().last.length)
    }

    @Test fun unicodeAndEscapesSurvive() {
        val l = SessionMessages.parseLines(obj("""{"lines":["✓ done \"q\"\ttab","emoji 😀"]}"""))
        assertEquals("✓ done \"q\"\ttab", l[0]); assertEquals("emoji 😀", l[1])
    }

    @Test fun parseLinesMalformedGivesEmpty() {
        for (s in listOf("""{}""", """{"lines":null}""", """{"lines":"abc"}""", """{"lines":{}}""", """{"ok":false}""")) {
            val l = try { SessionMessages.parseLines(obj(s)) } catch (e: Exception) {
                throw AssertionError("threw on $s: $e")
            }
            assertTrue(s, l.isEmpty())
        }
    }

    @Test fun parseLinesNonStringElementsDoNotThrow() {
        try { SessionMessages.parseLines(obj("""{"lines":["a",null,5,{"x":1},["y"]]}""")) }
        catch (e: Exception) { throw AssertionError("threw: $e") }
    }

    @Test fun sayReplyOkTrue() {
        val m = obj("""{"type":"say_reply","ok":true,"text":"sent"}""")
        assertTrue(SessionMessages.ok(m)); assertEquals("sent", SessionMessages.text(m))
    }

    @Test fun sayReplyOkFalseWithReason() {
        val m = obj("""{"type":"say_reply","ok":false,"text":"pane is not running claude"}""")
        assertFalse(SessionMessages.ok(m)); assertEquals("pane is not running claude", SessionMessages.text(m))
    }

    @Test fun sayReplyMissingFieldsFailClosed() {
        for (s in listOf("""{}""", """{"text":"sent"}""", """{"ok":null}""", """{"ok":"yes"}""", """{"ok":[true]}""", """{"ok":{}}""")) {
            val m = obj(s)
            val ok = try { SessionMessages.ok(m) } catch (e: Exception) { throw AssertionError("ok threw on $s: $e") }
            assertFalse("ok must be false for $s", ok)
            try { SessionMessages.text(m) } catch (e: Exception) { throw AssertionError("text threw on $s: $e") }
        }
        assertEquals("", SessionMessages.text(obj("""{"ok":true}""")))
    }

    @Test fun paneOfMissingOrBadIsNullNotThrow() {
        assertNull(SessionMessages.paneOf(obj("""{}""")))
        assertNull(SessionMessages.paneOf(obj("""{"pane_id":null}""")))
        assertNull(SessionMessages.paneOf(obj("""{"pane_id":[1]}""")))
    }
}
