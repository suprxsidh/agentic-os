package kai.protocol

import com.google.gson.JsonObject
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Fixes from the 2026-11-19 security review: pairing trust, https, atomic state, ack failure. */
class ReviewFixesTest {
    private val mac = Keys.generate()
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val url = "http://127.0.0.1:${server.address.port}"
    @Volatile private var relayMacSign = b64(mac.signPub)
    @Volatile private var ackStatus = 200

    init {
        server.createContext("/pair/finish") { ex ->
            reply(ex, 200, JsonObject().apply { addProperty("mac_sign", relayMacSign); addProperty("mac_box", b64(mac.boxPub)) })
        }
        server.createContext("/ack") { ex -> ex.requestBody.readBytes(); reply(ex, ackStatus, JsonObject()) }
        server.createContext("/poll") { ex ->
            val ct = b64(Crypto.seal(phoneBox, """{"type":"pong"}""".toByteArray()))
            val e = Envelope("pid", "mac", 5, 4_000_000_000, "n5", ct)
            val env = e.copy(sig = b64(Crypto.sign(mac.signSeed, e.canon()))).toJson()
            reply(ex, 200, JsonObject().apply { add("messages", com.google.gson.JsonArray().also { it.add(env) }) })
        }
        server.start()
    }
    @Volatile private var phoneBox = ByteArray(32)

    @AfterTest fun stop() = server.stop(0)

    private fun reply(ex: com.sun.net.httpserver.HttpExchange, code: Int, o: JsonObject) {
        val b = Protocol.gson.toJson(o).toByteArray()
        ex.sendResponseHeaders(code, b.size.toLong()); ex.responseBody.use { it.write(b) }
    }

    private fun payload(sign: String? = b64(mac.signPub)) = PairPayload(url, "pid", "tok", sign, b64(mac.boxPub))

    @Test fun pairSucceedsWhenRelayKeysMatchQr() {
        val store = MemoryStore()
        val r = PhoneClient(store).pair(payload())
        assertEquals(Protocol.fingerprint(b64(mac.signPub), b64(mac.boxPub)), r.macFingerprint)
        assertEquals(r.macFingerprint, PhoneClient(store).macFingerprint())  // saved for the Home screen
    }

    @Test fun pairRefusedWhenRelaySwapsMacKey() {
        relayMacSign = b64(Keys.generate().signPub)  // a lying relay
        val store = MemoryStore()
        assertFailsWith<ProtocolException> { PhoneClient(store).pair(payload()) }
        assertNull(store.loadPair())  // nothing trusted
    }

    @Test fun pairRefusedWhenQrLacksMacKeys() {
        val store = MemoryStore()
        assertFailsWith<ProtocolException> { PhoneClient(store).pair(payload(sign = null)) }
        assertNull(store.loadPair())
    }

    @Test fun relayUrlRules() {
        assertTrue(PairPayload.isAllowedRelay("https://agentic-phone-relay.example.workers.dev"))
        assertTrue(PairPayload.isAllowedRelay("http://127.0.0.1:8787"))
        assertTrue(PairPayload.isAllowedRelay("http://localhost:8787"))
        assertFalse(PairPayload.isAllowedRelay("http://evil.example"))
        assertFalse(PairPayload.isAllowedRelay("ftp://x"))
        assertFalse(PairPayload.isAllowedRelay("https://"))
        assertFailsWith<ProtocolException> {
            PairPayload.parse("""{"relay":"http://evil.example","pair_id":"p","token":"t"}""")
        }
    }

    @Test fun pingsAndPollsNeverUndoEachOther() {
        val store = MemoryStore()
        store.saveKeys(Keys.generate())
        store.savePair(PairState(url, "pid", "s", "b", 0, 0))
        val start = CountDownLatch(1)
        val a = thread { start.await(); repeat(500) { store.updatePair { it.copy(sendSeq = it.sendSeq + 1) } } }
        val b = thread { start.await(); repeat(500) { i -> store.updatePair { it.copy(lastSeen = maxOf(it.lastSeen, i.toLong() + 1)) } } }
        start.countDown(); a.join(); b.join()
        val p = store.loadPair()!!
        assertEquals(500, p.sendSeq)   // no lost increment
        assertEquals(500, p.lastSeen)  // never rolled back
    }

    @Test fun ackFailureStillDeliversAndKeepsLastSeen() {
        val phone = Keys.generate(); phoneBox = phone.boxPub
        ackStatus = 500
        val store = MemoryStore()
        store.saveKeys(phone)
        store.savePair(PairState(url, "pid", b64(mac.signPub), b64(mac.boxPub), 0, 4))
        val got = PhoneClient(store).poll(0)
        assertEquals(listOf(5L), got.map { it.seq })
        assertEquals(5, store.loadPair()!!.lastSeen)
    }

    @Test fun missingKeysWithExistingPairIsAnErrorNotNewKeys() {
        val store = MemoryStore()
        store.savePair(PairState(url, "pid", "s", "b", 0, 0))
        assertFailsWith<ProtocolException> { PhoneClient(store).keys() }
        assertNull(store.loadKeys())
    }

    @Test fun writeAtomicReplacesFile() {
        val dir = kotlin.io.path.createTempDirectory().toFile()
        val f = java.io.File(dir, "pair.json")
        writeAtomic(f, "one".toByteArray()); writeAtomic(f, "two".toByteArray())
        assertEquals("two", f.readText())
        assertFalse(java.io.File(dir, "pair.json.tmp").exists())
    }
}
