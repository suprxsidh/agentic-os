package kai.phone

import android.content.Context

/** The only place that picks speech engines. To swap an engine, change these two lines. */
object Voice {
    fun input(context: Context): SpeechInput = AndroidSpeechInput(context)
    // Kai is silent until we pick a voice she suits (2026-11-20). To bring Android's voice back,
    // return AndroidSpeechOutput(context). Replies still show on screen.
    fun output(context: Context): SpeechOutput = SilentSpeechOutput
}

object SilentSpeechOutput : SpeechOutput {
    override fun speak(text: String) {}
    override fun stop() {}
    override fun shutdown() {}
}
