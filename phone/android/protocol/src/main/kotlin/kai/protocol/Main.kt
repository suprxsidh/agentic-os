package kai.protocol

import com.google.gson.JsonObject
import java.io.File
import java.nio.file.Files
import java.nio.file.attribute.PosixFilePermissions
import kotlin.system.exitProcess

/** File store for the CLI stand-in phone. Files mode 0600. State dir: $KAI_PHONE_DIR. */
class FileStore(private val dir: File) : StateStore {
    private fun write(name: String, data: String) {
        dir.mkdirs()
        val f = File(dir, name)
        if (!f.exists()) {
            Files.createFile(f.toPath(), PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")))
        }
        val tmp = File(dir, "$name.tmp")
        if (!tmp.exists()) {
            Files.createFile(tmp.toPath(), PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")))
        }
        tmp.writeText(data)
        Files.move(tmp.toPath(), f.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING, java.nio.file.StandardCopyOption.ATOMIC_MOVE)
    }

    private fun read(name: String): JsonObject? =
        File(dir, name).takeIf { it.exists() }?.let { Protocol.gson.fromJson(it.readText(), JsonObject::class.java) }

    override fun loadKeys(): Keys? = read("keys.json")?.let { Keys(unb64(it["sign"].asString), unb64(it["box"].asString)) }
    override fun saveKeys(keys: Keys) = write("keys.json", Protocol.gson.toJson(
        mapOf("sign" to b64(keys.signSeed), "box" to b64(keys.boxSecret))))

    override fun loadPair(): PairState? = read("pair.json")?.let {
        PairState(it["relay"].asString, it["pair_id"].asString, it["mac_sign"].asString, it["mac_box"].asString,
            it["send_seq"].asLong, it["last_seen"].asLong)
    }

    override fun savePair(pair: PairState) = write("pair.json", Protocol.gson.toJson(mapOf(
        "relay" to pair.relay, "pair_id" to pair.pairId, "mac_sign" to pair.macSign, "mac_box" to pair.macBox,
        "send_seq" to pair.sendSeq, "last_seen" to pair.lastSeen)))

    override fun clear() { File(dir, "keys.json").delete(); File(dir, "pair.json").delete() }
}

private fun opt(args: List<String>, name: String, default: String? = null): String? {
    val i = args.indexOf(name)
    return if (i >= 0 && i + 1 < args.size) args[i + 1] else default
}

fun main(argv: Array<String>) {
    val dir = File(System.getenv("KAI_PHONE_DIR") ?: (System.getProperty("user.home") + "/.config/agentic-os/kotlin_phone"))
    val phone = PhoneClient(FileStore(dir))
    val args = argv.toList()
    try {
        when (args.firstOrNull()) {
            "pair" -> {
                val r = phone.pair(PairPayload.parse(opt(args, "--payload") ?: error("--payload required")))
                println("paired. phone fingerprint: ${r.phoneFingerprint}  mac fingerprint: ${r.macFingerprint}")
            }
            "ping" -> {
                val seq = phone.ping(opt(args, "--text", "ping")!!, opt(args, "--expires", "604800")!!.toLong(),
                    opt(args, "--seq", "0")!!.toLong())
                println("ping sent seq=$seq status=200")
            }
            "wait" -> {
                val got = phone.waitForPong(opt(args, "--timeout", "60")!!.toInt())
                got.forEach { println("received seq=${it.seq} type=${it.type} ack=${it.ack} (signature ok)") }
                if (got.none { it.type == "pong" }) { System.err.println("no pong before timeout"); exitProcess(1) }
            }
            "command" -> {
                val seq = phone.command(opt(args, "--text") ?: error("--text required"))
                println("command sent seq=$seq")
            }
            "wait-reply" -> {
                val got = phone.waitFor("reply", opt(args, "--timeout", "120")!!.toInt())
                got.filter { it.type == "reply" }.forEach { println("reply ack=${it.ack} ok=${it.ok} text=${it.text}") }
                if (got.none { it.type == "reply" }) { System.err.println("no reply before timeout"); exitProcess(1) }
            }
            "fingerprint" -> println(phone.phoneFingerprint())
            // Interop helpers: seal-open with raw keys, for the one-off PyNaCl check.
            "seal" -> println(b64(Crypto.seal(unb64(opt(args, "--pk")!!), (opt(args, "--msg")!!).toByteArray())))
            "open" -> {
                val sk = unb64(opt(args, "--sk")!!)
                println(String(Crypto.sealOpen(sk, Crypto.boxPublic(sk), unb64(opt(args, "--ct")!!))))
            }
            else -> { System.err.println("usage: pair --payload JSON | ping [--text T] [--expires S] [--seq N] | wait [--timeout S] | fingerprint"); exitProcess(2) }
        }
    } catch (e: Exception) {
        System.err.println("error: ${e.message}")
        exitProcess(1)
    }
}
