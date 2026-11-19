package kai.protocol

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Plan tests 1, 2, 3: values made by PyNaCl (scripts/gen_phone_vectors.py) must work in Kotlin. */
class InteropVectorsTest {
    private val v: JsonObject = JsonParser.parseString(
        javaClass.getResourceAsStream("/vectors.json")!!.readBytes().toString(Charsets.UTF_8)
    ).asJsonObject
    private fun s(k: String) = v[k].asString
    private fun bytes(k: String) = unb64(s(k))
    private fun env(): Envelope = Envelope.fromJson(v["envelope"].asJsonObject)
    private fun flip(b: ByteArray, i: Int) = b.copyOf().also { it[i] = (it[i].toInt() xor 1).toByte() }

    private val keys get() = Keys(bytes("sign_seed"), bytes("box_secret"))
    // "Mac" in the envelope is the same keypair; fine for these checks.
    private val pair get() = PairState("http://x", "pid1", s("sign_pk"), s("box_pk"))

    // ---- item 1 ----
    @Test fun derivedPublicKeysMatchPython() {
        assertContentEquals(bytes("sign_pk"), Crypto.signPublic(bytes("sign_seed")))
        assertContentEquals(bytes("box_pk"), Crypto.boxPublic(bytes("box_secret")))
    }

    @Test fun opensPythonSealedBox() {
        val plain = Crypto.sealOpen(bytes("box_secret"), bytes("box_pk"), bytes("sealed"))
        assertEquals(s("plaintext"), String(plain, Charsets.UTF_8))
    }

    @Test fun verifiesPythonSignature() {
        assertTrue(Crypto.verify(bytes("sign_pk"), s("sig_message").toByteArray(), bytes("signature")))
    }

    @Test fun kotlinSignatureEqualsPythonSignature() {
        // Ed25519 is deterministic, so the bytes must be identical.
        assertContentEquals(bytes("signature"), Crypto.sign(bytes("sign_seed"), s("sig_message").toByteArray()))
    }

    @Test fun opensPythonEnvelopeEndToEnd() {
        val msg = Protocol.openEnvelope(keys, pair, env())
        assertEquals("pong", msg["type"].asString)
        assertEquals("vector", msg["ack"].asString)
    }

    @Test fun envelopeCanonMatchesPythonSignedBytes() {
        assertTrue(Protocol.verifyEnvelope(pair, env()))
    }

    // ---- item 3 ----
    @Test fun fingerprintMatchesPython() {
        assertEquals(s("fingerprint"), Protocol.fingerprint(s("sign_pk"), s("box_pk")))
    }

    // ---- item 2 ----
    @Test fun everyFlippedCiphertextByteFailsToOpen() {
        val sealed = bytes("sealed")
        for (i in sealed.indices) {
            assertFailsWith<CryptoException>("byte $i") {
                Crypto.sealOpen(bytes("box_secret"), bytes("box_pk"), flip(sealed, i))
            }
        }
    }

    @Test fun truncatedCiphertextFails() {
        assertFailsWith<CryptoException> {
            Crypto.sealOpen(bytes("box_secret"), bytes("box_pk"), bytes("sealed").copyOf(40))
        }
    }

    @Test fun wrongRecipientKeyFailsToOpen() {
        val other = Crypto.newBoxSecret()
        assertFailsWith<CryptoException> {
            Crypto.sealOpen(other, Crypto.boxPublic(other), bytes("sealed"))
        }
    }

    @Test fun everyFlippedSignatureByteFailsToVerify() {
        val sig = bytes("signature")
        for (i in sig.indices) {
            assertFalse(Crypto.verify(bytes("sign_pk"), s("sig_message").toByteArray(), flip(sig, i)), "byte $i")
        }
    }

    @Test fun flippedMessageFailsToVerify() {
        assertFalse(Crypto.verify(bytes("sign_pk"), (s("sig_message") + "x").toByteArray(), bytes("signature")))
    }

    @Test fun badLengthSignatureFailsWithoutThrowing() {
        assertFalse(Crypto.verify(bytes("sign_pk"), s("sig_message").toByteArray(), ByteArray(10)))
    }

    @Test fun eachTamperedEnvelopeFieldFailsVerifyAndOpen() {
        val e = env()
        val tampered = mapOf(
            "pair_id" to e.copy(pairId = "pid2"),
            "from" to e.copy(from = "phone"),
            "seq" to e.copy(seq = e.seq + 1),
            "expires" to e.copy(expires = e.expires + 1),
            "nonce" to e.copy(nonce = "0a0b0c0d0e0f101112131416"),
            "ciphertext" to e.copy(ciphertext = b64(flip(unb64(e.ciphertext), 40))),
            "sig" to e.copy(sig = b64(flip(unb64(e.sig), 3))),
        )
        for ((field, bad) in tampered) {
            assertFalse(Protocol.verifyEnvelope(pair, bad), "verify accepted tampered $field")
            assertFailsWith<ProtocolException>("open accepted tampered $field") {
                Protocol.openEnvelope(keys, pair, bad)
            }
        }
    }

    @Test fun malformedBase64SignatureDoesNotThrowInVerify() {
        assertFalse(Protocol.verifyEnvelope(pair, env().copy(sig = "!!!not base64")))
    }
}
