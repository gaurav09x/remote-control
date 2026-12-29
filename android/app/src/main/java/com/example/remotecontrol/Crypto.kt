package com.example.remotecontrol

import java.math.BigInteger
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.IvParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/**
 * Session crypto, byte-for-byte compatible with agent/remotecontrol/crypto.py.
 *
 * Pairing code + host id -> PBKDF2 master key. Each session derives two
 * ChaCha20-Poly1305 keys (client->host, host->client) with HKDF-SHA256.
 * Prototype construction: replace with a PAKE or QR token before release.
 */
object Crypto {
    private const val PROTO_LABEL = "rc-proto-v1|"
    private const val PBKDF2_ROUNDS = 600_000

    fun deriveMasterKey(code: String, hostId: ByteArray): ByteArray {
        val salt = PROTO_LABEL.toByteArray(Charsets.US_ASCII) + hostId
        val spec = PBEKeySpec(code.toCharArray(), salt, PBKDF2_ROUNDS, 256)
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
            .generateSecret(spec).encoded
    }

    fun hkdf(master: ByteArray, session: Int, direction: Int): ByteArray =
        hkdfWithInfo(master, session, "rc-v1-dir-$direction")

    /** Wake key for T_WAKE / T_WAKE_ACK, separate from the session keys. */
    fun hkdfWake(master: ByteArray, session: Int, direction: Int): ByteArray =
        hkdfWithInfo(master, session, "rc-wake-v1-dir-$direction")

    private fun hkdfWithInfo(master: ByteArray, session: Int, info: String): ByteArray {
        val salt = ByteArray(4)
        putU32(salt, 0, session)
        val extract = Mac.getInstance("HmacSHA256")
        extract.init(SecretKeySpec(salt, "HmacSHA256"))
        val prk = extract.doFinal(master)
        val expand = Mac.getInstance("HmacSHA256")
        expand.init(SecretKeySpec(prk, "HmacSHA256"))
        expand.update(info.toByteArray(Charsets.US_ASCII))
        expand.update(1.toByte())
        return expand.doFinal().copyOf(32)
    }

    /** Key for relay control messages, same as crypto.derive_relay_key. */
    fun relayKey(master: ByteArray): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(master, "HmacSHA256"))
        return mac.doFinal("rc-relay-v1".toByteArray(Charsets.US_ASCII))
    }

    /** Proof that this phone knows the pairing key for the room. */
    fun relayRoomAuth(master: ByteArray, room: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(relayKey(master), "HmacSHA256"))
        return mac.doFinal(("rc-relay-room-v1|" + room).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }
}

class ReplayException(message: String) : Exception(message)

/** Sliding replay window, same logic as crypto.py ReplayWindow. */
class ReplayWindow(private val size: Int = 4096) {
    private var highest = -1L
    private var bitmap = BigInteger.ZERO
    private val mask = BigInteger.ONE.shiftLeft(size).subtract(BigInteger.ONE)

    fun checkAndMark(seq: Int) {
        val s = seq.toLong() and 0xFFFFFFFFL
        val delta = s - highest
        if (delta > 0) {
            bitmap = if (delta >= size) {
                BigInteger.ONE
            } else {
                bitmap.shiftLeft(delta.toInt()).or(BigInteger.ONE).and(mask)
            }
            highest = s
            return
        }
        val back = -delta
        if (back >= size) throw ReplayException("sequence $s too old")
        val bit = BigInteger.ONE.shiftLeft(back.toInt())
        if (bitmap.and(bit) != BigInteger.ZERO) throw ReplayException("duplicate sequence $s")
        bitmap = bitmap.or(bit)
    }
}

class SessionCipher(
    masterKey: ByteArray,
    val session: Int,
    direction: Int,
    replayProtect: Boolean = true,
    wake: Boolean = false,
) {
    private val key = if (wake) {
        Crypto.hkdfWake(masterKey, session, direction)
    } else {
        Crypto.hkdf(masterKey, session, direction)
    }
    private var seq = 0
    private val replay: ReplayWindow? = if (replayProtect) ReplayWindow() else null

    @Synchronized
    fun nextSeq(): Int {
        seq += 1
        return seq
    }

    private fun nonce(seq: Int): ByteArray {
        val n = ByteArray(12)
        putU32(n, 0, session)
        putU32(n, 4, seq)
        return n
    }

    fun seal(header: ByteArray, plaintext: ByteArray, seq: Int): ByteArray {
        val cipher = Cipher.getInstance("ChaCha20-Poly1305")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "ChaCha20"), IvParameterSpec(nonce(seq)))
        cipher.updateAAD(header)
        return cipher.doFinal(plaintext)
    }

    @Synchronized
    fun open(header: ByteArray, ciphertext: ByteArray, seq: Int): ByteArray {
        replay?.checkAndMark(seq)
        val cipher = Cipher.getInstance("ChaCha20-Poly1305")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "ChaCha20"), IvParameterSpec(nonce(seq)))
        cipher.updateAAD(header)
        return cipher.doFinal(ciphertext) // throws AEADBadTagException on tamper/wrong key
    }
}
