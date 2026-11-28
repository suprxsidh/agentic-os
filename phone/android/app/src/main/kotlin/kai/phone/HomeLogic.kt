package kai.phone

/** Colour and words for the Ping dot. The words carry the meaning, the colour only helps. */
enum class MacDot { AWAKE, QUEUED, ASLEEP }

object HomeLogic {
    /** Button labels for a card, in order: yes, no, and a third only on a reminder card ("Not needed"). */
    fun cardButtonLabels(c: kai.protocol.ConfirmCard): List<String> =
        listOfNotNull(c.yesLabel, c.noLabel, c.dropLabel)

    /** AWAKE: a pong came and no ping waits too long. QUEUED: ping sent, answer not due yet, or never seen. ASLEEP: no answer after the wait. */
    fun dot(s: MacSeen, now: Long): MacDot {
        val waiting = s.pingAt > s.pongAt
        if (waiting && now - s.pingAt >= MacStatus.ANSWER_WITHIN_S) return MacDot.ASLEEP
        if (s.pongAt == 0L) return MacDot.QUEUED
        return MacDot.AWAKE
    }

    /** Short label beside the dot. Asleep shows the time since the last pong. */
    fun dotLabel(s: MacSeen, now: Long): String = when (dot(s, now)) {
        MacDot.AWAKE -> "Mac on"
        MacDot.QUEUED -> "Mac checking"
        MacDot.ASLEEP -> if (s.pongAt == 0L) "Mac asleep, never seen" else "Mac asleep, seen ${ago(now - s.pongAt)} ago"
    }

    /** The Mac sends the running line about once a minute. Older than this, the Mac may be asleep: hide it. */
    const val RUNNING_STALE_S = 180L

    /** Text for the running-work line, or null when no job runs or the last line is stale. */
    fun runningText(line: kai.protocol.RunningLine?, receivedAt: Long, now: Long): String? {
        if (line == null) return null
        if (now - receivedAt > RUNNING_STALE_S) return null
        val head = if (line.label.isNotBlank()) "${line.label}: " else ""
        return head + line.text
    }

    /** The keyboard's Send key sends only when the textbox has text, like the Send button. */
    fun sendOnImeAction(text: String): Boolean = text.isNotBlank()

    fun ago(seconds: Long): String {
        val s = seconds.coerceAtLeast(0)
        return when {
            s < 60 -> "${s}s"
            s < 3600 -> "${s / 60} min"
            s < 86400 -> "${s / 3600} h"
            else -> "${s / 86400} d"
        }
    }

    /** The newest line in the inbox that came from Kai, not from him or a pong. Inbox lines look like "#12 Kai: text". */
    fun lastReply(inbox: List<String>): String? =
        inbox.firstOrNull { it.contains(" Kai: ") || it.contains(" Kai (failed): ") }
            ?.substringAfter(" ")
}
