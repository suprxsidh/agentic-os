package kai.phone

import android.util.Log

/** Voice capture lines for the file log (tag KaiVoice). Counts only: never the words, never audio. */
object VoiceLog {
    const val TAG = "KaiVoice"

    fun listenStart() = "listen_start"
    fun bias(on: Boolean, count: Int, sdk: Int, lang: String) = "bias=${if (on) "on" else "off"} count=$count sdk=$sdk lang=$lang"
    fun partial(text: String?) = "partial chars=${text?.length ?: 0}"
    fun final(text: String?, alternatives: Int) = "final chars=${text?.length ?: 0} alts=$alternatives"
    fun error(code: Int) = "error code=$code"
    fun clipSkipped(why: String) = "clip_skipped why=$why"
    fun end(reason: String) = "end reason=$reason"

    /** Writes to logcat and the file log. */
    fun log(line: String) {
        Log.i(TAG, line)
        FileLog.line(TAG, line)
    }
}
