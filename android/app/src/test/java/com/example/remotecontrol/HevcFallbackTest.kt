package com.example.remotecontrol

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the HEVC fallback rules (PR 4). */
class HevcFallbackTest {
    private val hevc = DecoderEntry("video/hevc", hardware = true)
    private val hevcSoft = DecoderEntry("video/hevc", hardware = false)
    private val h264 = DecoderEntry("video/avc", hardware = true)

    @Test
    fun hardwareHevcOnApi29IsUsable() {
        assertTrue(hevcDecoderUsable(29, "Pixel 6", listOf(h264, hevc)))
        assertTrue(hevcDecoderUsable(34, "Pixel 9", listOf(hevc)))
    }

    @Test
    fun softwareHevcOnApi29IsNotUsable() {
        assertFalse(hevcDecoderUsable(29, "Pixel 6", listOf(h264, hevcSoft)))
    }

    @Test
    fun oldApiAcceptsAnyHevcDecoder() {
        // Before API 29 there is no isHardwareAccelerated flag.
        assertTrue(hevcDecoderUsable(28, "Pixel 2", listOf(hevcSoft)))
    }

    @Test
    fun blockedModelListsH264Only() {
        assertFalse(hevcDecoderUsable(30, "Redmi 7A", listOf(hevc)))
        assertFalse(hevcDecoderUsable(30, " SM-A505F ", listOf(hevc)))
        assertTrue(hevcDecoderUsable(30, "SM-X200", listOf(hevc)))
    }

    @Test
    fun noHevcDecoderIsNotUsable() {
        assertFalse(hevcDecoderUsable(34, "Pixel 9", listOf(h264)))
        assertFalse(hevcDecoderUsable(34, "Pixel 9", emptyList()))
    }

    @Test
    fun mimeMatchIgnoresCase() {
        assertTrue(hevcDecoderUsable(33, "Pixel 9", listOf(DecoderEntry("video/HEVC", true))))
    }

    @Test
    fun fallbackRequestNeedsHevcFailureAndCapability() {
        assertTrue(codecFallbackNeeded(CODEC_HEVC, CAP_CODEC_SWITCH, false, true))
        // An old host does not set the capability.
        assertFalse(codecFallbackNeeded(CODEC_HEVC, 0, false, true))
        // H.264 needs no fallback.
        assertFalse(codecFallbackNeeded(CODEC_H264, CAP_CODEC_SWITCH, false, true))
        // No failure, no request.
        assertFalse(codecFallbackNeeded(CODEC_HEVC, CAP_CODEC_SWITCH, false, false))
        // Send the request only once.
        assertFalse(codecFallbackNeeded(CODEC_HEVC, CAP_CODEC_SWITCH, true, true))
    }

    @Test
    fun stallNeedsNoDecodedFrameThreeSecondsAfterFirstKeyframe() {
        assertFalse(hevcStalled(0L, 0L, 0))
        assertFalse(hevcStalled(3_500_000_000L, 1_000_000_000L, 0))
        assertTrue(hevcStalled(4_000_000_001L, 1_000_000_000L, 0))
        // A rendered frame clears the stall.
        assertFalse(hevcStalled(10_000_000_000L, 1_000_000_000L, 1))
    }
}
