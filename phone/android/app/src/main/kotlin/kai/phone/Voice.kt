package kai.phone

import android.content.Context

/** The only place that picks speech engines. To swap an engine, change these lines. */
object Voice {
    /** The Piper voice. One-line change: use another folder name from the sherpa-onnx tts-models release
     *  (for example vits-piper-en_US-lessac-medium). The build downloads it on the next online build. */
    const val PIPER_VOICE = "vits-piper-en_US-amy-medium"

    fun input(context: Context): SpeechInput = AndroidSpeechInput(context)

    /** Piper on the phone (Part 6). Falls back to Android's own voice if the model cannot load or run.
     *  For silence, return SilentSpeechOutput. Replies always show on screen.
     *  media = true plays on the media stream (alerts), so a silenced phone still speaks. */
    @JvmOverloads
    fun output(context: Context, media: Boolean = false): SpeechOutput {
        val usage = if (media) android.media.AudioAttributes.USAGE_MEDIA else android.media.AudioAttributes.USAGE_ASSISTANT
        return PiperSpeechOutput(context, PIPER_VOICE, usage) { AndroidSpeechOutput(context, usage) }
    }
}

object SilentSpeechOutput : SpeechOutput {
    override fun speak(text: String) {}
    override fun stop() {}
    override fun shutdown() {}
}
