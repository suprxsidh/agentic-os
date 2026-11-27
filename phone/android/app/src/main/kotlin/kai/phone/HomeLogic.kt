package kai.phone

/** Colour and words for the Ping dot. The words carry the meaning, the colour only helps. */
enum class MacDot { AWAKE, QUEUED, ASLEEP }

object HomeLogic {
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
