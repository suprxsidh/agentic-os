package kai.protocol

import com.google.gson.JsonObject
import com.google.gson.JsonParser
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

/** Thin HTTP layer over the relay. Blocking; call off the main thread. */
class RelayClient(
    private val http: OkHttpClient = OkHttpClient.Builder()
        .callTimeout(40, TimeUnit.SECONDS).readTimeout(40, TimeUnit.SECONDS).build(),
) {
    private val json = "application/json".toMediaType()

    private fun exec(req: Request): JsonObject = http.newCall(req).execute().use { r ->
        val body = r.body?.string() ?: ""
        if (!r.isSuccessful) throw RelayException(r.code, body)
        if (body.isBlank()) JsonObject() else JsonParser.parseString(body).asJsonObject
    }

    fun post(relay: String, path: String, body: JsonObject): JsonObject =
        exec(Request.Builder().url(relay + path).post(Protocol.gson.toJson(body).toRequestBody(json)).build())

    fun get(relay: String, path: String, params: Map<String, String>): JsonObject {
        val b = (relay + path).toHttpUrl().newBuilder()
        params.forEach { (k, v) -> b.addQueryParameter(k, v) }
        return exec(Request.Builder().url(b.build()).get().build())
    }
}
