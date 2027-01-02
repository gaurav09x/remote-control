package com.example.remotecontrol

import kotlin.math.abs
import java.util.Locale

/**
 * Pure link summary helpers for the connection report (#49). No Android
 * framework calls, so JVM tests cover them directly.
 */

/** Jitter in ms: mean of the absolute difference between neighbours. NaN if under 2 samples. */
fun jitterMs(samples: List<Double>): Double {
    if (samples.size < 2) return Double.NaN
    var sum = 0.0
    for (i in 1 until samples.size) sum += abs(samples[i] - samples[i - 1])
    return sum / (samples.size - 1)
}

data class ConnectionReport(
    val pingMinMs: Double,
    val pingAvgMs: Double,
    val jitterMs: Double,
    val lossPercent: Double,
    val score: String,
    val reason: String,
)

/**
 * Read-only summary of the link: ping (min and average), jitter, frame loss
 * and a three-level score with a one-line reason.
 */
fun summarizeConnection(
    pings: List<Double>,
    framesReceived: Int,
    framesDropped: Int,
): ConnectionReport {
    val valid = pings.filter { !it.isNaN() && it >= 0.0 }
    val minMs = valid.minOrNull() ?: Double.NaN
    val avgMs = if (valid.isEmpty()) Double.NaN else valid.average()
    val jitter = jitterMs(valid)
    val dropped = framesDropped.coerceAtLeast(0)
    val received = framesReceived.coerceAtLeast(0)
    val total = received + dropped
    val loss = if (total > 0) dropped * 100.0 / total else 0.0

    val goodPing = avgMs.isNaN() || avgMs <= 50.0
    val fairPing = avgMs.isNaN() || avgMs <= 120.0
    val goodJitter = jitter.isNaN() || jitter <= 15.0
    val fairJitter = jitter.isNaN() || jitter <= 40.0
    val goodLoss = loss <= 1.0
    val fairLoss = loss <= 5.0

    val score: String
    val reason: String
    if (goodPing && goodJitter && goodLoss) {
        score = "Good"
        val pingText = if (avgMs.isNaN()) "no ping yet" else String.format(Locale.US, "%.0f ms ping", avgMs)
        reason = String.format(Locale.US, "%s, %.1f%% loss", pingText, loss)
    } else {
        score = if (fairPing && fairJitter && fairLoss) "Fair" else "Poor"
        val notes = ArrayList<String>()
        if (!fairLoss) notes.add("high loss")
        if (!fairJitter) notes.add("high jitter")
        if (!fairPing) notes.add("high ping")
        if (notes.isEmpty()) {
            if (!goodLoss) notes.add("some loss")
            if (!goodJitter) notes.add("some jitter")
            if (!goodPing) notes.add("some ping")
        }
        notes.add(String.format(Locale.US, "%.1f%% loss", loss))
        reason = notes.joinToString(", ")
    }
    return ConnectionReport(
        pingMinMs = minMs,
        pingAvgMs = avgMs,
        jitterMs = jitter,
        lossPercent = loss,
        score = score,
        reason = reason,
    )
}

/** Short word and shape for the session link indicator (#200). Word first: not color alone. */
fun linkQualityMark(score: String): String = when (score) {
    "Good" -> "\u25CF Good"   // filled circle
    "Fair" -> "\u25D0 Fair"   // half circle
    else -> "\u25CB Poor"     // empty circle
}

/**
 * One line for the main screen: the last ping and path of the last used laptop
 * (#140). Empty when nothing is known yet.
 */
fun lastLinkText(pingMs: Double, path: String): String {
    val where = when (path) {
        "direct" -> "direct path"
        "relay" -> "relay path"
        else -> ""
    }
    val hasPing = !pingMs.isNaN() && pingMs >= 0.0
    val ping = if (hasPing) String.format(Locale.US, "%.0f ms ping", pingMs) else ""
    val parts = listOf(ping, where).filter { it.isNotEmpty() }
    if (parts.isEmpty()) return ""
    return "Last session: " + parts.joinToString(", ")
}

/** One decimal, with a point in every language; "--" for a value not measured yet. */
fun fmt1(v: Double): String =
    if (v.isNaN()) "--" else String.format(Locale.US, "%.1f", v)

/** The numbers of the current session that the diagnostics block shows (#56). */
data class SessionNumbers(
    val pingMs: Double,
    val fps: Double,
    val kbps: Double,
    val framesDropped: Int,
    val decodeP50Ms: Double,
    val e2eP50Ms: Double,
    val decodeP99Ms: Double,
    val e2eP99Ms: Double,
    val inputLost: Int,
    val keyframes: Int,
    val decoderErrors: Int,
)

/**
 * Plain-text block to paste into an issue (#56). The pairing code, the host id
 * and the relay room are secrets: they are not parameters, so they cannot get in.
 */
fun diagnosticsText(
    appVersion: String,
    androidVersion: String,
    phoneModel: String,
    host: String,
    port: Int,
    n: SessionNumbers,
): String = listOf(
    "App: $appVersion",
    "Android: $androidVersion",
    "Phone: $phoneModel",
    // An IPv6 address needs brackets before a port.
    "Host: ${if (':' in host) "[$host]" else host}:$port",
    "Ping: ${fmt1(n.pingMs)} ms",
    "FPS: ${fmt1(n.fps)}",
    "Bitrate: ${fmt1(n.kbps)} kbps",
    "Dropped frames: ${n.framesDropped}",
    "Decode p50: ${fmt1(n.decodeP50Ms)} ms",
    "E2E p50: ${fmt1(n.e2eP50Ms)} ms",
    "Decode p99: ${fmt1(n.decodeP99Ms)} ms",
    "E2E p99: ${fmt1(n.e2eP99Ms)} ms",
    "Input lost: ${n.inputLost}",
    "Keyframes: ${n.keyframes}",
    "Decoder errors: ${n.decoderErrors}",
).joinToString("\n")
