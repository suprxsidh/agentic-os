package kai.phone

import android.content.Context
import kai.protocol.PhoneClient
import kai.protocol.Received

/** What the Mac said to one call turn. */
data class CallReply(val say: String?, val end: Boolean, val call: String?)

/**
 * Sends `call_turn` and `call_outcome` to the Mac over the signed relay and reads `call_reply` (block B5).
 * Blocking: call from a background thread. Never logs words.
 */
object CallLink {
    private fun client(c: Context) = PhoneClient(AppStore(c.applicationContext.filesDir, Vault()))

    /** Sends one `call_turn` and waits up to [CallTalk.REPLY_WAIT_S] s for the reply with the same ack. Null: no reply. */
    fun exchange(c: Context, msg: Map<String, Any?>): CallReply? = try {
        val phone = client(c)
        val seq = phone.sendMessage(msg, CallTalk.TURN_EXPIRES_S)
        val deadline = System.currentTimeMillis() + CallTalk.REPLY_WAIT_S * 1000L
        var found: Received? = null
        while (found == null && System.currentTimeMillis() < deadline) {
            val left = ((deadline - System.currentTimeMillis()) / 1000L).toInt().coerceIn(1, 25)
            found = phone.poll(left).firstOrNull { it.type == "call_reply" && it.ack == seq.toString() }
        }
        found?.let { parse(it) }
    } catch (e: Exception) {
        if (Errors.isCancel(e)) throw e
        null
    }

    private fun parse(r: Received): CallReply {
        fun str(k: String) = r.message[k]?.takeIf { it.isJsonPrimitive }?.asString
        val end = r.message["end"]?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
        return CallReply(str("say"), end, str("call"))
    }

    /** Tells the Mac how a ring or call ended. Best effort, on its own thread, so a dying screen can still call it. */
    fun sendOutcome(c: Context, callId: String, result: String) {
        val app = c.applicationContext
        Thread {
            try { client(app).sendMessage(CallTalk.outcomeMessage(callId, result), 120L) } catch (e: Exception) { /* the Mac times the call out itself */ }
        }.start()
    }
}
