package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale

/** JVM tests for the connection report (#49). */
class LinkStatsTest {
    @Test
    fun jitterIsMeanAbsoluteDifference() {
        assertEquals(Double.NaN, jitterMs(emptyList()), 0.0)
        assertEquals(Double.NaN, jitterMs(listOf(10.0)), 0.0)
        assertEquals(0.0, jitterMs(listOf(10.0, 10.0, 10.0)), 1e-9)
        // |12-10| + |11-12| = 3 over 2 steps = 1.5
        assertEquals(1.5, jitterMs(listOf(10.0, 12.0, 11.0)), 1e-9)
    }

    @Test
    fun goodLinkScoresGoodWithPingAndLoss() {
        val r = summarizeConnection(listOf(11.0, 13.0), framesReceived = 998, framesDropped = 2)
        assertEquals("Good", r.score)
        assertEquals(11.0, r.pingMinMs, 1e-9)
        assertEquals(12.0, r.pingAvgMs, 1e-9)
        assertEquals(2.0, r.jitterMs, 1e-9)
        assertEquals(0.2, r.lossPercent, 1e-9)
        assertEquals("12 ms ping, 0.2% loss", r.reason)
    }

    @Test
    fun poorLossAndJitterScorePoorWithReason() {
        val r = summarizeConnection(
            listOf(20.0, 90.0, 25.0),
            framesReceived = 940,
            framesDropped = 60,
        )
        assertEquals("Poor", r.score)
        assertTrue(r.reason.contains("high loss"))
        assertTrue(r.reason.contains("high jitter"))
        assertTrue(r.reason.contains("6.0% loss"))
    }

    @Test
    fun poorPingScoresPoor() {
        val r = summarizeConnection(listOf(250.0, 260.0), 200, 0)
        assertEquals("Poor", r.score)
        assertTrue(r.reason.contains("high ping"))
        assertEquals(0.0, r.lossPercent, 1e-9)
    }

    @Test
    fun middleValuesScoreFair() {
        val r = summarizeConnection(
            listOf(80.0, 95.0, 100.0),
            framesReceived = 970,
            framesDropped = 20,
        )
        assertEquals("Fair", r.score)
        assertTrue(r.reason.contains("some ping"))
        assertTrue(r.reason.contains("2.0% loss"))
    }

    @Test
    fun noPingYetStillGivesALossScore() {
        val r = summarizeConnection(emptyList(), framesReceived = 0, framesDropped = 0)
        assertEquals("Good", r.score)
        assertTrue(r.pingAvgMs.isNaN())
        assertTrue(r.reason.contains("no ping yet"))
        assertTrue(r.reason.contains("0.0% loss"))
    }

    @Test
    fun lastLinkTextShowsPingAndPath() {
        val before = Locale.getDefault()
        Locale.setDefault(Locale.GERMANY)
        try {
            assertEquals("Last session: 23 ms ping, direct path", lastLinkText(23.4, "direct"))
            assertEquals("Last session: 41 ms ping, relay path", lastLinkText(41.0, "relay"))
            assertEquals("Last session: 23 ms ping", lastLinkText(23.4, ""))
            assertEquals("Last session: relay path", lastLinkText(Double.NaN, "relay"))
            assertEquals("", lastLinkText(Double.NaN, ""))
            assertEquals("", lastLinkText(-1.0, "unknown"))
        } finally {
            Locale.setDefault(before)
        }
    }

    @Test
    fun diagnosticsTextHoldsEveryLineOfTheBlock() {
        val before = Locale.getDefault()
        Locale.setDefault(Locale.GERMANY)
        try {
            val n = SessionNumbers(12.34, 59.9, 5012.0, 7, 4.26, 38.6, 12.5, 71.4, 1, 8, 2)
            assertEquals(
                """
                App: 0.8.0
                Android: 14 (API 34)
                Phone: Google Pixel 8
                Host: 192.0.2.7:47800
                Ping: 12.3 ms
                FPS: 59.9
                Bitrate: 5012.0 kbps
                Dropped frames: 7
                Decode p50: 4.3 ms
                E2E p50: 38.6 ms
                Decode p99: 12.5 ms
                E2E p99: 71.4 ms
                Input lost: 1
                Keyframes: 8
                Decoder errors: 2
                """.trimIndent(),
                diagnosticsText("0.8.0", "14 (API 34)", "Google Pixel 8", "192.0.2.7", 47800, n),
            )
        } finally {
            Locale.setDefault(before)
        }
    }

    @Test
    fun diagnosticsTextBeforeTheFirstFrame() {
        val nan = Double.NaN
        val n = SessionNumbers(nan, nan, nan, 0, nan, nan, nan, nan, 0, 0, 0)
        val lines = diagnosticsText("0.8.0", "14", "Pixel", "2001:db8::7", 47800, n).lines()
        assertTrue(lines.contains("Host: [2001:db8::7]:47800"))
        assertTrue(lines.contains("Ping: -- ms"))
        assertTrue(lines.contains("FPS: --"))
        assertTrue(lines.contains("E2E p50: -- ms"))
    }

    @Test
    fun scoreBoundariesUseTheExactThresholds() {
        // Ping 50 ms is still Good; 51 ms is Fair. Loss 1% and jitter 15 ms are Good edges.
        assertEquals(
            "Good",
            summarizeConnection(listOf(50.0, 50.0), 100, 1).score,
        )
        val fairPing = summarizeConnection(listOf(51.0, 51.0), 100, 0)
        assertEquals("Fair", fairPing.score)
        assertEquals(
            "Good",
            summarizeConnection(listOf(10.0, 25.0), 100, 1).score,
        )
        // Jitter over 15 ms, loss over 1% => only Fair.
        assertEquals(
            "Fair",
            summarizeConnection(listOf(10.0, 30.0), 100, 1).score,
        )
        // Ping 120 ms is the Fair edge; 121 ms is Poor. Loss 5% is the Fair edge.
        assertEquals("Fair", summarizeConnection(listOf(120.0, 120.0), 100, 0).score)
        assertEquals("Poor", summarizeConnection(listOf(121.0, 121.0), 100, 0).score)
        assertEquals("Fair", summarizeConnection(listOf(10.0, 10.0), 95, 5).score)
        assertEquals("Poor", summarizeConnection(listOf(10.0, 10.0), 94, 6).score)
    }

    @Test
    fun linkQualityMarkUsesAWordAndAShape() {
        assertTrue(linkQualityMark("Good").contains("Good"))
        assertTrue(linkQualityMark("Fair").contains("Fair"))
        assertTrue(linkQualityMark("Poor").contains("Poor"))
        // Each level has its own shape as well as the word.
        assertEquals(3, setOf(
            linkQualityMark("Good"), linkQualityMark("Fair"), linkQualityMark("Poor"),
        ).size)
    }
}
