package kai.phone

import android.content.Context
import android.media.AudioAttributes

/**
 * One Piper engine for the whole process. The app screen and AlertPlayer both speak through a [Handle] that
 * points at it, so a reply and an alert never load two copies of the model (about 60 MB each). The engine loads
 * on its first line and releases the model after 2 minutes idle (5 minutes after a mic-open warm-up with no speech) (see PiperSpeechOutput). One line plays at a
 * time: a newer line from either handle replaces the older one. A handle's stop() only stops its own line.
 * Main thread only.
 */
internal object SharedPiper {
    private var engine: PiperSpeechOutput? = null
    private var current: Handle? = null

    /** [fallback] builds the voice used when the model cannot load. Voice.kt supplies it, so only Voice.kt names
     *  the Android engines. */
    private fun engine(app: Context, fallback: (Context, Int) -> SpeechOutput): PiperSpeechOutput =
        engine ?: PiperSpeechOutput(app, Voice.PIPER_VOICE) { usage -> fallback(app, usage) }.also { engine = it }

    /** Starts loading the model in the background. Call when the mic opens. */
    fun warm(app: Context, fallback: (Context, Int) -> SpeechOutput) = engine(app, fallback).warm()

    fun handle(context: Context, media: Boolean, fallback: (Context, Int) -> SpeechOutput): SpeechOutput =
        Handle(context.applicationContext, if (media) AudioAttributes.USAGE_MEDIA else AudioAttributes.USAGE_ASSISTANT, fallback)

    private class Handle(
        private val app: Context,
        private val usage: Int,
        private val fallback: (Context, Int) -> SpeechOutput,
    ) : SpeechOutput {
        override fun speak(text: String) = speak(text, null)

        override fun speak(text: String, onDone: (() -> Unit)?) {
            current = this
            engine(app, fallback).speak(text, usage, onDone)
        }

        override fun stop() {
            if (current === this) { current = null; engine?.stop() }
        }

        /** The engine is shared, so a handle never shuts it down. Idle release frees the model. */
        override fun shutdown() = stop()
    }
}
