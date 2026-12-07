package kai.phone

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import java.util.Locale

/** Android's own recogniser. Online recogniser when there is a network, else on-device; no paid service. Call from the main thread. */
class AndroidSpeechInput(private val context: Context) : SpeechInput {
    private var recognizer: SpeechRecognizer? = null

    override fun start(listener: SpeechInput.Listener) {
        cancel()
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            VoiceLog.log(VoiceLog.end("no_recogniser"))
            listener.onError("No speech recogniser on this phone.")
            return
        }
        VoiceLog.log(VoiceLog.listenStart())
        val biasOn = Build.VERSION.SDK_INT >= 33
        VoiceLog.log(VoiceLog.bias(biasOn, if (biasOn) VoiceVocab.HINTS.size else 0, Build.VERSION.SDK_INT, Locale.getDefault().language))
        val r = SpeechRecognizer.createSpeechRecognizer(context)
        recognizer = r
        r.setRecognitionListener(object : RecognitionListener {
            override fun onPartialResults(partialResults: Bundle?) {
                first(partialResults)?.let { VoiceLog.log(VoiceLog.partial(it)); listener.onPartial(it) }
            }
            override fun onResults(results: Bundle?) {
                release(r)
                val t = first(results)
                val alts = all(results)
                VoiceLog.log(VoiceLog.final(t, alts.size))
                VoiceLog.log(VoiceLog.end(if (t.isNullOrBlank()) "empty_result" else "final"))
                listener.onAlternatives(alts)
                if (t.isNullOrBlank()) listener.onError("Heard nothing.") else listener.onFinal(t)
            }
            override fun onError(error: Int) {
                VoiceLog.log(VoiceLog.error(error))
                VoiceLog.log(VoiceLog.end("error"))
                release(r)
                listener.onError(when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Heard nothing."
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission is off."
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
                        "Speech needs a network on this phone (no offline pack)."
                    else -> "Speech error $error."
                })
            }
            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) { listener.onLevel(rmsdB) }
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() { VoiceLog.log(VoiceLog.end("end_of_speech")) }
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        r.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5)  // online by default; Android falls back offline with no network
            if (Build.VERSION.SDK_INT >= 33) {
                putStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS, ArrayList(VoiceVocab.HINTS))
            }
        })
    }

    /** Ends listening. The recogniser stays alive until it delivers the final text or an error. */
    override fun stop() {
        if (recognizer != null) VoiceLog.log(VoiceLog.end("stop_pressed"))
        recognizer?.stopListening()
    }

    override fun cancel() {
        val r = recognizer ?: return
        VoiceLog.log(VoiceLog.end("cancel"))
        recognizer = null
        r.destroy()
    }

    private fun release(r: SpeechRecognizer) {
        if (recognizer === r) recognizer = null
        r.destroy()
    }

    /** Every hearing, in order, trimmed, without repeats. */
    private fun all(b: Bundle?): List<String> =
        (b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION) ?: arrayListOf())
            .map { it.trim() }.filter { it.isNotEmpty() }.distinct()

    private fun first(b: Bundle?): String? =
        b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
}

/** Android's own text to speech. Lines said before the engine is ready wait in a queue. */
class AndroidSpeechOutput(context: Context, usage: Int = android.media.AudioAttributes.USAGE_ASSISTANT) : SpeechOutput {
    private var ready = false
    private val waiting = ArrayDeque<String>()
    private val main = android.os.Handler(android.os.Looper.getMainLooper())
    private var onDone: (() -> Unit)? = null     // main thread only; for the line now speaking or waiting
    private val tts: TextToSpeech = TextToSpeech(context.applicationContext) { status ->
        if (status == TextToSpeech.SUCCESS) {
            ready = true
            while (waiting.isNotEmpty()) say(waiting.removeFirst())
        }
    }.apply {
        language = Locale.getDefault()
        setAudioAttributes(android.media.AudioAttributes.Builder().setUsage(usage)
            .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH).build())
    }

    init {
        tts.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) { Latency.firstAudio() }
            override fun onDone(utteranceId: String?) { finished() }
            @Deprecated("old callback") override fun onError(utteranceId: String?) { finished() }
        })
    }

    private fun finished() = main.post { onDone?.also { onDone = null }?.invoke() }

    override fun speak(text: String) = speak(text, null)

    override fun speak(text: String, onDone: (() -> Unit)?) {
        this.onDone = onDone
        if (ready) say(text) else waiting.addLast(text)
    }

    private fun say(text: String) {
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "kai")
    }

    override fun stop() { onDone = null; waiting.clear(); tts.stop() }
    override fun shutdown() { onDone = null; waiting.clear(); tts.shutdown() }
}
