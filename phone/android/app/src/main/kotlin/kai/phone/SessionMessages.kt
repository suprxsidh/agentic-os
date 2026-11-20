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

    fun sessions(): Map<String, Any?> = mapOf("type" to "sessions")

    fun tail(pane: Int, n: Int = TAIL_LINES): Map<String, Any?> =
        mapOf("type" to "tail", "pane" to pane, "n" to n.coerceIn(1, TAIL_LINES))

    /** Null when the text is blank. Text only; keys never go through here. */
    fun sayText(pane: Int, text: String): Map<String, Any?>? {
        val t = text.trim().take(MAX_TEXT_CHARS)
        return if (t.isEmpty()) null else mapOf("type" to "say", "pane" to pane, "text" to t)
    }

    /** Every key needs its own tap, so `tap` is always true. Null for a key that is not in [KEYS]. */
    fun sayKey(pane: Int, key: String): Map<String, Any?>? =
        if (key in KEYS) mapOf("type" to "say", "pane" to pane, "key" to key, "tap" to true) else null

    data class Row(val pane: Int, val title: String, val folder: String, val state: String,
                   val last: String, val isWork: Boolean)

    private fun JsonObject.str(k: String) = get(k)?.takeIf { it.isJsonPrimitive }?.asString ?: ""
    private fun JsonObject.bool(k: String) = get(k)?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
    private fun JsonObject.okFlag() = bool("ok")

    fun parseSessions(m: JsonObject): List<Row> {
        if (!m.okFlag()) return emptyList()
        val arr = m.get("sessions")?.takeIf { it.isJsonArray }?.asJsonArray ?: return emptyList()
        return arr.mapNotNull { el ->
            val o = el.takeIf { it.isJsonObject }?.asJsonObject ?: return@mapNotNull null
            val pane = o.get("pane_id")?.takeIf { it.isJsonPrimitive }?.asInt ?: return@mapNotNull null
            Row(pane, o.str("title"), o.str("folder"), o.str("state").ifEmpty { "unknown" },
                o.str("last"), o.bool("is_work"))
        }
    }

    fun parseLines(m: JsonObject): List<String> {
        val arr = m.get("lines")?.takeIf { it.isJsonArray }?.asJsonArray ?: return emptyList()
        return arr.map { if (it.isJsonPrimitive) it.asString else "" }
    }

    fun paneOf(m: JsonObject): Int? = m.get("pane_id")?.takeIf { it.isJsonPrimitive }?.asInt
    fun ok(m: JsonObject): Boolean = m.okFlag()
    /** The Mac's refusal reason (or "sent"). */
    fun text(m: JsonObject): String = m.str("text")
}
