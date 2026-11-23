package kai.phone

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** What the phone knows about the Mac. Times are epoch seconds on the phone clock. */
data class MacSeen(
    val pingAt: Long = 0,        // when the newest status ping went out; 0 = none yet
    val pongAt: Long = 0,        // when the newest pong arrived; 0 = never
    val idleSeconds: Long? = null,  // idle time the Mac reported in that pong
)

object MacStatus {
    const val PING_EVERY_S = 60L
    const val PING_EXPIRES_S = 30L
    const val ANSWER_WITHIN_S = 20L
    const val IDLE_AFTER_S = 180L

    fun line(s: MacSeen, now: Long, clock: (Long) -> String = ::hhmm): String {
        val waiting = s.pingAt > s.pongAt
        if (waiting && now - s.pingAt >= ANSWER_WITHIN_S) {
            return "Mac: no answer, asleep or off. " + if (s.pongAt == 0L) "Never seen." else "Last seen ${clock(s.pongAt)}"
        }
        if (s.pongAt == 0L) return "Mac: checking..."
        val idle = s.idleSeconds
        return if (idle == null || idle < IDLE_AFTER_S) "Mac: awake" else "Mac: idle ${idle / 60} min"
    }

    fun hhmm(epoch: Long): String = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(epoch * 1000))
}
