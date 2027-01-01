package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** JVM tests for the capability block, HELLO / HELLO_ACK helpers and reject reason. */
class CapsTest {
    @Test
    fun capsRoundtrip() {
        val raw = packCaps(CAP_FEEDBACK or CAP_AUDIO, listOf(CODEC_HEVC, CODEC_H264))
        assertEquals(CAPS_HEAD_SIZE + 2, raw.size)
        assertEquals(Caps(CAP_FEEDBACK or CAP_AUDIO, listOf(CODEC_HEVC, CODEC_H264)), unpackCaps(raw))
        assertEquals(Caps(CAP_FEEDBACK, emptyList()), unpackCaps(packCaps(CAP_FEEDBACK, emptyList())))
    }

    @Test
    fun badCapsAreRejected() {
        assertNull(unpackCaps(ByteArray(0)))
        assertNull(unpackCaps(byteArrayOf(1, 2)))
        val good = packCaps(CAP_FEEDBACK, listOf(CODEC_H264))
        assertNull(unpackCaps(good.copyOf(good.size - 1)))
        val badVersion = good.copyOf()
        badVersion[0] = (CAPS_VERSION + 1).toByte()
        assertNull(unpackCaps(badVersion))
    }

    @Test
    fun helloOldAndNewPayloadsParse() {
        val old = parseHello(byteArrayOf(PROTO_VERSION.toByte()))
        assertEquals(PROTO_VERSION, old.first)
        assertNull(old.second)
        val (version, caps) = parseHello(packHello())
        assertEquals(PROTO_VERSION, version)
        assertNotNull(caps)
        assertEquals(CAP_FEEDBACK or CAP_REJECT_REASON, caps!!.flags)
        assertEquals(listOf(CODEC_H264), caps.codecs)
        assertEquals(0, parseHello(ByteArray(0)).first)
    }

    @Test
    fun helloWithPhoneIdAppendsEightBytes() {
        val pid = ByteArray(8) { (0x10 + it).toByte() }
        val plain = packHello()
        val withId = packHello(CAP_FEEDBACK or CAP_REJECT_REASON, listOf(CODEC_H264), pid)
        assertEquals(plain.size + 8, withId.size)
        assertEquals(plain.toList(), withId.copyOfRange(0, plain.size).toList())
        assertEquals(pid.toList(), withId.copyOfRange(plain.size, withId.size).toList())
        // The caps block still parses the same with the extra id bytes.
        assertEquals(CAP_FEEDBACK or CAP_REJECT_REASON, unpackCaps(withId, 1)!!.flags)
    }

    @Test
    fun helloAckOldAndNewPayloadsParse() {
        val old = packHelloAck(1280, 720, 60)
        assertEquals(7, old.size)
        val ackOld = unpackHelloAck(old)
        assertEquals(1280, ackOld.width)
        assertEquals(720, ackOld.height)
        assertEquals(60, ackOld.fps)
        assertNull(ackOld.caps)
        val newer = packHelloAck(640, 360, 30, Caps(CAP_REJECT_REASON, listOf(CODEC_H264)))
        val ack = unpackHelloAck(newer)
        assertEquals(640, ack.width)
        assertEquals(360, ack.height)
        assertEquals(30, ack.fps)
        assertEquals(Caps(CAP_REJECT_REASON, listOf(CODEC_H264)), ack.caps)
    }

    @Test
    fun negotiateCapsKeepsCommonParts() {
        assertNull(negotiateCaps(null, CAP_REJECT_REASON, listOf(CODEC_H264)))
        val chosen = negotiateCaps(
            Caps(CAP_FEEDBACK or CAP_AUDIO, listOf(CODEC_HEVC, CODEC_H264)),
            CAP_FEEDBACK or CAP_REJECT_REASON,
            listOf(CODEC_H264),
        )
        assertEquals(Caps(CAP_FEEDBACK, listOf(CODEC_H264)), chosen)
    }

    @Test
    fun rejectReasonParsedFromOldAndNewHost() {
        val header = ByteArray(HEADER_SIZE)
        assertNull(parseRejectReason(header))
        val withReason = header + packRejectReason(REJECT_BAD_CODE)
        assertEquals(REJECT_BAD_CODE, parseRejectReason(withReason))
        // #128: another phone is already connected.
        val inUse = header + packRejectReason(REJECT_IN_USE)
        assertEquals(REJECT_IN_USE, parseRejectReason(inUse))
    }
}
