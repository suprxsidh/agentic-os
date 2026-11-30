package kai.phone

import android.content.Context
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Appends `<epoch_ms> <tag> <text>` lines to a file, one per call, on one background thread.
 * Never blocks the caller and never throws: any error drops the line. At [maxBytes] the file is
 * renamed to `<name>.1` (replacing the old one) and a new file starts. Plain JVM, so it has a unit test.
 */
class FileLogWriter(
    private val file: File,
    private val maxBytes: Long = 1_000_000L,
    private val clock: () -> Long = { System.currentTimeMillis() },
) {
    private val exec = try {
        Executors.newSingleThreadExecutor { r -> Thread(r, "kai-filelog").apply { isDaemon = true } }
    } catch (e: Throwable) { null }

    fun line(tag: String, text: String) {
        try {
            val s = "${clock()} ${clean(tag)} ${clean(text)}\n"
            exec?.execute { write(s) }
        } catch (e: Throwable) { /* dropped */ }
    }

    /** Waits for the lines queued so far (tests only). */
    fun flush() {
        try { exec?.submit {}?.get(5, TimeUnit.SECONDS) } catch (e: Throwable) { /* dropped */ }
    }

    private fun clean(s: String) = s.replace('\n', ' ').replace('\r', ' ')

    private fun write(s: String) {
        try {
            file.absoluteFile.parentFile?.mkdirs()
            if (file.length() >= maxBytes) {
                val old = File(file.path + ".1")
                old.delete()
                file.renameTo(old)
            }
            file.appendText(s)
        } catch (e: Throwable) { /* dropped */ }
    }
}

/** App-wide file log. Read it with: adb shell run-as <package> cat files/kai-phone.log */
object FileLog {
    @Volatile private var writer: FileLogWriter? = null

    /** Call once at app start. A second call does nothing. */
    fun init(context: Context) {
        if (writer != null) return
        try { writer = FileLogWriter(File(context.applicationContext.filesDir, "kai-phone.log")) } catch (e: Throwable) { /* no log */ }
    }

    /** App start: opens the file and connects the protocol module's sinks to it. */
    fun install(context: Context) {
        init(context)
        kai.protocol.RelayClient.extraLatencySink = { line("KaiLatency", it) }
        kai.protocol.RelayClient.eventSink = { tag, text -> line(tag, text) }
        line("KaiApp", "start")
    }

    /** Never log message text, keys or tokens. */
    fun line(tag: String, text: String) {
        try { writer?.line(tag, text) } catch (e: Throwable) { /* dropped */ }
    }
}
