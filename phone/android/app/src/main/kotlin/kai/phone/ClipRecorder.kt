package kai.phone

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.ParcelFileDescriptor
import java.io.File
import java.io.OutputStream

/**
 * Listen-only voice test: our own mic capture feeds both the speech recogniser (through a pipe, SDK 33+)
 * and a WAV file. The recogniser then hears the same audio we save. Clips stay on the phone until
 * `agentic listen-only pull` copies them to the Mac.
 */
class ClipRecorder private constructor(
    private val record: AudioRecord,
    private val pipeOut: OutputStream,
    private val wav: WavWriter,
    private val part: File,
    private val final: File,
    val timeline: ClipTimeline,
) {
    @Volatile private var running = true
    @Volatile private var pipeBroken = false
    private val thread = Thread({ pump() }, "kai-clip").apply { isDaemon = true }

    private fun pump() {
        val buf = ByteArray(3200)  // 100 ms
        val deadline = System.currentTimeMillis() + MAX_MS
        try {
            record.startRecording()
            while (running && System.currentTimeMillis() < deadline) {
                val n = record.read(buf, 0, buf.size)
                if (n <= 0) continue
                wav.write(buf, 0, n)
                if (!pipeBroken) try { pipeOut.write(buf, 0, n); pipeOut.flush() } catch (e: Exception) { pipeBroken = true }
            }
        } catch (e: Exception) {
            VoiceLog.log("clip_error ${e.javaClass.simpleName}")
        } finally {
            try { record.stop() } catch (e: Exception) {}
            record.release()
            try { pipeOut.close() } catch (e: Exception) {}  // end of stream: the recogniser knows the audio is over
        }
    }

    private var captured = false
    private var settled = false

    /** Stops the mic and closes the pipe, so the recogniser sees the end of the audio. Safe to call twice. */
    @Synchronized fun stopCapture() {
        if (captured) return
        captured = true
        running = false
        try { thread.join(1000) } catch (e: InterruptedException) {}
        wav.close()
    }

    /** Keeps the clip when [keep], else deletes it. [reason] goes into the log line. Safe to call twice. */
    @Synchronized fun settle(keep: Boolean, reason: String) {
        if (settled) return
        settled = true
        timeline.finish(reason)
        stopCapture()
        val bytes = wav.bytes
        if (!keep || bytes == 0L) { part.delete(); return }
        if (final.exists()) final.delete()
        part.renameTo(final)
        VoiceLog.log(timeline.line(final.name, bytes, if (pipeBroken) "pipe_broken" else "pipe"))
    }

    companion object {
        const val RATE = 16000
        const val MAX_MS = 30_000L
        private var seq = 0

        /** Null when recording is not possible; the reason goes to the log. [onReady] receives the read end for the recogniser. */
        @SuppressLint("MissingPermission")
        fun open(dir: File): Pair<ClipRecorder, ParcelFileDescriptor>? {
            try {
                dir.mkdirs()
                val minBuf = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
                if (minBuf <= 0) { VoiceLog.log(VoiceLog.clipSkipped("no_buffer")); return null }
                val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuf, 6400))
                if (rec.state != AudioRecord.STATE_INITIALIZED) { rec.release(); VoiceLog.log(VoiceLog.clipSkipped("audiorecord_init")); return null }
                val pipe = ParcelFileDescriptor.createPipe()
                val name = "clip-${System.currentTimeMillis()}-${"%03d".format(seq++)}.wav"
                val final = File(dir, name)
                val part = File(dir, "$name.part")  // pull lists only *.wav, so a half-written clip is never copied
                val r = ClipRecorder(rec, ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]), WavWriter(part, RATE), part, final,
                    ClipTimeline { System.currentTimeMillis() })
                return r to pipe[0]
            } catch (e: Exception) {
                VoiceLog.log(VoiceLog.clipSkipped(e.javaClass.simpleName))
                return null
            }
        }
    }

    fun begin() { thread.start() }
}
