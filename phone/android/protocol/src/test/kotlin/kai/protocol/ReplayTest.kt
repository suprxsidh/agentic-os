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

/** Plan test 5: PhoneClient refuses replayed, expired and wrongly signed pongs. Fake relay on localhost. */
class ReplayTest {
    private val now = 1_800_000_000L
    private val phoneKeys = Keys.generate()
    private val macKeys = Keys.generate()
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val queued = CopyOnWriteArrayList<JsonObject>()
    private val acks = CopyOnWriteArrayList<JsonObject>()
    private val relayUrl = "http://127.0.0.1:${server.address.port}"

    init {
        server.createContext("/poll") { ex ->
            val arr = JsonArray().also { a -> queued.forEach { a.add(it) } }
            reply(ex, JsonObject().apply { add("messages", arr) })
        }
        server.createContext("/ack") { ex ->
            acks += Protocol.gson.fromJson(ex.requestBody.readBytes().toString(Charsets.UTF_8), JsonObject::class.java)
            reply(ex, JsonObject())
        }
        server.start()
    }

    @AfterTest fun stop() = server.stop(0)

    private fun reply(ex: com.sun.net.httpserver.HttpExchange, o: JsonObject) {
        val b = Protocol.gson.toJson(o).toByteArray()
        ex.sendResponseHeaders(200, b.size.toLong())
        ex.responseBody.use { it.write(b) }
    }

    private fun client(lastSeen: Long): PhoneClient {
        val store = MemoryStore()
        store.saveKeys(phoneKeys)
        store.savePair(PairState(relayUrl, "pid", b64(macKeys.signPub), b64(macKeys.boxPub), 0, lastSeen))
        return PhoneClient(store, RelayClient(), { now })
    }

    /** A pong as the Mac would build it: sealed to the phone, signed by [signer]. */
    private fun pong(seq: Long, expires: Long = now + 600, signer: Keys = macKeys): JsonObject {
        val ct = b64(Crypto.seal(phoneKeys.boxPub, """{"type":"pong","ack":"s$seq"}""".toByteArray()))
        val e = Envelope("pid", "mac", seq, expires, "n$seq", ct)
        return e.copy(sig = b64(Crypto.sign(signer.signSeed, e.canon()))).toJson()
    }

    @Test fun controlFreshPongIsAccepted() {
        queued += pong(4)
        val got = client(3).poll(0)
        assertEquals(listOf(4L), got.map { it.seq })
        assertEquals("pong", got[0].type)
        assertEquals(1, acks.size)
    }

    @Test fun pongWithSeqEqualToLastSeenIsRefused() {
        queued += pong(3)
        val c = client(3)
        assertTrue(c.poll(0).isEmpty())
        assertTrue(acks.isEmpty(), "must not ack a refused message")
    }

    @Test fun pongWithSeqBelowLastSeenIsRefused() {
        queued += pong(2)
        assertTrue(client(3).poll(0).isEmpty())
        assertTrue(acks.isEmpty())
    }

    @Test fun expiredPongIsRefused() {
        queued += pong(4, expires = now - 1)
        assertTrue(client(3).poll(0).isEmpty())
        assertTrue(acks.isEmpty())
    }

    @Test fun pongSignedByWrongKeyIsRefused() {
        queued += pong(4, signer = Keys.generate())
        assertTrue(client(3).poll(0).isEmpty())
        assertTrue(acks.isEmpty())
    }

    @Test fun refusedMessagesDoNotBlockAGoodOneInTheSameBatch() {
        queued += pong(2); queued += pong(5, expires = now - 5); queued += pong(6, signer = Keys.generate()); queued += pong(7)
        val got = client(3).poll(0)
        assertEquals(listOf(7L), got.map { it.seq })
    }

    @Test fun replayingTheSamePongTwiceDeliversOnce() {
        queued += pong(4)
        val c = client(3)
        assertEquals(1, c.poll(0).size)
        assertTrue(c.poll(0).isEmpty(), "same seq again must be refused")
    }
}
