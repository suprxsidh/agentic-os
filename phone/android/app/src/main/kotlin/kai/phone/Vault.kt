package kai.phone

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.UserNotAuthenticatedException
import kai.protocol.Keys
import kai.protocol.PairState
import kai.protocol.Protocol
import kai.protocol.StateStore
import kai.protocol.b64
import kai.protocol.unb64
import com.google.gson.JsonObject
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Thrown when the Keystore key needs a fresh fingerprint or PIN. */
class LockedException : Exception("locked")

/** Thrown when Android dropped the key (for example, fingerprints changed). Keys are gone: pair again. */
class InvalidatedException : Exception("phone key invalidated; pair again")

/**
 * AES-GCM key in the Android Keystore. Every use needs user auth no older than 60 s.
 */
class Vault {
    private val alias = "kai_phone_wrap_v1"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(alias, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .setUserAuthenticationRequired(true)
            .setUserAuthenticationParameters(
                60, KeyProperties.AUTH_BIOMETRIC_STRONG or KeyProperties.AUTH_DEVICE_CREDENTIAL)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            .apply { init(spec) }.generateKey()
    }

    /** Throws LockedException when auth has expired. */
    fun probe() {
        try {
            Cipher.getInstance("AES/GCM/NoPadding").init(Cipher.ENCRYPT_MODE, key())
        } catch (e: android.security.keystore.KeyPermanentlyInvalidatedException) {
            throw InvalidatedException()
        } catch (e: UserNotAuthenticatedException) {
            throw LockedException()
        } catch (e: java.security.InvalidKeyException) {
            if (e.cause is UserNotAuthenticatedException || e.message?.contains("authenticat", true) == true) throw LockedException()
            throw e
        }
    }

    /** Returns iv(12) || ciphertext. */
    fun wrap(plain: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        try { c.init(Cipher.ENCRYPT_MODE, key()) } catch (e: java.security.InvalidKeyException) { throw classify(e) }
        return c.iv + c.doFinal(plain)
    }

    fun unwrap(blob: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        try {
            c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, blob.copyOfRange(0, 12)))
        } catch (e: java.security.InvalidKeyException) { throw classify(e) }
        return c.doFinal(blob, 12, blob.size - 12)
    }

    private fun classify(e: java.security.InvalidKeyException): Exception = when (e) {
        is android.security.keystore.KeyPermanentlyInvalidatedException -> InvalidatedException()
        is UserNotAuthenticatedException -> LockedException()
        else -> e
    }

    /** A second Keystore key with NO auth requirement, for the alert topic only. The alert service runs in the
     *  background and boots without a fingerprint prompt, so it cannot use the key above. The topic is a low-value
     *  secret (it can only trigger two fixed alerts), and the key never leaves the Keystore. */
    private val openAlias = "kai_phone_topic_v1"

    private fun openKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(openAlias, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(openAlias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            .apply { init(spec) }.generateKey()
    }

    fun wrapOpen(plain: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, openKey()) }
        return c.iv + c.doFinal(plain)
    }

    fun unwrapOpen(blob: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
            .apply { init(Cipher.DECRYPT_MODE, openKey(), GCMParameterSpec(128, blob.copyOfRange(0, 12))) }
        return c.doFinal(blob, 12, blob.size - 12)
    }

    /** Remove the Keystore key (after invalidation), so a fresh one is made on the next pair. */
    fun reset() {
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(alias)
    }
}

/**
 * Secret keys: wrapped file, plus an in-memory copy while the app is open and unlocked.
 * Pair state and counters are not secret: plain JSON.
 */
class AppStore(private val dir: File, private val vault: Vault) : StateStore {
    @Volatile private var cached: Keys? = null
    private val keyFile get() = File(dir, "keys.bin")
    private val pairFile get() = File(dir, "pair.json")

    fun lock() { cached = null }
    fun isUnlocked() = cached != null

    override fun loadKeys(): Keys? {
        cached?.let { return it }
        if (!keyFile.exists()) return null
        val raw = vault.unwrap(keyFile.readBytes())
        return Keys(raw.copyOfRange(0, 32), raw.copyOfRange(32, 64)).also { cached = it }
    }

    override fun saveKeys(keys: Keys) {
        kai.protocol.writeAtomic(keyFile, vault.wrap(keys.signSeed + keys.boxSecret))
        cached = keys
    }

    override fun loadPair(): PairState? {
        if (!pairFile.exists()) return null
        val o = Protocol.gson.fromJson(pairFile.readText(), JsonObject::class.java)
        return PairState(o["relay"].asString, o["pair_id"].asString, o["mac_sign"].asString,
            o["mac_box"].asString, o["send_seq"].asLong, o["last_seen"].asLong)
    }

    @Synchronized
    override fun savePair(pair: PairState) {
        kai.protocol.writeAtomic(pairFile, Protocol.gson.toJson(mapOf(
            "relay" to pair.relay, "pair_id" to pair.pairId, "mac_sign" to pair.macSign,
            "mac_box" to pair.macBox, "send_seq" to pair.sendSeq, "last_seen" to pair.lastSeen)).toByteArray())
    }

    override fun clear() { keyFile.delete(); pairFile.delete(); cached = null }
}

/** The ntfy alert topic from the Mac: encrypted file, no auth needed to read. Never logged, never shown. */
class TopicStore(private val dir: File, private val vault: Vault) {
    private val file get() = File(dir, "alert_topic.bin")

    /** The saved topic, or null when none, or when it cannot be read (then the app shows "No alert topic yet"). */
    fun load(): String? = try {
        if (file.exists()) String(vault.unwrapOpen(file.readBytes()), Charsets.UTF_8).takeIf { AlertLogic.validTopic(it) } else null
    } catch (e: Exception) { null }

    /** Saves a valid topic. Returns true when it differs from the saved one. */
    fun save(topic: String): Boolean {
        if (!AlertLogic.validTopic(topic) || topic == load()) return false
        kai.protocol.writeAtomic(file, vault.wrapOpen(topic.toByteArray(Charsets.UTF_8)))
        return true
    }

    fun clear() { file.delete() }
}
