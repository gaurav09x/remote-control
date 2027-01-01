package com.example.remotecontrol

/** State of the phone's file send shown in the Files sheet (#138). */
enum class FileSendState { IDLE, WAITING, SENDING, VERIFYING, DONE, FAILED, CANCELLED }

/**
 * Pure file transfer helpers. No Android framework, so JVM tests cover them.
 *
 * One send is active at a time. The sender keeps a window of 16 chunks
 * in flight, paced at about 64 chunks per second (one per 15 ms input tick).
 */
object FileTransfer {
    /** Chunks the sender may have in flight before an ack comes back. */
    const val WINDOW_CHUNKS = 16

    /** Pause between two chunk datagrams: 64 chunks per second. */
    const val PACE_NS = 15_625_000L

    /** Resend chunks not acked after this time. */
    const val ACK_TIMEOUT_NS = 400_000_000L

    /** Give up when the host does not answer the offer. */
    const val OFFER_TIMEOUT_NS = 3_000_000_000L

    /** Give up when no result comes after T_FILE_DONE. */
    const val RESULT_TIMEOUT_NS = 10_000_000_000L

    /** Whole percent sent, 0..100. 0 when the size is 0. */
    fun percent(sent: Long, total: Long): Int {
        if (total <= 0L) return 0
        if (sent <= 0L) return 0
        if (sent >= total) return 100
        return (sent * 100L / total).toInt()
    }

    /** Progress bar value 0..1000 for the 4 dp bar. */
    fun barProgress(sent: Long, total: Long): Int = percent(sent, total) * 10

    /** Size text: "512 B", "1.5 KB", "2.0 MB", "1.2 GB". */
    fun formatSize(bytes: Long): String {
        if (bytes < 1024L) return "$bytes B"
        val units = arrayOf("KB", "MB", "GB")
        var v = bytes.toDouble() / 1024.0
        var i = 0
        while (v >= 1024.0 && i < units.size - 1) {
            v /= 1024.0
            i += 1
        }
        return String.format(java.util.Locale.US, "%.1f %s", v, units[i])
    }

    /** Speed text: "1.5 MB/s" or "0 B/s". */
    fun formatSpeed(bytesPerSec: Double): String {
        if (bytesPerSec < 1.0) return "0 B/s"
        return formatSize(bytesPerSec.toLong()) + "/s"
    }

    /** Time left text: "3 s", "1:05", "12 min". Empty when unknown. */
    fun formatTimeLeft(seconds: Long): String {
        if (seconds <= 0L) return ""
        if (seconds < 60L) return "$seconds s"
        val m = seconds / 60L
        val s = seconds % 60L
        if (s == 0L) return "$m min"
        if (m < 60L) return String.format(java.util.Locale.US, "%d:%02d", m, s)
        return "$m min"
    }

    /** Time left from the bytes still to send and the current speed. */
    fun secondsLeft(remaining: Long, bytesPerSec: Double): Long {
        if (remaining <= 0L || bytesPerSec < 1.0) return 0L
        return kotlin.math.ceil(remaining / bytesPerSec).toLong()
    }

    /** State word for the transfer row. */
    fun stateLabel(state: FileSendState): String = when (state) {
        FileSendState.IDLE -> "Ready"
        FileSendState.WAITING -> "Waiting for the laptop"
        FileSendState.SENDING -> "Sending"
        FileSendState.VERIFYING -> "Checking file"
        FileSendState.DONE -> "Sent"
        FileSendState.FAILED -> "Failed"
        FileSendState.CANCELLED -> "Cancelled"
    }

    /** True while the row shows a progress bar and a Cancel button. */
    fun isActive(state: FileSendState): Boolean =
        state == FileSendState.WAITING || state == FileSendState.SENDING || state == FileSendState.VERIFYING

    /** True when the row shows a Retry button. */
    fun canRetry(state: FileSendState): Boolean =
        state == FileSendState.FAILED || state == FileSendState.CANCELLED

    /** Host reason text for a FILE_ACCEPT status. */
    fun acceptRefusal(status: Int): String = when (status) {
        FILE_ACCEPT_NO_SPACE -> "The laptop is out of disk space"
        FILE_ACCEPT_BAD_PATH -> "The laptop refused the file name"
        else -> "The laptop refused the file"
    }

    /** Phone reason text for a FILE_RESULT status. */
    fun resultError(status: Int): String = when (status) {
        FILE_RESULT_CHECKSUM -> "The file did not match the checksum"
        FILE_RESULT_CANCELLED -> "The laptop cancelled the file"
        else -> "The laptop could not save the file"
    }

    /** Resume offset for the sender: the next byte the receiver needs. */
    fun resumeOffset(acked: Int, total: Long): Int {
        if (acked < 0) return 0
        if (acked.toLong() > total) return total.toInt()
        return acked
    }

    /** Number of chunks for a file of this size (0 for an empty file). */
    fun chunkCount(size: Long): Int =
        if (size <= 0L) 0 else ((size + FILE_CHUNK_SIZE - 1) / FILE_CHUNK_SIZE).toInt()
}

/**
 * Sender window state: acked offset, next offset to send, and the time of the
 * last chunk. No I/O. The session thread drives it.
 */
class FileSendWindow(val size: Long) {
    /** Next byte the receiver asked for (cumulative ack). */
    var acked: Int = 0
        private set
    /** Next byte to send. Never above [acked] + window bytes. */
    var next: Int = 0
        private set
    var lastSentNs: Long = 0L
        private set

    private val chunkCount = FileTransfer.chunkCount(size)

    fun inFlight(): Int =
        if (next <= acked) 0 else ((next - acked + FILE_CHUNK_SIZE - 1) / FILE_CHUNK_SIZE)

    /** Chunk offset to send now, or -1 when the window is full or the file is done. */
    fun dueOffset(): Int {
        if (next >= size) return -1
        if (inFlight() >= FileTransfer.WINDOW_CHUNKS) return -1
        return next
    }

    /** Note that a chunk at [offset] went out. */
    fun onSent(offset: Int, nowNs: Long) {
        next = offset + FILE_CHUNK_SIZE
        lastSentNs = nowNs
    }

    /** Apply a T_FILE_CHUNK_ACK next_offset. Returns true when it moved forward. */
    fun onAck(nextOffset: Int): Boolean {
        val want = FileTransfer.resumeOffset(nextOffset, size)
        if (want <= acked) return false
        acked = want
        if (next < acked) next = acked
        return true
    }

    /** Time to resend from [acked] because no ack came back. */
    fun timedOut(nowNs: Long): Boolean =
        inFlight() > 0 && nowNs - lastSentNs >= FileTransfer.ACK_TIMEOUT_NS

    /** Rewind to the acked offset after a timeout. */
    fun resend() {
        next = acked
    }

    /** True when every chunk was sent and acked. */
    fun complete(): Boolean = acked.toLong() >= size && chunkCount >= 0
}
