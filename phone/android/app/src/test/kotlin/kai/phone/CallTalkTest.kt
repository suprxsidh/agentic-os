package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallTalkTest {
    private var now = 1_000_000L
    private fun machine() = CallTalk.Machine { now }

    @Test fun firstTurnHasNoIdAndFirstFlag() {
        val a = machine().start() as CallTalk.Act.Send
        assertEquals(mapOf("type" to "call_turn", "call" to "", "first" to true), a.msg)
    }

    @Test fun replyGivesTheIdAndAsksToListenAfterSpeaking() {
        val m = machine(); m.start()
        val a = m.onReply("Keep the name?", false, "123abc") as CallTalk.Act.Say
        assertEquals("Keep the name?", a.text)
        assertTrue(a.listenAfter)
        assertEquals("123abc", m.callId)
    }

    @Test fun heardWordsGoOutWithTheIdAndNoFirstFlag() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1")
        val a = m.onHeard("  yes keep it ") as CallTalk.Act.Send
        assertEquals(mapOf("type" to "call_turn", "call" to "c1", "text" to "yes keep it"), a.msg)
    }

    @Test fun silenceSendsATurnWithNoText() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1")
        assertEquals(mapOf("type" to "call_turn", "call" to "c1"), (m.onHeard(null) as CallTalk.Act.Send).msg)
        assertEquals(mapOf("type" to "call_turn", "call" to "c1"), (m.onHeard("   ") as CallTalk.Act.Send).msg)
    }

    @Test fun longTextIsCutToTheMacLimit() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1")
        val a = m.onHeard("x".repeat(900)) as CallTalk.Act.Send
        assertEquals(CallTalk.MAX_TEXT_CHARS, (a.msg["text"] as String).length)
    }

    @Test fun macEndSpeaksTheLineThenHangsUpWithoutAnOutcome() {
        val m = machine(); m.start()
        val a = m.onReply("That's all. Bye.", true, "c1") as CallTalk.Act.HangUp
        assertEquals("That's all. Bye.", a.say)
        assertNull(a.result)  // the Mac already logged the end
        assertTrue(m.done)
    }

    @Test fun redButtonTellsTheMacEnded() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1")
        val a = m.onRedButton() as CallTalk.Act.HangUp
        assertNull(a.say)
        assertEquals(CallTalk.RESULT_ENDED, a.result)
        assertEquals(CallTalk.Act.HangUp(null, null), m.onRedButton())  // a second tap does nothing more
    }

    @Test fun noMacReplySaysLostMacThenHangsUp() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1"); m.onHeard("yes")
        val a = m.onNoReply() as CallTalk.Act.HangUp
        assertEquals("Lost Mac", a.say)
        assertEquals(CallTalk.RESULT_ENDED, a.result)
    }

    @Test fun phoneCutsAfterFiveAndAHalfMinutes() {
        val m = machine(); m.start(); m.onReply("Q?", false, "c1")
        now += CallTalk.MAX_MS + 1
        val a = m.onHeard("hello") as CallTalk.Act.HangUp
        assertEquals(CallTalk.RESULT_ENDED, a.result)
        assertFalse(m.onHeard("again") is CallTalk.Act.Send)
    }

    @Test fun outcomeMessageShape() {
        assertEquals(mapOf("type" to "call_outcome", "call" to "c1", "result" to "declined"),
            CallTalk.outcomeMessage("c1", CallTalk.RESULT_DECLINED))
    }
}
