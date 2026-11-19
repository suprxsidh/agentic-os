package kai.phone

import android.content.Context

/** The only place that picks speech engines. To swap an engine, change these two lines. */
object Voice {
    fun input(context: Context): SpeechInput = AndroidSpeechInput(context)
    fun output(context: Context): SpeechOutput = AndroidSpeechOutput(context)
}
