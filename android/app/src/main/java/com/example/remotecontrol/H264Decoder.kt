package com.example.remotecontrol

import android.media.MediaCodec
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.view.Surface

/** MediaCodec MIME types for the two video codecs (plain strings: JVM tests can read them). */
const val MIME_VIDEO_H264 = "video/avc"
const val MIME_VIDEO_HEVC = "video/hevc"

fun videoMime(codec: Int): String =
    if (codec == CODEC_HEVC) MIME_VIDEO_HEVC else MIME_VIDEO_H264

/** Operating rate for MediaFormat.KEY_OPERATING_RATE: stream fps, 15..120 (60 when unset). */
fun decoderOperatingRate(fps: Int): Int =
    if (fps <= 0) 60 else fps.coerceIn(15, 120)

/** MediaCodec priority for a live stream: 0 = realtime. */
const val DECODER_PRIORITY_REALTIME = 0

/** One decoder entry from MediaCodecList, for the pure HEVC support rule. */
data class DecoderEntry(val mime: String, val hardware: Boolean)

/**
 * Models with an HEVC decoder that is slow or broken in practice (PR 4).
 * They list H.264 only, so the host sends H.264 from the start.
 */
val HEVC_BLOCKED_MODELS: Set<String> = setOf(
    "SM-A505F",
    "SM-A515F",
    "SM-A105F",
    "Redmi 7",
    "Redmi 7A",
    "Moto G7 Power",
)

/**
 * True when the phone should list HEVC in HELLO (PR 4).
 * API 29+ needs a hardware HEVC decoder (isHardwareAccelerated). On older
 * APIs the hardware flag is not available, so any HEVC decoder counts.
 */
fun hevcDecoderUsable(api: Int, model: String, entries: List<DecoderEntry>): Boolean {
    if (model.trim() in HEVC_BLOCKED_MODELS) return false
    return entries.any { entry ->
        entry.mime.equals(MIME_VIDEO_HEVC, ignoreCase = true) &&
            (api < 29 || entry.hardware)
    }
}

/** True when this phone has a usable HEVC decoder. Never throws. */
fun decoderSupportsHevc(): Boolean = try {
    val list = MediaCodecList(MediaCodecList.REGULAR_CODECS)
    val entries = list.codecInfos.filter { !it.isEncoder }.flatMap { info ->
        val hw = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && info.isHardwareAccelerated
        info.supportedTypes.map { DecoderEntry(it, hw) }
    }
    hevcDecoderUsable(Build.VERSION.SDK_INT, Build.MODEL ?: "", entries)
} catch (_: Throwable) {
    false
}

/**
 * Hardware H.264 or HEVC decoder that renders straight into a Surface.
 *
 * Low-latency choices:
 *  - KEY_LOW_LATENCY before configure() on API 30+, plus the runtime
 *    parameter key after start (best effort, ignored if unsupported).
 *  - releaseOutputBuffer(index, true): render at once, never hold a frame.
 *  - no app-side frame queue: one access unit in, outputs drained at once.
 *  - SurfaceView (not TextureView) so the frame is not copied by the view.
 */
class H264Decoder(
    private val surface: Surface,
    width: Int,
    height: Int,
    val videoCodec: Int = CODEC_H264,
    private val fps: Int = 0,
) {
    val mime: String = videoMime(videoCodec)
    var codec: MediaCodec = createCodec(width, height)
        private set
    private val info = MediaCodec.BufferInfo()

    private fun createCodec(width: Int, height: Int): MediaCodec {
        val c = MediaCodec.createDecoderByType(mime)
        val fmt = MediaFormat.createVideoFormat(mime, width, height)
        fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 2 * 1024 * 1024)
        // Realtime priority and the stream frame rate as the operating rate:
        // the decoder then keeps its buffers small and does not buffer ahead.
        fmt.setInteger(MediaFormat.KEY_PRIORITY, DECODER_PRIORITY_REALTIME)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            fmt.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            fmt.setInteger(MediaFormat.KEY_OPERATING_RATE, decoderOperatingRate(fps))
        }
        try {
            c.configure(fmt, surface, null, 0)
        } catch (e: Exception) {
            // Some decoders reject KEY_LOW_LATENCY; retry with a plain format.
            try {
                c.reset()
            } catch (_: Exception) {
            }
            val plain = MediaFormat.createVideoFormat(mime, width, height)
            plain.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 2 * 1024 * 1024)
            plain.setInteger(MediaFormat.KEY_PRIORITY, DECODER_PRIORITY_REALTIME)
            c.configure(plain, surface, null, 0)
        }
        c.start()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                c.setParameters(Bundle().apply {
                    putInt(MediaCodec.PARAMETER_KEY_LOW_LATENCY, 1)
                })
            } catch (_: Exception) {
                // Optional tune; ignore when the decoder does not support it.
            }
        }
        return c
    }

    /**
     * Feed one complete Annex-B access unit and drain all ready output.
     * Returns true when at least one frame was rendered, false when the frame
     * was queued but not ready. Throws on codec errors (caller recreates).
     */
    @Synchronized
    fun submit(data: ByteArray, ptsUs: Long): Boolean {
        val inIdx = codec.dequeueInputBuffer(20_000)
        if (inIdx < 0) return false
        val ib = codec.getInputBuffer(inIdx) ?: return false
        ib.clear()
        if (ib.capacity() < data.size) return false
        ib.put(data)
        codec.queueInputBuffer(inIdx, 0, data.size, ptsUs, 0)

        var rendered = false
        while (true) {
            val outIdx = codec.dequeueOutputBuffer(info, 0)
            if (outIdx >= 0) {
                // Render immediately; no presentation-time waiting.
                codec.releaseOutputBuffer(outIdx, true)
                rendered = true
            } else if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                continue
            } else {
                break
            }
        }
        return rendered
    }

    @Synchronized
    fun release() {
        try {
            codec.stop()
        } catch (_: Exception) {
        }
        try {
            codec.release()
        } catch (_: Exception) {
        }
    }
}

// HEVC auto fallback (PR 4) -------------------------------------------------

/** True when the phone may ask the host for another codec (PR 4). */
fun codecFallbackNeeded(
    codec: Int,
    capsFlags: Int,
    asked: Boolean,
    failed: Boolean,
): Boolean = codec == CODEC_HEVC && !asked && failed && (capsFlags and CAP_CODEC_SWITCH) != 0

/** True when HEVC still has no decoded frame this long after the first keyframe. */
const val HEVC_FALLBACK_NS = 3_000_000_000L

fun hevcStalled(nowNs: Long, firstKeyframeNs: Long, framesRendered: Int): Boolean =
    framesRendered == 0 && firstKeyframeNs > 0 && nowNs - firstKeyframeNs > HEVC_FALLBACK_NS
