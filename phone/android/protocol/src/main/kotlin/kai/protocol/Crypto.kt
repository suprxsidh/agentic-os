package kai.protocol

import org.bouncycastle.crypto.digests.Blake2bDigest
import org.bouncycastle.crypto.engines.XSalsa20Engine
import org.bouncycastle.crypto.agreement.X25519Agreement
import org.bouncycastle.crypto.generators.Ed25519KeyPairGenerator
import org.bouncycastle.crypto.macs.Poly1305
import org.bouncycastle.crypto.params.Ed25519KeyGenerationParameters
import org.bouncycastle.crypto.params.Ed25519PrivateKeyParameters
import org.bouncycastle.crypto.params.Ed25519PublicKeyParameters
import org.bouncycastle.crypto.params.KeyParameter
import org.bouncycastle.crypto.params.ParametersWithIV
import org.bouncycastle.crypto.params.X25519PrivateKeyParameters
import org.bouncycastle.crypto.params.X25519PublicKeyParameters
import org.bouncycastle.crypto.signers.Ed25519Signer
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

class CryptoException(msg: String) : Exception(msg)

fun b64(b: ByteArray): String = Base64.getEncoder().encodeToString(b)
fun unb64(s: String): ByteArray = Base64.getDecoder().decode(s)

object Crypto {
    private val rng = SecureRandom()

    fun randomBytes(n: Int): ByteArray = ByteArray(n).also { rng.nextBytes(it) }

    // ---- Ed25519 (PyNaCl SigningKey bytes = 32-byte seed) ----
    fun newSignSeed(): ByteArray = randomBytes(32)

    fun signPublic(seed: ByteArray): ByteArray =
        Ed25519PrivateKeyParameters(seed, 0).generatePublicKey().encoded

    fun sign(seed: ByteArray, msg: ByteArray): ByteArray {
        val s = Ed25519Signer()
        s.init(true, Ed25519PrivateKeyParameters(seed, 0))
        s.update(msg, 0, msg.size)
        return s.generateSignature()
    }

    fun verify(pub: ByteArray, msg: ByteArray, sig: ByteArray): Boolean = try {
        val s = Ed25519Signer()
        s.init(false, Ed25519PublicKeyParameters(pub, 0))
        s.update(msg, 0, msg.size)
        s.verifySignature(sig)
    } catch (e: Exception) {
        false
    }

    // ---- X25519 (PyNaCl PrivateKey bytes = 32-byte scalar) ----
    fun newBoxSecret(): ByteArray = randomBytes(32)

    fun boxPublic(secret: ByteArray): ByteArray =
        X25519PrivateKeyParameters(secret, 0).generatePublicKey().encoded

    private fun dh(secret: ByteArray, pub: ByteArray): ByteArray {
        val a = X25519Agreement()
        a.init(X25519PrivateKeyParameters(secret, 0))
        val out = ByteArray(32)
        a.calculateAgreement(X25519PublicKeyParameters(pub, 0), out, 0)
        return out
    }

    // ---- HSalsa20 (not exposed by BouncyCastle) ----
    private fun rotl(x: Int, n: Int) = (x shl n) or (x ushr (32 - n))

    private fun le32(b: ByteArray, o: Int): Int =
        (b[o].toInt() and 0xff) or ((b[o + 1].toInt() and 0xff) shl 8) or
            ((b[o + 2].toInt() and 0xff) shl 16) or ((b[o + 3].toInt() and 0xff) shl 24)

    private fun putLe32(v: Int, out: ByteArray, o: Int) {
        for (i in 0 until 4) out[o + i] = (v ushr (8 * i)).toByte()
    }

    /** HSalsa20(key32, input16) -> 32 bytes. Same as libsodium crypto_core_hsalsa20. */
    fun hsalsa20(key: ByteArray, input: ByteArray): ByteArray {
        val x = IntArray(16)
        x[0] = 0x61707865; x[5] = 0x3320646e; x[10] = 0x79622d32; x[15] = 0x6b206574
        for (i in 0 until 4) {
            x[1 + i] = le32(key, 4 * i)
            x[11 + i] = le32(key, 16 + 4 * i)
            x[6 + i] = le32(input, 4 * i)
        }
        repeat(10) {
            x[4] = x[4] xor rotl(x[0] + x[12], 7); x[8] = x[8] xor rotl(x[4] + x[0], 9)
            x[12] = x[12] xor rotl(x[8] + x[4], 13); x[0] = x[0] xor rotl(x[12] + x[8], 18)
            x[9] = x[9] xor rotl(x[5] + x[1], 7); x[13] = x[13] xor rotl(x[9] + x[5], 9)
            x[1] = x[1] xor rotl(x[13] + x[9], 13); x[5] = x[5] xor rotl(x[1] + x[13], 18)
            x[14] = x[14] xor rotl(x[10] + x[6], 7); x[2] = x[2] xor rotl(x[14] + x[10], 9)
            x[6] = x[6] xor rotl(x[2] + x[14], 13); x[10] = x[10] xor rotl(x[6] + x[2], 18)
            x[3] = x[3] xor rotl(x[15] + x[11], 7); x[7] = x[7] xor rotl(x[3] + x[15], 9)
            x[11] = x[11] xor rotl(x[7] + x[3], 13); x[15] = x[15] xor rotl(x[11] + x[7], 18)
            x[1] = x[1] xor rotl(x[0] + x[3], 7); x[2] = x[2] xor rotl(x[1] + x[0], 9)
            x[3] = x[3] xor rotl(x[2] + x[1], 13); x[0] = x[0] xor rotl(x[3] + x[2], 18)
            x[6] = x[6] xor rotl(x[5] + x[4], 7); x[7] = x[7] xor rotl(x[6] + x[5], 9)
            x[4] = x[4] xor rotl(x[7] + x[6], 13); x[5] = x[5] xor rotl(x[4] + x[7], 18)
            x[11] = x[11] xor rotl(x[10] + x[9], 7); x[8] = x[8] xor rotl(x[11] + x[10], 9)
            x[9] = x[9] xor rotl(x[8] + x[11], 13); x[10] = x[10] xor rotl(x[9] + x[8], 18)
            x[12] = x[12] xor rotl(x[15] + x[14], 7); x[13] = x[13] xor rotl(x[12] + x[15], 9)
            x[14] = x[14] xor rotl(x[13] + x[12], 13); x[15] = x[15] xor rotl(x[14] + x[13], 18)
        }
        val out = ByteArray(32)
        val idx = intArrayOf(0, 5, 10, 15, 6, 7, 8, 9)
        for (i in 0 until 8) putLe32(x[idx[i]], out, 4 * i)
        return out
    }

    // ---- crypto_box / sealed box (libsodium construction) ----
    private fun boxKey(secret: ByteArray, pub: ByteArray): ByteArray =
        hsalsa20(dh(secret, pub), ByteArray(16))

    private fun sealNonce(epk: ByteArray, rpk: ByteArray): ByteArray {
        val d = Blake2bDigest(192)
        d.update(epk, 0, epk.size)
        d.update(rpk, 0, rpk.size)
        return ByteArray(24).also { d.doFinal(it, 0) }
    }

    private fun stream(key: ByteArray, nonce: ByteArray, data: ByteArray): ByteArray {
        val e = XSalsa20Engine()
        e.init(true, ParametersWithIV(KeyParameter(key), nonce))
        val out = ByteArray(data.size)
        e.processBytes(data, 0, data.size, out, 0)
        return out
    }

    private fun poly(key: ByteArray, data: ByteArray): ByteArray {
        val m = Poly1305()
        m.init(KeyParameter(key))
        m.update(data, 0, data.size)
        return ByteArray(16).also { m.doFinal(it, 0) }
    }

    /** crypto_secretbox_xsalsa20poly1305: returns tag(16) || ciphertext. */
    private fun secretbox(key: ByteArray, nonce: ByteArray, msg: ByteArray): ByteArray {
        val ks = stream(key, nonce, ByteArray(32 + msg.size))
        val ct = ByteArray(msg.size) { (msg[it].toInt() xor ks[32 + it].toInt()).toByte() }
        return poly(ks.copyOfRange(0, 32), ct) + ct
    }

    private fun secretboxOpen(key: ByteArray, nonce: ByteArray, box: ByteArray): ByteArray {
        if (box.size < 16) throw CryptoException("box too short")
        val tag = box.copyOfRange(0, 16)
        val ct = box.copyOfRange(16, box.size)
        val ks = stream(key, nonce, ByteArray(32 + ct.size))
        if (!MessageDigest.isEqual(tag, poly(ks.copyOfRange(0, 32), ct))) throw CryptoException("bad tag")
        return ByteArray(ct.size) { (ct[it].toInt() xor ks[32 + it].toInt()).toByte() }
    }

    /** crypto_box_seal: epk(32) || secretbox. */
    fun seal(recipientPub: ByteArray, msg: ByteArray): ByteArray {
        val esk = newBoxSecret()
        val epk = boxPublic(esk)
        val nonce = sealNonce(epk, recipientPub)
        return epk + secretbox(boxKey(esk, recipientPub), nonce, msg)
    }

    /** crypto_box_seal_open. Throws CryptoException on any failure. */
    fun sealOpen(secret: ByteArray, pub: ByteArray, sealed: ByteArray): ByteArray {
        if (sealed.size < 32 + 16) throw CryptoException("sealed box too short")
        val epk = sealed.copyOfRange(0, 32)
        val nonce = sealNonce(epk, pub)
        return try {
            secretboxOpen(boxKey(secret, epk), nonce, sealed.copyOfRange(32, sealed.size))
        } catch (e: CryptoException) {
            throw e
        } catch (e: Exception) {
            throw CryptoException("cannot open: ${e.message}")
        }
    }

    fun sha256(b: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(b)
}
