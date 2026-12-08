package kai.phone

import android.content.Context

/** The only place that picks speech engines. To swap an engine, change these lines. */
object Voice {
    /** The Piper voice. One-line change: use another folder name from the sherpa-onnx tts-models release
     *  (for example vits-piper-en_US-lessac-medium). The build downloads it on the next online build. */
    const val PIPER_VOICE = "vits-piper-en_US-amy-medium"

    fun input(context: Context): SpeechInput = AndroidSpeechInput(context)

    /** Turns listen-only clip capture on or off for engines that support it. Keeps engine types inside this file. */
    fun captureClips(input: SpeechInput?, on: Boolean) { (input as? AndroidSpeechInput)?.captureClips = on }

    /** Piper on the phone (Part 6), one engine shared by the whole process (see SharedPiper). Falls back to
     *  Android's own voice if the model cannot load or run.
     *  For silence, return SilentSpeechOutput. Replies always show on screen.
     *  media = true plays on the media stream (alerts), so a silenced phone still speaks. */
    /** Loads the Piper model in the background (call when the mic opens). Released after 5 min if unused. */
    fun warmUp(context: Context) = SharedPiper.warm(context.applicationContext) { app, usage -> AndroidSpeechOutput(app, usage) }

    @JvmOverloads
    fun output(context: Context, media: Boolean = false): SpeechOutput = SharedPiper.handle(context, media) { app, usage -> AndroidSpeechOutput(app, usage) }
}

object SilentSpeechOutput : SpeechOutput {
    override fun speak(text: String) {}
    override fun stop() {}
    override fun shutdown() {}
}
