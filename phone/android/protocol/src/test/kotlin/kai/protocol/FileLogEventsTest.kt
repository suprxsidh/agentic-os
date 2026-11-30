package kai.protocol

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** File-log block 3: KaiRecv and KaiSend event lines. Fake relay on localhost. */
class FileLogEventsTest {
    private val now = 1_800_000_000L
    private val phoneKeys = Keys.generate()
    private val macKeys = Keys.generate()
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val queued = CopyOnWriteArrayList<JsonObject>()
    private val events = CopyOnWriteArrayList<Pair<String, String>>()
    private val relayUrl = "http://127.0.0.1:${server.address.port}"

    init {
        server.createContext("/send") { ex -> ex.requestBody.readBytes(); reply(ex, JsonObject()) }
        server.createContext("/poll") { ex ->
            val arr = JsonArray().also { a -> queued.forEach { a.add(it) } }
            reply(ex, JsonObject().apply { add("messages", arr) })
        }
        server.createContext("/ack") { ex -> ex.requestBody.readBytes(); reply(ex, JsonObject()) }
        server.start()
        RelayClient.eventSink = { tag, text -> events.add(tag to text) }
    }

    @AfterTest fun stop() {
        RelayClient.eventSink = null
        server.stop(0)
    }

    private fun reply(ex: com.sun.net.httpserver.HttpExchange, o: JsonObject) {
        val b = Protocol.gson.toJson(o).toByteArray()
        ex.sendResponseHeaders(200, b.size.toLong())
        ex.responseBody.use { it.write(b) }
    }

    private fun client(): PhoneClient {
        val store = MemoryStore()
        store.saveKeys(phoneKeys)
        store.savePair(PairState(relayUrl, "pid", b64(macKeys.signPub), b64(macKeys.boxPub), 0, 0))
        return PhoneClient(store, RelayClient(), { now })
    }

    private fun macReply(seq: Long, json: String): JsonObject {
        val ct = b64(Crypto.seal(phoneKeys.boxPub, json.toByteArray()))
        val e = Envelope("pid", "mac", seq, now + 600, "n$seq", ct)
        return e.copy(sig = b64(Crypto.sign(macKeys.signSeed, e.canon()))).toJson()
    }

    @Test fun receivedMessageWritesOneKaiRecvLine() {
        queued += macReply(7, """{"type":"reply","text":"secret words","mac_ts":{"recv_ms":5}}""")
        val got = client().poll(1)
        assertEquals(1, got.size)
        val recv = events.filter { it.first == "KaiRecv" }
        assertEquals(1, recv.size)
        assertTrue(Regex("""seq=7 type=reply mac_ts=\{recv_ms=5\} got_ms=\d+""").matches(recv[0].second), recv[0].second)
        assertTrue(events.none { "secret" in it.second }, "message text must not be logged")
    }

    @Test fun missingMacTsIsLoggedAsNone() {
        queued += macReply(3, """{"type":"pong"}""")
        client().poll(1)
        val recv = events.single { it.first == "KaiRecv" }
        assertTrue(Regex("""seq=3 type=pong mac_ts=none got_ms=\d+""").matches(recv.second), recv.second)
    }

    @Test fun sendWritesStartAndDoneLines() {
        val seq = client().command("hello there")
        val send = events.filter { it.first == "KaiSend" }.map { it.second }
        assertEquals(2, send.size)
        assertTrue(Regex("""seq=$seq type=command start_ms=\d+""").matches(send[0]), send[0])
        assertTrue(Regex("""seq=$seq done_ms=\d+ result=ok""").matches(send[1]), send[1])
        assertTrue(events.none { "hello there" in it.second }, "message text must not be logged")
    }
}
