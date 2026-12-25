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
) {
    interface Listener {
        fun onConnected(width: Int, height: Int, fps: Int, handshakeMs: Double)
        fun onStats(text: String)

        /** retryable=false means the pair was rejected (bad code/host id): do
         *  not retry, because every failed HELLO counts toward the host's
         *  lockout after 10 failures in 60 s. */
        fun onError(message: String, retryable: Boolean)
    }

    private val hostAddress: InetAddress = InetAddress.getByName(host)
    private val hostSocket = InetSocketAddress(hostAddress, port)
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
    private var framesReceived = 0
    private var framesDropped = 0
    private var keyframesReceived = 0
    private var keyframeRequests = 0
    private var decodeErrors = 0
    private var inputLost = 0
    private var cursorUpdates = 0
    private var lastFrameId = -1
    private var lastVideoNs = 0L
    private var lastRenderedNs = 0L
    private var lastKeyframeReqNs = 0L
    private var clockOffsetNs = Long.MIN_VALUE // host clock minus client clock
    private var pingMs = Double.NaN
    private var lastPingSentNs = 0L
    private var statsBytes = 0L
    @Volatile
    private var pendingQuality: ByteArray? = null
    private val decodeMs = ArrayDeque<Double>()
    private val e2eMs = ArrayDeque<Double>()
    private val inputRttMs = ArrayDeque<Double>()
    private var statsStartNs = System.nanoTime()
    private var statsFrames = 0
    private var lastStatsSentNs = 0L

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
                sendInput { seq -> encodeInputClose(seq) }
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
    }

    fun sendMouseMove(x: Int, y: Int) = sendInput { seq -> encodeInputMouseMove(seq, x, y) }
    fun sendMouseButton(button: Int, pressed: Boolean, x: Int, y: Int) =
        sendInput { seq -> encodeInputMouseButton(seq, button, pressed, x, y) }
    fun sendWheel(dx: Int, dy: Int) = sendInput { seq -> encodeInputWheel(seq, dx, dy) }
    fun sendKey(keysym: Int, pressed: Boolean, modifiers: Int = 0) =
        sendInput { seq -> encodeInputKey(seq, keysym, pressed, modifiers) }
    fun sendText(text: String) = sendInput { seq -> encodeInputText(seq, text) }

    /** Ask the host for a new video fps and bitrate (bits/s).
     *  Called from the UI thread: the packet is queued and sent by the
     *  background input thread (Android blocks socket sends on the main
     *  thread). */
    fun sendQuality(fps: Int, bitrate: Int) {
        val p = ByteArray(6)
        putU16(p, 0, fps)
        putU32(p, 2, bitrate)
        pendingQuality = p
    }

    // Handshake --------------------------------------------------------------

    private enum class Handshake { OK, REJECTED, TIMEOUT }

    private fun handshake(): Handshake {
        val startNs = System.nanoTime()
        val deadline = startNs + 3_000_000_000L
        val hello = c2h.seal(T_HELLO, byteArrayOf(1))
        var nextSend = 0L
        val buf = ByteArray(65535)
        val pkt = DatagramPacket(buf, buf.size)
        while (System.nanoTime() < deadline) {
            val now = System.nanoTime()
            if (now >= nextSend) {
                socket.send(DatagramPacket(hello, hello.size, hostSocket))
                // 1 s between HELLO tries: at most 3 per 3 s attempt. Fast
                // retries would trip the host's 10-failure lockout when the
                // pairing code is wrong.
                nextSend = now + 1_000_000_000L
            }
            pkt.length = buf.size
            try {
                socket.receive(pkt)
            } catch (_: SocketTimeoutException) {
                continue
            }
            if (pkt.address != hostAddress || pkt.port != hostSocket.port) continue
            try {
                val plainHeader = unpackHeader(buf, pkt.offset)
                if (plainHeader.session == sessionId && plainHeader.type == T_HELLO_REJECT) {
                    return Handshake.REJECTED
                }
                val (header, payload) = h2c.open(buf, pkt.offset, pkt.length)
                if (header.type == T_HELLO_ACK && payload.size >= 7) {
                    screenWidth = u16(payload, 0)
                    screenHeight = u16(payload, 2)
                    screenFps = u16(payload, 4)
                    handshakeMs = (System.nanoTime() - startNs) / 1e6
                    return if (screenWidth > 0 && screenHeight > 0) Handshake.OK else Handshake.TIMEOUT
                }
            } catch (_: Exception) {
                // Not for this session or corrupted: keep waiting.
            }
        }
        return Handshake.TIMEOUT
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
                    listener.onError("Pairing code or host id was rejected. Check them and try again.", false)
                    return
                }
                Handshake.TIMEOUT -> {
                    // No answer: host down, wrong address or no network. Retry.
                    listener.onError("No answer from the host at $hostAddress:${hostSocket.port}. Retrying...", true)
                    return
                }
            }
            decoder = H264Decoder(surface, screenWidth, screenHeight)
            lastVideoNs = System.nanoTime()
            listener.onConnected(screenWidth, screenHeight, screenFps, handshakeMs)
            inputThread = Thread({ inputLoop() }, "rc-input").also { it.start() }

            val buf = ByteArray(65535)
            val pkt = DatagramPacket(buf, buf.size)
            while (running.get()) {
                pkt.length = buf.size
                try {
                    socket.receive(pkt)
                } catch (_: SocketTimeoutException) {
                    maybePing()
                    // No video for 3 s: the path died (network switch, host
                    // restart, NAT reset). End this session so the Activity
                    // can reconnect.
                    if (lastVideoNs > 0 && System.nanoTime() - lastVideoNs > 3_000_000_000L) {
                        throw java.io.IOException("no video for 3 s")
                    }
                    continue
                }
                val recvNs = System.nanoTime()
                if (pkt.address != hostAddress || pkt.port != hostSocket.port) continue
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
        when (pkt.type) {
            T_VIDEO -> {
                lastVideoNs = System.nanoTime()
                val frame = try {
                    reassembler.add(pkt, payload)
                } catch (_: Exception) {
                    null
                } ?: return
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
                // hostTime ~= clientTime + (hostNow - (clientSent + rtt/2))
                clockOffsetNs = hostNowNs + rttNs / 2 - recvNs
            }
            T_CURSOR -> cursorUpdates += 1
        }
    }

    private fun onFrame(frame: CompletedFrame) {
        val recvNs = System.nanoTime()
        if (lastFrameId >= 0 && frame.frameId > lastFrameId + 1) {
            framesDropped += frame.frameId - lastFrameId - 1
            if (!frame.keyframe) requestKeyframe()
        } else if (lastFrameId >= 0 && frame.frameId <= lastFrameId) {
            return
        }
        lastFrameId = frame.frameId
        if (frame.keyframe) keyframesReceived += 1

        val d = decoder ?: return
        val t0 = System.nanoTime()
        val rendered = try {
            d.submit(frame.data, frame.captureNs / 1000)
        } catch (_: Exception) {
            decodeErrors += 1
            recoverDecoder()
            return
        }
        val t1 = System.nanoTime()
        synchronized(decodeMs) { addCapped(decodeMs, (t1 - t0) / 1e6) }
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
        statsFrames += 1
        statsBytes += frame.data.size
        if (clockOffsetNs != Long.MIN_VALUE) {
            // clockOffsetNs is host clock minus client clock. captureNs is a
            // host clock stamp, so subtract the offset to get client time.
            val e2e = (t1 - hostNsToClientNs(frame.captureNs, clockOffsetNs)) / 1e6
            synchronized(e2eMs) { addCapped(e2eMs, e2e) }
        }
        maybeSendStats(t1)
    }

    private fun recoverDecoder() {
        val surface = pendingSurface ?: return
        try {
            decoder?.release()
        } catch (_: Exception) {
        }
        decoder = try {
            H264Decoder(surface, screenWidth, screenHeight)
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

    private fun sendInput(build: (Int) -> ByteArray) {
        if (!keysReady) return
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

    private fun inputLoop() {
        while (running.get()) {
            try {
                Thread.sleep(15)
            } catch (_: InterruptedException) {
                break
            }
            val quality = pendingQuality
            if (quality != null) {
                pendingQuality = null
                try {
                    sendRaw(c2h.seal(T_QUALITY, quality))
                } catch (_: Exception) {
                }
            }
            val now = System.nanoTime()
            val resendNs = 30_000_000L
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

    private fun sendRaw(datagram: ByteArray) {
        synchronized(socket) {
            socket.send(DatagramPacket(datagram, datagram.size, hostSocket))
        }
    }

    // Stats overlay ----------------------------------------------------------

    private fun maybeSendStats(now: Long) {
        if (now - lastStatsSentNs < 500_000_000L) return
        lastStatsSentNs = now
        val elapsed = (now - statsStartNs) / 1e9
        val fps = if (elapsed > 0) statsFrames / elapsed else 0.0
        val kbps = if (elapsed > 0) statsBytes * 8.0 / 1000.0 / elapsed else 0.0
        statsFrames = 0
        statsBytes = 0
        statsStartNs = now
        val decP50 = synchronized(decodeMs) { percentile(decodeMs, 50.0) }
        val e2eP50 = synchronized(e2eMs) { percentile(e2eMs, 50.0) }
        val rttP50 = synchronized(inputRttMs) { percentile(inputRttMs, 50.0) }
        val text = buildString {
            append("%.1f fps  %.0f kbps  drop %d  kf %d/%d\n".format(fps, kbps, framesDropped, keyframesReceived, keyframeRequests))
            append("ping %.2f ms  input rtt %.2f ms\n".format(pingMs, rttP50))
            append("decode p50 %.2f ms  e2e p50 %.2f ms\n".format(decP50, e2eP50))
            append("%.0fx%.0f@%d  cursor %d  decErr %d".format(screenWidth.toDouble(), screenHeight.toDouble(), screenFps, cursorUpdates, decodeErrors))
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
