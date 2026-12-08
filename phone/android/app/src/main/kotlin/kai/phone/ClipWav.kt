package kai.phone

import java.io.File
import java.io.RandomAccessFile

/** Writes 16 kHz mono 16-bit PCM into a WAV file. The header sizes are filled in by [close]. */
class WavWriter(private val file: File, private val sampleRate: Int = 16000) {
    private val raf = RandomAccessFile(file, "rw")
    private var dataBytes = 0L
    private var closed = false

    init {
        raf.setLength(0)
        raf.write(header(0, sampleRate))
    }

    val bytes: Long get() = dataBytes

    @Synchronized fun write(pcm: ByteArray, off: Int = 0, len: Int = pcm.size) {
        if (closed || len <= 0) return
        raf.write(pcm, off, len)
        dataBytes += len
    }

    @Synchronized fun close() {
        if (closed) return
        closed = true
        raf.seek(0)
        raf.write(header(dataBytes, sampleRate))
        raf.close()
    }

    companion object {
        const val HEADER_BYTES = 44

        fun header(dataLen: Long, sampleRate: Int): ByteArray {
            val b = java.nio.ByteBuffer.allocate(HEADER_BYTES).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            b.put("RIFF".toByteArray()).putInt((36 + dataLen).toInt()).put("WAVE".toByteArray())
            b.put("fmt ".toByteArray()).putInt(16).putShort(1).putShort(1)   // PCM, mono
            b.putInt(sampleRate).putInt(sampleRate * 2).putShort(2).putShort(16)
            b.put("data".toByteArray()).putInt(dataLen.toInt())
            return b.array()
        }
    }
}

/** Whether the Mac said listen-only is on. It counts only while the Mac keeps saying so: pongs come every 60 s. */
class ListenOnlyState(private val ttlSeconds: Long = TTL_S) {
    @Volatile private var on = false
    @Volatile private var at = 0L

    fun update(listenOnly: Boolean, nowSeconds: Long) { on = listenOnly; at = nowSeconds }
    fun active(nowSeconds: Long): Boolean = on && nowSeconds - at in 0..ttlSeconds

    companion object { const val TTL_S = 150L }
}

object ListenOnly {
    val state = ListenOnlyState()
    fun active(): Boolean = state.active(System.currentTimeMillis() / 1000)
}

/** Marks on one clip's clock, so a log line shows how the recogniser ended the clip. Times are ms since the clip began. */
class ClipTimeline(private val clock: () -> Long) {
    private val t0 = clock()
    private var speechBegan: Long? = null
    private var speechEnded: Long? = null
    private var stopPressed: Long? = null
    private var finished: Long? = null
    private var how: String = "open"

    private fun now() = clock() - t0
    fun speechBegan() { if (speechBegan == null) speechBegan = now() }
    fun speechEnded() { if (speechEnded == null) speechEnded = now() }
    fun stopPressed() { if (stopPressed == null) stopPressed = now() }
    fun finish(reason: String) { if (finished == null) { finished = now(); how = reason } }

    /** Counts and times only, never the words. */
    fun line(file: String, bytes: Long, source: String): String {
        val ms = bytes / 32  // 16000 samples/s * 2 bytes
        fun v(x: Long?) = x?.toString() ?: "-"
        return "clip file=$file audio_ms=$ms bytes=$bytes source=$source speech_begin_ms=${v(speechBegan)} " +
            "end_of_speech_ms=${v(speechEnded)} stop_ms=${v(stopPressed)} done_ms=${v(finished)} ended=$how"
    }
}
