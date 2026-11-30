package kai.phone

import android.util.Log

/** Live mic level for the talk button. Pure maths here; the bar itself is drawn in MainActivity. */
object VoiceLevel {
    /** Android's recogniser reports about -2 dB (silence) to 10 dB (loud). */
    const val FLOOR_DB = -2f
    const val CEIL_DB = 10f

    /** Bar fill from 0.0 to 1.0. Out-of-range and NaN values are clamped. */
    fun fraction(rmsdB: Float): Float {
        if (rmsdB.isNaN()) return 0f
        return ((rmsdB - FLOOR_DB) / (CEIL_DB - FLOOR_DB)).coerceIn(0f, 1f)
    }
}

/** Min, max and average level for one press. */
class LevelStats {
    private var count = 0
    private var sum = 0.0
    private var min = Float.MAX_VALUE
    private var max = -Float.MAX_VALUE

    fun add(rmsdB: Float) {
        if (rmsdB.isNaN()) return
        count++
        sum += rmsdB
        if (rmsdB < min) min = rmsdB
        if (rmsdB > max) max = rmsdB
    }

    fun reset() {
        count = 0; sum = 0.0; min = Float.MAX_VALUE; max = -Float.MAX_VALUE
    }

    /** One log line, or null when no level arrived. */
    fun summary(): String? {
        if (count == 0) return null
        return "level_min_db=%.1f level_max_db=%.1f level_avg_db=%.1f samples=%d"
            .format(java.util.Locale.US, min, max, sum / count, count)
    }

    /** Writes the summary to logcat (tag KaiVoice), then resets. Same place as [Latency]. */
    fun logAndReset() {
        summary()?.let { Log.i("KaiVoice", it); FileLog.line("KaiVoice", it) }
        reset()
    }
}
