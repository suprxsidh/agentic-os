package kai.phone

import android.util.Log

/** Stage times for one spoken command, in epoch ms, written to logcat (tag KaiLatency). Phone clock; the Mac has its own. */
object Latency {
    private const val TAG = "KaiLatency"
    @Volatile private var replyMs = 0L

    /** Reply arrived from the Mac. [macTs] is the Mac's recv_ms, hands_start_ms and reply_ms, if it sent them. */
    fun replyReceived(macTs: Map<String, Long>) {
        replyMs = System.currentTimeMillis()
        Log.i(TAG, "reply_received_ms=$replyMs mac_ts=$macTs")
    }

    /** First audio sample reached the speaker for the reply above. Logs once per reply. */
    fun firstAudio() {
        val r = replyMs
        if (r == 0L) return
        replyMs = 0L
        val now = System.currentTimeMillis()
        Log.i(TAG, "first_audio_ms=$now after_reply_ms=${now - r}")
    }

    /** Piper model load time. [trigger] is "mic_open" (warm-up) or "first_speak" (the old path, a cold load). */
    fun piperLoaded(ms: Long, trigger: String) {
        Log.i(TAG, "piper_load_ms=$ms trigger=$trigger")
    }
}
