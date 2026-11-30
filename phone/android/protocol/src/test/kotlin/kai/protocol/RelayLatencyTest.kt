package kai.protocol

import com.google.gson.JsonObject
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Block 1 (timing log) and block 2 (4 s first attempt, fresh-pool retry) of the phone send latency fix. */
class RelayLatencyTest {
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val url = "http://127.0.0.1:${server.address.port}"
    private val hits = AtomicInteger()
    @Volatile private var hangFirst = false
    @Volatile private var storedThenDup = false   // first call stored but times out; retry gets 409
    private val lines = CopyOnWriteArrayList<String>()
    private val relay = RelayClient(latencyLog = { lines.add(it) })

    init {
        server.executor = Executors.newCachedThreadPool()
        server.createContext("/send") { ex ->
            ex.requestBody.readBytes()
            val n = hits.incrementAndGet()
            if ((hangFirst || storedThenDup) && n == 1) Thread.sleep(8_000)
            val dup = storedThenDup && n >= 2
            val b = (if (dup) """{"error":"duplicate"}""" else """{"ok":true}""").toByteArray()
            try {
                ex.sendResponseHeaders(if (dup) 409 else 200, b.size.toLong()); ex.responseBody.use { it.write(b) }
            } catch (_: java.io.IOException) {}  // client gave up on the hung call
        }
        server.start()
    }

    @AfterTest fun stop() = server.stop(0)

    /** Block 5: a long poll that hangs on a dead socket retries once on a fresh pool. */
    @Test fun hungFirstGetRetriesOnFreshPool() {
        val gets = AtomicInteger()
        server.createContext("/poll") { ex ->
            val n = gets.incrementAndGet()
            if (n == 1) Thread.sleep(5_000)
            val b = """{"messages":[]}""".toByteArray()
            try {
                ex.sendResponseHeaders(200, b.size.toLong()); ex.responseBody.use { it.write(b) }
            } catch (_: java.io.IOException) {}
        }
        val shortHttp = okhttp3.OkHttpClient.Builder()
            .callTimeout(1, java.util.concurrent.TimeUnit.SECONDS)
            .readTimeout(1, java.util.concurrent.TimeUnit.SECONDS).build()
        val r = RelayClient(http = shortHttp, latencyLog = { lines.add(it) })
        val out = r.get(url, "/poll", mapOf("wait" to "25"))
        assertTrue(out["messages"].isJsonArray)
        assertEquals(2, gets.get())
    }

    /** File-log block 2: the settable sink gets the same line the logger gets. */
    @Test fun extraLatencySinkReceivesTheSameLine() {
        val sunk = CopyOnWriteArrayList<String>()
        RelayClient.extraLatencySink = { sunk.add(it) }
        try {
            relay.post(url, "/send", JsonObject())
        } finally {
            RelayClient.extraLatencySink = null
        }
        assertEquals(1, sunk.size)
        assertEquals(lines[0], sunk[0])
    }

    @Test fun throwingSinkDoesNotBreakAPost() {
        RelayClient.extraLatencySink = { throw IllegalStateException("boom") }
        try {
            relay.post(url, "/send", JsonObject())
        } finally {
            RelayClient.extraLatencySink = null
        }
        assertEquals(1, lines.size)
    }

    @Test fun normalCallSucceedsOnAttempt1AndLogsOneLine() {
        relay.post(url, "/send", JsonObject())
        assertEquals(1, hits.get())
        assertEquals(1, lines.size)
        val m = Regex("""post path=/send ms=(\d+) attempt=1 result=ok""").matchEntire(lines[0])
        assertTrue(m != null, "bad line: ${lines[0]}")
    }

    @Test fun retryGets409AfterFirstCallStoredIsTreatedAsDelivered() {
        storedThenDup = true
        val out = relay.post(url, "/send", JsonObject())   // must not throw
        assertTrue(out["ok"].asBoolean)
        assertEquals(2, lines.size)
        assertTrue(Regex("""post path=/send ms=\d+ attempt=2 result=duplicate_ok""").matches(lines[1]), lines[1])
    }

    @Test fun hungFirstCallRetriesOnFreshConnectionUnderSixSeconds() {
        hangFirst = true
        val t0 = System.nanoTime()
        val out = relay.post(url, "/send", JsonObject())
        val ms = (System.nanoTime() - t0) / 1_000_000
        assertTrue(out["ok"].asBoolean)
        assertTrue(ms < 6_000, "post took $ms ms")
        assertEquals(2, lines.size)
        assertTrue(Regex("""post path=/send ms=\d+ attempt=1 result=\w+""").matches(lines[0]), lines[0])
        assertTrue(!lines[0].endsWith("result=ok"), lines[0])
        assertTrue(Regex("""post path=/send ms=\d+ attempt=2 result=ok""").matches(lines[1]), lines[1])
    }
}
