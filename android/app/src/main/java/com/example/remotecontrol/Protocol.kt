package com.example.remotecontrol

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.TreeMap

// Little-endian helpers ------------------------------------------------------

fun putU16(b: ByteArray, off: Int, v: Int) {
    b[off] = (v and 0xFF).toByte()
    b[off + 1] = ((v ushr 8) and 0xFF).toByte()
}

fun putU32(b: ByteArray, off: Int, v: Int) {
    b[off] = (v and 0xFF).toByte()
    b[off + 1] = ((v ushr 8) and 0xFF).toByte()
    b[off + 2] = ((v ushr 16) and 0xFF).toByte()
    b[off + 3] = ((v ushr 24) and 0xFF).toByte()
}

fun putU64(b: ByteArray, off: Int, v: Long) {
    for (i in 0 until 8) b[off + i] = ((v ushr (8 * i)) and 0xFF).toByte()
}

fun u16(b: ByteArray, off: Int): Int =
    (b[off].toInt() and 0xFF) or ((b[off + 1].toInt() and 0xFF) shl 8)

fun u32(b: ByteArray, off: Int): Int =
    (b[off].toInt() and 0xFF) or
        ((b[off + 1].toInt() and 0xFF) shl 8) or
        ((b[off + 2].toInt() and 0xFF) shl 16) or
        ((b[off + 3].toInt() and 0xFF) shl 24)

fun u64(b: ByteArray, off: Int): Long {
    var v = 0L
    for (i in 0 until 8) v = v or ((b[off + i].toLong() and 0xFF) shl (8 * i))
    return v
}

fun hexToBytes(hex: String): ByteArray {
    val clean = hex.trim()
    require(clean.length % 2 == 0) { "hex string must have even length" }
    return ByteArray(clean.length / 2) { i ->
        clean.substring(2 * i, 2 * i + 2).toInt(16).toByte()
    }
}

// Protocol constants ---------------------------------------------------------

const val PROTO_VERSION = 1
const val HEADER_SIZE = 20
const val META_SIZE = 24
const val DEFAULT_MTU = 1200

const val DIR_C2H = 0
const val DIR_H2C = 1

const val T_VIDEO = 0x01
const val T_INPUT = 0x02
const val T_CURSOR = 0x03
const val T_INPUT_ACK = 0x04
const val T_HELLO = 0x10
const val T_HELLO_ACK = 0x11
const val T_KEYFRAME_REQ = 0x12
const val T_PING = 0x13
const val T_PONG = 0x14
const val T_STATS = 0x15
const val T_QUALITY = 0x16
const val T_VIDEO_FEC = 0x17  // host -> phone: video parity fragment (CAP_FEC)
const val T_HELLO_REJECT = 0x17
const val T_IDLE = 0x1B
const val T_PRIVATE = 0x1C
const val T_CLIPBOARD_SET = 0x1D
const val T_CLIPBOARD_GET = 0x1E
const val T_CLIPBOARD_DATA = 0x1F
const val T_CLIPBOARD_ACK = 0x2D  // host -> phone: <u8 status> ack for CLIPBOARD_SET (#127)
const val T_CODEC_REQ = 0x2E  // phone -> host: <u8 codec id> switch the session codec
const val T_CODEC_STATE = 0x2F  // host -> phone: <u8 codec id, u8 status>
const val T_WAKE = 0x20
const val T_WAKE_ACK = 0x21
const val T_ROTATE_CODE = 0x22
const val T_ROTATE_CODE_RESULT = 0x23
const val T_POWER = 0x26
const val T_POWER_RESULT = 0x27
const val T_MONITORS = 0x24
const val T_MONITORS_RESULT = 0x25
const val T_AUDIO = 0x28
const val T_AUDIO_STATE = 0x29
const val T_AUDIO_CONFIG = 0x2A
const val T_CAPTURE_SIZE = 0x2B
const val T_CAPTURE_SIZE_RESULT = 0x2C
const val T_FILE_OFFER = 0x30
const val T_FILE_ACCEPT = 0x31
const val T_FILE_CHUNK = 0x32
const val T_FILE_CHUNK_ACK = 0x33
const val T_FILE_DONE = 0x34
const val T_FILE_RESULT = 0x35
const val T_FILE_CANCEL = 0x36

const val WAKE_NONCE_SIZE = 16
const val WAKE_STATE_RUNNING = 0
const val WAKE_STATE_STARTED = 1
const val WAKE_STATE_STARTING = 2

const val FRAME_FLAG_KEY = 0x01

/** T_IDLE payload: 1 when the phone has had no input for a while. Mirrors pack_idle. */
fun packIdle(idle: Boolean): ByteArray = byteArrayOf(if (idle) 1 else 0)

fun unpackIdle(payload: ByteArray): Boolean {
    if (payload.size != 1) throw ProtocolException("bad idle payload size")
    return payload[0].toInt() != 0
}

/** T_PRIVATE payload: 1 = private mode on, 0 = off. Mirrors pack_private. */
fun packPrivate(on: Boolean): ByteArray = byteArrayOf(if (on) 1 else 0)

fun unpackPrivate(payload: ByteArray): Boolean {
    if (payload.size != 1) throw ProtocolException("bad private payload size")
    return payload[0].toInt() != 0
}

// Capabilities (HELLO / HELLO_ACK). The v1 handshake payload is one version
// byte; a capability block may follow it. Mirrors protocol.py.
const val CAPS_VERSION = 1
const val CAPS_HEAD_SIZE = 6
const val CAPS_MAX_CODECS = 8

const val CAP_FEEDBACK = 0x01
const val CAP_REJECT_REASON = 0x02
const val CAP_AUDIO = 0x04
const val CAP_FILE_TRANSFER = 0x08
const val CAP_FEC = 0x10
const val CAP_CAPTURE_SIZE = 0x40
const val CAP_CODEC_SWITCH = 0x20

const val CODEC_H264 = 1
const val CODEC_HEVC = 2

const val REJECT_BAD_CODE = 1
const val REJECT_BUSY = 2
const val REJECT_APPROVAL = 3
const val REJECT_OLD_VERSION = 4
const val REJECT_IN_USE = 5

data class Caps(val flags: Int, val codecs: List<Int>)

/** Capability block: <u8 version, u32 flags, u8 codec count, codecs>. */
fun packCaps(flags: Int, codecs: List<Int> = listOf(CODEC_H264)): ByteArray {
    val list = codecs.take(CAPS_MAX_CODECS)
    val b = ByteArray(CAPS_HEAD_SIZE + list.size)
    b[0] = CAPS_VERSION.toByte()
    putU32(b, 1, flags)
    b[5] = list.size.toByte()
    for (i in list.indices) b[CAPS_HEAD_SIZE + i] = list[i].toByte()
    return b
}

/** Capabilities from a block at [offset], or null when it is malformed. */
fun unpackCaps(data: ByteArray, offset: Int = 0): Caps? {
    if (data.size - offset < CAPS_HEAD_SIZE) return null
    val version = data[offset].toInt() and 0xFF
    val flags = u32(data, offset + 1)
    val count = data[offset + 5].toInt() and 0xFF
    if (version != CAPS_VERSION || count > CAPS_MAX_CODECS) return null
    if (data.size - offset < CAPS_HEAD_SIZE + count) return null
    val codecs = (0 until count).map { data[offset + CAPS_HEAD_SIZE + it].toInt() and 0xFF }
    return Caps(flags, codecs)
}

/** HELLO payload: protocol version byte + capability block. */
fun packHello(
    flags: Int = CAP_FEEDBACK or CAP_REJECT_REASON,
    codecs: List<Int> = listOf(CODEC_H264),
    phoneId: ByteArray? = null,
): ByteArray {
    val base = byteArrayOf(PROTO_VERSION.toByte()) + packCaps(flags, codecs)
    // Pairing approval (#58): 8-byte phone id after the capability block.
    // Old hosts ignore it; a null id sends the old HELLO.
    if (phoneId == null) return base
    require(phoneId.size == PHONE_ID_SIZE) { "phone id must be 8 bytes" }
    return base + phoneId
}

const val PHONE_ID_SIZE = 8

/** Returns (protocol version, caps); caps is null for an old phone. */
fun parseHello(payload: ByteArray): Pair<Int, Caps?> {
    if (payload.isEmpty()) return 0 to null
    return (payload[0].toInt() and 0xFF) to unpackCaps(payload, 1)
}

/** Capabilities both sides support, or null when the phone sent none. */
fun negotiateCaps(client: Caps?, hostFlags: Int, hostCodecs: List<Int>): Caps? {
    if (client == null) return null
    return Caps(client.flags and hostFlags, client.codecs.filter { it in hostCodecs })
}

/** HELLO_ACK payload: screen block + optional chosen capabilities. */
/** Video codec for a session: HEVC when the host's HELLO_ACK lists it, else H.264. */
fun pickCodec(caps: Caps?): Int =
    if (caps != null && caps.codecs.contains(CODEC_HEVC)) CODEC_HEVC else CODEC_H264

/** Codecs the app lists in HELLO: HEVC only when the phone decoder supports it. */
fun clientCodecs(hevcSupported: Boolean): List<Int> =
    if (hevcSupported) listOf(CODEC_H264, CODEC_HEVC) else listOf(CODEC_H264)

fun packHelloAck(width: Int, height: Int, fps: Int, caps: Caps? = null): ByteArray {
    val b = ByteArray(7)
    putU16(b, 0, width)
    putU16(b, 2, height)
    putU16(b, 4, fps)
    b[6] = 0
    return if (caps == null) b else b + packCaps(caps.flags, caps.codecs)
}

data class HelloAck(val width: Int, val height: Int, val fps: Int, val caps: Caps?)

/** Returns screen info and caps; caps is null for an old host. */
fun unpackHelloAck(payload: ByteArray): HelloAck {
    if (payload.size < 7) throw ProtocolException("short hello ack")
    val caps = if (payload.size > 7) unpackCaps(payload, 7) else null
    return HelloAck(u16(payload, 0), u16(payload, 2), u16(payload, 4), caps)
}

/** HELLO_REJECT reason byte, sent after the 20-byte plaintext header. */
fun packRejectReason(reason: Int): ByteArray {
    if (reason !in REJECT_BAD_CODE..REJECT_IN_USE) {
        throw ProtocolException("unknown reject reason $reason")
    }
    return byteArrayOf(reason.toByte())
}

/** Reason byte from a plaintext HELLO_REJECT datagram, or null for an old host. */
fun parseRejectReason(datagram: ByteArray, offset: Int = 0, length: Int = datagram.size - offset): Int? {
    if (length <= HEADER_SIZE) return null
    return datagram[offset + HEADER_SIZE].toInt() and 0xFF
}

// Feedback packet (T_STATS): phone -> host every 250 ms. Mirrors STATS_FMT in
// protocol.py: frames_received, frames_lost, jitter_us, decode_us, rtt_us and
// requested_bitrate, all u32.
const val STATS_SIZE = 24
const val STATS_BITRATE_MIN = 200_000
const val STATS_BITRATE_MAX = 20_000_000

data class StatsFeedback(
    val framesReceived: Int,
    val framesLost: Int,
    val jitterUs: Int,
    val decodeUs: Int,
    val rttUs: Int,
    val requestedBitrate: Int,
)

fun packStats(
    framesReceived: Int,
    framesLost: Int,
    jitterUs: Int,
    decodeUs: Int,
    rttUs: Int,
    requestedBitrate: Int,
): ByteArray {
    val b = ByteArray(STATS_SIZE)
    putU32(b, 0, framesReceived.coerceAtLeast(0))
    putU32(b, 4, framesLost.coerceAtLeast(0))
    putU32(b, 8, jitterUs.coerceAtLeast(0))
    putU32(b, 12, decodeUs.coerceAtLeast(0))
    putU32(b, 16, rttUs.coerceAtLeast(0))
    putU32(b, 20, requestedBitrate.coerceAtLeast(0))
    return b
}

fun unpackStats(payload: ByteArray): StatsFeedback {
    if (payload.size < STATS_SIZE) throw ProtocolException("short stats packet")
    return StatsFeedback(
        u32(payload, 0), u32(payload, 4), u32(payload, 8),
        u32(payload, 12), u32(payload, 16), u32(payload, 20),
    )
}

// Clipboard text limit: 8192 UTF-8 bytes in one sealed datagram. Longer text
// is cut on a UTF-8 character boundary. Matches CLIPBOARD_MAX_BYTES in
// protocol.py.
const val CLIPBOARD_MAX_BYTES = 8192
const val CLIPBOARD_STATUS_OK = 0
const val CLIPBOARD_STATUS_ERROR = 1

// Input event types and key codes (X11 keysyms) -- match inputs.py -----------
const val EV_MOUSE_MOVE = 1
const val EV_MOUSE_BUTTON = 2
const val EV_WHEEL = 3
const val EV_KEY = 4
const val EV_TEXT = 5
const val EV_CLOSE = 6
const val EV_KEY_EXT = 7 // key with a 32-bit keysym (media keys, above 0xFFFF)

// Lowercase letter keysyms are their ASCII codes: 'a' = 0x61, 'd' = 0x64.
const val KEY_A = 0x61
const val KEY_C = 0x63
const val KEY_D = 0x64
const val KEY_L = 0x6C
const val KEY_S = 0x73
const val KEY_V = 0x76
const val KEY_X = 0x78
const val KEY_Z = 0x7A
const val KEY_SUPER_L = 0xFFEB
const val KEY_CAPS_LOCK = 0xFFE5
const val KEY_BACKSPACE = 0xFF08
const val KEY_TAB = 0xFF09
const val KEY_RETURN = 0xFF0D
const val KEY_ESCAPE = 0xFF1B
const val KEY_LEFT = 0xFF51
const val KEY_UP = 0xFF52
const val KEY_RIGHT = 0xFF53
const val KEY_DOWN = 0xFF54
const val KEY_F1 = 0xFFBE
const val KEY_F2 = 0xFFBF
const val KEY_F3 = 0xFFC0
const val KEY_F4 = 0xFFC1
const val KEY_F5 = 0xFFC2
const val KEY_F6 = 0xFFC3
const val KEY_F7 = 0xFFC4
const val KEY_F8 = 0xFFC5
const val KEY_F9 = 0xFFC6
const val KEY_F10 = 0xFFC7
const val KEY_F11 = 0xFFC8
const val KEY_F12 = 0xFFC9
const val KEY_F13 = 0xFFCA
const val KEY_F14 = 0xFFCB
const val KEY_F15 = 0xFFCC
const val KEY_F16 = 0xFFCD
const val KEY_F17 = 0xFFCE
const val KEY_F18 = 0xFFCF
const val KEY_F19 = 0xFFD0
const val KEY_F20 = 0xFFD1
const val KEY_F21 = 0xFFD2
const val KEY_F22 = 0xFFD3
const val KEY_F23 = 0xFFD4
const val KEY_F24 = 0xFFD5

// Media keys (#139): X11 keysyms above 0xFFFF, so they need EV_KEY_EXT.
const val KEY_MEDIA_PLAY_PAUSE = 0x1008FF14
const val KEY_MEDIA_NEXT = 0x1008FF17
const val KEY_MEDIA_PREV = 0x1008FF16
const val KEY_MEDIA_STOP = 0x1008FF15
const val KEY_MEDIA_MUTE = 0x1008FF12
const val KEY_MEDIA_VOLUME_DOWN = 0x1008FF11
const val KEY_MEDIA_VOLUME_UP = 0x1008FF13

const val MOD_SHIFT = 0x01
const val MOD_CTRL = 0x02
const val MOD_ALT = 0x04
const val MOD_SUPER = 0x08

const val MOUSE_LEFT = 1
const val MOUSE_MIDDLE = 2
const val MOUSE_RIGHT = 3

class ProtocolException(message: String) : Exception(message)

data class Packet(
    val type: Int,
    val flags: Int,
    val session: Int,
    val seq: Int,
    val frameId: Int,
    val fragIndex: Int,
    val fragCount: Int,
    val version: Int = PROTO_VERSION,
)

fun packHeader(p: Packet): ByteArray {
    val b = ByteArray(HEADER_SIZE)
    b[0] = p.version.toByte()
    b[1] = p.type.toByte()
    putU16(b, 2, p.flags)
    putU32(b, 4, p.session)
    putU32(b, 8, p.seq)
    putU32(b, 12, p.frameId)
    putU16(b, 16, p.fragIndex)
    putU16(b, 18, p.fragCount)
    return b
}

fun unpackHeader(data: ByteArray, offset: Int = 0): Packet {
    if (data.size - offset < HEADER_SIZE) throw ProtocolException("short header")
    val version = data[offset].toInt() and 0xFF
    if (version != PROTO_VERSION) throw ProtocolException("unsupported version $version")
    return Packet(
        type = data[offset + 1].toInt() and 0xFF,
        flags = u16(data, offset + 2),
        session = u32(data, offset + 4),
        seq = u32(data, offset + 8),
        frameId = u32(data, offset + 12),
        fragIndex = u16(data, offset + 16),
        fragCount = u16(data, offset + 18),
        version = version,
    )
}

class SecureChannel(
    masterKey: ByteArray,
    val session: Int,
    val direction: Int,
    replayProtect: Boolean = true,
) {
    private val cipher = SessionCipher(masterKey, session, direction, replayProtect)

    fun seal(
        type: Int,
        payload: ByteArray,
        frameId: Int = 0,
        fragIndex: Int = 0,
        fragCount: Int = 0,
        flags: Int = 0,
    ): ByteArray {
        val seq = cipher.nextSeq()
        val pkt = Packet(type, flags, session, seq, frameId, fragIndex, fragCount)
        val header = packHeader(pkt)
        return header + cipher.seal(header, payload, seq)
    }

    fun open(datagram: ByteArray, offset: Int, length: Int): Pair<Packet, ByteArray> {
        if (length < HEADER_SIZE + 16) throw ProtocolException("datagram too short")
        val header = datagram.copyOfRange(offset, offset + HEADER_SIZE)
        val pkt = unpackHeader(header)
        if (pkt.session != session) throw ProtocolException("wrong session")
        val body = datagram.copyOfRange(offset + HEADER_SIZE, offset + length)
        val plain = cipher.open(header, body, pkt.seq)
        return pkt to plain
    }
}

// Video frame reassembly -----------------------------------------------------

class CompletedFrame(
    val frameId: Int,
    val captureNs: Long,
    val encodeNs: Long,
    val width: Int,
    val height: Int,
    val keyframe: Boolean,
    val data: ByteArray,
)

private class PendingFrame(
    val fragCount: Int,
    val captureNs: Long,
    val encodeNs: Long,
    val width: Int,
    val height: Int,
    val keyframe: Boolean,
) {
    val chunks = HashMap<Int, ByteArray>()
    var parity: ByteArray? = null
    var totalLen: Int = -1
}

/** Mirrors protocol.py FrameReassembler: drops old and incomplete frames. */
class FrameReassembler(private val maxPending: Int = 32) {
    private val frames = TreeMap<Int, PendingFrame>()
    private var latestDone = -1
    /** Frames rebuilt from a parity datagram (#135). */
    var recovered = 0
        private set

    fun add(pkt: Packet, payload: ByteArray): CompletedFrame? {
        if (pkt.type != T_VIDEO && pkt.type != T_VIDEO_FEC) return null
        if (payload.size < META_SIZE) throw ProtocolException("short video payload")
        if (pkt.fragCount == 0 || pkt.fragIndex >= pkt.fragCount) {
            throw ProtocolException("bad fragment index")
        }
        if (pkt.frameId <= latestDone) return null

        val pending = frames[pkt.frameId] ?: run {
            if (frames.size >= maxPending) frames.remove(frames.firstKey())
            PendingFrame(
                fragCount = pkt.fragCount,
                captureNs = u64(payload, 0),
                encodeNs = u64(payload, 8),
                width = u16(payload, 16),
                height = u16(payload, 18),
                keyframe = (payload[20].toInt() and FRAME_FLAG_KEY) != 0,
            ).also { frames[pkt.frameId] = it }
        }
        if (pending.fragCount != pkt.fragCount) throw ProtocolException("fragment count mismatch")

        if (pkt.type == T_VIDEO_FEC) {
            if (payload.size - META_SIZE < 4) throw ProtocolException("short parity payload")
            pending.totalLen = u32(payload, META_SIZE)
            pending.parity = payload.copyOfRange(META_SIZE + 4, payload.size)
        } else {
            pending.chunks[pkt.fragIndex] = payload.copyOfRange(META_SIZE, payload.size)
        }
        if (pending.chunks.size < pending.fragCount) {
            val parity = pending.parity ?: return null
            if (pending.totalLen < 0) return null
            var missing = -1
            for (i in 0 until pending.fragCount) {
                if (!pending.chunks.containsKey(i)) {
                    if (missing >= 0) return null  // more than one lost: parity cannot help
                    missing = i
                }
            }
            if (missing < 0) return null
            // Rebuild the one lost chunk: parity XOR all other chunks.
            val acc = parity.copyOf()
            for (c in pending.chunks.values) {
                for (i in c.indices) acc[i] = (acc[i].toInt() xor c[i].toInt()).toByte()
            }
            val known = pending.chunks.values.sumOf { it.size }
            val want = pending.totalLen - known
            if (want < 0 || want > parity.size) return null
            pending.chunks[missing] = acc.copyOfRange(0, want)
            recovered += 1
        }

        val out = ByteArray(0)
        val builder = java.io.ByteArrayOutputStream()
        for (i in 0 until pending.fragCount) {
            val c = pending.chunks[i] ?: return null
            builder.write(c)
        }
        frames.remove(pkt.frameId)
        while (frames.isNotEmpty() && frames.firstKey() < pkt.frameId) frames.remove(frames.firstKey())
        latestDone = pkt.frameId
        return CompletedFrame(
            frameId = pkt.frameId,
            captureNs = pending.captureNs,
            encodeNs = pending.encodeNs,
            width = pending.width,
            height = pending.height,
            keyframe = pending.keyframe,
            data = builder.toByteArray(),
        )
    }
}

// Input encoding -------------------------------------------------------------

// Layout matches inputs.py: <u32 seq><u8 type><body>. Header is 5 bytes.
private const val INPUT_HEADER = 5

fun encodeInputMouseMove(seq: Int, x: Int, y: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_MOUSE_MOVE.toByte()
    putU16(b, 5, x)
    putU16(b, 7, y)
    return b
}

fun encodeInputMouseButton(seq: Int, button: Int, pressed: Boolean, x: Int, y: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 6)
    putU32(b, 0, seq)
    b[4] = EV_MOUSE_BUTTON.toByte()
    b[5] = button.toByte()
    b[6] = (if (pressed) 1 else 0).toByte()
    putU16(b, 7, x)
    putU16(b, 9, y)
    return b
}

fun encodeInputWheel(seq: Int, dx: Int, dy: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_WHEEL.toByte()
    putU16(b, 5, dx and 0xFFFF)
    putU16(b, 7, dy and 0xFFFF)
    return b
}

fun encodeInputKey(seq: Int, keysym: Int, pressed: Boolean, modifiers: Int = 0): ByteArray {
    val b = ByteArray(INPUT_HEADER + 4)
    putU32(b, 0, seq)
    b[4] = EV_KEY.toByte()
    putU16(b, 5, keysym)
    b[7] = (if (pressed) 1 else 0).toByte()
    b[8] = modifiers.toByte()
    return b
}

fun encodeInputKeyExt(seq: Int, keysym: Int, pressed: Boolean, modifiers: Int = 0): ByteArray {
    val b = ByteArray(INPUT_HEADER + 6)
    putU32(b, 0, seq)
    b[4] = EV_KEY_EXT.toByte()
    putU32(b, 5, keysym)
    b[9] = (if (pressed) 1 else 0).toByte()
    b[10] = modifiers.toByte()
    return b
}

fun encodeInputText(seq: Int, text: String): ByteArray {
    val raw = text.toByteArray(Charsets.UTF_8).let { if (it.size > 64) it.copyOf(64) else it }
    val b = ByteArray(INPUT_HEADER + 1 + raw.size)
    putU32(b, 0, seq)
    b[4] = EV_TEXT.toByte()
    b[5] = raw.size.toByte()
    System.arraycopy(raw, 0, b, 6, raw.size)
    return b
}

fun encodeInputClose(seq: Int): ByteArray {
    val b = ByteArray(INPUT_HEADER)
    putU32(b, 0, seq)
    b[4] = EV_CLOSE.toByte()
    return b
}

/**
 * Convert a host clock stamp (monotonic ns) into the client clock.
 * clockOffset = host clock minus client clock, so host time = client time + offset.
 */
fun hostNsToClientNs(hostNs: Long, clockOffsetNs: Long): Long = hostNs - clockOffsetNs

// Unused import guard: keep ByteBuffer/Order referenced for future expansions.
@Suppress("unused")
private fun leBuffer(size: Int): ByteBuffer = ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN)

// Clipboard packets ----------------------------------------------------------

/** Cut text to maxBytes of UTF-8 without splitting a character. */
fun truncateUtf8(text: String, maxBytes: Int = CLIPBOARD_MAX_BYTES): String {
    if (maxBytes <= 0) return ""
    val raw = text.toByteArray(Charsets.UTF_8)
    if (raw.size <= maxBytes) return text
    var end = maxBytes
    while (end > 0 && (raw[end].toInt() and 0xC0) == 0x80) end--
    return String(raw, 0, end, Charsets.UTF_8)
}

/** T_CLIPBOARD_SET payload: UTF-8 text, truncated to the limit. */
fun encodeClipboardText(text: String): ByteArray = truncateUtf8(text).toByteArray(Charsets.UTF_8)

/** T_CLIPBOARD_DATA payload: <u8 status> + UTF-8 text. Mirrors pack_clipboard_data. */
fun packClipboardData(status: Int, text: String): ByteArray {
    require(status == CLIPBOARD_STATUS_OK || status == CLIPBOARD_STATUS_ERROR) {
        "unknown clipboard status"
    }
    val body = encodeClipboardText(text)
    val b = ByteArray(1 + body.size)
    b[0] = status.toByte()
    System.arraycopy(body, 0, b, 1, body.size)
    return b
}

/** Return (status, text) from a T_CLIPBOARD_DATA payload. Mirrors unpack_clipboard_data. */
fun unpackClipboardData(payload: ByteArray): Pair<Int, String> {
    if (payload.isEmpty()) throw ProtocolException("short clipboard payload")
    val status = payload[0].toInt() and 0xFF
    if (status != CLIPBOARD_STATUS_OK && status != CLIPBOARD_STATUS_ERROR) {
        throw ProtocolException("unknown clipboard status $status")
    }
    return status to String(payload, 1, payload.size - 1, Charsets.UTF_8)
}

/** T_CLIPBOARD_ACK payload: <u8 status> for T_CLIPBOARD_SET (#127). Mirrors pack_clipboard_ack. */
fun packClipboardAck(status: Int): ByteArray {
    require(status == CLIPBOARD_STATUS_OK || status == CLIPBOARD_STATUS_ERROR) {
        "unknown clipboard status"
    }
    return byteArrayOf(status.toByte())
}

/** Return the status from a T_CLIPBOARD_ACK payload. Mirrors unpack_clipboard_ack. */
fun unpackClipboardAck(payload: ByteArray): Int {
    if (payload.size != 1) throw ProtocolException("bad clipboard ack payload size")
    val status = payload[0].toInt() and 0xFF
    if (status != CLIPBOARD_STATUS_OK && status != CLIPBOARD_STATUS_ERROR) {
        throw ProtocolException("unknown clipboard status $status")
    }
    return status
}

// Power actions (#50) --------------------------------------------------------

const val POWER_LOCK = 1
const val POWER_SIGNOUT = 2
const val POWER_SLEEP = 3
const val POWER_RESTART = 4
const val POWER_OK = 0
const val POWER_NOT_SUPPORTED = 1
const val POWER_FAILED = 2

/** T_POWER payload: one action byte. Mirrors pack_power. */
fun packPower(action: Int): ByteArray {
    require(action in POWER_LOCK..POWER_RESTART) { "unknown power action" }
    return byteArrayOf(action.toByte())
}

/** T_POWER_RESULT payload: <u8 action, u8 status>. Mirrors pack_power_result. */
fun packPowerResult(action: Int, status: Int): ByteArray {
    require(action in POWER_LOCK..POWER_RESTART) { "unknown power action" }
    require(status in POWER_OK..POWER_FAILED) { "unknown power status" }
    return byteArrayOf(action.toByte(), status.toByte())
}

/** Return (action, status) from a T_POWER_RESULT payload. Mirrors unpack_power_result. */
fun unpackPowerResult(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 2) throw ProtocolException("bad power result payload size")
    return (payload[0].toInt() and 0xFF) to (payload[1].toInt() and 0xFF)
}

// Monitors (#64) -------------------------------------------------------------

const val MONITOR_FLAG_PRIMARY = 0x01

/** One monitor from T_MONITORS_RESULT. */
data class MonitorInfo(
    val index: Int,
    val width: Int,
    val height: Int,
    val primary: Boolean,
)

/** T_MONITORS payload to pick a monitor. Empty payload asks for the list. */
fun packMonitorSelect(index: Int): ByteArray {
    require(index in 0..255) { "monitor index out of range" }
    return byteArrayOf(index.toByte())
}

/** Return (current, monitors) from a T_MONITORS_RESULT payload. Mirrors unpack_monitors_result. */
fun unpackMonitorsResult(payload: ByteArray): Pair<Int, List<MonitorInfo>> {
    if (payload.size < 2) throw ProtocolException("short monitors payload")
    val current = payload[0].toInt() and 0xFF
    val count = payload[1].toInt() and 0xFF
    if (payload.size != 2 + count * 5) throw ProtocolException("bad monitors payload size")
    val list = ArrayList<MonitorInfo>(count)
    for (i in 0 until count) {
        val off = 2 + i * 5
        list.add(
            MonitorInfo(
                i,
                u16(payload, off),
                u16(payload, off + 2),
                (payload[off + 4].toInt() and MONITOR_FLAG_PRIMARY) != 0,
            )
        )
    }
    return current to list
}

// Audio streaming (#137) -----------------------------------------------------

const val AUDIO_HEAD_SIZE = 15
const val AUDIO_FLAG_STEREO = 0x01
const val AUDIO_FLAG_SILENCE = 0x02
const val AUDIO_STATE_OFF = 0
const val AUDIO_STATE_ON = 1
const val AUDIO_STATE_UNAVAILABLE = 2
const val AUDIO_REASON_OK = 0
const val AUDIO_REASON_NO_CAPTURE = 1
const val AUDIO_REASON_NO_CODEC = 2
const val AUDIO_REASON_NOT_SUPPORTED = 3
const val AUDIO_BITRATE_MIN_KBPS = 16
const val AUDIO_BITRATE_MAX_KBPS = 128
const val AUDIO_BITRATE_DEFAULT_KBPS = 64

data class AudioFrame(
    val seq: Int,
    val hostNs: Long,
    val flags: Int,
    val opus: ByteArray,
)

/** T_AUDIO payload: <u32 seq, u64 host_ns, u8 flags, u16 frame_size, opus>. Mirrors pack_audio. */
fun packAudio(seq: Int, hostNs: Long, flags: Int, opus: ByteArray): ByteArray {
    val b = ByteArray(AUDIO_HEAD_SIZE + opus.size)
    putU32(b, 0, seq)
    putU64(b, 4, hostNs)
    b[12] = flags.toByte()
    putU16(b, 13, opus.size)
    System.arraycopy(opus, 0, b, AUDIO_HEAD_SIZE, opus.size)
    return b
}

/** Return (seq, host_ns, flags, opus) from T_AUDIO. Mirrors unpack_audio. */
fun unpackAudio(payload: ByteArray): AudioFrame {
    if (payload.size < AUDIO_HEAD_SIZE) throw ProtocolException("short audio payload")
    val seq = u32(payload, 0)
    val hostNs = u64(payload, 4)
    val flags = payload[12].toInt() and 0xFF
    val frameSize = u16(payload, 13)
    if (payload.size - AUDIO_HEAD_SIZE != frameSize) {
        throw ProtocolException("bad audio frame size")
    }
    return AudioFrame(seq, hostNs, flags, payload.copyOfRange(AUDIO_HEAD_SIZE, payload.size))
}

/** T_AUDIO_STATE payload: <u8 state, u8 reason>. Mirrors pack_audio_state. */
fun packAudioState(state: Int, reason: Int = AUDIO_REASON_OK): ByteArray {
    require(state in AUDIO_STATE_OFF..AUDIO_STATE_UNAVAILABLE) { "unknown audio state" }
    return byteArrayOf(state.toByte(), reason.toByte())
}

/** Return (state, reason) from T_AUDIO_STATE. Mirrors unpack_audio_state. */
fun unpackAudioState(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 2) throw ProtocolException("bad audio state payload size")
    return (payload[0].toInt() and 0xFF) to (payload[1].toInt() and 0xFF)
}

/** T_AUDIO_CONFIG payload. Bitrate is clamped to 16..128 kbps, stereo only. */
fun packAudioConfig(bitrateKbps: Int): ByteArray {
    val bitrate = bitrateKbps.coerceIn(AUDIO_BITRATE_MIN_KBPS, AUDIO_BITRATE_MAX_KBPS)
    val b = ByteArray(4)
    putU16(b, 0, bitrate)
    b[2] = 2
    return b
}

/** Return (bitrate_kbps, channels, reserved) from T_AUDIO_CONFIG. */
fun unpackAudioConfig(payload: ByteArray): Triple<Int, Int, Int> {
    if (payload.size != 4) throw ProtocolException("bad audio config payload size")
    return Triple(u16(payload, 0), payload[2].toInt() and 0xFF, payload[3].toInt() and 0xFF)
}

// Capture resolution (#259) --------------------------------------------------

const val CAPTURE_SIZE_OK = 0
const val CAPTURE_SIZE_NOT_SUPPORTED = 1
const val CAPTURE_SIZE_BAD = 2

/** T_CAPTURE_SIZE payload: <u16 width, u16 height>; 0, 0 = native. */
fun packCaptureSize(width: Int, height: Int): ByteArray {
    require(width in 0..4096 && height in 0..2160) { "capture size out of range" }
    val b = ByteArray(4)
    putU16(b, 0, width)
    putU16(b, 2, height)
    return b
}

/** Return (x, y, visible) from a T_CURSOR payload. Normalized 0..65535. */
fun unpackCursor(payload: ByteArray): Triple<Int, Int, Boolean> {
    if (payload.size != 5) throw ProtocolException("bad cursor payload size")
    return Triple(u16(payload, 0), u16(payload, 2), payload[4].toInt() != 0)
}

/** Return (width, height) from a T_CAPTURE_SIZE_RESULT payload. */
fun unpackCaptureSizeResult(payload: ByteArray): Triple<Int, Int, Int> {
    if (payload.size != 5) throw ProtocolException("bad capture size result payload size")
    return Triple(u16(payload, 0), u16(payload, 2), payload[4].toInt() and 0xFF)
}

// Codec switch (PR 4) ------------------------------------------------------

const val CODEC_SWITCH_OK = 0
const val CODEC_SWITCH_NOT_SUPPORTED = 1
const val CODEC_SWITCH_FAILED = 2

/** T_CODEC_REQ payload: one codec id byte. */
fun packCodecReq(codec: Int): ByteArray {
    require(codec == CODEC_H264 || codec == CODEC_HEVC) { "unknown codec id $codec" }
    return byteArrayOf(codec.toByte())
}

/** Codec id from a T_CODEC_REQ payload, or null when it is malformed. */
fun unpackCodecReq(payload: ByteArray): Int? {
    if (payload.size != 1) return null
    val codec = payload[0].toInt() and 0xFF
    return if (codec == CODEC_H264 || codec == CODEC_HEVC) codec else null
}

/** T_CODEC_STATE payload: <u8 codec id, u8 status>. */
fun packCodecState(codec: Int, status: Int): ByteArray =
    byteArrayOf(codec.toByte(), status.toByte())

/** Return (codec id, status) from a T_CODEC_STATE payload. */
fun unpackCodecState(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 2) throw ProtocolException("bad codec state payload size")
    return (payload[0].toInt() and 0xFF) to (payload[1].toInt() and 0xFF)
}

// File transfer (#138) ------------------------------------------------------

const val FILE_CHUNK_SIZE = 1024
const val FILE_NAME_MAX = 255
const val FILE_MAX_SIZE = 2L * 1024 * 1024 * 1024L

const val FILE_ACCEPT_OK = 0
const val FILE_ACCEPT_REFUSED = 1
const val FILE_ACCEPT_NO_SPACE = 2
const val FILE_ACCEPT_BAD_PATH = 3

const val FILE_RESULT_OK = 0
const val FILE_RESULT_CHECKSUM = 1
const val FILE_RESULT_CANCELLED = 2
const val FILE_RESULT_FAILED = 3

data class FileOffer(val xid: Int, val name: String, val size: Long, val crc32: Int)

private fun isBaseName(name: String): Boolean =
    name.isNotEmpty() && '/' !in name && '\\' !in name && name != "." && name != ".." && '\u0000' !in name

/** T_FILE_OFFER payload: <u32 xid, u16 name_len, u64 size, u32 crc32, utf8 name>. */
fun packFileOffer(xid: Int, name: String, size: Long, crc32: Int): ByteArray {
    val raw = name.toByteArray(Charsets.UTF_8)
    require(raw.isNotEmpty() && raw.size <= FILE_NAME_MAX) { "file name length out of range" }
    require(isBaseName(name)) { "file name must be a base name" }
    require(size in 0..FILE_MAX_SIZE) { "file size out of range" }
    val b = ByteArray(18 + raw.size)
    putU32(b, 0, xid)
    putU16(b, 4, raw.size)
    putU64(b, 6, size)
    putU32(b, 14, crc32)
    System.arraycopy(raw, 0, b, 18, raw.size)
    return b
}

fun unpackFileOffer(payload: ByteArray): FileOffer {
    if (payload.size < 18) throw ProtocolException("bad file offer payload size")
    val xid = u32(payload, 0)
    val nameLen = u16(payload, 4)
    val size = u64(payload, 6)
    val crc32 = u32(payload, 14)
    if (nameLen == 0 || nameLen > FILE_NAME_MAX) throw ProtocolException("bad file name length")
    if (payload.size != 18 + nameLen) throw ProtocolException("bad file offer payload size")
    if (size < 0 || size > FILE_MAX_SIZE) throw ProtocolException("file size out of range")
    val name = String(payload, 18, nameLen, Charsets.UTF_8)
    if (!isBaseName(name)) throw ProtocolException("bad file name")
    return FileOffer(xid, name, size, crc32)
}

/** T_FILE_ACCEPT payload: <u32 xid, u8 status>. */
fun packFileAccept(xid: Int, status: Int): ByteArray {
    require(status in FILE_ACCEPT_OK..FILE_ACCEPT_BAD_PATH) { "unknown file accept status" }
    val b = ByteArray(5)
    putU32(b, 0, xid)
    b[4] = status.toByte()
    return b
}

fun unpackFileAccept(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 5) throw ProtocolException("bad file accept payload size")
    val status = payload[4].toInt() and 0xFF
    if (status !in FILE_ACCEPT_OK..FILE_ACCEPT_BAD_PATH) {
        throw ProtocolException("unknown file accept status $status")
    }
    return u32(payload, 0) to status
}

/** T_FILE_CHUNK payload: <u32 xid, u32 offset, u16 len, bytes data>. */
fun packFileChunk(xid: Int, offset: Int, data: ByteArray): ByteArray {
    require(data.isNotEmpty() && data.size <= FILE_CHUNK_SIZE) { "file chunk length out of range" }
    val b = ByteArray(10 + data.size)
    putU32(b, 0, xid)
    putU32(b, 4, offset)
    putU16(b, 8, data.size)
    System.arraycopy(data, 0, b, 10, data.size)
    return b
}

/** Returns (xid, offset, data). */
fun unpackFileChunk(payload: ByteArray): Triple<Int, Int, ByteArray> {
    if (payload.size < 10) throw ProtocolException("bad file chunk payload size")
    val xid = u32(payload, 0)
    val offset = u32(payload, 4)
    val len = u16(payload, 8)
    if (len == 0 || len > FILE_CHUNK_SIZE) throw ProtocolException("bad file chunk length")
    if (payload.size != 10 + len) throw ProtocolException("bad file chunk payload size")
    return Triple(xid, offset, payload.copyOfRange(10, 10 + len))
}

/** T_FILE_CHUNK_ACK payload: <u32 xid, u32 next_offset>. */
fun packFileChunkAck(xid: Int, nextOffset: Int): ByteArray {
    val b = ByteArray(8)
    putU32(b, 0, xid)
    putU32(b, 4, nextOffset)
    return b
}

fun unpackFileChunkAck(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 8) throw ProtocolException("bad file chunk ack payload size")
    return u32(payload, 0) to u32(payload, 4)
}

/** T_FILE_DONE / T_FILE_CANCEL payload: <u32 xid>. */
fun packFileDone(xid: Int): ByteArray {
    val b = ByteArray(4)
    putU32(b, 0, xid)
    return b
}

fun unpackFileDone(payload: ByteArray): Int {
    if (payload.size != 4) throw ProtocolException("bad file id payload size")
    return u32(payload, 0)
}

fun unpackFileCancel(payload: ByteArray): Int = unpackFileDone(payload)

/** T_FILE_RESULT payload: <u32 xid, u8 status>. */
fun packFileResult(xid: Int, status: Int): ByteArray {
    require(status in FILE_RESULT_OK..FILE_RESULT_FAILED) { "unknown file result status" }
    val b = ByteArray(5)
    putU32(b, 0, xid)
    b[4] = status.toByte()
    return b
}

fun unpackFileResult(payload: ByteArray): Pair<Int, Int> {
    if (payload.size != 5) throw ProtocolException("bad file result payload size")
    val status = payload[4].toInt() and 0xFF
    if (status !in FILE_RESULT_OK..FILE_RESULT_FAILED) {
        throw ProtocolException("unknown file result status $status")
    }
    return u32(payload, 0) to status
}

// Wake packets ---------------------------------------------------------------

/** T_WAKE payload: <u64 unix_time_ns><16-byte nonce>. Mirrors pack_wake. */
fun packWake(unixTimeNs: Long, nonce: ByteArray): ByteArray {
    require(nonce.size == WAKE_NONCE_SIZE) { "wake nonce must be 16 bytes" }
    require(unixTimeNs >= 0) { "wake time out of range" }
    val b = ByteArray(8 + WAKE_NONCE_SIZE)
    putU64(b, 0, unixTimeNs)
    System.arraycopy(nonce, 0, b, 8, WAKE_NONCE_SIZE)
    return b
}

fun unpackWake(payload: ByteArray): Pair<Long, ByteArray> {
    if (payload.size != 8 + WAKE_NONCE_SIZE) throw ProtocolException("bad wake payload size")
    return u64(payload, 0) to payload.copyOfRange(8, 8 + WAKE_NONCE_SIZE)
}

/** T_WAKE_ACK payload: <16-byte nonce><u8 state><u8 reserved>. Mirrors pack_wake_ack. */
fun packWakeAck(nonce: ByteArray, state: Int): ByteArray {
    require(nonce.size == WAKE_NONCE_SIZE) { "wake nonce must be 16 bytes" }
    require(state in WAKE_STATE_RUNNING..WAKE_STATE_STARTING) { "unknown wake state" }
    val b = ByteArray(WAKE_NONCE_SIZE + 2)
    System.arraycopy(nonce, 0, b, 0, WAKE_NONCE_SIZE)
    b[WAKE_NONCE_SIZE] = state.toByte()
    return b
}

fun unpackWakeAck(payload: ByteArray): Pair<ByteArray, Int> {
    if (payload.size != WAKE_NONCE_SIZE + 2) throw ProtocolException("bad wake ack payload size")
    val state = payload[WAKE_NONCE_SIZE].toInt() and 0xFF
    if (state !in WAKE_STATE_RUNNING..WAKE_STATE_STARTING) {
        throw ProtocolException("unknown wake state $state")
    }
    return payload.copyOfRange(0, WAKE_NONCE_SIZE) to state
}

/**
 * Seals and opens T_WAKE / T_WAKE_ACK with the wake keys. Mirrors WakeChannel
 * in protocol.py: wake keys, no replay window (the helper dedupes by nonce).
 */
class WakeChannel(masterKey: ByteArray, val session: Int, val direction: Int) {
    private val cipher = SessionCipher(masterKey, session, direction, replayProtect = false, wake = true)

    fun seal(type: Int, payload: ByteArray): ByteArray {
        if (type != T_WAKE && type != T_WAKE_ACK) {
            throw ProtocolException("not a wake packet type: $type")
        }
        val seq = cipher.nextSeq()
        val header = packHeader(Packet(type, 0, session, seq, 0, 0, 0))
        return header + cipher.seal(header, payload, seq)
    }

    fun open(datagram: ByteArray, offset: Int = 0, length: Int = datagram.size - offset): Pair<Packet, ByteArray> {
        if (length < HEADER_SIZE + 16) throw ProtocolException("datagram too short")
        val header = datagram.copyOfRange(offset, offset + HEADER_SIZE)
        val pkt = unpackHeader(header)
        if (pkt.session != session) throw ProtocolException("wrong session")
        if (pkt.type != T_WAKE && pkt.type != T_WAKE_ACK) {
            throw ProtocolException("not a wake packet type: ${pkt.type}")
        }
        val body = datagram.copyOfRange(offset + HEADER_SIZE, offset + length)
        val plain = cipher.open(header, body, pkt.seq)
        return pkt to plain
    }
}
