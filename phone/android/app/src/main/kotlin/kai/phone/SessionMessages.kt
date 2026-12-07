package kai.phone

import com.google.gson.JsonObject

/** Pure Kotlin (no Android types): message shapes for the Sessions tab and reply parsing. */
object SessionMessages {
    const val TAIL_LINES = 60
    const val MAX_TEXT_CHARS = 500
    /** Same wait the command path uses (`wait --timeout` default is 120 s). */
    const val REPLY_TIMEOUT_MS = 120_000L
    /** A request that sits on the relay longer than the timeout is stale: the Mac must not run it later. */
    const val EXPIRES_IN_S = 120L
    val KEYS = listOf("1", "2", "3", "Enter", "Esc")
    val ARROWS = listOf("Up", "Down")

    fun sessions(): Map<String, Any?> = mapOf("type" to "sessions")

    fun tail(pane: Int, n: Int = TAIL_LINES, chat: Boolean = false): Map<String, Any?> =
        mapOf("type" to "tail", "pane" to pane, "n" to n.coerceIn(1, TAIL_LINES)) +
            (if (chat) mapOf("chat" to true) else emptyMap())

    /** Tail of a transcript-only session, by session id. */
    fun tailSession(sessionId: String, n: Int = TAIL_LINES, chat: Boolean = false): Map<String, Any?> =
        mapOf("type" to "tail", "session" to sessionId, "n" to n.coerceIn(1, TAIL_LINES)) +
            (if (chat) mapOf("chat" to true) else emptyMap())

    /** Null when the text is blank. Text only; keys never go through here. */
    fun sayText(pane: Int, text: String): Map<String, Any?>? {
        val t = text.trim().take(MAX_TEXT_CHARS)
        return if (t.isEmpty()) null else mapOf("type" to "say", "pane" to pane, "text" to t)
    }

    /** Every key needs its own tap, so `tap` is always true. `screenHash` is the hash of the screen the
     *  user was looking at: the Mac acts only if the pane still shows it. Null for a key not in [KEYS]. */
    fun sayKey(pane: Int, key: String, screenHash: String = ""): Map<String, Any?>? =
        if (key in KEYS || key in ARROWS)
            mapOf("type" to "say", "pane" to pane, "key" to key, "tap" to true) +
                (if (screenHash.isEmpty()) emptyMap() else mapOf("screen_hash" to screenHash))
        else null

    /** `pane` is -1 for a transcript-only row. `kind` is "pane" or "transcript"; old Macs send neither. */
    data class Row(val pane: Int, val title: String, val folder: String, val state: String,
                   val last: String, val isWork: Boolean, val kind: String = "pane", val sessionId: String = "") {
        val readOnly get() = kind == "transcript"
        /** One-line name: a transcript has a real title, a pane has a noisy one, so it shows the folder. */
        val name get() = if (readOnly) title.ifEmpty { folder } else folder.ifEmpty { title }
    }

    private fun JsonObject.str(k: String) = get(k)?.takeIf { it.isJsonPrimitive }?.asString ?: ""
    private fun JsonObject.bool(k: String) = get(k)?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
    private fun JsonObject.okFlag() = bool("ok")

    fun parseSessions(m: JsonObject): List<Row> {
        if (!m.okFlag()) return emptyList()
        val arr = m.get("sessions")?.takeIf { it.isJsonArray }?.asJsonArray ?: return emptyList()
        return arr.mapNotNull { el ->
            val o = el.takeIf { it.isJsonObject }?.asJsonObject ?: return@mapNotNull null
            val kind = o.str("kind").ifEmpty { "pane" }
            val sid = o.str("session_id")
            val pane = o.get("pane_id")?.takeIf { it.isJsonPrimitive }?.asInt
                ?: if (kind == "transcript" && sid.isNotEmpty()) -1 else return@mapNotNull null
            Row(pane, o.str("title"), o.str("folder"), o.str("state").ifEmpty { "unknown" },
                o.str("last"), o.bool("is_work"), kind, sid)
        }
    }

    fun parseLines(m: JsonObject): List<String> {
        val arr = m.get("lines")?.takeIf { it.isJsonArray }?.asJsonArray ?: return emptyList()
        return arr.map { if (it.isJsonPrimitive) it.asString else "" }
    }

    /** Hash of the screen the Mac showed (tail reply, or a refused tap that re-sends the screen). */
    fun screenHashOf(m: JsonObject): String = m.str("screen_hash")
    fun paneOf(m: JsonObject): Int? = m.get("pane_id")?.takeIf { it.isJsonPrimitive }?.asInt
    fun sessionIdOf(m: JsonObject): String? = m.get("session_id")?.takeIf { it.isJsonPrimitive }?.asString
    fun ok(m: JsonObject): Boolean = m.okFlag()
    /** The Mac's refusal reason (or "sent"). */
    fun text(m: JsonObject): String = m.str("text")
}
