package com.example.remotecontrol

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Properties
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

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
    fun monitorVectorsMatchPython() {
        val raw = hex("monitors_result")
        val (current, monitors) = unpackMonitorsResult(raw)
        assertEquals(0, current)
        assertEquals(2, monitors.size)
        assertEquals(MonitorInfo(0, 1920, 1080, true), monitors[0])
        assertEquals(MonitorInfo(1, 2560, 1440, false), monitors[1])
        assertEquals(hexString("monitors_select"), packMonitorSelect(1).toHex())
    }

    @Test
    fun powerVectorsMatchPython() {
        assertEquals(hexString("power_lock"), packPower(POWER_LOCK).toHex())
        assertEquals(hexString("power_result_ok"), packPowerResult(POWER_LOCK, POWER_OK).toHex())
        assertEquals(
            hexString("power_result_not_supported"),
            packPowerResult(POWER_RESTART, POWER_NOT_SUPPORTED).toHex(),
        )
        assertEquals(
            POWER_RESTART to POWER_NOT_SUPPORTED,
            unpackPowerResult(hex("power_result_not_supported")),
        )
    }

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
    fun relayRoomAuthMatchesProtocol() {
        val relayMac = Mac.getInstance("HmacSHA256")
        relayMac.init(SecretKeySpec(master, "HmacSHA256"))
        val relayKey = relayMac.doFinal("rc-relay-v1".toByteArray(Charsets.US_ASCII))
        val roomMac = Mac.getInstance("HmacSHA256")
        roomMac.init(SecretKeySpec(relayKey, "HmacSHA256"))
        val expected = roomMac.doFinal(
            "rc-relay-room-v1|ROOM42".toByteArray(Charsets.UTF_8)
        ).joinToString("") { "%02x".format(it) }
        assertEquals(relayKey.toHex(), Crypto.relayKey(master).toHex())
        assertEquals(expected, Crypto.relayRoomAuth(master, "ROOM42"))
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
        // Media key (#139): EV_KEY_EXT with a 32-bit keysym.
        assertEquals(
            hexString("input_key_ext"),
            encodeInputKeyExt(13, KEY_MEDIA_PLAY_PAUSE, true, 0).toHex()
        )
        assertEquals(hexString("input_text"), encodeInputText(11, "hi").toHex())
        assertEquals(hexString("input_close"), encodeInputClose(12).toHex())
    }

    @Test
    fun idlePayloadsMatchPython() {
        assertEquals(hexString("idle_idle"), packIdle(true).toHex())
        assertEquals(hexString("idle_active"), packIdle(false).toHex())
        assertTrue(unpackIdle(packIdle(true)))
        assertFalse(unpackIdle(packIdle(false)))
    }

    @Test
    fun clipboardEncodingMatchesPython() {
        assertEquals(hexString("clipboard_set"), encodeClipboardText("hi \u2713").toHex())
        assertEquals(
            hexString("clipboard_data_ok"),
            packClipboardData(CLIPBOARD_STATUS_OK, "laptop text \u2713").toHex()
        )
        assertEquals(
            hexString("clipboard_data_error"),
            packClipboardData(CLIPBOARD_STATUS_ERROR, "").toHex()
        )
        val (status, text) = unpackClipboardData(hex("clipboard_data_ok"))
        assertEquals(CLIPBOARD_STATUS_OK, status)
        assertEquals("laptop text \u2713", text)
        assertEquals(hexString("clipboard_ack_ok"), packClipboardAck(CLIPBOARD_STATUS_OK).toHex())
        assertEquals(hexString("clipboard_ack_error"), packClipboardAck(CLIPBOARD_STATUS_ERROR).toHex())
        assertEquals(CLIPBOARD_STATUS_OK, unpackClipboardAck(hex("clipboard_ack_ok")))
        assertEquals(CLIPBOARD_STATUS_ERROR, unpackClipboardAck(hex("clipboard_ack_error")))
    }

    @Test
    fun codecSwitchMatchesPython() {
        assertEquals(hexString("codec_req_h264"), packCodecReq(CODEC_H264).toHex())
        assertEquals(hexString("codec_req_hevc"), packCodecReq(CODEC_HEVC).toHex())
        assertEquals(hexString("codec_state_ok"), packCodecState(CODEC_H264, CODEC_SWITCH_OK).toHex())
        assertEquals(
            hexString("codec_state_failed"),
            packCodecState(CODEC_HEVC, CODEC_SWITCH_FAILED).toHex(),
        )
        assertEquals(CODEC_H264, unpackCodecReq(hex("codec_req_h264")))
        assertEquals(CODEC_HEVC, unpackCodecReq(hex("codec_req_hevc")))
        assertNull(unpackCodecReq(byteArrayOf(9)))
        assertNull(unpackCodecReq(ByteArray(0)))
        assertEquals(
            CODEC_H264 to CODEC_SWITCH_OK,
            unpackCodecState(hex("codec_state_ok")),
        )
        assertEquals(
            CODEC_HEVC to CODEC_SWITCH_FAILED,
            unpackCodecState(hex("codec_state_failed")),
        )
    }

    @Test
    fun clipboardTextIsCutOnCharacterBoundary() {
        // Each '\u2713' is 3 UTF-8 bytes. 8191 bytes ends inside a character.
        val long = "a" + "\u2713".repeat(4000)
        val raw = encodeClipboardText(long)
        assertTrue(raw.size <= CLIPBOARD_MAX_BYTES)
        // 1 + 3*2730 = 8191 bytes; the next 3-byte character would cross 8192.
        assertEquals(8191, raw.size)
        assertEquals(truncateUtf8(long), String(raw, Charsets.UTF_8))
        assertTrue(String(raw, Charsets.UTF_8).endsWith("\u2713"))
        assertEquals("", encodeClipboardText("\u2713").let { truncateUtf8("\u2713", 2) })
        assertEquals("ab", truncateUtf8("ab\u2713", 4))
    }

    @Test
    fun audioVectorsMatchPython() {
        val opus = byteArrayOf(0xF8.toByte(), 0xFF.toByte(), 0xFE.toByte(), 0x01)
        val frame = packAudio(7, 1_797_000_000_000_000_000L, AUDIO_FLAG_STEREO or AUDIO_FLAG_SILENCE, opus)
        assertEquals(hexString("audio_frame"), frame.toHex())
        val parsed = unpackAudio(hex("audio_frame"))
        assertEquals(7, parsed.seq)
        assertEquals(1_797_000_000_000_000_000L, parsed.hostNs)
        assertEquals(AUDIO_FLAG_STEREO or AUDIO_FLAG_SILENCE, parsed.flags)
        assertArrayEquals(opus, parsed.opus)
        assertEquals(hexString("audio_state_off"), packAudioState(AUDIO_STATE_OFF).toHex())
        assertEquals(hexString("audio_state_on"), packAudioState(AUDIO_STATE_ON).toHex())
        assertEquals(
            hexString("audio_state_unavailable"),
            packAudioState(AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NO_CAPTURE).toHex(),
        )
        assertEquals(
            AUDIO_STATE_UNAVAILABLE to AUDIO_REASON_NO_CAPTURE,
            unpackAudioState(hex("audio_state_unavailable")),
        )
        assertEquals(hexString("audio_config_default"), packAudioConfig(64).toHex())
        assertEquals(hexString("audio_config_clamped_low"), packAudioConfig(1).toHex())
        assertEquals(hexString("audio_config_clamped_high"), packAudioConfig(999).toHex())
        assertEquals(
            Triple(64, 2, 0),
            unpackAudioConfig(hex("audio_config_default")),
        )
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
    fun fileTransferVectorsMatchPython() {
        val offer = hex("file_offer")
        val parsed = unpackFileOffer(offer)
        assertEquals(FileOffer(0x01020304, "report \u2713.txt", 0x11223344L, 0xDEADBEEF.toInt()), parsed)
        assertEquals(
            hexString("file_offer"),
            packFileOffer(0x01020304, "report \u2713.txt", 0x11223344L, 0xDEADBEEF.toInt()).toHex(),
        )
        assertEquals(hexString("file_accept_ok"), packFileAccept(0x01020304, FILE_ACCEPT_OK).toHex())
        assertEquals(0x01020304 to FILE_ACCEPT_OK, unpackFileAccept(hex("file_accept_ok")))
        assertEquals(
            hexString("file_accept_bad_path"),
            packFileAccept(0x01020304, FILE_ACCEPT_BAD_PATH).toHex(),
        )
        assertEquals(
            0x01020304 to FILE_ACCEPT_BAD_PATH,
            unpackFileAccept(hex("file_accept_bad_path")),
        )
        val chunk = byteArrayOf(0x41, 0x42, 0x00, 0xFF.toByte())
        assertEquals(hexString("file_chunk"), packFileChunk(0x01020304, 0x400, chunk).toHex())
        assertEquals(
            Triple(0x01020304, 0x400, chunk.toList()),
            unpackFileChunk(hex("file_chunk")).let { Triple(it.first, it.second, it.third.toList()) },
        )
        assertEquals(
            hexString("file_chunk_ack"),
            packFileChunkAck(0x01020304, 0x800).toHex(),
        )
        assertEquals(0x01020304 to 0x800, unpackFileChunkAck(hex("file_chunk_ack")))
        assertEquals(hexString("file_done"), packFileDone(0x01020304).toHex())
        assertEquals(0x01020304, unpackFileDone(hex("file_done")))
        assertEquals(0x01020304, unpackFileCancel(hex("file_cancel")))
        assertEquals(hexString("file_result_ok"), packFileResult(0x01020304, FILE_RESULT_OK).toHex())
        assertEquals(0x01020304 to FILE_RESULT_OK, unpackFileResult(hex("file_result_ok")))
        assertEquals(
            hexString("file_result_checksum"),
            packFileResult(0x01020304, FILE_RESULT_CHECKSUM).toHex(),
        )
        assertEquals(
            0x01020304 to FILE_RESULT_CHECKSUM,
            unpackFileResult(hex("file_result_checksum")),
        )
    }

    @Test
    fun fileTransferRejectsBadPayloads() {
        val badOffer = packFileOffer(7, "a.txt", 1L, 0)
        for (raw in listOf(badOffer.copyOf(badOffer.size - 1), badOffer + byteArrayOf(0))) {
            try {
                unpackFileOffer(raw)
                throw AssertionError("bad file offer accepted")
            } catch (e: ProtocolException) {
                // expected
            }
        }
        try {
            packFileOffer(7, "../evil.txt", 1L, 0)
            throw AssertionError("bad file name accepted")
        } catch (e: IllegalArgumentException) {
            // expected
        }
        try {
            packFileChunk(7, 0, ByteArray(FILE_CHUNK_SIZE + 1))
            throw AssertionError("oversize chunk accepted")
        } catch (e: IllegalArgumentException) {
            // expected
        }
        try {
            unpackFileAccept(byteArrayOf(1, 0, 0, 0, 9))
            throw AssertionError("bad accept status accepted")
        } catch (e: ProtocolException) {
            // expected
        }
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
