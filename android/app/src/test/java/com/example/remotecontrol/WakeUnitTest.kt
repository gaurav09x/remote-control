package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the beacon parser and the wake-on-LAN magic packet. */
class WakeUnitTest {
    private val hostId = "0011223344556677"
    private val mac = "aabbccddeeff"

    @Test
    fun parsesNewSixFieldBeacon() {
        val b = parseBeacon("RC1 $hostId 47800 laptop $mac 47822")
        assertNotNull(b)
        assertEquals(hostId, b!!.hostId)
        assertEquals(47800, b.port)
        assertEquals("laptop", b.hostname)
        assertEquals(mac, b.mac)
        assertEquals(47822, b.helperPort)
    }

    @Test
    fun helperOffIsZero() {
        val b = parseBeacon("RC1 $hostId 47800 laptop $mac 0")
        assertEquals(0, b!!.helperPort)
    }

    @Test
    fun parsesOldThreeAndFourFieldBeacons() {
        val b3 = parseBeacon("RC1 $hostId 47800")
        assertNotNull(b3)
        assertEquals("", b3!!.hostname)
        assertEquals("", b3.mac)
        assertEquals(DEFAULT_HELPER_PORT, b3.helperPort)

        val b4 = parseBeacon("RC1 $hostId 47800 old-laptop")
        assertNotNull(b4)
        assertEquals("old-laptop", b4!!.hostname)
        assertEquals("", b4.mac)
        assertEquals(DEFAULT_HELPER_PORT, b4.helperPort)
    }

    @Test
    fun rejectsBadBeacons() {
        assertNull(parseBeacon(""))
        assertNull(parseBeacon("XX1 $hostId 47800 laptop"))
        assertNull(parseBeacon("RC1 $hostId notaport laptop"))
        assertNull(parseBeacon("RC1 $hostId 47800 laptop notamac 47822"))
        assertNull(parseBeacon("RC1 $hostId 47800 laptop $mac 99999"))
        assertNull(parseBeacon("RC1 $hostId 47800 laptop $mac 47822 extra"))
    }

    @Test
    fun macValidation() {
        assertTrue(isValidMac(mac))
        assertTrue(isValidMac("AABBCCDDEEFF"))
        assertFalse(isValidMac("aa:bb:cc:dd:ee:ff"))
        assertFalse(isValidMac("aabbccddee"))
    }

    @Test
    fun magicPacketIs102BytesAndRepeatsMac16Times() {
        val p = WakeClient.magicPacket(mac)
        assertEquals(102, p.size)
        for (i in 0 until 6) assertEquals(0xFF.toByte(), p[i])
        for (i in 0 until 16) {
            val off = 6 + i * 6
            assertEquals(0xaa.toByte(), p[off])
            assertEquals(0xbb.toByte(), p[off + 1])
            assertEquals(0xcc.toByte(), p[off + 2])
            assertEquals(0xdd.toByte(), p[off + 3])
            assertEquals(0xee.toByte(), p[off + 4])
            assertEquals(0xff.toByte(), p[off + 5])
        }
    }
}
