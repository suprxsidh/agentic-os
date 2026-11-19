package kai.protocol

import com.google.gson.Gson
import com.google.gson.GsonBuilder
import com.google.gson.JsonObject
import com.google.gson.JsonParser

/** Secret keys. Raw 32-byte values, same as PyNaCl SigningKey / PrivateKey bytes. */
class Keys(val signSeed: ByteArray, val boxSecret: ByteArray) {
    val signPub: ByteArray get() = Crypto.signPublic(signSeed)
    val boxPub: ByteArray get() = Crypto.boxPublic(boxSecret)

    companion object {
        fun generate() = Keys(Crypto.newSignSeed(), Crypto.newBoxSecret())
    }
}

data class PairState(
    val relay: String,
    val pairId: String,
    val macSign: String,
    val macBox: String,
    val sendSeq: Long = 0,
    val lastSeen: Long = 0,
)

/** Where keys and counters live. The app wraps keys with Android Keystore; the CLI uses files. */
interface StateStore {
    fun loadKeys(): Keys?
    fun saveKeys(keys: Keys)
    fun loadPair(): PairState?
    fun savePair(pair: PairState)
    fun clear()

    /** Read, change and save the pair in one step, so a ping and a poll never undo each other. */
    fun updatePair(change: (PairState) -> PairState): PairState = synchronized(this) {
        val pair = loadPair() ?: throw ProtocolException("not paired")
        change(pair).also { savePair(it) }
    }
}

/** Write a file through a temp file and a rename, so a crash never leaves half a file. */
fun writeAtomic(f: java.io.File, bytes: ByteArray) {
    f.parentFile?.mkdirs()
    val tmp = java.io.File(f.parentFile, f.name + ".tmp")
    tmp.writeBytes(bytes)
    if (!tmp.renameTo(f)) { f.delete(); check(tmp.renameTo(f)) { "cannot replace ${f.name}" } }
}

/** In-memory store, for tests. */
class MemoryStore : StateStore {
    private var keys: Keys? = null
    private var pair: PairState? = null
    override fun loadKeys() = keys
    override fun saveKeys(keys: Keys) { this.keys = keys }
    override fun loadPair() = pair
    override fun savePair(pair: PairState) { this.pair = pair }
    override fun clear() { keys = null; pair = null }
}

class ProtocolException(msg: String) : Exception(msg)

data class Envelope(
    val pairId: String,
    val from: String,
    val seq: Long,
    val expires: Long,
    val nonce: String,
    val ciphertext: String,
    val sig: String = "",
) {
    /** "pair_id|from|seq|expires|nonce|ciphertext" */
    fun canon(): ByteArray =
        listOf(pairId, from, seq, expires, nonce, ciphertext).joinToString("|").toByteArray(Charsets.UTF_8)

    fun toJson(): JsonObject = JsonObject().apply {
        addProperty("pair_id", pairId); addProperty("from", from); addProperty("seq", seq)
        addProperty("expires", expires); addProperty("nonce", nonce)
        addProperty("ciphertext", ciphertext); addProperty("sig", sig)
    }

    companion object {
        fun fromJson(o: JsonObject) = Envelope(
            o["pair_id"].asString, o["from"].asString, o["seq"].asLong, o["expires"].asLong,
            o["nonce"].asString, o["ciphertext"].asString, o["sig"].asString,
        )
    }
}

object Protocol {
    val gson: Gson = GsonBuilder().disableHtmlEscaping().create()

    /** 20 hex chars of sha256(sign_pk || box_pk), in 5 groups of 4 joined by "-". */
    fun fingerprint(signPk: String, boxPk: String): String {
        val h = Crypto.sha256(unb64(signPk) + unb64(boxPk)).joinToString("") { "%02x".format(it) }.take(20)
        return h.chunked(4).joinToString("-")
    }

    /** Signature string: label|part|part... signed as UTF-8, returns base64. */
    fun signLabel(keys: Keys, label: String, vararg parts: Any): String =
        b64(Crypto.sign(keys.signSeed, (listOf<Any>(label) + parts).joinToString("|").toByteArray(Charsets.UTF_8)))

    fun pairFinishSig(keys: Keys, pairId: String, token: String): String =
        signLabel(keys, "pair-finish", pairId, b64(keys.signPub), b64(keys.boxPub), token)

    fun buildEnvelope(
        keys: Keys, pair: PairState, seq: Long, message: Map<String, Any?>, expiresAt: Long, nonce: String? = null,
    ): Envelope {
        val plain = gson.toJson(message).toByteArray(Charsets.UTF_8)
        val ct = b64(Crypto.seal(unb64(pair.macBox), plain))
        val n = nonce ?: Crypto.randomBytes(12).joinToString("") { "%02x".format(it) }
        val e = Envelope(pair.pairId, "phone", seq, expiresAt, n, ct)
        return e.copy(sig = b64(Crypto.sign(keys.signSeed, e.canon())))
    }

    fun verifyEnvelope(pair: PairState, e: Envelope): Boolean = try {
        e.from == "mac" && e.pairId == pair.pairId &&
            Crypto.verify(unb64(pair.macSign), e.canon(), unb64(e.sig))
    } catch (ex: Exception) {
        false
    }

    /** Verify then decrypt. Throws ProtocolException on a bad signature or box. */
    fun openEnvelope(keys: Keys, pair: PairState, e: Envelope): JsonObject {
        if (!verifyEnvelope(pair, e)) throw ProtocolException("bad signature")
        val plain = try {
            Crypto.sealOpen(keys.boxSecret, keys.boxPub, unb64(e.ciphertext))
        } catch (ex: CryptoException) {
            throw ProtocolException("cannot decrypt")
        }
        return try {
            JsonParser.parseString(String(plain, Charsets.UTF_8)).asJsonObject
        } catch (ex: Exception) {
            throw ProtocolException("bad payload")
        }
    }
}
