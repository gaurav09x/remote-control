package com.example.remotecontrol

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the link watchdog: a still screen stays alive while host PONGs arrive. */
class IdleWatchdogTest {
    private val sec = 1_000_000_000L

    @Test
    fun watchdogFiresAfterThreeSecondsWithoutHostPackets() {
        val last = 10 * sec
        assertFalse(linkWatchdogExpired(last + 2 * sec, last))
        assertFalse(linkWatchdogExpired(last + 3 * sec, last))
        assertTrue(linkWatchdogExpired(last + 3 * sec + 1, last))
        assertTrue(linkWatchdogExpired(last + 4 * sec, last))
    }

    @Test
    fun watchdogWaitsForFirstHostPacketAndRestartsOnEveryPacket() {
        val last = 10 * sec
        assertFalse(linkWatchdogExpired(last + 60 * sec, 0L))
        // Any host packet moves lastHostNs: PONG, T_CURSOR or video.
        assertFalse(linkWatchdogExpired(last + 4 * sec, last + 2 * sec))
        assertTrue(linkWatchdogExpired(last + 5 * sec + 1, last + 2 * sec))
    }
}
