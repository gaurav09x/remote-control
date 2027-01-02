package com.example.remotecontrol

import android.view.Surface
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import java.util.ArrayDeque
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max

/** Input resend delay: at least 30 ms, and at least one ping RTT when known (#48). */
const val INPUT_RESEND_MIN_NS = 30_000_000L

/** Capabilities the app advertises in HELLO: feedback, reject reason and FEC. */
const val CLIENT_CAPS_FLAGS = CAP_FEEDBACK or CAP_REJECT_REASON or CAP_AUDIO or CAP_FEC or CAP_CAPTURE_SIZE or CAP_FILE_TRANSFER or CAP_CODEC_SWITCH

/** One file the phone sends (#138): local copy, base name and crc32. */
class FileSend(val file: java.io.File, val name: String, val crc32: Int)

fun inputResendNs(pingMs: Double): Long {
    if (pingMs.isNaN() || pingMs <= 0.0) return INPUT_RESEND_MIN_NS
    return max(INPUT_RESEND_MIN_NS, (pingMs * 1_000_000.0).toLong())
}

/** Clipboard resend delay: at least 300 ms, and at least one ping RTT when known (#127). */
const val CLIPBOARD_RETRY_MIN_NS = 300_000_000L

fun clipboardRetryNs(pingMs: Double): Long {
    if (pingMs.isNaN() || pingMs <= 0.0) return CLIPBOARD_RETRY_MIN_NS
    return max(CLIPBOARD_RETRY_MIN_NS, (pingMs * 1_000_000.0).toLong())
}

/** One in-flight clipboard request: payload and send time, retried once (#127). */
class ClipboardRetry(val payload: ByteArray, val sentNs: Long) {
    fun retryDue(nowNs: Long, retryNs: Long): Boolean = nowNs - sentNs >= retryNs
}

/** Link watchdog: true when no valid packet from the host arrived for 3 s.
 *  The phone pings every 500 ms and the host answers with PONG even when the
 *  laptop screen is still and the host sends no video, so a still screen does
 *  not look like a dead link. */
fun linkWatchdogExpired(nowNs: Long, lastHostNs: Long): Boolean =
    lastHostNs > 0 && nowNs - lastHostNs > 3_000_000_000L

/**
 * Phone-side remote session: UDP transport, handshake, video reassembly and
 * MediaCodec decode, plus reliable-enough input sending. Protocol matches
 * agent/remotecontrol/client.py and docs/PROTOCOL.md.
 */
class RemoteSession(
    host: String,
    port: Int,
    private val code: String,
    hostIdHex: String,
    private val listener: Listener,
    relayHost: String = "",
    relayPort: Int = 0,
    private val room: String = "",
    private val phoneIdHex: String = "",
) {
    /** True while the laptop asks its user to approve this phone (#58). */
    @Volatile
    var approvalPending: Boolean = false
        private set
    private val phoneId: ByteArray? =
        if (phoneIdHex.length == 16) {
            ByteArray(8) { i -> phoneIdHex.substring(i * 2, i * 2 + 2).toInt(16).toByte() }
        } else null
    interface Listener {
        fun onConnected(width: Int, height: Int, fps: Int, handshakeMs: Double)
        fun onStats(text: String)

        /** The first decoded frame is on screen. */
        fun onFirstFrame() {}

        /** The HELLO / HELLO_ACK handshake started. */
        fun onHandshake() {}

        /** The laptop asks its user to approve this phone (#58). */
        fun onApprovalPending() {}

        /** Reply to requestClipboard(): status 0 = ok, 1 = laptop clipboard unavailable. */
        fun onClipboard(status: Int, text: String)

        /** Ack for sendClipboardText(): status 0 = set, 1 = laptop clipboard unavailable (#127). */
        fun onClipboardAck(status: Int) {}

        /** Reply to requestRotateCode(): the new pairing code. */
        fun onRotateCodeResult(newCode: String)

        /** Reply to requestPower(): status 0 = ok, 1 = not supported, 2 = failed. */
        fun onPowerResult(action: Int, status: Int)
        /** Reply to requestMonitors() or selectMonitor(): current index and list. */
        fun onMonitors(current: Int, monitors: List<MonitorInfo>)

        /** Reply to requestCaptureSize(): status 0 = ok, 1 = not supported, 2 = bad. */
        fun onCaptureSize(width: Int, height: Int, status: Int) {}

        /** Host AUDIO_STATE reply or audio failure (#137): state 0 off, 1 on, 2 unavailable. */
        fun onAudioState(state: Int, reason: Int) {}

        /** Pointer echo from the host (#262, D3): x and y normalized 0..65535. */
        fun onCursor(x: Int, y: Int, visible: Boolean) {}

        /** File send progress or result (#138). [sent] of [total] bytes. */
        fun onFileState(state: FileSendState, sent: Long, total: Long, message: String) {}

        /** The phone fell back from HEVC to H.264 (PR 4): skip HEVC next time. */
        fun onCodecFallback() {}

        /** retryable=false means the pair was rejected (bad code/host id): do
         *  not retry, because every failed HELLO counts toward the host's
         *  lockout after 10 failures in 60 s. */
        fun onError(message: String, retryable: Boolean)
    }

    private val hostAddress: InetAddress = InetAddress.getByName(host)
    private val directSocket = InetSocketAddress(hostAddress, port)
    // Session target: the host directly, or the relay after a fallback.
    @Volatile
    private var targetSocket = directSocket
    private val relayAddress: InetAddress? =
        if (relayHost.isNotBlank() && relayPort > 0) InetAddress.getByName(relayHost) else null
    private val relaySocket: InetSocketAddress? =
        relayAddress?.let { InetSocketAddress(it, relayPort) }
    private val useRelay = relaySocket != null && room.isNotBlank()
    /** "direct" or "relay" once connected; shown in the stats overlay. */
    @Volatile
    var path = ""
        private set
    /** Capabilities agreed with the host in HELLO_ACK; null with an old host. */
    @Volatile
    var caps: Caps? = null
        private set
    /** Video codec picked from HELLO_ACK: HEVC when both sides list it, else H.264. */
    @Volatile
    var videoCodec: Int = CODEC_H264
        private set
    /** True when the last session to this laptop fell back to H.264 (PR 4). */
    var skipHevc: Boolean = false
    private val hevcSupported: Boolean by lazy { !skipHevc && decoderSupportsHevc() }
    private var codecAsked = false
    private var firstHevcKeyframeNs = 0L
    /** HELLO_REJECT reason byte; null with an old host or no answer yet. */
    @Volatile
    var rejectReason: Int? = null
        private set
    private val hostId = hexToBytes(hostIdHex)
    private val sessionId: Int = java.security.SecureRandom().nextInt().let { if (it == 0) 1 else it }
    // PBKDF2 (600k rounds) takes seconds on a slow device. Derive the keys
    // on the receiver thread, not in the constructor on the UI thread.
    private val master by lazy(LazyThreadSafetyMode.SYNCHRONIZED) {
        Crypto.deriveMasterKey(code, hostId)
    }
    private val c2h by lazy { SecureChannel(master, sessionId, DIR_C2H) }
    private val h2c by lazy { SecureChannel(master, sessionId, DIR_H2C) }
    @Volatile
    private var keysReady = false
    private val socket = DatagramSocket().apply {
        soTimeout = 20
        receiveBufferSize = 1 shl 20
        sendBufferSize = 1 shl 20
    }
    private val running = AtomicBoolean(false)
    private val pendingLock = Any()
    private val pending = HashMap<Int, PendingInput>()
    private var inputSeq = 0

    private var screenWidth = 0
    private var screenHeight = 0
    private var screenFps = 0
    private var handshakeMs = 0.0
    private var decoder: H264Decoder? = null
    private val reassembler = FrameReassembler()
    private var receiverThread: Thread? = null
    private var inputThread: Thread? = null
    private var pendingSurface: Surface? = null

    // Stats ------------------------------------------------------------------
    @Volatile
    private var framesReceived = 0
    @Volatile
    private var framesDropped = 0
    @Volatile
    private var keyframesReceived = 0
    private var keyframeRequests = 0
    @Volatile
    private var decodeErrors = 0
    @Volatile
    private var inputLost = 0
    private var cursorUpdates = 0
    private var lastFrameId = -1
    private val frameGate = SessionUi.FrameGate()
    @Volatile
    private var lastHostNs = 0L
    private var lastRenderedNs = 0L
    private var lastKeyframeReqNs = 0L
    private var clockOffsetNs = Long.MIN_VALUE // host clock minus client clock
    @Volatile
    private var pingMs = Double.NaN
    private val pingHistory = ArrayDeque<Double>()
    private var lastPingSentNs = 0L
    private var statsBytes = 0L
    @Volatile
    private var pendingQuality: ByteArray? = null
    private val decodeMs = ArrayDeque<Double>()
    private val e2eMs = ArrayDeque<Double>()
    private val inputRttMs = ArrayDeque<Double>()
    private var statsStartNs = System.nanoTime()
    private var statsFrames = 0
    // Last values of the stats overlay, for the diagnostics block (#56).
    @Volatile
    private var lastFps = Double.NaN
    @Volatile
    private var lastKbps = Double.NaN
    private var lastStatsSentNs = 0L
    // Idle-aware streaming: no input for 20 s -> T_IDLE(1); next input -> T_IDLE(0).
    private val idleAfterNs = 20_000_000_000L
    @Volatile
    private var idle = false
    @Volatile
    private var lastInputNs = 0L
    // Adaptive bitrate: step fps/bitrate down on loss or high RTT, up on recovery.
    private val adaptive = AdaptiveBitrate(startStep = QUALITY_STEPS.lastIndex)
    private val adaptLock = Any()
    private var adaptReceived = 0
    private var adaptLost = 0
    // Link feedback (T_STATS): counters for the 250 ms window, sent by the
    // input thread when the host advertised CAP_FEEDBACK.
    @Volatile
    private var requestedBitrate = 0
    private var fbLastSentNs = 0L
    @Volatile
    private var fbFrames = 0
    @Volatile
    private var fbLost = 0
    private var fbJitterUsSum = 0L
    private var fbJitterN = 0
    private var fbDecodeUsSum = 0L
    private var fbDecodeN = 0
    private var lastE2eUs = -1L
    // Private mode (#51): set by the phone, echoed by the host (a stop from the
    // laptop also updates this).
    @Volatile
    var privateMode = false
        private set
    @Volatile
    private var pendingPrivate: Boolean? = null
    /** View-only mode (#129): drop touch, mouse and key input. The idle timer
     *  stays off so the host keeps sending video. */
    @Volatile
    var viewOnly = false
    // Clipboard text (#26): set by the UI thread, sent by the input thread.
    @Volatile
    private var pendingClipboardSet: ByteArray? = null
    @Volatile
    private var pendingClipboardGet = false
    private val clipboardLock = Any()
    private var clipboardSetOut: ClipboardRetry? = null
    private var clipboardGetOut: ClipboardRetry? = null

    @Volatile
    private var pendingRotateCode = false
    @Volatile
    private var pendingPower: Int? = null
    // Chosen monitor to select after the handshake (#136). 0 = keep the host
    // monitor, so the phone does not send a select packet for the main one.
    @Volatile
    var preferredMonitor: Int = 0

    // Monitors (#64): set by the UI thread, sent by the input thread.
    @Volatile
    private var pendingMonitorsList = false
    @Volatile
    private var pendingMonitorSelect: Int? = null
    // Capture resolution (#259): width/height requested by the UI thread.
    @Volatile
    private var pendingCaptureSize: Pair<Int, Int>? = null
    // Audio (#137): off by default; the panel switch asks the host.
    @Volatile
    var audioState = AUDIO_STATE_OFF
        private set
    @Volatile
    var audioReason = AUDIO_REASON_OK
        private set
    @Volatile
    private var audioWanted = false
    @Volatile
    private var pendingAudio: Boolean? = null
    @Volatile
    private var pendingAudioFailure = false
    private val audioSupported by lazy { opusDecoderAvailable() }
    private var audioPlayer: AudioPlayer? = null

    // File send (#138): one active send, driven by the input thread.
    private val fileLock = Any()
    private var fileCurrent: FileSend? = null
    private var fileLast: FileSend? = null
    private var fileXid = 0
    private var fileState = FileSendState.IDLE
    private var fileWindow: FileSendWindow? = null
    private var fileSent = 0L
    private var fileTotal = 0L
    private var fileError = ""
    private var fileOfferNs = 0L
    private var fileDoneNs = 0L
    private var fileLastChunkNs = 0L
    private var fileLastNotifyNs = 0L
    private var fileWantSend = false
    private var fileWantCancel = false
    private var fileWantRetry = false
    private var fileStream: java.io.RandomAccessFile? = null

    private class PendingInput(
        val payload: ByteArray,
        val firstSentNs: Long,
        var lastSentNs: Long,
        var attempts: Int = 1,
    )

    // Public API -------------------------------------------------------------

    fun start(surface: Surface) {
        synchronized(this) {
            pendingSurface = surface
        }
        if (!running.compareAndSet(false, true)) return
        lastRenderedNs = System.nanoTime()
        receiverThread = Thread({ receiveLoop(surface) }, "rc-recv").also { it.start() }
    }

    fun stop() {
        if (running.getAndSet(false)) {
            try {
                sendInput(force = true) { seq -> encodeInputClose(seq) }
            } catch (_: Exception) {
            }
        }
        try {
            socket.close()
        } catch (_: Exception) {
        }
        receiverThread?.interrupt()
        inputThread?.interrupt()
        try {
            decoder?.release()
        } catch (_: Exception) {
        }
        decoder = null
        stopAudioPlayer()
        // An active file send ends with the session (#138).
        synchronized(fileLock) {
            val wasActive = fileCurrent != null
            closeFileStreamLocked()
            fileWindow = null
            fileCurrent = null
            fileSent = 0L
            fileError = ""
            if (wasActive) {
                fileState = FileSendState.IDLE
                notifyFileLocked(force = true)
            }
        }
    }

    fun sendMouseMove(x: Int, y: Int) = sendInput { seq -> encodeInputMouseMove(seq, x, y) }
    fun sendMouseButton(button: Int, pressed: Boolean, x: Int, y: Int) =
        sendInput { seq -> encodeInputMouseButton(seq, button, pressed, x, y) }
    fun sendWheel(dx: Int, dy: Int) = sendInput { seq -> encodeInputWheel(seq, dx, dy) }
    fun sendKey(keysym: Int, pressed: Boolean, modifiers: Int = 0) =
        sendInput { seq -> encodeInputKey(seq, keysym, pressed, modifiers) }

    /** Key with a 32-bit keysym, for media keys above 0xFFFF (#139). */
    fun sendKeyExt(keysym: Int, pressed: Boolean, modifiers: Int = 0) =
        sendInput { seq -> encodeInputKeyExt(seq, keysym, pressed, modifiers) }
    fun sendText(text: String) = sendInput { seq -> encodeInputText(seq, text) }

    /** Turn private mode on or off on the host (blank screen + mute).
     *  Queued for the input thread, like sendQuality. */
    fun setPrivate(on: Boolean) {
        pendingPrivate = on
    }

    /** Put text on the laptop clipboard (UTF-8, cut to 8192 bytes).
     *  Called from the UI thread: queued for the input thread, like sendQuality. */
    fun sendClipboardText(text: String) {
        val payload = encodeClipboardText(text)
        if (payload.isEmpty()) return
        pendingClipboardSet = payload
    }

    /** Ask the laptop for its clipboard text. The reply comes to onClipboard().
     *  Called from the UI thread: queued for the input thread. */
    fun requestClipboard() {
        pendingClipboardGet = true
    }

    /** Ask the host to rotate the pairing code. The reply comes to onRotateCodeResult().
     *  Called from the UI thread: queued for the input thread. */
    fun requestRotateCode() {
        pendingRotateCode = true
    }

    /** Ask the laptop to lock, sign out, sleep or restart. The reply comes to
     *  onPowerResult(). Called from the UI thread: queued for the input thread. */
    fun requestPower(action: Int) {
        pendingPower = action
    }

    /** Send a power action now, before the session closes (#258).
     *  Stops the input thread first, so only this thread seals with c2h. */
    fun sendPowerBeforeClose(action: Int) {
        val t = inputThread
        if (t != null && t !== Thread.currentThread()) {
            t.interrupt()
            try {
                t.join(300)
            } catch (_: InterruptedException) {
            }
        }
        if (!keysReady) return
        // onDestroy runs on the main thread, where Android blocks UDP sends
        // (NetworkOnMainThreadException). Send on a short worker and wait for
        // it, so the packet leaves before stop() closes the socket (#258).
        val sender = Thread({
            try {
                sendRaw(c2h.seal(T_POWER, packPower(action)))
            } catch (_: Exception) {
            }
        }, "rc-power-close")
        sender.start()
        try {
            sender.join(400)
        } catch (_: InterruptedException) {
        }
    }

    /** Ask the host for its monitor list. The reply comes to onMonitors().
     *  Called from the UI thread: queued for the input thread. */
    fun requestMonitors() {
        pendingMonitorsList = true
    }

    /** Ask the host to share monitor `index`. The reply comes to onMonitors()
     *  and the next keyframe has the new size. Called from the UI thread. */
    fun selectMonitor(index: Int) {
        pendingMonitorSelect = index
    }

    /** Ask the host for a capture size in pixels. 0, 0 means native size.
     *  The reply comes to onCaptureSize(). Called from the UI thread. */
    fun requestCaptureSize(width: Int, height: Int) {
        pendingCaptureSize = Pair(width, height)
    }

    /** Turn phone sound on or off (#137). Queued for the input thread.
     *  On sends AUDIO_CONFIG then AUDIO_STATE(1); off sends AUDIO_STATE(0). */
    fun setAudio(on: Boolean) {
        audioWanted = on
        pendingAudio = on
    }
    // File send (#138) -------------------------------------------------------
    /** True when the host agreed to file transfer in HELLO_ACK. */
    fun fileTransferSupported(): Boolean {
        val c = caps ?: return false
        return (c.flags and CAP_FILE_TRANSFER) != 0
    }
    /** Start sending one file. Called from the UI thread; the input thread
     *  sends the offer and chunks. Does nothing when the host has no flag. */
    fun sendFile(send: FileSend) {
        synchronized(fileLock) {
            if (!fileTransferSupported()) {
                fileState = FileSendState.FAILED
                fileError = "The laptop does not accept files"
                fileTotal = send.file.length()
                fileSent = 0L
                notifyFileLocked(force = true)
                return
            }
            fileCurrent = send
            fileLast = send
            fileWantSend = true
            fileWantCancel = false
            fileWantRetry = false
            fileState = FileSendState.WAITING
            fileTotal = send.file.length()
            fileSent = 0L
            fileError = ""
            notifyFileLocked(force = true)
        }
    }
    /** Cancel the active send, or clear a finished row. UI thread. */
    fun cancelFileSend() {
        synchronized(fileLock) {
            if (fileCurrent == null) return
            fileWantCancel = true
        }
    }
    /** Send the same file again after a failure or a cancel. UI thread. */
    fun retryFileSend() {
        synchronized(fileLock) {
            val last = fileLast ?: return
            if (FileTransfer.canRetry(fileState)) {
                fileCurrent = last
                fileWantSend = true
                fileWantCancel = false
                fileWantRetry = false
                fileState = FileSendState.WAITING
                fileSent = 0L
                fileError = ""
                notifyFileLocked(force = true)
            }
        }
    }

    /** Ask the host for a new video fps and bitrate (bits/s).
     *  Called from the UI thread: the packet is queued and sent by the
     *  background input thread (Android blocks socket sends on the main
     *  thread). */
    fun sendQuality(fps: Int, bitrate: Int) {
        requestedBitrate = bitrate
        val p = ByteArray(6)
        putU16(p, 0, fps)
        putU32(p, 2, bitrate)
        pendingQuality = p
    }

    /** The live link summary from `summarizeConnection` (#200, #49). */
    fun linkSummary(): ConnectionReport {
        val pings = synchronized(pingHistory) { pingHistory.toList() }
        return summarizeConnection(pings, framesReceived, framesDropped)
    }

    /** Read-only connection report: ping, jitter, frame loss and a score (#49). */
    fun connectionReport(): String {
        val received = framesReceived
        val dropped = framesDropped
        val r = linkSummary()
        val total = received + dropped
        return buildString {
            append("Score: ${r.score}: ${r.reason}\n")
            append("Ping: min ${fmt1(r.pingMinMs)} ms, avg ${fmt1(r.pingAvgMs)} ms\n")
            append("Jitter: ${fmt1(r.jitterMs)} ms\n")
            append("Frame loss: ${fmt1(r.lossPercent)}% ($dropped of $total frames)\n")
            append("Path: ${if (path.isEmpty()) "?" else path}")
        }
    }

    /** The numbers of this session for the diagnostics block (#56). */
    fun numbers(): SessionNumbers = SessionNumbers(
        pingMs = pingMs,
        fps = lastFps,
        kbps = lastKbps,
        framesDropped = framesDropped,
        decodeP50Ms = synchronized(decodeMs) { percentile(decodeMs, 50.0) },
        e2eP50Ms = synchronized(e2eMs) { percentile(e2eMs, 50.0) },
        decodeP99Ms = synchronized(decodeMs) { percentile(decodeMs, 99.0) },
        e2eP99Ms = synchronized(e2eMs) { percentile(e2eMs, 99.0) },
        inputLost = inputLost,
        keyframes = keyframesReceived,
        decoderErrors = decodeErrors,
    )

    /** Manual quality preset (0 = Low .. 2 = High). Resets adaptive cooldown. */
    fun setManualQuality(index: Int) {
        val i = index.coerceIn(0, QUALITY_STEPS.lastIndex)
        adaptive.setManual(i, System.nanoTime())
        sendQuality(QUALITY_STEPS[i].fps, QUALITY_STEPS[i].bitrateBps)
    }

    // Handshake --------------------------------------------------------------

    private enum class Handshake { OK, REJECTED, TIMEOUT }

    /** Ask the relay room for the host address; the reply also tells the
     *  relay our public address so it can forward our HELLO in the fallback. */
    private fun relayJoin() {
        val sock = relaySocket ?: return
        val join = org.json.JSONObject()
            .put("t", "join").put("room", room)
            .put("auth", Crypto.relayRoomAuth(master, room))
            .toString().toByteArray(Charsets.UTF_8)
        try {
            socket.send(DatagramPacket(join, join.size, sock))
        } catch (_: Exception) {
        }
    }

    /** Send HELLO to one target until HELLO_ACK, HELLO_REJECT or the time ends. */
    private fun tryPath(
        hello: ByteArray,
        target: InetSocketAddress,
        startNs: Long,
        untilNs: Long,
    ): Handshake {
        var nextSend = 0L
        val buf = ByteArray(65535)
        val pkt = DatagramPacket(buf, buf.size)
        val isRelay = target == relaySocket
        while (System.nanoTime() < (if (approvalPending) maxOf(untilNs, startNs + 70_000_000_000L) else untilNs)) {
            val now = System.nanoTime()
            if (now >= nextSend) {
                try {
                    socket.send(DatagramPacket(hello, hello.size, target))
                    if (isRelay) relayJoin()
                } catch (_: Exception) {
                    return Handshake.TIMEOUT
                }
                // 0.5 s between HELLO tries. A reachable host answers the first
                // one (ACK or REJECT), so a bad code never trips the host's
                // 10-failure lockout.
                nextSend = now + 500_000_000L
            }
            pkt.length = buf.size
            try {
                socket.receive(pkt)
            } catch (_: SocketTimeoutException) {
                continue
            }
            if (pkt.address != target.address || pkt.port != target.port) continue
            try {
                val plainHeader = unpackHeader(buf, pkt.offset)
                if (plainHeader.session == sessionId && plainHeader.type == T_HELLO_REJECT) {
                    val reason = parseRejectReason(buf, pkt.offset, pkt.length)
                    rejectReason = reason
                    if (reason == REJECT_APPROVAL) {
                        // #58: the laptop asks its user. Keep sending HELLO
                        // until the user approves (ACK) or denies (reject).
                        if (!approvalPending) listener.onApprovalPending()
                        approvalPending = true
                        continue
                    }
                    return Handshake.REJECTED
                }
                val (header, payload) = h2c.open(buf, pkt.offset, pkt.length)
                if (header.type == T_HELLO_ACK && payload.size >= 7) {
                    val ack = unpackHelloAck(payload)
                    screenWidth = ack.width
                    screenHeight = ack.height
                    screenFps = ack.fps
                    caps = ack.caps
                    videoCodec = pickCodec(ack.caps)
                    handshakeMs = (System.nanoTime() - startNs) / 1e6
                    return if (screenWidth > 0 && screenHeight > 0) Handshake.OK else Handshake.TIMEOUT
                }
            } catch (_: Exception) {
                // Not for this session or corrupted: keep waiting.
            }
        }
        return Handshake.TIMEOUT
    }

    private fun handshake(): Handshake {
        listener.onHandshake()
        val startNs = System.nanoTime()
        // #58: an unknown phone may wait up to 60 s for the user to approve it.
        val approvalEnd = startNs + 70_000_000_000L
        fun pathDeadline(): Long = if (approvalPending) approvalEnd else startNs + 3_000_000_000L
        val hello = c2h.seal(
            T_HELLO,
            packHello(clientCapsFlags(audioSupported), clientCodecs(hevcSupported), phoneId),
        )
        if (useRelay) {
            // Direct path first; the relay is the fallback when no HELLO_ACK
            // arrives within the direct timeout (1.5 s).
            relayJoin()
            val directUntil = minOf(pathDeadline(), System.nanoTime() + 1_500_000_000L)
            val direct = tryPath(hello, directSocket, startNs, directUntil)
            if (direct == Handshake.OK) {
                targetSocket = directSocket
                path = "direct"
            } else if (direct == Handshake.REJECTED) {
                return Handshake.REJECTED
            } else {
                val relayed = tryPath(hello, relaySocket!!, startNs, pathDeadline())
                if (relayed != Handshake.OK) return relayed
                targetSocket = relaySocket
                path = "relay"
            }
        } else {
            val direct = tryPath(hello, directSocket, startNs, pathDeadline())
            if (direct != Handshake.OK) return direct
            targetSocket = directSocket
            path = "direct"
        }
        android.util.Log.i("RemoteSession", "path=$path")
        val codecName = if (videoCodec == CODEC_HEVC) "hevc" else "h264"
        android.util.Log.i(
            "RemoteSession",
            "codec=$codecName capsFlags=0x${(caps?.flags ?: 0).toString(16)}",
        )
        return Handshake.OK
    }

    // Receive loop -----------------------------------------------------------

    private fun receiveLoop(surface: Surface) {
        try {
            c2h
            h2c
            keysReady = true
            when (handshake()) {
                Handshake.OK -> Unit
                Handshake.REJECTED -> {
                    // The host answered and refused this code/host id: do not
                    // retry (it would trip the host's 10-failure lockout).
                    if (rejectReason == REJECT_APPROVAL) {
                        listener.onError("The laptop did not approve this phone. Approve it on the laptop and try again.", false)
                    } else if (rejectReason == REJECT_IN_USE) {
                        listener.onError("Another phone is already connected to this laptop. Close that session and try again.", false)
                    } else {
                        listener.onError("Pairing code or host id was rejected. Check them and try again.", false)
                    }
                    return
                }
                Handshake.TIMEOUT -> {
                    // No answer: host down, wrong address or no network. Retry.
                    listener.onError("No answer from the host at $hostAddress:${directSocket.port}. Check the laptop is on and on the same Wi-Fi. Retrying...", true)
                    return
                }
            }
            decoder = try {
                H264Decoder(surface, screenWidth, screenHeight, videoCodec, screenFps)
            } catch (_: Exception) {
                requestCodecSwitch(CODEC_H264)
                null
            }
            lastHostNs = System.nanoTime()
            lastInputNs = System.nanoTime()
            idle = false
            listener.onConnected(screenWidth, screenHeight, screenFps, handshakeMs)
            // #136: select the monitor saved for this laptop. The reply comes
            // to onMonitors() with the new size.
            val wantMonitor = preferredMonitor
            if (wantMonitor > 0) {
                try {
                    sendRaw(c2h.seal(T_MONITORS, packMonitorSelect(wantMonitor)))
                } catch (_: Exception) {
                }
            }
            inputThread = Thread({ inputLoop() }, "rc-input").also { it.start() }

            val buf = ByteArray(65535)
            val pkt = DatagramPacket(buf, buf.size)
            while (running.get()) {
                pkt.length = buf.size
                try {
                    socket.receive(pkt)
                } catch (_: SocketTimeoutException) {
                    maybePing()
                    // No packet from the host for 3 s: the path died (network
                    // switch, host restart, NAT reset). PONG replies keep a
                    // still screen alive. End this session so the Activity can
                    // reconnect.
                    if (linkWatchdogExpired(System.nanoTime(), lastHostNs)) {
                        throw java.io.IOException("No answer from the laptop for 3 seconds. Check the Wi-Fi connection.")
                    }
                    continue
                }
                val recvNs = System.nanoTime()
                val target = targetSocket
                if (pkt.address != target.address || pkt.port != target.port) continue
                handleDatagram(buf, pkt.offset, pkt.length, recvNs)
                maybePing()
            }
        } catch (e: Exception) {
            if (running.get()) {
                listener.onError(e.message ?: e.javaClass.simpleName, true)
            }
        } finally {
            running.set(false)
        }
    }

    private fun handleDatagram(buf: ByteArray, offset: Int, length: Int, recvNs: Long) {
        val pkt: Packet
        val payload: ByteArray
        try {
            val header = unpackHeader(buf, offset)
            if (header.session != sessionId || header.type == T_HELLO_ACK) return
            val opened = h2c.open(buf, offset, length)
            pkt = opened.first
            payload = opened.second
        } catch (_: Exception) {
            return
        }
        // Any valid packet proves the link is alive: PONG, video, cursor echo.
        lastHostNs = recvNs
        when (pkt.type) {
            T_VIDEO, T_VIDEO_FEC -> {
                val beforeRecovered = reassembler.recovered
                val frame = try {
                    reassembler.add(pkt, payload)
                } catch (_: Exception) {
                    null
                } ?: return
                if (reassembler.recovered > beforeRecovered) {
                    android.util.Log.i(
                        "RemoteSession",
                        "FEC rebuilt a lost fragment for frame ${frame.frameId} " +
                            "(total ${reassembler.recovered})",
                    )
                }
                onFrame(frame)
            }
            T_INPUT_ACK -> if (payload.size >= 4) {
                val seq = u32(payload, 0)
                val p = synchronized(pendingLock) { pending.remove(seq) }
                if (p != null) {
                    synchronized(inputRttMs) {
                        addCapped(inputRttMs, (recvNs - p.firstSentNs) / 1e6)
                    }
                }
            }
            T_PONG -> if (payload.size >= 24) {
                val clientSentNs = u64(payload, 0)
                val hostNowNs = u64(payload, 16)
                val rttNs = max(0L, recvNs - clientSentNs)
                pingMs = rttNs / 1e6
                synchronized(pingHistory) { addCapped(pingHistory, pingMs) }
                // hostTime ~= clientTime + (hostNow - (clientSent + rtt/2))
                clockOffsetNs = hostNowNs + rttNs / 2 - recvNs
            }
            T_PRIVATE -> if (payload.size >= 1) {
                try {
                    privateMode = unpackPrivate(payload)
                    pendingPrivate = null
                } catch (_: Exception) {
                }
            }
            T_CURSOR -> {
                cursorUpdates += 1
                try {
                    val (x, y, visible) = unpackCursor(payload)
                    listener.onCursor(x, y, visible)
                } catch (_: Exception) {
                }
            }
            T_CLIPBOARD_ACK -> {
                try {
                    val status = unpackClipboardAck(payload)
                    synchronized(clipboardLock) { clipboardSetOut = null }
                    listener.onClipboardAck(status)
                } catch (_: Exception) {
                }
            }
            T_CLIPBOARD_DATA -> {
                try {
                    val (status, text) = unpackClipboardData(payload)
                    synchronized(clipboardLock) { clipboardGetOut = null }
                    listener.onClipboard(status, text)
                } catch (_: Exception) {
                }
            }
            T_ROTATE_CODE_RESULT -> {
                try {
                    listener.onRotateCodeResult(payload.toString(Charsets.UTF_8))
                } catch (_: Exception) {
                }
            }
            T_POWER_RESULT -> {
                try {
                    val (action, status) = unpackPowerResult(payload)
                    listener.onPowerResult(action, status)
                } catch (_: Exception) {
                }
            }
            T_AUDIO -> {
                try {
                    val frame = unpackAudio(payload)
                    audioPlayer?.enqueue(frame, clockOffsetNs, recvNs)
                } catch (_: Exception) {
                }
            }
            T_AUDIO_STATE -> {
                try {
                    val (state, reason) = unpackAudioState(payload)
                    audioState = state
                    audioReason = reason
                    if (state != AUDIO_STATE_ON) {
                        if (state == AUDIO_STATE_UNAVAILABLE) audioWanted = false
                        stopAudioPlayer()
                    }
                    listener.onAudioState(state, reason)
                } catch (_: Exception) {
                }
            }
            T_CODEC_STATE -> {
                try {
                    val (codec, status) = unpackCodecState(payload)
                    if (status == CODEC_SWITCH_OK && codec != videoCodec) {
                        videoCodec = codec
                        framesReceived = 0
                        firstHevcKeyframeNs = 0L
                        recoverDecoder()
                        if (codec == CODEC_H264) listener.onCodecFallback()
                    }
                } catch (_: Exception) {
                }
            }
            T_CAPTURE_SIZE_RESULT -> {
                try {
                    val (width, height, status) = unpackCaptureSizeResult(payload)
                    if (status == CAPTURE_SIZE_OK && width > 0 && height > 0) {
                        if (width != screenWidth || height != screenHeight) {
                            screenWidth = width
                            screenHeight = height
                            recoverDecoder()
                        }
                    }
                    listener.onCaptureSize(width, height, status)
                } catch (_: Exception) {
                }
            }
            T_MONITORS_RESULT -> {
                try {
                    val (current, monitors) = unpackMonitorsResult(payload)
                    val changed = monitors.getOrNull(current)?.let {
                        it.width != screenWidth || it.height != screenHeight
                    } ?: false
                    if (changed) {
                        // The host now shares another monitor: restart the
                        // decoder at its size; the host sends a keyframe.
                        screenWidth = monitors[current].width
                        screenHeight = monitors[current].height
                        recoverDecoder()
                    }
                    listener.onMonitors(current, monitors)
                } catch (_: Exception) {
                }
            }
            T_FILE_ACCEPT -> {
                try {
                    val (xid, status) = unpackFileAccept(payload)
                    onFileAccept(xid, status)
                } catch (_: Exception) {
                }
            }
            T_FILE_CHUNK_ACK -> {
                try {
                    val (xid, nextOffset) = unpackFileChunkAck(payload)
                    onFileChunkAck(xid, nextOffset)
                } catch (_: Exception) {
                }
            }
            T_FILE_RESULT -> {
                try {
                    val (xid, status) = unpackFileResult(payload)
                    onFileResult(xid, status)
                } catch (_: Exception) {
                }
            }
            T_FILE_CANCEL -> {
                try {
                    onFileCancel(unpackFileCancel(payload))
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun onFrame(frame: CompletedFrame) {
        val recvNs = System.nanoTime()
        if (lastFrameId >= 0 && frame.frameId > lastFrameId + 1) {
            val dropped = frame.frameId - lastFrameId - 1
            framesDropped += dropped
            fbLost += dropped
            synchronized(adaptLock) { adaptLost += dropped }
            frameGate.onGap()
            if (!frame.keyframe) requestKeyframe()
        } else if (lastFrameId >= 0 && frame.frameId <= lastFrameId) {
            return
        }
        lastFrameId = frame.frameId
        fbFrames += 1
        synchronized(adaptLock) { adaptReceived += 1 }
        if (frame.keyframe) keyframesReceived += 1
        if (frame.keyframe && videoCodec == CODEC_HEVC && firstHevcKeyframeNs == 0L) {
            firstHevcKeyframeNs = recvNs
        }
        if (videoCodec == CODEC_HEVC && hevcStalled(recvNs, firstHevcKeyframeNs, framesReceived)) {
            requestCodecSwitch(CODEC_H264)
        }

        val d = decoder ?: return
        if (!frameGate.shouldSubmit(frame.keyframe)) return
        val t0 = System.nanoTime()
        val rendered = try {
            d.submit(frame.data, frame.captureNs / 1000)
        } catch (_: Exception) {
            decodeErrors += 1
            requestCodecSwitch(CODEC_H264)
            recoverDecoder()
            return
        }
        val t1 = System.nanoTime()
        synchronized(decodeMs) { addCapped(decodeMs, (t1 - t0) / 1e6) }
        fbDecodeUsSum += (t1 - t0) / 1000
        fbDecodeN += 1
        if (!rendered) {
            // Hardware decoders often emit a frame one submit late. Do not ask
            // for a keyframe on every empty drain: only when the decoder has
            // produced nothing for 500 ms (a real stall). This is independent
            // of the frame rate.
            if (t1 - lastRenderedNs > 500_000_000L && !frame.keyframe) requestKeyframe()
            return
        }
        lastRenderedNs = t1
        framesReceived += 1
        if (framesReceived == 1) {
            android.util.Log.i(
                "RemoteSession",
                "first frame rendered decoder=${decoder?.mime ?: "?"} " +
                    "size=${frame.width}x${frame.height} key=${frame.keyframe}",
            )
            listener.onFirstFrame()
        }
        statsFrames += 1
        statsBytes += frame.data.size
        if (clockOffsetNs != Long.MIN_VALUE) {
            // clockOffsetNs is host clock minus client clock. captureNs is a
            // host clock stamp, so subtract the offset to get client time.
            val e2e = (t1 - hostNsToClientNs(frame.captureNs, clockOffsetNs)) / 1e6
            synchronized(e2eMs) { addCapped(e2eMs, e2e) }
            // Jitter: how much the end-to-end time changes per frame.
            val e2eUs = (e2e * 1000).toLong()
            if (lastE2eUs >= 0) {
                fbJitterUsSum += kotlin.math.abs(e2eUs - lastE2eUs)
                fbJitterN += 1
            }
            lastE2eUs = e2eUs
        }
        maybeSendStats(t1)
    }

    /** Ask the host for another codec once, only when both sides can switch (PR 4). */
    private fun requestCodecSwitch(codec: Int) {
        if (codecAsked) return
        if (!codecFallbackNeeded(videoCodec, caps?.flags ?: 0, codecAsked, true)) return
        codecAsked = true
        try {
            sendRaw(c2h.seal(T_CODEC_REQ, packCodecReq(codec)))
        } catch (_: Exception) {
        }
    }

    private fun recoverDecoder() {
        frameGate.onGap()
        val surface = pendingSurface ?: return
        try {
            decoder?.release()
        } catch (_: Exception) {
        }
        decoder = try {
            H264Decoder(surface, screenWidth, screenHeight, videoCodec, screenFps)
        } catch (_: Exception) {
            null
        }
        requestKeyframe()
    }

    private fun requestKeyframe() {
        val now = System.nanoTime()
        if (now - lastKeyframeReqNs < 100_000_000L) return
        lastKeyframeReqNs = now
        keyframeRequests += 1
        try {
            sendRaw(c2h.seal(T_KEYFRAME_REQ, ByteArray(0)))
        } catch (_: Exception) {
        }
    }

    @Synchronized
    private fun maybePing() {
        val now = System.nanoTime()
        if (now - lastPingSentNs < 500_000_000L) return
        lastPingSentNs = now
        try {
            val payload = ByteArray(16)
            putU64(payload, 0, now)
            putU64(payload, 8, 0)
            sendRaw(c2h.seal(T_PING, payload))
        } catch (_: Exception) {
        }
    }

    // Input ------------------------------------------------------------------

    private fun sendInput(force: Boolean = false, build: (Int) -> ByteArray) {
        if (!keysReady) return
        lastInputNs = System.nanoTime()
        // View-only mode drops touch, mouse, wheel and key input (#129).
        if (viewOnly && !force) return
        if (idle) sendIdle(false)
        val seq: Int
        val payload: ByteArray
        synchronized(pendingLock) {
            inputSeq += 1
            seq = inputSeq
            payload = build(seq)
            val now = System.nanoTime()
            pending[seq] = PendingInput(payload, now, now)
        }
        try {
            sendRaw(c2h.seal(T_INPUT, payload))
        } catch (_: Exception) {
        }
    }

    private fun sendIdle(value: Boolean) {
        if (!keysReady) return
        idle = value
        // While idle the host pauses video; link liveness still comes from
        // PONG replies to the phone's pings.
        try {
            sendRaw(c2h.seal(T_IDLE, packIdle(value)))
        } catch (_: Exception) {
        }
    }

    private fun maybeAdapt(now: Long) {
        val step = synchronized(adaptLock) {
            val r = adaptReceived
            val l = adaptLost
            adaptReceived = 0
            adaptLost = 0
            adaptive.sample(now, r, l, pingMs)
        }
        if (step != null) sendQuality(step.fps, step.bitrateBps)
    }

    private fun inputLoop() {
        while (running.get()) {
            try {
                Thread.sleep(15)
            } catch (_: InterruptedException) {
                break
            }
            val priv = pendingPrivate
            if (priv != null) {
                pendingPrivate = null
                try {
                    sendRaw(c2h.seal(T_PRIVATE, packPrivate(priv)))
                } catch (_: Exception) {
                }
            }
            val quality = pendingQuality
            if (quality != null) {
                pendingQuality = null
                try {
                    sendRaw(c2h.seal(T_QUALITY, quality))
                } catch (_: Exception) {
                }
            }
            maybeSendFeedback(System.nanoTime())
            maybePing()
            val clipSet = pendingClipboardSet
            if (clipSet != null) {
                pendingClipboardSet = null
                synchronized(clipboardLock) {
                    clipboardSetOut = ClipboardRetry(clipSet, System.nanoTime())
                }
                try {
                    sendRaw(c2h.seal(T_CLIPBOARD_SET, clipSet))
                } catch (_: Exception) {
                }
            }
            if (pendingClipboardGet) {
                pendingClipboardGet = false
                synchronized(clipboardLock) {
                    clipboardGetOut = ClipboardRetry(ByteArray(0), System.nanoTime())
                }
                try {
                    sendRaw(c2h.seal(T_CLIPBOARD_GET, ByteArray(0)))
                } catch (_: Exception) {
                }
            }
            if (pendingRotateCode) {
                pendingRotateCode = false
                try {
                    sendRaw(c2h.seal(T_ROTATE_CODE, ByteArray(0)))
                } catch (_: Exception) {
                }
            }
            val power = pendingPower
            if (power != null) {
                pendingPower = null
                try {
                    sendRaw(c2h.seal(T_POWER, packPower(power)))
                } catch (_: Exception) {
                }
            }
            if (pendingMonitorsList) {
                pendingMonitorsList = false
                try {
                    sendRaw(c2h.seal(T_MONITORS, ByteArray(0)))
                } catch (_: Exception) {
                }
            }
            val monitorPick = pendingMonitorSelect
            if (monitorPick != null) {
                pendingMonitorSelect = null
                try {
                    sendRaw(c2h.seal(T_MONITORS, packMonitorSelect(monitorPick)))
                } catch (_: Exception) {
                }
            }
            val audioAsk = pendingAudio
            if (audioAsk != null) {
                pendingAudio = null
                val capsNow = caps
                if (audioAsk) {
                    if (capsNow == null || (capsNow.flags and CAP_AUDIO) == 0) {
                        listener.onAudioState(AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NOT_SUPPORTED)
                    } else {
                        try {
                            sendRaw(c2h.seal(T_AUDIO_CONFIG, packAudioConfig(AUDIO_BITRATE_DEFAULT_KBPS)))
                            sendRaw(c2h.seal(T_AUDIO_STATE, packAudioState(AUDIO_STATE_ON)))
                            startAudioPlayer()
                        } catch (_: Exception) {
                        }
                    }
                } else {
                    try {
                        sendRaw(c2h.seal(T_AUDIO_STATE, packAudioState(AUDIO_STATE_OFF)))
                    } catch (_: Exception) {
                    }
                    stopAudioPlayer()
                }
            }
            if (pendingAudioFailure) {
                pendingAudioFailure = false
                stopAudioPlayer()
                audioWanted = false
                audioState = AUDIO_STATE_UNAVAILABLE
                audioReason = AUDIO_REASON_NO_CODEC
                try {
                    sendRaw(c2h.seal(T_AUDIO_STATE, packAudioState(AUDIO_STATE_OFF)))
                } catch (_: Exception) {
                }
                listener.onAudioState(AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NO_CODEC)
            }
            val sizeAsk = pendingCaptureSize
            if (sizeAsk != null) {
                pendingCaptureSize = null
                val capsNow = caps
                if (capsNow != null && (capsNow.flags and CAP_CAPTURE_SIZE) != 0) {
                    try {
                        sendRaw(c2h.seal(T_CAPTURE_SIZE, packCaptureSize(sizeAsk.first, sizeAsk.second)))
                    } catch (_: Exception) {
                    }
                } else {
                    listener.onCaptureSize(0, 0, CAPTURE_SIZE_NOT_SUPPORTED)
                }
            }
            val now = System.nanoTime()
            // View-only mode sends no input, so the idle timer stays off (#129).
            if (idle && viewOnly) sendIdle(false)
            if (SessionUi.idleDue(viewOnly, idle, lastInputNs, now, idleAfterNs)) {
                sendIdle(true)
            }
            maybeAdapt(now)
            driveFileSend(now)
            // #127: resend a lost clipboard request once when no ack arrives.
            val clipRetryNs = clipboardRetryNs(pingMs)
            val (setRetry, getRetry) = synchronized(clipboardLock) {
                val s = clipboardSetOut?.takeIf { it.retryDue(now, clipRetryNs) }
                if (s != null) clipboardSetOut = null
                val g = clipboardGetOut?.takeIf { it.retryDue(now, clipRetryNs) }
                if (g != null) clipboardGetOut = null
                s to g
            }
            if (setRetry != null) {
                try {
                    sendRaw(c2h.seal(T_CLIPBOARD_SET, setRetry.payload))
                } catch (_: Exception) {
                }
            }
            if (getRetry != null) {
                try {
                    sendRaw(c2h.seal(T_CLIPBOARD_GET, ByteArray(0)))
                } catch (_: Exception) {
                }
            }
            // #48: at least one RTT, so a slow link does not resend every input.
            val resendNs = inputResendNs(pingMs)
            val due = ArrayList<Pair<Int, PendingInput>>()
            var lost = 0
            synchronized(pendingLock) {
                val it = pending.entries.iterator()
                while (it.hasNext()) {
                    val e = it.next()
                    val p = e.value
                    if (now - p.lastSentNs < resendNs) continue
                    if (p.attempts >= 6) {
                        it.remove()
                        lost += 1
                        continue
                    }
                    p.attempts += 1
                    p.lastSentNs = now
                    due.add(e.key to p)
                }
            }
            inputLost += lost
            for ((_, p) in due) {
                try {
                    sendRaw(c2h.seal(T_INPUT, p.payload))
                } catch (_: Exception) {
                }
            }
        }
    }

    /** Send T_STATS once per 250 ms when the host advertised CAP_FEEDBACK. */
    private fun maybeSendFeedback(now: Long) {
        val c = caps ?: return
        if ((c.flags and CAP_FEEDBACK) == 0) return
        if (now - fbLastSentNs < 250_000_000L) return
        fbLastSentNs = now
        val jitterUs = if (fbJitterN > 0) (fbJitterUsSum / fbJitterN).toInt() else 0
        val decodeUs = if (fbDecodeN > 0) (fbDecodeUsSum / fbDecodeN).toInt() else 0
        val rttUs = if (pingMs.isNaN()) 0 else (pingMs * 1000.0).toInt()
        val payload = packStats(fbFrames, fbLost, jitterUs, decodeUs, rttUs, requestedBitrate)
        // Reset the window. A sample that lands between the read and the
        // reset is dropped; that is fine for link feedback.
        fbFrames = 0
        fbLost = 0
        fbJitterUsSum = 0
        fbJitterN = 0
        fbDecodeUsSum = 0
        fbDecodeN = 0
        try {
            sendRaw(c2h.seal(T_STATS, payload))
        } catch (_: Exception) {
        }
    }

    @Synchronized
    private fun startAudioPlayer() {
        stopAudioPlayer()
        val player = AudioPlayer { pendingAudioFailure = true }
        audioPlayer = player
        player.start()
    }

    @Synchronized
    private fun stopAudioPlayer() {
        audioPlayer?.stop()
        audioPlayer = null
    }

    private fun sendRaw(datagram: ByteArray) {
        synchronized(socket) {
            socket.send(DatagramPacket(datagram, datagram.size, targetSocket))
        }
    }
    // File send (#138) ------------------------------------------------------
    private fun notifyFileLocked(force: Boolean) {
        val now = System.nanoTime()
        if (!force && now - fileLastNotifyNs < 150_000_000L) return
        fileLastNotifyNs = now
        listener.onFileState(fileState, fileSent, fileTotal, fileError)
    }
    private fun closeFileStreamLocked() {
        try {
            fileStream?.close()
        } catch (_: Exception) {
        }
        fileStream = null
    }
    /** Receive thread: the host accepted or refused the offer. Sets state only;
     *  the input thread sends the chunks. */
    private fun onFileAccept(xid: Int, status: Int) {
        synchronized(fileLock) {
            if (fileCurrent == null || xid != fileXid) return
            if (fileState != FileSendState.WAITING) return
            if (status == FILE_ACCEPT_OK) {
                val size = fileTotal
                val window = FileSendWindow(size)
                try {
                    val stream = java.io.RandomAccessFile(fileCurrent!!.file, "r")
                    fileStream = stream
                } catch (_: Exception) {
                    fileState = FileSendState.FAILED
                    fileError = "Could not read the file"
                    fileCurrent = null
                    notifyFileLocked(force = true)
                    return
                }
                if (size > 0L && fileStream == null) {
                    fileState = FileSendState.FAILED
                    fileError = "Could not read the file"
                    fileCurrent = null
                    notifyFileLocked(force = true)
                    return
                }
                fileWindow = window
                fileState = FileSendState.SENDING
                fileSent = 0L
                notifyFileLocked(force = true)
            } else {
                fileState = FileSendState.FAILED
                fileError = FileTransfer.acceptRefusal(status)
                fileCurrent = null
                notifyFileLocked(force = true)
            }
        }
    }
    /** Receive thread: the host acked up to nextOffset. */
    private fun onFileChunkAck(xid: Int, nextOffset: Int) {
        synchronized(fileLock) {
            if (fileCurrent == null || xid != fileXid) return
            if (fileState != FileSendState.SENDING) return
            val w = fileWindow ?: return
            if (w.onAck(nextOffset)) {
                fileSent = w.acked.toLong()
                notifyFileLocked(force = false)
            }
        }
    }
    /** Receive thread: the final result of the save on the laptop. */
    private fun onFileResult(xid: Int, status: Int) {
        synchronized(fileLock) {
            if (fileCurrent == null || xid != fileXid) return
            if (fileState != FileSendState.VERIFYING && fileState != FileSendState.SENDING) return
            closeFileStreamLocked()
            fileWindow = null
            if (status == FILE_RESULT_OK) {
                fileState = FileSendState.DONE
                fileSent = fileTotal
                fileError = ""
            } else {
                fileState = FileSendState.FAILED
                fileError = FileTransfer.resultError(status)
            }
            fileCurrent = null
            notifyFileLocked(force = true)
        }
    }
    /** Receive thread: the laptop cancelled the transfer. */
    private fun onFileCancel(xid: Int) {
        synchronized(fileLock) {
            if (fileCurrent == null || xid != fileXid) return
            closeFileStreamLocked()
            fileWindow = null
            fileState = FileSendState.CANCELLED
            fileError = "The laptop cancelled the file"
            fileCurrent = null
            notifyFileLocked(force = true)
        }
    }
    /** Input thread: offer, paced chunks, resend on timeout, and T_FILE_DONE. */
    private fun driveFileSend(now: Long) {
        synchronized(fileLock) {
            // Cancel from the phone: tell the laptop once and stop.
            if (fileWantCancel) {
                fileWantCancel = false
                val cur = fileCurrent
                if (cur != null) {
                    val xid = fileXid
                    closeFileStreamLocked()
                    fileWindow = null
                    fileState = FileSendState.CANCELLED
                    fileError = ""
                    fileCurrent = null
                    notifyFileLocked(force = true)
                    try {
                        sendRaw(c2h.seal(T_FILE_CANCEL, packFileDone(xid)))
                    } catch (_: Exception) {
                    }
                }
                return
            }
            val cur = fileCurrent ?: run {
                fileWantSend = false
                return
            }
            if (fileWantSend) {
                fileWantSend = false
                fileXid = java.security.SecureRandom().nextInt().let { if (it == 0) 1 else it }
                fileWindow = null
                fileState = FileSendState.WAITING
                fileSent = 0L
                fileError = ""
                fileTotal = cur.file.length()
                fileOfferNs = now
                notifyFileLocked(force = true)
                try {
                    sendRaw(c2h.seal(T_FILE_OFFER, packFileOffer(fileXid, cur.name, fileTotal, cur.crc32)))
                } catch (_: Exception) {
                    fileState = FileSendState.FAILED
                    fileError = "Could not send the file"
                    fileCurrent = null
                    notifyFileLocked(force = true)
                }
                return
            }
            when (fileState) {
                FileSendState.WAITING -> {
                    if (now - fileOfferNs >= FileTransfer.OFFER_TIMEOUT_NS) {
                        fileState = FileSendState.FAILED
                        fileError = "No answer from the laptop"
                        fileCurrent = null
                        notifyFileLocked(force = true)
                    }
                }
                FileSendState.SENDING -> {
                    val w = fileWindow ?: return
                    val stream = fileStream
                    if (stream == null) return
                    if (w.timedOut(now)) {
                        w.resend()
                    } else if (now - w.lastSentNs < FileTransfer.PACE_NS && w.inFlight() > 0) {
                        return
                    }
                    if (w.complete()) {
                        closeFileStreamLocked()
                        fileWindow = null
                        fileSent = fileTotal
                        fileState = FileSendState.VERIFYING
                        fileDoneNs = now
                        notifyFileLocked(force = true)
                        try {
                            sendRaw(c2h.seal(T_FILE_DONE, packFileDone(fileXid)))
                        } catch (_: Exception) {
                            fileState = FileSendState.FAILED
                            fileError = "Could not send the file"
                            fileCurrent = null
                            notifyFileLocked(force = true)
                        }
                        return
                    }
                    val offset = w.dueOffset()
                    if (offset < 0) return
                    val want = minOf(FILE_CHUNK_SIZE.toLong(), fileTotal - offset).toInt()
                    if (want <= 0) return
                    val data = ByteArray(want)
                    try {
                        stream.seek(offset.toLong())
                        stream.readFully(data)
                    } catch (_: Exception) {
                        closeFileStreamLocked()
                        fileWindow = null
                        fileState = FileSendState.FAILED
                        fileError = "Could not read the file"
                        fileCurrent = null
                        notifyFileLocked(force = true)
                        return
                    }
                    try {
                        sendRaw(c2h.seal(T_FILE_CHUNK, packFileChunk(fileXid, offset, data)))
                    } catch (_: Exception) {
                        return
                    }
                    w.onSent(offset, now)
                    fileSent = minOf(w.next.toLong(), fileTotal)
                    notifyFileLocked(force = false)
                }
                FileSendState.VERIFYING -> {
                    if (now - fileDoneNs >= FileTransfer.RESULT_TIMEOUT_NS) {
                        fileState = FileSendState.FAILED
                        fileError = "No answer from the laptop"
                        fileCurrent = null
                        notifyFileLocked(force = true)
                    }
                }
                else -> Unit
            }
        }
    }
    // Stats overlay ----------------------------------------------------------

    private fun maybeSendStats(now: Long) {
        if (now - lastStatsSentNs < 500_000_000L) return
        lastStatsSentNs = now
        val elapsed = (now - statsStartNs) / 1e9
        val fps = if (elapsed > 0) statsFrames / elapsed else 0.0
        val kbps = if (elapsed > 0) statsBytes * 8.0 / 1000.0 / elapsed else 0.0
        lastFps = fps
        lastKbps = kbps
        statsFrames = 0
        statsBytes = 0
        statsStartNs = now
        val decP50 = synchronized(decodeMs) { percentile(decodeMs, 50.0) }
        val e2eP50 = synchronized(e2eMs) { percentile(e2eMs, 50.0) }
        val decP90 = synchronized(decodeMs) { percentile(decodeMs, 90.0) }
        val decP99 = synchronized(decodeMs) { percentile(decodeMs, 99.0) }
        val e2eP90 = synchronized(e2eMs) { percentile(e2eMs, 90.0) }
        val e2eP99 = synchronized(e2eMs) { percentile(e2eMs, 99.0) }
        val rttP50 = synchronized(inputRttMs) { percentile(inputRttMs, 50.0) }
        val text = buildString {
            append("%.1f fps  %.0f kbps  drop %d  kf %d/%d\n".format(fps, kbps, framesDropped, keyframesReceived, keyframeRequests))
            append("ping %.2f ms  input rtt %.2f ms\n".format(pingMs, rttP50))
            append("decode p50 %.2f ms  e2e p50 %.2f ms\n".format(decP50, e2eP50))
            append("%.0fx%.0f@%d  cursor %d  decErr %d".format(screenWidth.toDouble(), screenHeight.toDouble(), screenFps, cursorUpdates, decodeErrors))
            append("  path %s%s%s".format(if (path.isEmpty()) "?" else path, if (idle) "  idle" else "", if (privateMode) "  private" else ""))
        }
        listener.onStats(text)
    }

    private fun addCapped(q: ArrayDeque<Double>, v: Double) {
        q.addLast(v)
        while (q.size > 120) q.removeFirst()
    }

    private fun percentile(q: ArrayDeque<Double>, pct: Double): Double {
        val n = q.size
        if (n == 0) return Double.NaN
        val s = q.sorted()
        val k = (n - 1) * pct / 100.0
        val lo = kotlin.math.floor(k).toInt()
        val hi = kotlin.math.ceil(k).toInt()
        return if (lo == hi) s[lo] else s[lo] + (s[hi] - s[lo]) * (k - lo)
    }
}
