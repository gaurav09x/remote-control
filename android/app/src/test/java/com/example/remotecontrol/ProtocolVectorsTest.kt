package com.example.remotecontrol

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Properties

/**
 * Cross-language parity tests against vectors produced by the Python reference
 * implementation (agent/tools/gen_vectors.py). If these pass, the Android
 * crypto, framing, reassembly and input encoders speak the exact same bytes.
 */
class ProtocolVectorsTest {
    private val props: Properties = Properties().also { p ->
        val stream = javaClass.classLoader!!.getResourceAsStream("vectors.properties")
        assertNotNull("vectors.properties missing; run agent/tools/gen_vectors.py", stream)
        stream!!.use { p.load(it) }
    }

    private fun hex(key: String): ByteArray = hexToBytes(props.getProperty(key))
    private fun hexString(key: String): String = props.getProperty(key)

    private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }

    private val code = props.getProperty("code")
    private val hostId = hex("host_id")
    private val session = props.getProperty("session").toInt()
    private val master by lazy { Crypto.deriveMasterKey(code, hostId) }
    private val wakeSession = props.getProperty("wake_session").toInt()
    private val wakeTimeNs = props.getProperty("wake_time_ns").toLong()
    private val wakeNonce = hex("wake_nonce")
    private val wakeState = props.getProperty("wake_state").toInt()

    @Test
    fun wakeKeysMatchPython() {
        assertEquals(hexString("key_wake_c2h"), Crypto.hkdfWake(master, wakeSession, DIR_C2H).toHex())
        assertEquals(hexString("key_wake_h2c"), Crypto.hkdfWake(master, wakeSession, DIR_H2C).toHex())
        // Wake keys are domain separated from the live session keys.
        assertTrue(
            hexString("key_wake_c2h") != Crypto.hkdf(master, wakeSession, DIR_C2H).toHex()
        )
    }

    @Test
    fun sealedWakePacketIsByteIdentical() {
        val tx = WakeChannel(master, wakeSession, DIR_C2H)
        val packet = tx.seal(T_WAKE, packWake(wakeTimeNs, wakeNonce))
        assertEquals(hexString("wake_packet"), packet.toHex())
    }

    @Test
    fun sealedWakeAckIsByteIdentical() {
        val tx = WakeChannel(master, wakeSession, DIR_H2C)
        val packet = tx.seal(T_WAKE_ACK, packWakeAck(wakeNonce, wakeState))
        assertEquals(hexString("wake_ack_packet"), packet.toHex())
    }

    @Test
    fun opensPythonWakePacket() {
        val rx = WakeChannel(master, wakeSession, DIR_C2H)
        val raw = hex("wake_packet")
        val (header, payload) = rx.open(raw, 0, raw.size)
        assertEquals(T_WAKE, header.type)
        assertEquals(wakeSession, header.session)
        val (timeNs, nonce) = unpackWake(payload)
        assertEquals(wakeTimeNs, timeNs)
        assertArrayEquals(wakeNonce, nonce)
    }

    @Test
    fun opensPythonWakeAckAndParsesState() {
        val rx = WakeChannel(master, wakeSession, DIR_H2C)
        val raw = hex("wake_ack_packet")
        val (header, payload) = rx.open(raw, 0, raw.size)
        assertEquals(T_WAKE_ACK, header.type)
        assertEquals(wakeSession, header.session)
        val (nonce, state) = unpackWakeAck(payload)
        assertArrayEquals(wakeNonce, nonce)
        assertEquals(wakeState, state)
    }

    @Test
    fun wakePacketFromWrongKeyIsRejected() {
        val wrongMaster = Crypto.deriveMasterKey("000000", hostId)
        val wrong = WakeChannel(wrongMaster, wakeSession, DIR_C2H)
        val raw = hex("wake_packet")
        var failed = false
        try {
            wrong.open(raw, 0, raw.size)
        } catch (_: Exception) {
            failed = true
        }
        assertTrue("wrong key must fail authentication", failed)
    }

    @Test
    fun masterKeyMatchesPython() {
        assertEquals(hexString("master"), master.toHex())
    }

    @Test
    fun hkdfDirectionKeysMatchPython() {
        assertEquals(hexString("key_c2h"), Crypto.hkdf(master, session, DIR_C2H).toHex())
        assertEquals(hexString("key_h2c"), Crypto.hkdf(master, session, DIR_H2C).toHex())
    }

    @Test
    fun sealedHelloPacketIsByteIdentical() {
        val c2h = SecureChannel(master, session, DIR_C2H)
        val packet = c2h.seal(T_HELLO, byteArrayOf(1))
        assertEquals(hexString("hello_packet"), packet.toHex())
    }

    @Test
    fun opensPythonHelloAckAndParsesScreenInfo() {
        val h2c = SecureChannel(master, session, DIR_H2C)
        val raw = hex("hello_ack_packet")
        val (header, payload) = h2c.open(raw, 0, raw.size)
        assertEquals(T_HELLO_ACK, header.type)
        assertEquals(PROTO_VERSION, header.version)
        assertEquals(1280, u16(payload, 0))
        assertEquals(720, u16(payload, 2))
        assertEquals(60, u16(payload, 4))
    }

    @Test
    fun packetFromWrongKeyIsRejected() {
        val wrongMaster = Crypto.deriveMasterKey("000000", hostId)
        val wrong = SecureChannel(wrongMaster, session, DIR_H2C)
        val raw = hex("hello_ack_packet")
        var failed = false
        try {
            wrong.open(raw, 0, raw.size)
        } catch (_: Exception) {
            failed = true
        }
        assertTrue("wrong key must fail authentication", failed)
    }

    @Test
    fun duplicatePacketIsRejectedByReplayWindow() {
        val h2c = SecureChannel(master, session, DIR_H2C)
        val raw = hex("hello_ack_packet")
        h2c.open(raw, 0, raw.size)
        var failed = false
        try {
            h2c.open(raw, 0, raw.size)
        } catch (_: Exception) {
            failed = true
        }
        assertTrue("replayed packet must be rejected", failed)
    }

    @Test
    fun reassemblesPythonVideoFragments() {
        val h2c = SecureChannel(master, session, DIR_H2C)
        val reassembler = FrameReassembler()
        val count = props.getProperty("video_fragment_count").toInt()
        var done: CompletedFrame? = null
        // Feed fragments out of order to also exercise reordering.
        val order = (0 until count).reversed()
        for (i in order) {
            val raw = hex("video_fragment_$i")
            val (pkt, payload) = h2c.open(raw, 0, raw.size)
            assertEquals(T_VIDEO, pkt.type)
            done = reassembler.add(pkt, payload) ?: done
        }
        assertNotNull(done)
        assertEquals(props.getProperty("video_frame_id").toInt(), done!!.frameId)
        assertEquals(1280, done.width)
        assertEquals(720, done.height)
        assertEquals(111L, done.captureNs)
        assertEquals(222L, done.encodeNs)
        assertTrue(done.keyframe)
        assertEquals(props.getProperty("video_data"), done.data.toHex())
    }

    @Test
    fun inputEncodersMatchPythonByteForByte() {
        assertEquals(hexString("input_mouse_move"), encodeInputMouseMove(7, 6553, 13107).toHex())
        assertEquals(
            hexString("input_mouse_button"),
            encodeInputMouseButton(8, 1, true, 100, 200).toHex()
        )
        assertEquals(hexString("input_wheel"), encodeInputWheel(9, 0, -3).toHex())
        assertEquals(hexString("input_key"), encodeInputKey(10, 0xFF0D, true, 3).toHex())
        assertEquals(hexString("input_text"), encodeInputText(11, "hi").toHex())
        assertEquals(hexString("input_close"), encodeInputClose(12).toHex())
    }

    @Test
    fun hostClockConvertedToClientClock() {
        // Client booted at t=1000 s, host at t=7000 s: offset = +6000 s.
        val offset = 6_000_000_000_000L
        val hostCapture = 6_999_900_000_000L // 6999.9 s on the host clock
        val clientTime = hostNsToClientNs(hostCapture, offset)
        assertEquals(999_900_000_000L, clientTime)
        // Decode finished 10 ms later on the client clock -> e2e = 100 ms.
        assertEquals(100.0, (1_000_000_000_000L - clientTime) / 1e6, 1e-9)
        // Negative offset (host booted later) works the same way.
        assertEquals(1_500L, hostNsToClientNs(500L, -1_000L))
    }

    @Test
    fun headerRoundtrip() {
        val p = Packet(T_INPUT, 3, session, 99, 5, 1, 4)
        val packed = packHeader(p)
        assertEquals(20, packed.size)
        val back = unpackHeader(packed)
        assertEquals(p, back)
    }

    @Test
    fun reassemblerIgnoresOldFrames() {
        val reassembler = FrameReassembler()
        // Synthesize two small frames (single fragment each) directly.
        fun meta(capture: Long, key: Boolean): ByteArray {
            val m = ByteArray(24)
            putU64(m, 0, capture)
            putU64(m, 8, capture + 1)
            putU16(m, 16, 640)
            putU16(m, 18, 360)
            m[20] = if (key) FRAME_FLAG_KEY.toByte() else 0
            return m
        }
        val pkt10 = Packet(T_VIDEO, 0, session, 1, 10, 0, 1)
        val pkt9 = Packet(T_VIDEO, 0, session, 2, 9, 0, 1)
        var frame = reassembler.add(pkt10, meta(100, true) + byteArrayOf(1, 2, 3))
        assertNotNull(frame)
        // Older frame arriving late is ignored.
        assertNull(reassembler.add(pkt9, meta(50, false) + byteArrayOf(4, 5, 6)))
        // Incomplete newer frame is not delivered until complete.
        val pkt11a = Packet(T_VIDEO, 0, session, 3, 11, 0, 2)
        val pkt11b = Packet(T_VIDEO, 0, session, 4, 11, 1, 2)
        assertNull(reassembler.add(pkt11a, meta(200, false) + byteArrayOf(7)))
        frame = reassembler.add(pkt11b, meta(200, false) + byteArrayOf(8))
        assertNotNull(frame)
        assertEquals(11, frame!!.frameId)
        assertArrayEquals(byteArrayOf(7, 8), frame.data)
    }
}
