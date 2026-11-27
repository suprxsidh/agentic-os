package kai.phone

/**
 * Pure rules for the Kai call talk loop (block B5, phone half). No Android types, so plain unit tests cover them.
 * The Mac decides what Kai says and when the call ends. This machine only turns his words into `call_turn`
 * messages and Kai's `call_reply` into the next action. Words are never logged.
 */
object CallTalk {
    /** He says nothing for this long: the app sends an empty turn. The Mac ends the call after two. */
    const val SILENCE_MS = 20_000L
    /** The Mac must answer a turn within this many seconds, else "Lost Mac". */
    const val REPLY_WAIT_S = 30
    /** The Mac ends a call at 5 min. The phone cuts at 5 min 30 s even if the Mac says nothing. */
    const val MAX_MS = 5 * 60_000L + 30_000L
    const val LOST_MAC = "Lost Mac"
    const val MAX_TEXT_CHARS = 500
    /** How long a turn waits on the relay before it expires. */
    const val TURN_EXPIRES_S = 60L

    const val RESULT_DECLINED = "declined"
    const val RESULT_MISSED = "missed"
    const val RESULT_ENDED = "ended"

    /** The next thing the screen does. */
    sealed class Act {
        /** Send this signed message, then wait for the matching `call_reply`. */
        data class Send(val msg: Map<String, Any?>) : Act()
        /** Speak [text]. When [listenAfter] is true, open the mic when the speech ends. */
        data class Say(val text: String, val listenAfter: Boolean) : Act()
        /** Hang up. Speak [say] first when not null. Tell the Mac [result] when not null
         *  (null: the Mac already ended the call and logged it). */
        data class HangUp(val say: String?, val result: String?) : Act()
    }

    fun outcomeMessage(callId: String, result: String): Map<String, Any?> =
        mapOf("type" to "call_outcome", "call" to callId, "result" to result)

    /** One call from answer to hang up. */
    class Machine(private val nowMs: () -> Long) {
        private var startMs = 0L
        var callId = ""
            private set
        var done = false
            private set

        /** The first turn: no id yet (the ring text carries none), `first` true. The reply carries the id. */
        fun start(): Act {
            startMs = nowMs()
            return Act.Send(turn(null, first = true))
        }

        /** The Mac answered. */
        fun onReply(say: String?, end: Boolean, call: String?): Act {
            if (done) return Act.HangUp(null, null)
            if (!call.isNullOrBlank()) callId = call
            val line = say?.trim().orEmpty()
            if (end) {
                done = true
                return Act.HangUp(line.ifEmpty { null }, null)
            }
            if (line.isEmpty()) return Act.Say("", true)  // nothing to say: just listen
            return Act.Say(line, true)
        }

        /** He spoke (or the 20 s of silence passed, text empty or null). */
        fun onHeard(text: String?): Act {
            if (done) return Act.HangUp(null, null)
            if (nowMs() - startMs > MAX_MS) return hangUp(null)
            return Act.Send(turn(text?.trim()?.take(MAX_TEXT_CHARS)?.ifEmpty { null }, first = false))
        }

        /** The Mac did not answer in time. */
        fun onNoReply(): Act = hangUp(LOST_MAC)

        /** The red button. */
        fun onRedButton(): Act = hangUp(null)

        private fun hangUp(say: String?): Act {
            if (done) return Act.HangUp(null, null)
            done = true
            return Act.HangUp(say, RESULT_ENDED)
        }

        private fun turn(text: String?, first: Boolean): Map<String, Any?> {
            val m = mutableMapOf<String, Any?>("type" to "call_turn", "call" to callId)
            if (first) m["first"] = true
            if (text != null) m["text"] = text
            return m
        }
    }
}
