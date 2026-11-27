package kai.phone

/** Pure rules for the Kai call ring (block B4). No Android types, so plain unit tests cover them. */
object CallLogic {
    /** The ring lasts this long. After it, the call counts as missed. */
    const val RING_MS = 30_000L

    /** How a ring ended. The Mac learns it in block B5 (decline and missed keep items in the inbox, no call for 3 h). */
    enum class Outcome { ANSWERED, DECLINED, MISSED }

    /** What the ring screen and the notification say. Fixed texts, no question text. */
    const val RING_TITLE = "Kai is calling"
    const val MISSED_TEXT = "Kai tried to call"

    /** One call state per ring. Holds the ring start and decides the outcome once. */
    class Ring(private val startMs: Long) {
        var outcome: Outcome? = null
            private set

        /** True while the ring is open: no outcome yet and under [RING_MS]. */
        fun open(nowMs: Long): Boolean = outcome == null && nowMs - startMs < RING_MS

        /** Milliseconds left on the ring, never below 0. */
        fun leftMs(nowMs: Long): Long = (RING_MS - (nowMs - startMs)).coerceIn(0, RING_MS)

        /** Marks the outcome. Only the first one counts: a late tap after a miss changes nothing.
         *  Returns true when this call set the outcome. */
        fun finish(o: Outcome, nowMs: Long): Boolean {
            if (outcome != null) return false
            if (o != Outcome.MISSED && nowMs - startMs >= RING_MS) {
                outcome = Outcome.MISSED  // the tap came too late
                return false
            }
            outcome = o
            return true
        }

        /** Ends the ring as missed when the 30 s have passed. Returns true when it just became missed. */
        fun expire(nowMs: Long): Boolean =
            outcome == null && nowMs - startMs >= RING_MS && finish(Outcome.MISSED, nowMs)
    }

    /** Whether a new ring should start. A second ring while one is open is ignored (one ring at a time). */
    fun shouldStartRing(current: Ring?, nowMs: Long): Boolean = current == null || !current.open(nowMs)

    /** Notification text for a finished ring, or null when nothing should show. */
    fun recordText(o: Outcome): String? = when (o) {
        Outcome.MISSED -> MISSED_TEXT
        Outcome.DECLINED, Outcome.ANSWERED -> null
    }
}
