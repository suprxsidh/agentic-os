package kai.phone

import android.content.Context
import android.content.res.AssetManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.k2fsa.sherpa.onnx.OfflineTts
import com.k2fsa.sherpa.onnx.OfflineTtsConfig
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig
import java.io.File
import java.util.concurrent.Executors

/**
 * Piper voice through sherpa-onnx (Part 6). The model loads on the first line she says and is released after
 * [IDLE_RELEASE_MS] with no speech, so it holds no RAM while idle. Synthesis runs on one worker thread.
 * Any load or synthesis error sends that line to [fallback] (Android's own voice) instead.
 * Call speak, stop and shutdown from the main thread.
 */
class PiperSpeechOutput(
    context: Context,
    private val voice: String,
    private val fallback: (usage: Int) -> SpeechOutput,
) : SpeechOutput {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor { r -> Thread(r, "kai-piper").apply { isDaemon = true } }
    private val lock = Any()
    private var tts: OfflineTts? = null          // touched on the worker thread only
    private var track: AudioTrack? = null        // guarded by lock
    private var loadFailed = false               // worker thread only: do not retry a broken model every line
    private var fallbackOut: SpeechOutput? = null
    private var fallbackUsage = -1
    @Volatile private var generation = 0

    private val idleRelease = Runnable { worker.execute { releaseModel() } }

    override fun speak(text: String) = speak(text, USAGE_DEFAULT, null)

    /** [onDone] runs on the main thread after the last sample played (or after the Android voice finished).
     *  A stop or a newer line cancels it. */
    override fun speak(text: String, onDone: (() -> Unit)?) = speak(text, USAGE_DEFAULT, onDone)

    /** [usage] is the AudioAttributes usage for this line: USAGE_MEDIA for alerts, USAGE_ASSISTANT for replies. */
    fun speak(text: String, usage: Int, onDone: (() -> Unit)?) {
        if (text.isBlank()) return
        val gen = ++generation
        stopTrack()
        main.removeCallbacks(idleRelease)
        worker.execute { run(text, gen, usage, onDone) }
    }

    /** Loads the model in the background, before the first line, so the reply does not wait for it. Called when the
     *  mic opens. Does nothing if the model is loaded, loading or broken. If no line follows, the model is
     *  released after [WARM_HOLD_MS] (5 min) so it does not hold RAM. Main thread only. */
    fun warm() {
        main.removeCallbacks(idleRelease)
        main.postDelayed(idleRelease, WARM_HOLD_MS)
        worker.execute {
            if (tts != null || loadFailed) return@execute
            try { tts = load("mic_open") } catch (e: Throwable) { Log.w(TAG, "Piper warm-up failed: ${e.message}"); VoiceLog.log(VoiceLog.end("piper_warmup_failed:${e.javaClass.simpleName}")) }
        }
    }

    override fun stop() {
        generation++
        stopTrack()
        fallbackOut?.stop()
        main.postDelayed(idleRelease, IDLE_RELEASE_MS)
    }

    override fun shutdown() {
        stop()
        main.removeCallbacks(idleRelease)
        worker.execute { releaseModel() }
        worker.shutdown()
        fallbackOut?.shutdown()
    }

    private fun run(text: String, gen: Int, usage: Int, onDone: (() -> Unit)?) {
        if (gen != generation) return  // a newer line or a stop came first
        try {
            if (loadFailed) throw IllegalStateException("model failed to load earlier")
            val engine = tts ?: load("first_speak").also { tts = it }
            synthesize(engine, text, gen, usage)
            if (onDone != null) main.post { if (gen == generation) onDone() }
        } catch (e: Throwable) {
            if (gen != generation) return  // stopped on purpose: not an error
            Log.w(TAG, "Piper failed, using Android voice: ${e.message}")
            VoiceLog.log(VoiceLog.end("piper_failed:${e.javaClass.simpleName}"))
            main.post { if (gen == generation) fallbackSpeak(text, usage, onDone) }
        } finally {
            main.post { if (gen == generation) main.postDelayed(idleRelease, IDLE_RELEASE_MS) }
        }
    }

    private fun load(trigger: String): OfflineTts {
        val t0 = System.nanoTime()
        try {
            val dataDir = copyEspeakData()
            val name = voice.removePrefix("vits-piper-")
            val config = OfflineTtsConfig(model = OfflineTtsModelConfig(
                vits = OfflineTtsVitsModelConfig(model = "$voice/$name.onnx", tokens = "$voice/tokens.txt", dataDir = dataDir),
                numThreads = 2, debug = false, provider = "cpu"))
            val engine = OfflineTts(assetManager = app.assets, config = config)
            val ms = (System.nanoTime() - t0) / 1_000_000
            Log.i(TAG, "Piper model $voice loaded in $ms ms")
            Latency.piperLoaded(ms, trigger)
            return engine
        } catch (e: Throwable) {
            loadFailed = true
            throw e
        }
    }

    /** espeak-ng needs real files, so the phoneme data is copied out of the APK once. Returns its path. */
    private fun copyEspeakData(): String {
        val target = File(app.filesDir, "$voice/espeak-ng-data")
        val done = File(app.filesDir, "$voice/espeak-ng-data.done")
        if (!done.exists()) {
            target.deleteRecursively()
            copyAssetDir(app.assets, "$voice/espeak-ng-data", target)
            done.writeText("ok")
        }
        return target.absolutePath
    }

    private fun copyAssetDir(assets: AssetManager, path: String, to: File) {
        val kids = assets.list(path) ?: emptyArray()
        if (kids.isEmpty()) {  // a file (or an empty folder)
            to.parentFile?.mkdirs()
            assets.open(path).use { i -> to.outputStream().use { o -> i.copyTo(o) } }
            return
        }
        to.mkdirs()
        for (k in kids) copyAssetDir(assets, "$path/$k", File(to, k))
    }

    private fun synthesize(engine: OfflineTts, text: String, gen: Int, usage: Int) {
        val rate = engine.sampleRate()
        val minBuf = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_FLOAT)
        val t = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder()
                .setUsage(usage).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_FLOAT)
                .setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(maxOf(minBuf, rate * 4))  // about 1 s
            .setTransferMode(AudioTrack.MODE_STREAM).build()
        synchronized(lock) {
            if (gen != generation) { t.release(); return }
            track = t
        }
        var frames = 0
        try {
            t.play()
            // The callback gets chunks while synthesis runs; returning 0 stops synthesis (a newer line or stop).
            engine.generateWithCallback(text, 0, 1.0f) { chunk ->
                if (gen != generation) 0 else {
                    if (frames == 0) Latency.firstAudio()
                    t.write(chunk, 0, chunk.size, AudioTrack.WRITE_BLOCKING)
                    frames += chunk.size
                    1
                }
            }
            // Let the tail play out, then free the track. A stop() releases it earlier and ends this loop.
            var waited = 0
            while (gen == generation && t.playbackHeadPosition < frames && waited < 15_000) { Thread.sleep(40); waited += 40 }
        } finally {
            synchronized(lock) { if (track === t) track = null }
            try { t.release() } catch (e: Exception) { /* already released by stop() */ }
        }
    }

    private fun stopTrack() {
        val t = synchronized(lock) { track.also { track = null } } ?: return
        try { t.pause(); t.flush(); t.release() } catch (e: Exception) { /* already released */ }
    }

    /** Frees the model after idle. Skips it when a line is still playing. */
    private fun releaseModel() {
        if (synchronized(lock) { track != null }) return
        tts?.release()
        tts = null
        Log.i(TAG, "Piper model released after idle")
    }

    private fun fallbackSpeak(text: String, usage: Int, onDone: (() -> Unit)?) {
        if (fallbackOut == null || fallbackUsage != usage) {
            fallbackOut?.shutdown()
            fallbackOut = fallback(usage); fallbackUsage = usage
        }
        fallbackOut?.speak(text, onDone)
    }

    private companion object {
        const val TAG = "KaiVoice"
        const val IDLE_RELEASE_MS = 120_000L
        const val WARM_HOLD_MS = 300_000L  // a warm-up with no speech after it: release after 5 min
        const val USAGE_DEFAULT = AudioAttributes.USAGE_ASSISTANT
    }
}
