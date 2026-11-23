package kai.protocol

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

/** Plan test 6: command() builds a signed, sealed envelope of type command; a reply shows its text. Fake relay on localhost. */
class CommandTest {
    private val now = 1_800_000_000L
    private val phoneKeys = Keys.generate()
    private val macKeys = Keys.generate()
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val sent = CopyOnWriteArrayList<JsonObject>()
    private val queued = CopyOnWriteArrayList<JsonObject>()
    private val relayUrl = "http://127.0.0.1:${server.address.port}"

    init {
        server.createContext("/send") { ex ->
            sent += Protocol.gson.fromJson(ex.requestBody.readBytes().toString(Charsets.UTF_8), JsonObject::class.java)
            reply(ex, JsonObject())
        }
        server.createContext("/poll") { ex ->
            val arr = JsonArray().also { a -> queued.forEach { a.add(it) } }
            reply(ex, JsonObject().apply { add("messages", arr) })
        }
        server.createContext("/ack") { ex -> ex.requestBody.readBytes(); reply(ex, JsonObject()) }
        server.start()
    }

    @AfterTest fun stop() = server.stop(0)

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

    @Test fun commandSendsSealedSignedEnvelopeOfTypeCommand() {
        val seq = client().command("volume 30")
        assertEquals(1, sent.size)
        val env = Envelope.fromJson(sent[0])
        assertEquals(seq, env.seq)
        assertEquals("phone", env.from)
        assertEquals("pid", env.pairId)
        assertTrue(env.expires > now)
        assertTrue(Crypto.verify(phoneKeys.signPub, env.canon(), unb64(env.sig)), "signature must verify")
        assertTrue(!Crypto.verify(macKeys.signPub, env.canon(), unb64(env.sig)), "must not verify under another key")
        assertTrue("volume 30" !in sent[0].toString(), "plain text must not travel in the clear")
        val plain = Crypto.sealOpen(macKeys.boxSecret, macKeys.boxPub, unb64(env.ciphertext))
        val msg = Protocol.gson.fromJson(String(plain, Charsets.UTF_8), JsonObject::class.java)
        assertEquals("command", msg["type"].asString)
        assertEquals("volume 30", msg["text"].asString)
    }

    @Test fun commandCarriesPhoneTsAndReplyExposesMacTs() {
        client().command("hi", phoneTs = mapOf("speech_end_ms" to 1000L, "send_ms" to 1500L, "" to 5L, "x".repeat(25) to 6L))
        val env = Envelope.fromJson(sent[0])
        val msg = Protocol.gson.fromJson(String(Crypto.sealOpen(macKeys.boxSecret, macKeys.boxPub, unb64(env.ciphertext)), Charsets.UTF_8), JsonObject::class.java)
        val ts = msg["phone_ts"].asJsonObject
        assertEquals(setOf("speech_end_ms", "send_ms"), ts.keySet())
        assertEquals(1500L, ts["send_ms"].asLong)
        queued += macReply(1, """{"type":"reply","ack":"1","text":"ok","mac_ts":{"recv_ms":10,"hands_start_ms":20,"reply_ms":30}}""")
        val r = client().poll(0).single()
        assertEquals(mapOf("recv_ms" to 10L, "hands_start_ms" to 20L, "reply_ms" to 30L), r.macTs)
    }

    @Test fun eachCommandGetsAHigherSeq() {
        val c = client()
        val a = c.command("one"); val b = c.command("two")
        assertTrue(b > a)
    }

    @Test fun emptyOrBlankTextIsRefused() {
        val c = client()
        assertFailsWith<ProtocolException> { c.command("") }
        assertFailsWith<ProtocolException> { c.command("   ") }
        assertTrue(sent.isEmpty(), "nothing may reach the relay")
    }

    @Test fun textOver500CharsIsRefusedAnd500IsAllowed() {
        val c = client()
        assertFailsWith<ProtocolException> { c.command("x".repeat(501)) }
        assertTrue(sent.isEmpty())
        c.command("x".repeat(500))
        assertEquals(1, sent.size)
    }

    @Test fun replyEnvelopeExposesTextAndOk() {
        queued += macReply(1, """{"type":"reply","ack":"5","ok":false,"text":"Needs a tap on the phone."}""")
        queued += macReply(2, """{"type":"reply","ack":"6","ok":true,"text":"Volume set to 30."}""")
        val got = client().poll(0)
        assertEquals(2, got.size)
        assertEquals("reply", got[0].type)
        assertEquals("Needs a tap on the phone.", got[0].text)
        assertEquals(false, got[0].ok)
        assertEquals("Volume set to 30.", got[1].text)
        assertEquals(true, got[1].ok)
    }

    @Test fun nonReplyMessageHasNoText() {
        queued += macReply(1, """{"type":"pong","ack":"5"}""")
        val got = client().poll(0)
        assertEquals(null, got[0].text)
    }
}
