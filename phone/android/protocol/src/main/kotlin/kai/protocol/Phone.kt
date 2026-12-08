package kai.protocol

import com.google.gson.JsonObject

/**
 * A card the Mac waits on: a WhatsApp message (Send or Cancel), a build plan (Start or Drop) or a finished
 * build (Ready or Not yet). The exact recipient or project, the text, one short id. Only a tap answers it.
 */
data class ConfirmCard(val to: String, val text: String, val id: String, val kind: String = "whatsapp") {
    val yesLabel: String get() = when (kind) { "build_start" -> "Start"; "build_ready" -> "Ready"; "build_command" -> "Approve"; "build_failed" -> "Dismiss"; "build_merge" -> "Merge"; "apk_build" -> "Build"; "apk_install" -> "Install"; "nudge", "nudge_overdue" -> "Done"; else -> "Send" }
    val noLabel: String get() = when (kind) { "build_start" -> "Drop"; "build_ready" -> "Not yet"; "build_command" -> "Deny"; "build_failed" -> "Keep"; "build_merge" -> "Not now"; "apk_build", "apk_install" -> "Skip"; "nudge", "nudge_overdue" -> "Snooze"; else -> "Cancel" }
    /** Third answer, only on a reminder card: "Not needed". Null on every other card. */
    val dropLabel: String? get() = if (kind == "nudge" || kind == "nudge_overdue") "Not needed" else null
    /** build_question and build_info are text only: he answers a question by typing in the box. */
    val hasButtons: Boolean get() = kind != "build_question" && kind != "build_info"
    val title: String get() = when (kind) {
        "build_start" -> "Build plan for $to"
        "build_ready" -> "Build done: $to"
        "build_command" -> "Build wants to run a command: $to"
        "build_failed" -> "Build failed: $to"
        "build_merge" -> "Merge into main: $to"
        "apk_build" -> "Build app on Mac: $to"
        "apk_install" -> "Install on phone: $to"
        "build_question" -> "Build question: $to"
        "build_info" -> "Build update: $to"
        "nudge" -> "Reminder"
        "nudge_overdue" -> "Reminder overdue"
        else -> "WhatsApp to $to"
    }
}

/** The running-work line from the Mac's shared stage file: what stage, which step, minutes so far, minutes left. */
data class RunningLine(val label: String, val stage: String, val step: Int, val steps: Int, val mins: Int, val left: Int?) {
    /** One line for the home screen: "Code, about 3 min left" when 1 or more minutes are left, else the stage name alone. */
    val text: String get() = if (left != null && left >= 1) "$stage, about $left min left" else stage
}

data class Received(val seq: Long, val type: String?, val ack: String?, val message: JsonObject) {
    /** Reply text from the Mac, if this is a reply. */
    val text: String? get() = message["text"]?.takeIf { it.isJsonPrimitive }?.asString
    /** Short line to speak aloud, if the Mac sent one. */
    val say: String? get() = message["say"]?.takeIf { it.isJsonPrimitive }?.asString
    /** Phrase to say aloud (at most 12 words, built from tool results). Empty means tone only. Null from an old Mac. */
    val spoken: String? get() = message["spoken"]?.takeIf { it.isJsonPrimitive }?.asString
    /** True when the Mac says the action was simple and finished cleanly: play a tone, do not speak. Old Macs omit it. */
    val quiet: Boolean get() = message["quiet"]?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
    /** The card on a reply, or null. Kind is whatsapp, build_start or build_ready; to, text and id are non-empty. */
    val card: ConfirmCard? get() {
        val c = message["confirm"]?.takeIf { it.isJsonObject }?.asJsonObject ?: return null
        fun f(k: String) = c[k]?.takeIf { it.isJsonPrimitive }?.asString ?: ""
        if (f("kind") !in CARD_KINDS || f("to").isEmpty() || f("text").isEmpty() || f("id").isEmpty()) return null
        return ConfirmCard(f("to"), f("text"), f("id"), f("kind"))
    }
    /** The running line on a "progress" message, or null when no job runs, the message is another type or a field is bad. */
    val running: RunningLine? get() {
        if (type != "progress") return null
        fun p(k: String) = message[k]?.takeIf { it.isJsonPrimitive }?.asJsonPrimitive
        if (p("running")?.takeIf { it.isBoolean }?.asBoolean != true) return null
        val stage = p("stage")?.takeIf { it.isString }?.asString?.takeIf { it.isNotBlank() } ?: return null
        fun n(k: String) = p(k)?.takeIf { it.isNumber }?.asInt
        return RunningLine(p("label")?.takeIf { it.isString }?.asString ?: "", stage,
            n("step") ?: 0, n("steps") ?: 0, (n("mins") ?: 0).coerceAtLeast(0), n("left")?.coerceAtLeast(0))
    }
    /** Seconds the Mac has been idle, on a pong. Null from an old Mac. */
    val idleSeconds: Long? get() = message["idle_s"]?.takeIf { it.isJsonPrimitive }?.asLong
    /** True on a pong while the Mac is in listen-only voice test mode. False from an old Mac or when off. */
    val listenOnly: Boolean get() = message["listen_only"]?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isBoolean }?.asBoolean == true
    /** Mac stage times on a reply: recv_ms, hands_start_ms, reply_ms (epoch ms). Empty from an old Mac. */
    val macTs: Map<String, Long> get() {
        val o = message["mac_ts"]?.takeIf { it.isJsonObject }?.asJsonObject ?: return emptyMap()
        val out = mutableMapOf<String, Long>()
        for ((k, v) in o.entrySet()) if (v.isJsonPrimitive && v.asJsonPrimitive.isNumber) out[k] = v.asLong
        return out
    }
    val ok: Boolean get() = message["ok"]?.takeIf { it.isJsonPrimitive }?.asBoolean ?: true
}
private val CARD_KINDS = setOf("whatsapp", "build_start", "build_ready", "build_command", "build_question", "build_info",
    "build_failed", "build_merge", "apk_build", "apk_install", "nudge", "nudge_overdue")
data class PairResult(val phoneFingerprint: String, val macFingerprint: String)

/**
 * The phone side of the protocol. Mirrors scripts/fake_phone.py.
 * `now` is seconds since the epoch; tests may replace it.
 */
class PhoneClient(
    private val store: StateStore,
    private val relay: RelayClient = RelayClient(),
    private val now: () -> Long = { System.currentTimeMillis() / 1000 },
) {
    fun keys(): Keys = store.loadKeys()
        ?: if (store.loadPair() != null) throw ProtocolException("keys missing for an existing pair; pair again")
        else Keys.generate().also { store.saveKeys(it) }

    fun macFingerprint(): String? = store.loadPair()?.let { Protocol.fingerprint(it.macSign, it.macBox) }

    fun phoneFingerprint(): String {
        val k = keys()
        return Protocol.fingerprint(b64(k.signPub), b64(k.boxPub))
    }

    fun pair(payload: PairPayload): PairResult {
        val k = keys()
        val sign = b64(k.signPub)
        val box = b64(k.boxPub)
        val body = JsonObject().apply {
            addProperty("pair_id", payload.pairId); addProperty("token", payload.token)
            addProperty("phone_sign", sign); addProperty("phone_box", box)
            addProperty("sig", Protocol.pairFinishSig(k, payload.pairId, payload.token))
        }
        val mac = relay.post(payload.relay, "/pair/finish", body)
        val macSign = mac["mac_sign"].asString
        val macBox = mac["mac_box"].asString
        // The QR is scanned in person; the relay is not trusted. Its Mac keys must equal the QR's.
        if (payload.macSign == null || payload.macBox == null)
            throw ProtocolException("pairing code lacks the Mac keys")
        if (macSign != payload.macSign || macBox != payload.macBox)
            throw ProtocolException("relay returned different Mac keys than the pairing code; not paired")
        store.savePair(PairState(payload.relay, payload.pairId, macSign, macBox, 0, 0))
        return PairResult(Protocol.fingerprint(sign, box), Protocol.fingerprint(macSign, macBox))
    }

    fun isPaired() = store.loadPair() != null

    /** Flush pooled connections that may have died while the app was in the background. */
    fun dropIdleConnections() = relay.dropIdleConnections()

    /** Sends a ping. `forceSeq` > 0 overrides the counter (tests only). Returns the seq used. */
    fun ping(text: String = "ping", expiresIn: Long = 7 * 86400, forceSeq: Long = 0): Long =
        send(mapOf("type" to "ping", "text" to text), expiresIn, forceSeq)

    /** Tells the Mac the mic just opened, so it reads what plays once while he talks. No reply. Short expiry:
     *  a ping that waits on the relay is useless once he has finished speaking. */
    fun listening(expiresIn: Long = 30): Long = send(mapOf("type" to "listening"), expiresIn)

    /** Sends typed text to Kai hands on the Mac. The reply comes back as type "reply" with the same ack. */
    fun command(text: String, expiresIn: Long = 7 * 86400, alts: List<String> = emptyList(), phoneTs: Map<String, Long> = emptyMap()): Long {
        val t = text.trim()
        if (t.isEmpty() || t.length > MAX_COMMAND_CHARS) throw ProtocolException("command must be 1-$MAX_COMMAND_CHARS characters")
        // Other speech to text hearings; the text above stays the top guess. An old Mac ignores the field.
        val a = alts.map { it.trim().take(MAX_COMMAND_CHARS) }.filter { it.isNotEmpty() && it != t }.distinct().take(5)
        val msg = mutableMapOf<String, Any?>("type" to "command", "text" to t)
        if (a.isNotEmpty()) msg["alts"] = a
        // Optional stage times (epoch ms), for latency logs. The Mac keeps 8 keys of 24 chars or fewer, so the phone does too.
        val ts = phoneTs.filter { it.key.isNotEmpty() && it.key.length <= 24 && it.value > 0 }.entries.take(8).associate { it.key to it.value }
        if (ts.isNotEmpty()) msg["phone_ts"] = ts
        return send(msg, expiresIn)
    }

    /** The tap on a card's Send (yes) or Cancel (no). The Mac sends only when tap is true and the id is the saved
     *  message's. Short expiry: a tap that waits on the relay must not run later. Returns the seq. */
    fun confirm(cardId: String, yes: Boolean, expiresIn: Long = 120): Long =
        send(mapOf("type" to "confirm", "tap" to true, "id" to cardId, "answer" to if (yes) "yes" else "no"), expiresIn)

    /** The third answer on a reminder card ("Not needed"). The Mac accepts "drop" only for a reminder card id. */
    fun confirmDrop(cardId: String, expiresIn: Long = 120): Long =
        send(mapOf("type" to "confirm", "tap" to true, "id" to cardId, "answer" to "drop"), expiresIn)

    /** Sends any signed message (Sessions tab shapes). Returns the seq; the Mac echoes it as `ack`. */
    fun sendMessage(message: Map<String, Any?>, expiresIn: Long): Long = send(message, expiresIn)

    private fun send(message: Map<String, Any?>, expiresIn: Long, forceSeq: Long = 0): Long {
        val pair = store.updatePair { it.copy(sendSeq = if (forceSeq > 0) forceSeq else it.sendSeq + 1) }
        val seq = pair.sendSeq
        val env = Protocol.buildEnvelope(keys(), pair, seq, message, now() + expiresIn)
        val type = message["type"]?.toString() ?: "none"
        RelayClient.event("KaiSend", "seq=$seq type=$type start_ms=${System.currentTimeMillis()}")
        var result = "fail"
        try {
            relay.post(pair.relay, "/send", env.toJson())
            result = if (relay.lastResult == "duplicate_ok") "duplicate_ok" else "ok"
        } finally {
            RelayClient.event("KaiSend", "seq=$seq done_ms=${System.currentTimeMillis()} result=$result")
        }
        return seq
    }

    companion object { const val MAX_COMMAND_CHARS = 500 }

    /**
     * One long poll. Verifies, decrypts, advances last_seen and acks.
     * A bad or replayed envelope is skipped, never delivered.
     */
    fun poll(waitSeconds: Int = 25): List<Received> {
        var pair = store.loadPair() ?: throw ProtocolException("not paired")
        val k = keys()
        val ts = now()
        val data = relay.get(pair.relay, "/poll", mapOf(
            "pair" to pair.pairId, "from" to "phone", "after" to pair.lastSeen.toString(),
            "ts" to ts.toString(), "wait" to waitSeconds.toString(),
            "sig" to Protocol.signLabel(k, "poll", pair.pairId, "phone", pair.lastSeen, ts),
        ))
        val out = mutableListOf<Received>()
        for (el in data["messages"].asJsonArray) {
            val env = try { Envelope.fromJson(el.asJsonObject) } catch (e: Exception) { continue }
            if (env.seq <= pair.lastSeen) continue
            if (env.expires < now()) continue
            val msg = try { Protocol.openEnvelope(k, pair, env) } catch (e: ProtocolException) { continue }
            val gotMs = System.currentTimeMillis()
            val macTsText = Received(env.seq, null, null, msg).macTs.takeIf { it.isNotEmpty() }?.toString()
                ?: msg["ts"]?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isNumber }?.asLong?.toString() ?: "none"
            RelayClient.event("KaiRecv", "seq=${env.seq} type=${msg["type"]?.takeIf { it.isJsonPrimitive }?.asString} mac_ts=$macTsText got_ms=$gotMs")
            pair = store.updatePair { it.copy(lastSeen = maxOf(it.lastSeen, env.seq)) }
            try { ack(pair, k) } catch (e: Exception) { /* relay keeps it; after=lastSeen skips it next poll */ }
            out += Received(env.seq, msg["type"]?.takeIf { it.isJsonPrimitive }?.asString,
                msg["ack"]?.takeIf { it.isJsonPrimitive }?.asString, msg)
        }
        return out
    }

    private fun ack(pair: PairState, k: Keys) {
        val ts = now()
        relay.post(pair.relay, "/ack", JsonObject().apply {
            addProperty("pair_id", pair.pairId); addProperty("from", "phone")
            addProperty("upto", pair.lastSeen); addProperty("ts", ts)
            addProperty("sig", Protocol.signLabel(k, "ack", pair.pairId, "phone", pair.lastSeen, ts))
        })
    }

    /** Polls until a pong arrives or the timeout ends. Returns everything received. */
    fun waitForPong(timeoutSeconds: Int): List<Received> = waitFor("pong", timeoutSeconds)

    /** Polls until a message of [type] arrives or the timeout ends. Returns everything received. */
    fun waitFor(type: String, timeoutSeconds: Int): List<Received> {
        val deadline = now() + timeoutSeconds
        val all = mutableListOf<Received>()
        while (now() < deadline) {
            val got = poll(minOf(25L, deadline - now() + 1).toInt())
            all += got
            if (got.any { it.type == type }) return all
        }
        return all
    }
}
