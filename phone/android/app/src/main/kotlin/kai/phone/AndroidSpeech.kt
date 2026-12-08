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
    /** Set by the caller: save a clip when listen-only is on. Left false for calls and typed replies. */
    @Volatile var captureClips = false
    private var clip: ClipRecorder? = null
    private var clipRead: android.os.ParcelFileDescriptor? = null

    /** Ends the clip: keeps it only when the recogniser gave real text, so clips line up with the Mac's "heard" rows. */
    private fun settleClip(keep: Boolean, reason: String) {
        clip?.settle(keep, reason)
        clip = null
        try { clipRead?.close() } catch (e: Exception) {}
        clipRead = null
    }

    /** Opens a clip recorder when listen-only is on and this phone can do it. Below SDK 33 the recogniser cannot take our audio. */
    private fun openClip(): android.os.ParcelFileDescriptor? {
        if (!captureClips || !ListenOnly.active()) return null
        if (Build.VERSION.SDK_INT < 33) { VoiceLog.log(VoiceLog.clipSkipped("sdk_below_33")); return null }
        if (androidx.core.content.ContextCompat.checkSelfPermission(context, android.Manifest.permission.RECORD_AUDIO)
            != android.content.pm.PackageManager.PERMISSION_GRANTED) { VoiceLog.log(VoiceLog.clipSkipped("no_mic_permission")); return null }
        val dir = context.getExternalFilesDir("clips") ?: run { VoiceLog.log(VoiceLog.clipSkipped("no_dir")); return null }
        val (rec, read) = ClipRecorder.open(dir) ?: return null
        clip = rec
        clipRead = read
        return read
    }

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
        val feed = openClip()
        if (feed != null) VoiceLog.log("clip_source=pipe sdk=${Build.VERSION.SDK_INT}")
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
                settleClip(!t.isNullOrBlank(), if (t.isNullOrBlank()) "empty_result" else "final")
                VoiceLog.log(VoiceLog.final(t, alts.size))
                VoiceLog.log(VoiceLog.end(if (t.isNullOrBlank()) "empty_result" else "final"))
                listener.onAlternatives(alts)
                if (t.isNullOrBlank()) listener.onError("Heard nothing.") else listener.onFinal(t)
            }
            override fun onError(error: Int) {
                VoiceLog.log(VoiceLog.error(error))
                VoiceLog.log(VoiceLog.end("error"))
                settleClip(false, "error_$error")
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
            override fun onBeginningOfSpeech() { clip?.timeline?.speechBegan() }
            override fun onRmsChanged(rmsdB: Float) { listener.onLevel(rmsdB) }
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {
                clip?.timeline?.speechEnded()
                clip?.stopCapture()  // normal mode closes the mic here too
                VoiceLog.log(VoiceLog.end("end_of_speech"))
            }
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        r.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5)  // online by default; Android falls back offline with no network
            if (Build.VERSION.SDK_INT >= 33) {
                putStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS, ArrayList(VoiceVocab.HINTS))
                if (feed != null) {  // listen-only: the recogniser reads our own capture instead of opening the mic
                    putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, feed)
                    putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
                    putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, android.media.AudioFormat.ENCODING_PCM_16BIT)
                    putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, ClipRecorder.RATE)
                }
            }
        })
        clip?.begin()
    }

    /** Ends listening. The recogniser stays alive until it delivers the final text or an error. */
    override fun stop() {
        if (recognizer != null) VoiceLog.log(VoiceLog.end("stop_pressed"))
        clip?.timeline?.stopPressed()
        clip?.stopCapture()
        recognizer?.stopListening()
    }

    override fun cancel() {
        val r = recognizer ?: return
        VoiceLog.log(VoiceLog.end("cancel"))
        settleClip(false, "cancel")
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
