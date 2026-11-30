package kai.protocol

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import okhttp3.ConnectionPool
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

class RelayException(val status: Int, msg: String) : Exception("relay $status: $msg")

class PairPayload(val relay: String, val pairId: String, val token: String,
                  val macSign: String? = null, val macBox: String? = null) {
    companion object {
        fun parse(json: String): PairPayload {
            val o = try { JsonParser.parseString(json.trim()).asJsonObject } catch (e: Exception) {
                throw ProtocolException("pairing text is not valid JSON")
            }
            fun f(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
                ?: throw ProtocolException("pairing text lacks '$k'")
            fun g(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
            val relay = f("relay").trimEnd('/')
            if (!isAllowedRelay(relay)) throw ProtocolException("relay must be https (got $relay)")
            return PairPayload(relay, f("pair_id"), f("token"), g("sign"), g("box"))
        }

        /** https anywhere; plain http only to this machine (local test relay). */
        fun isAllowedRelay(url: String): Boolean {
            val u = try { java.net.URI(url) } catch (e: Exception) { return false }
            return when (u.scheme) {
                "https" -> !u.host.isNullOrEmpty()
                "http" -> u.host in setOf("localhost", "127.0.0.1", "10.0.2.2")
                else -> false
            }
        }
    }
}

/** One line to logcat (tag KaiLatency) on Android; stdout elsewhere. Reflection keeps this module pure JVM. */
fun defaultLatencyLog(line: String) {
    try {
        Class.forName("android.util.Log").getMethod("i", String::class.java, String::class.java)
            .invoke(null, "KaiLatency", line)
    } catch (e: Throwable) {
        println("KaiLatency $line")
    }
}

/** Thin HTTP layer over the relay. Blocking; call off the main thread. */
class RelayClient(
    private val http: OkHttpClient = OkHttpClient.Builder()
        .callTimeout(40, TimeUnit.SECONDS).readTimeout(40, TimeUnit.SECONDS)
        .pingInterval(10, TimeUnit.SECONDS).build(),
    private val latencyLog: (String) -> Unit = ::defaultLatencyLog,
) {
    private val json = "application/json".toMediaType()

    /** Result of the last post attempt: ok, duplicate_ok or an error type. For the file log. */
    @Volatile var lastResult: String = ""
        private set

    companion object {
        /** The app sets this to copy every latency line to its file log. Null in tests and on the JVM. */
        @Volatile var extraLatencySink: ((String) -> Unit)? = null

        /** Tagged events (KaiRecv, KaiSend) for the app's file log: (tag, text). Never carries message text. */
        @Volatile var eventSink: ((String, String) -> Unit)? = null

        internal fun event(tag: String, text: String) {
            try { eventSink?.invoke(tag, text) } catch (e: Throwable) { /* dropped */ }
        }
    }

    private fun exec(req: Request, client: OkHttpClient = http): JsonObject = client.newCall(req).execute().use { r ->
        val body = r.body?.string() ?: ""
        if (!r.isSuccessful) throw RelayException(r.code, body)
        if (body.isBlank()) JsonObject() else JsonParser.parseString(body).asJsonObject
    }

    /** Runs one post attempt and logs: path, duration ms, attempt number, ok or error type. */
    private fun timed(path: String, attempt: Int, req: Request, client: OkHttpClient): JsonObject {
        val t0 = System.nanoTime()
        fun line(result: String) {
            val s = "post path=$path ms=${(System.nanoTime() - t0) / 1_000_000} attempt=$attempt result=$result"
            lastResult = result
            latencyLog(s)
            try { extraLatencySink?.invoke(s) } catch (e: Throwable) { /* a bad sink never breaks a post */ }
        }
        try {
            val out = exec(req, client)
            line("ok")
            return out
        } catch (e: RelayException) {
            if (attempt == 2 && e.status == 409) {
                // Attempt 1 reached the relay before it timed out: the message is stored.
                line("duplicate_ok")
                return JsonObject().apply { addProperty("ok", true) }
            }
            line(e.javaClass.simpleName)
            throw e
        } catch (e: Exception) {
            line(e.javaClass.simpleName)
            throw e
        }
    }

    /** First attempt waits 4 s. A dead pooled connection (radio slept, idle) fails there. The old pool is
     *  flushed and the retry runs on a fresh ConnectionPool (evictAll skips the HTTP/2 connection the long
     *  poll holds), waiting 12 s. The same envelope goes again; the Mac drops a repeat by seq. */
    fun post(relay: String, path: String, body: JsonObject): JsonObject {
        val req = Request.Builder().url(relay + path).post(Protocol.gson.toJson(body).toRequestBody(json)).build()
        val quick = http.newBuilder().callTimeout(4, TimeUnit.SECONDS).readTimeout(4, TimeUnit.SECONDS).build()
        return try {
            timed(path, 1, req, quick)
        } catch (e: java.io.IOException) {
            http.connectionPool.evictAll()
            val fresh = http.newBuilder().connectionPool(ConnectionPool())
                .callTimeout(12, TimeUnit.SECONDS).readTimeout(12, TimeUnit.SECONDS).build()
            try {
                timed(path, 2, req, fresh)
            } finally {
                fresh.connectionPool.evictAll()   // the retry pool is private: close its sockets
            }
        }
    }

    /** Call when the app returns to the screen: a pooled connection may have died while it slept. */
    fun dropIdleConnections() = http.connectionPool.evictAll()

    fun get(relay: String, path: String, params: Map<String, String>): JsonObject {
        val b = (relay + path).toHttpUrl().newBuilder()
        params.forEach { (k, v) -> b.addQueryParameter(k, v) }
        val req = Request.Builder().url(b.build()).get().build()
        return try {
            exec(req)   // first try keeps the client's own timeouts (40 s for a long poll)
        } catch (e: java.io.IOException) {
            // A dead pooled socket: drop the pool and retry once on a fresh pool, same timeouts.
            http.connectionPool.evictAll()
            val fresh = http.newBuilder().connectionPool(ConnectionPool()).build()
            try {
                exec(req, fresh)
            } finally {
                fresh.connectionPool.evictAll()
            }
        }
    }
}
