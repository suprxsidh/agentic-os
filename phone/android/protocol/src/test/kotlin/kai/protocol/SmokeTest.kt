package kai.protocol

import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertFailsWith

class SmokeTest {
    @Test
    fun sealedBoxRoundTrip() {
        val sk = Crypto.newBoxSecret()
        val pk = Crypto.boxPublic(sk)
        val ct = Crypto.seal(pk, "hello".toByteArray())
        assertContentEquals("hello".toByteArray(), Crypto.sealOpen(sk, pk, ct))
        ct[ct.size - 1] = (ct[ct.size - 1].toInt() xor 1).toByte()
        assertFailsWith<CryptoException> { Crypto.sealOpen(sk, pk, ct) }
    }
}
