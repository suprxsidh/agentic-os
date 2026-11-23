package kai.phone

import com.google.gson.JsonParser

/** Pure rules for ntfy alerts. No Android types, so plain unit tests cover them. */
object AlertLogic {
    const val ASK_TEXT = "A session needs your answer"
    const val DONE_TEXT = "Your job finished"
    /** A message older than this (after a long outage) is stale: the notification shows, the phone stays quiet. */
    const val MAX_AGE_S = 15 * 60L
    const val MIN_VOLUME_PERCENT = 50

    /** The only texts the phone will speak. The topic is public ntfy.sh, so a stranger who learned it could post
     *  anything. Speaking only these two fixed texts means a stranger cannot make the phone say arbitrary words. */
    private val KNOWN = setOf(ASK_TEXT, DONE_TEXT)

    /** The topic goes into a URL path. Letters, digits, dash and underscore only. */
    fun validTopic(t: String?): Boolean = t != null && Regex("^[A-Za-z0-9_-]{8,64}$").matches(t)

    /** One line of the ntfy /json stream. Returns the alert text to play, or null to ignore the line.
     *  Keepalive, open, other events, unknown text, a repeated id and a stale message all return null.
     *  [seen] holds recent ids (the caller keeps it across reconnects). */
    fun accept(line: String, seen: MutableSet<String>, nowS: Long): String? {
        val o = try { JsonParser.parseString(line).asJsonObject } catch (e: Exception) { return null }
        fun s(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
        if (s("event") != "message") return null
        val id = s("id") ?: return null
        val text = s("message")?.trim() ?: return null
        if (text !in KNOWN) return null
        if (!seen.add(id)) return null
        while (seen.size > 200) seen.remove(seen.first())
        val t = o["time"]?.takeIf { it.isJsonPrimitive }?.asLong
        if (t != null && nowS - t > MAX_AGE_S) return null
        return text
    }

    /** Volume to set for the alert, or null to leave it. [percent] of max, rounded up. */
    fun raisedVolume(current: Int, max: Int, percent: Int = MIN_VOLUME_PERCENT): Int? {
        if (max <= 0) return null
        val target = (max * percent + 99) / 100
        return if (current < target) target else null
    }

    /** After the alert: put the user's volume back, but only if nobody changed it meanwhile. */
    fun restoreVolume(original: Int, raisedTo: Int, nowVolume: Int): Int? =
        if (nowVolume == raisedTo && original != raisedTo) original else null

    /** Wait before 1, 2, 3... failed tries: 5 s, doubling, at most 120 s. */
    fun backoffMs(failures: Int): Long = minOf(120_000L, 5_000L shl (failures - 1).coerceIn(0, 10))
}
