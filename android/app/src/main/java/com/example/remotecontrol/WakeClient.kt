package com.example.remotecontrol

import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Phone side of the wake protocol (docs/WAKE_PLAN.md, work item 5).
 *
 * Sends one sealed T_WAKE to the wake helper, repeating the same bytes every
 * 1 s, for up to 20 s, until a T_WAKE_ACK with the same nonce arrives.
 * The helper answers state RUNNING (host already up), STARTED (host started)
 * or STARTING (host still starting). After STARTED/STARTING this client
 * sends a new request every second until the host reports RUNNING, then calls
 * onReady() so the screen can connect.
 *
 * The helper drops a bad code, bad host id, old timestamp or replayed packet
 * without a reply (it must not act as an oracle). So a wrong code looks like
 * silence here: the client stops after the 20 s timeout. If the screen then
 * tries to connect, HELLO_REJECT stops that attempt at once.
 */
class WakeClient(
    private val helperAddress: String,
    private val helperPort: Int,
    private val code: String,
    hostIdHex: String,
    private val listener: Listener,
) {
    interface Listener {
        /** Waking started or state changed: RUNNING, STARTED or STARTING. */
        fun onState(state: Int)

        /** The host is up and answers the helper. Connect now. */
        fun onReady()

        /** No ACK within the timeout: laptop off, helper down or bad code. */
        fun onTimeout()
    }

    private val hostId = hexToBytes(hostIdHex.trim().replace("-", ""))
    private val random = SecureRandom()
    private val running = AtomicBoolean(false)
    private var worker: Thread? = null
    private val buffer = ByteArray(2048)
    private val packet = DatagramPacket(buffer, buffer.size)
    private var lastState = -1

    fun start() {
        if (!running.compareAndSet(false, true)) return
        worker = Thread({ run() }, "rc-wake").also { it.start() }
    }

    fun stop() {
        running.set(false)
        worker?.interrupt()
    }

    private fun run() {
        var sock: DatagramSocket? = null
        try {
            val target = InetSocketAddress(InetAddress.getByName(helperAddress), helperPort)
            sock = DatagramSocket().apply { soTimeout = 100 }
            // PBKDF2 (600k rounds) takes seconds on a slow phone: derive the
            // wake keys here on the worker thread, not on the UI thread.
            val master = Crypto.deriveMasterKey(code, hostId)
            val deadline = System.nanoTime() + 20_000_000_000L
            var nextSend = 0L
            var request: WakeRequest? = null
            while (running.get() && System.nanoTime() < deadline) {
                val now = System.nanoTime()
                if (now >= nextSend) {
                    // New nonce and session for each request: the helper
                    // caches an ACK per nonce, so a fresh nonce is needed to
                    // ask again while the host is still starting.
                    if (request == null || request.acked) {
                        request = buildRequest(master)
                    }
                    val d = request!!.datagram
                    sock.send(DatagramPacket(d, d.size, target))
                    nextSend = now + 1_000_000_000L
                }
                packet.length = buffer.size
                try {
                    sock.receive(packet)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                if (packet.address != target.address || packet.port != target.port) continue
                val req = request ?: continue
                val state = openAck(master, req, buffer, packet.length) ?: continue
                req.acked = true
                when (state) {
                    WAKE_STATE_RUNNING -> {
                        report(state)
                        if (running.get()) listener.onReady()
                        return
                    }
                    WAKE_STATE_STARTED, WAKE_STATE_STARTING -> report(state)
                }
            }
            if (running.get()) listener.onTimeout()
        } catch (_: Exception) {
            if (running.get()) listener.onTimeout()
        } finally {
            try {
                sock?.close()
            } catch (_: Exception) {
            }
            running.set(false)
        }
    }

    private fun report(state: Int) {
        if (state != lastState) {
            lastState = state
            listener.onState(state)
        }
    }

    private class WakeRequest(val session: Int, val nonce: ByteArray, val datagram: ByteArray) {
        var acked = false
    }

    private fun buildRequest(master: ByteArray): WakeRequest {
        val session = random.nextInt().let { if (it == 0) 1 else it }
        val nonce = ByteArray(WAKE_NONCE_SIZE).also { random.nextBytes(it) }
        // Wall clock (not uptime): the helper checks it against its own clock.
        val unixNs = System.currentTimeMillis() * 1_000_000L
        val payload = packWake(unixNs, nonce)
        val chan = WakeChannel(master, session, DIR_C2H)
        return WakeRequest(session, nonce, chan.seal(T_WAKE, payload))
    }

    /** Returns the ACK state, or null if the packet is not our ACK. */
    private fun openAck(master: ByteArray, req: WakeRequest, buf: ByteArray, length: Int): Int? {
        return try {
            val header = unpackHeader(buf)
            if (header.session != req.session) return null
            if (header.type != T_WAKE_ACK) return null
            val chan = WakeChannel(master, req.session, DIR_H2C)
            val (pkt, payload) = chan.open(buf, 0, length)
            if (pkt.type != T_WAKE_ACK) return null
            val (nonce, state) = unpackWakeAck(payload)
            if (!nonce.contentEquals(req.nonce)) return null
            state
        } catch (_: Exception) {
            null
        }
    }

    companion object {
        const val TIMEOUT_MS = 20_000L

        /** 6 x 0xFF then the 6-byte MAC repeated 16 times (102 bytes). */
        fun magicPacket(macHex: String): ByteArray {
            val clean = macHex.trim().replace(":", "").replace("-", "").lowercase()
            require(isValidMac(clean)) { "MAC must be 12 hex characters" }
            val mac = hexToBytes(clean)
            val out = ByteArray(6 + 16 * 6)
            for (i in 0 until 6) out[i] = 0xFF.toByte()
            for (i in 0 until 16) System.arraycopy(mac, 0, out, 6 + i * 6, 6)
            return out
        }
    }
}
