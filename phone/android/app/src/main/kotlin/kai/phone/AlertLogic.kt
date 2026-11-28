package kai.phone

import com.google.gson.JsonParser

/** Pure rules for ntfy alerts. No Android types, so plain unit tests cover them. */
object AlertLogic {
    const val ASK_TEXT = "A session needs your answer"
    const val DONE_TEXT = "Your job finished"
    const val FAIL_TEXT = "A job failed"
    const val CALL_TEXT = "Kai is calling"
    const val NUDGE_TEXT = "Kai has a reminder"
    /** A message older than this (after a long outage) is stale: the notification shows, the phone stays quiet. */
    const val MAX_AGE_S = 15 * 60L
    const val MIN_VOLUME_PERCENT = 50

    /** Quiet hours, phone local time, in minutes after midnight. Edit these two lines to change them.
     *  Between start and end "Your job finished" and "A job failed" stay silent (notification only).
     *  "A session needs your answer" always plays. */
    const val QUIET_START_MIN = 0 * 60 + 30   // 00:30
    const val QUIET_END_MIN = 7 * 60 + 30     // 07:30

    /** At most this many played alerts an hour, and at least this many seconds between two. */
    const val MAX_PER_HOUR = 6
    const val MIN_GAP_S = 30L

    /** The only texts the phone will speak. The topic is public ntfy.sh, so a stranger who learned it could post
     *  anything. Speaking only these three fixed texts means a stranger cannot make the phone say arbitrary words. */
    private val KNOWN = setOf(ASK_TEXT, DONE_TEXT, FAIL_TEXT, CALL_TEXT, NUDGE_TEXT)

    /** The topic goes into a URL path. Letters, digits, dash and underscore only. */
    fun validTopic(t: String?): Boolean = t != null && Regex("^[A-Za-z0-9_-]{8,64}$").matches(t)

    /** One line of the ntfy /json stream. Returns the alert text to play, or null to ignore the line.
     *  Keepalive, open, other events, unknown text, a repeated id and a stale message all return null.
     *  [seen] holds recent ids (the caller keeps it across reconnects). */
    fun accept(line: String, seen: MutableSet<String>, nowS: Long): String? =
        acceptWith(line, seen, nowS) { it.trim() }

    /** Like [accept], but the message body must be a signed alert: JSON {"v":1,"t":text,"ts":secs,"sig":base64}
     *  with sig an Ed25519 signature by [macSign] (the Mac's public key from pairing) over "kai-alert-v1|t|ts".
     *  Plain text (an old Mac, or a stranger), a bad signature, a changed text or time, a stale or future ts,
     *  a replayed signature and no key at all all return null. */
    fun acceptSigned(line: String, seen: MutableSet<String>, nowS: Long, macSign: ByteArray?): String? {
        if (macSign == null) return null
        return acceptWith(line, seen, nowS) { body -> verifyBody(body, macSign, nowS, seen) }
    }

    /** The alert text if [body] is signed correctly and fresh, else null. Marks the signature as seen. */
    internal fun verifyBody(body: String, macSign: ByteArray, nowS: Long, seen: MutableSet<String>): String? {
        val o = try { JsonParser.parseString(body).asJsonObject } catch (e: Exception) { return null }
        fun s(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
        if (o["v"]?.takeIf { it.isJsonPrimitive }?.asInt != 1) return null
        val t = s("t") ?: return null
        val ts = o["ts"]?.takeIf { it.isJsonPrimitive }?.asLong ?: return null
        val sig = try { kai.protocol.unb64(s("sig") ?: return null) } catch (e: Exception) { return null }
        if (t !in KNOWN || kotlin.math.abs(nowS - ts) > MAX_AGE_S) return null
        if (!kai.protocol.Crypto.verify(macSign, "$SIGN_PREFIX|$t|$ts".toByteArray(Charsets.UTF_8), sig)) return null
        if (!seen.add("sig:" + s("sig"))) return null  // the same signed alert posted again
        while (seen.size > 200) seen.remove(seen.first())
        return t
    }

    const val SIGN_PREFIX = "kai-alert-v1"

    private fun acceptWith(line: String, seen: MutableSet<String>, nowS: Long, decode: (String) -> String?): String? {
        val o = try { JsonParser.parseString(line).asJsonObject } catch (e: Exception) { return null }
        fun s(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
        if (s("event") != "message") return null
        val id = s("id") ?: return null
        val raw = s("message") ?: return null
        val t0 = o["time"]?.takeIf { it.isJsonPrimitive }?.asLong
        if (t0 != null && nowS - t0 > MAX_AGE_S) return null
        val text = decode(raw) ?: return null
        if (text !in KNOWN) return null
        if (!seen.add(id)) return null
        while (seen.size > 200) seen.remove(seen.first())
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

    /** True when [minuteOfDay] (0..1439) falls inside the quiet hours. Works across midnight. */
    fun inQuietHours(minuteOfDay: Int, start: Int = QUIET_START_MIN, end: Int = QUIET_END_MIN): Boolean =
        if (start <= end) minuteOfDay in start until end else minuteOfDay >= start || minuteOfDay < end

    /** Do Not Disturb values of NotificationManager.currentInterruptionFilter: 1 all, 2 priority, 3 none, 4 alarms. */
    fun dndAllowsMedia(filter: Int, priorityAllowsMedia: Boolean): Boolean = when (filter) {
        2 -> priorityAllowsMedia   // priority only: media sounds pass only when the user allowed "media"
        3, 4 -> false              // total silence, alarms only
        else -> true               // all, or unknown
    }

    enum class Verdict { PLAY, QUIET_HOURS, DND, RATE, RING }

    /** Notification buttons (block U6). Each opens the app with [EXTRA_ANSWER]; the app answers only a card that is
     *  already on screen, through the normal signed tap. The notification itself never sends anything. */
    const val EXTRA_ANSWER = "kai_answer"
    const val ANSWER_APPROVE = "approve"
    const val ANSWER_DENY = "deny"

    /** Only "A session needs your answer" gets Approve and Deny. Done, failed and call alerts do not. */
    fun showsAnswerButtons(text: String): Boolean = text == ASK_TEXT

    /** true = Approve, false = Deny, null = no answer (missing or unknown value). */
    fun answerFromExtra(value: String?): Boolean? = when (value) {
        ANSWER_APPROVE -> true
        ANSWER_DENY -> false
        else -> null
    }

    /** Cold start: the Mac re-sends the card. The pressed answer waits this long for it. */
    const val ANSWER_WAIT_MS = 10_000L

    /** Shown when no card arrived in time. */
    const val NO_CARD_NOTE = "Open Kai to answer."

    /** A pressed Approve or Deny that waits for its card. */
    class PendingAnswer(val yes: Boolean, val startMs: Long) {
        fun expired(nowMs: Long): Boolean = nowMs - startMs >= ANSWER_WAIT_MS
    }

    /** The answer to apply now: only when a card has arrived and the wait is not over. Else null. */
    fun answerToApply(p: PendingAnswer?, nowMs: Long, cardArrived: Boolean): Boolean? =
        if (p == null || !cardArrived || p.expired(nowMs)) null else p.yes

    enum class Haptic { SEND, APPROVE, DENY, ERROR }

    /** A confirm click for send and approve, a reject buzz for deny and error. */
    fun isSoftHaptic(h: Haptic): Boolean = h == Haptic.SEND || h == Haptic.APPROVE

    /** The haptic for a card tap: Approve confirms, Deny rejects. */
    fun hapticForCard(yes: Boolean): Haptic = if (yes) Haptic.APPROVE else Haptic.DENY

    /** Sliding window of played alerts. Pure: times in seconds. */
    class RateLimiter(private val times: ArrayDeque<Long> = ArrayDeque()) {
        fun allows(nowS: Long): Boolean {
            while (times.isNotEmpty() && nowS - times.first() >= 3600) times.removeFirst()
            return times.size < MAX_PER_HOUR && (times.isEmpty() || nowS - times.last() >= MIN_GAP_S)
        }
        fun record(nowS: Long) { times.addLast(nowS) }
    }

    /** What to do with an accepted alert. Anything but PLAY means: show the quiet notification, make no sound.
     *  Only a PLAY counts against the rate limit. Headphones do not matter: alerts stay loud on purpose. */
    fun decide(text: String, minuteOfDay: Int, dndAllowsMedia: Boolean, limiter: RateLimiter, nowS: Long): Verdict {
        // A call is a ring, not a media alert: the Mac already applied the call rules (quiet hours, caps), and the
        // ring screen (block B4) rings on the alarm stream. It skips the media DND check and the alert rate limit.
        if (text == CALL_TEXT) return Verdict.RING
        if (text != ASK_TEXT && inQuietHours(minuteOfDay)) return Verdict.QUIET_HOURS
        if (!dndAllowsMedia) return Verdict.DND
        if (!limiter.allows(nowS)) return Verdict.RATE
        limiter.record(nowS)
        return Verdict.PLAY
    }
}
