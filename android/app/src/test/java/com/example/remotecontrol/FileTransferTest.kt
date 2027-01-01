package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the file transfer screen helpers and sender window (#138). */
class FileTransferTest {
    @Test
    fun percentAndBarClampToRange() {
        assertEquals(0, FileTransfer.percent(0, 100))
        assertEquals(50, FileTransfer.percent(50, 100))
        assertEquals(100, FileTransfer.percent(100, 100))
        assertEquals(100, FileTransfer.percent(150, 100))
        assertEquals(0, FileTransfer.percent(10, 0))
        assertEquals(500, FileTransfer.barProgress(50, 100))
        assertEquals(1000, FileTransfer.barProgress(100, 100))
    }

    @Test
    fun sizeAndSpeedUseReadableUnits() {
        assertEquals("0 B", FileTransfer.formatSize(0))
        assertEquals("512 B", FileTransfer.formatSize(512))
        assertEquals("1.5 KB", FileTransfer.formatSize(1536))
        assertEquals("2.0 MB", FileTransfer.formatSize(2L * 1024 * 1024))
        assertEquals("1.0 GB", FileTransfer.formatSize(1024L * 1024 * 1024))
        assertEquals("0 B/s", FileTransfer.formatSpeed(0.0))
        assertEquals("1.5 KB/s", FileTransfer.formatSpeed(1536.0))
    }

    @Test
    fun timeLeftIsShortAndReadable() {
        assertEquals("", FileTransfer.formatTimeLeft(0))
        assertEquals("", FileTransfer.formatTimeLeft(-5))
        assertEquals("3 s", FileTransfer.formatTimeLeft(3))
        assertEquals("1:05", FileTransfer.formatTimeLeft(65))
        assertEquals("2 min", FileTransfer.formatTimeLeft(120))
        assertEquals(0L, FileTransfer.secondsLeft(0, 1000.0))
        assertEquals(0L, FileTransfer.secondsLeft(1000, 0.0))
        // Part of a second rounds up, so the time left is never too short.
        assertEquals(3L, FileTransfer.secondsLeft(2500, 1000.0))
    }

    @Test
    fun stateLabelsAndButtons() {
        assertEquals("Sending", FileTransfer.stateLabel(FileSendState.SENDING))
        assertEquals("Sent", FileTransfer.stateLabel(FileSendState.DONE))
        assertEquals("Failed", FileTransfer.stateLabel(FileSendState.FAILED))
        assertTrue(FileTransfer.isActive(FileSendState.SENDING))
        assertTrue(FileTransfer.isActive(FileSendState.WAITING))
        assertFalse(FileTransfer.isActive(FileSendState.DONE))
        assertTrue(FileTransfer.canRetry(FileSendState.FAILED))
        assertTrue(FileTransfer.canRetry(FileSendState.CANCELLED))
        assertFalse(FileTransfer.canRetry(FileSendState.SENDING))
    }

    @Test
    fun refusalAndResultTexts() {
        assertEquals("The laptop is out of disk space", FileTransfer.acceptRefusal(FILE_ACCEPT_NO_SPACE))
        assertEquals("The laptop refused the file", FileTransfer.acceptRefusal(FILE_ACCEPT_REFUSED))
        assertEquals(
            "The file did not match the checksum",
            FileTransfer.resultError(FILE_RESULT_CHECKSUM),
        )
        assertEquals("The laptop cancelled the file", FileTransfer.resultError(FILE_RESULT_CANCELLED))
    }

    @Test
    fun resumeOffsetStaysInFile() {
        assertEquals(0, FileTransfer.resumeOffset(-1, 100))
        assertEquals(50, FileTransfer.resumeOffset(50, 100))
        assertEquals(100, FileTransfer.resumeOffset(200, 100))
        assertEquals(0, FileTransfer.chunkCount(0))
        assertEquals(1, FileTransfer.chunkCount(1))
        assertEquals(3, FileTransfer.chunkCount(2L * FILE_CHUNK_SIZE + 1))
    }

    @Test
    fun windowPacesAndResends() {
        val w = FileSendWindow(FILE_CHUNK_SIZE * 40L)
        assertEquals(0, w.dueOffset())
        w.onSent(0, 1_000L)
        assertEquals(FILE_CHUNK_SIZE, w.dueOffset())
        assertEquals(1, w.inFlight())
        // Ack moves the window forward.
        assertTrue(w.onAck(FILE_CHUNK_SIZE))
        assertEquals(FILE_CHUNK_SIZE, w.acked)
        // An old ack changes nothing.
        assertFalse(w.onAck(FILE_CHUNK_SIZE / 2))
        // Fill the window.
        var off = w.dueOffset()
        while (off >= 0) {
            w.onSent(off, 1_000L)
            off = w.dueOffset()
        }
        assertEquals(FileTransfer.WINDOW_CHUNKS, w.inFlight())
        assertEquals(-1, w.dueOffset())
        // Timeout rewinds to the acked offset.
        assertFalse(w.timedOut(1_000L))
        assertTrue(w.timedOut(1_000L + FileTransfer.ACK_TIMEOUT_NS))
        w.resend()
        assertEquals(w.acked, w.next)
        assertFalse(w.complete())
        assertTrue(w.onAck(FILE_CHUNK_SIZE * 40))
        assertTrue(w.complete())
    }

    @Test
    fun emptyFileIsCompleteAtOnce() {
        val w = FileSendWindow(0)
        assertEquals(-1, w.dueOffset())
        assertTrue(w.complete())
    }
}
