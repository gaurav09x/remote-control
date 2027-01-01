package com.example.remotecontrol

/** Audio playback helpers (#137). Pure Kotlin, so JVM tests cover them. */

/** Opus frame: 48 kHz stereo, 20 ms = 960 samples per channel, 16-bit PCM output. */
const val AUDIO_SAMPLE_RATE = 48000
const val AUDIO_SAMPLES = 960
const val AUDIO_FRAME_BYTES = AUDIO_SAMPLES * 2 * 2
/** Jitter buffer: wait for 3 frames (60 ms) before play, keep at most 5 (100 ms). */
const val AUDIO_PREFILL_FRAMES = 3
const val AUDIO_MAX_BUFFER_FRAMES = 5
/** Drop audio that is more than 100 ms late instead of delaying video. */
const val AUDIO_MAX_LATENCY_MS = 100.0
/** Opus codec delay: 312 samples at 48 kHz, in nanoseconds (csd-1). */
const val AUDIO_PRE_SKIP_NS = 6_500_000L
/** Opus seek pre-roll, in nanoseconds (csd-2). */
const val AUDIO_SEEK_PRE_ROLL_NS = 80_000_000L

/** Capabilities the app lists in HELLO. CAP_AUDIO only when the phone can decode Opus. */
fun clientCapsFlags(audioSupported: Boolean): Int =
    CAP_FEEDBACK or CAP_REJECT_REASON or CAP_FEC or CAP_CAPTURE_SIZE or CAP_FILE_TRANSFER or
        CAP_CODEC_SWITCH or (if (audioSupported) CAP_AUDIO else 0)

/**
 * Small jitter buffer for Opus frames. It holds [prefill] frames before the
 * first play, drops old or duplicate sequence numbers, and drops the oldest
 * frame above [maxFrames] so latency stays bounded.
 */
class AudioJitterBuffer(
    private val prefill: Int = AUDIO_PREFILL_FRAMES,
    private val maxFrames: Int = AUDIO_MAX_BUFFER_FRAMES,
) {
    private val frames = ArrayDeque<AudioFrame>()
    private var lastSeq = -1

    var dropped = 0
        private set

    val size: Int get() = frames.size

    /** Add one frame. False for an old or duplicate seq. */
    fun add(seq: Int, hostNs: Long, flags: Int, opus: ByteArray): Boolean {
        if (lastSeq >= 0 && seq <= lastSeq) {
            dropped += 1
            return false
        }
        lastSeq = seq
        frames.addLast(AudioFrame(seq, hostNs, flags, opus))
        while (frames.size > maxFrames) {
            frames.removeFirst()
            dropped += 1
        }
        return true
    }

    /** Next frame to play, or null while the buffer is still filling. */
    fun popReady(): AudioFrame? {
        if (frames.size < prefill) return null
        return frames.removeFirst()
    }

    fun clear() {
        frames.clear()
        lastSeq = -1
    }
}

/** Age of an audio frame in phone time, using the PING clock offset (host - client). */
fun audioAgeMs(hostNs: Long, clockOffsetNs: Long, nowNs: Long): Double {
    if (clockOffsetNs == Long.MIN_VALUE) return 0.0
    val clientNs = hostNsToClientNs(hostNs, clockOffsetNs)
    return (nowNs - clientNs) / 1e6
}

/** True when an audio frame is too old to play (more than 100 ms late). */
fun audioFrameLate(hostNs: Long, clockOffsetNs: Long, nowNs: Long): Boolean =
    audioAgeMs(hostNs, clockOffsetNs, nowNs) > AUDIO_MAX_LATENCY_MS
