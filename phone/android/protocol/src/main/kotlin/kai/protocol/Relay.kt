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

class PairPayload(val relay: String, val pairId: String, val token: String) {
    companion object {
        fun parse(json: String): PairPayload {
            val o = try { JsonParser.parseString(json.trim()).asJsonObject } catch (e: Exception) {
                throw ProtocolException("pairing text is not valid JSON")
            }
            fun f(k: String) = o[k]?.takeIf { it.isJsonPrimitive }?.asString
                ?: throw ProtocolException("pairing text lacks '$k'")
            return PairPayload(f("relay").trimEnd('/'), f("pair_id"), f("token"))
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
