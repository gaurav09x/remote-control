package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the main screen form checks. No Android framework. */
class MainFormTest {
    @Test
    fun codeLengthIsInRange() {
        assertFalse(MainForm.codeOk(""))
        assertFalse(MainForm.codeOk("12345"))
        assertTrue(MainForm.codeOk("123456"))
        assertTrue(MainForm.codeOk("  abcdef  "))
        assertTrue(MainForm.codeOk("a".repeat(64)))
        assertFalse(MainForm.codeOk("a".repeat(65)))
    }

    @Test
    fun hostIdNeeds16HexCharacters() {
        assertTrue(MainForm.hostIdOk("0123456789abcdef"))
        assertTrue(MainForm.hostIdOk("0123-4567-89ab-cdef"))
        assertTrue(MainForm.hostIdOk("0123456789ABCDEF"))
        assertFalse(MainForm.hostIdOk("0123456789abcde"))
        assertFalse(MainForm.hostIdOk("0123456789abcdeg"))
        assertFalse(MainForm.hostIdOk(""))
    }

    @Test
    fun portIsInRange() {
        assertFalse(MainForm.portOk(0))
        assertFalse(MainForm.portOk(-1))
        assertFalse(MainForm.portOk(65536))
        assertTrue(MainForm.portOk(1))
        assertTrue(MainForm.portOk(47800))
        assertTrue(MainForm.portOk(65535))
    }

    @Test
    fun connectReportsFirstBadFieldInOrder() {
        val code = "abcdef"
        val id = "0123456789abcdef"
        assertEquals(MainError.HOST, MainForm.connectError("", 47800, code, id))
        assertEquals(MainError.PORT, MainForm.connectError("192.168.1.20", 0, code, id))
        assertEquals(MainError.CODE, MainForm.connectError("192.168.1.20", 47800, "abc", id))
        assertEquals(MainError.HOST_ID, MainForm.connectError("192.168.1.20", 47800, code, "xyz"))
        assertEquals(MainError.NONE, MainForm.connectError("192.168.1.20", 47800, code, id))
    }

    @Test
    fun savedPlacePrefersTailscaleThenHostThenHostId() {
        val base = Saved(host = "192.168.1.20", port = 47800, code = "abcdef", hostId = "0123456789abcdef")
        assertEquals(PlaceKind.HOST_PORT, MainForm.savedPlace(base))
        assertEquals(PlaceKind.TAILSCALE, MainForm.savedPlace(base.copy(tailscale = "100.64.0.12")))
        assertEquals(PlaceKind.HOST_ID, MainForm.savedPlace(base.copy(host = "")))
        assertEquals(PlaceKind.HOST_ID, MainForm.savedPlace(base.copy(host = "  ", tailscale = " ")))
    }

    @Test
    fun portRuleAcceptsOnlyOneTo65535() {
        assertEquals(47800, parsePort("47800"))
        assertEquals(1, parsePort(" 1 "))
        assertEquals(65535, parsePort("65535"))
        assertNull(parsePort("0"))
        assertNull(parsePort("65536"))
        assertNull(parsePort(""))
        assertNull(parsePort("abc"))
        assertEquals(FormError.BAD_ADDRESS_PORT, checkAddressPort("", "47800").error)
        assertEquals(FormError.BAD_ADDRESS_PORT, checkAddressPort("192.168.1.20", "0").error)
        assertEquals(FormError.BAD_ADDRESS_PORT, checkAddressPort("192.168.1.20", "").error)
        assertEquals("192.168.1.20" to 47800, checkAddressPort(" 192.168.1.20 ", "47800").value)
        assertEquals(FormError.BAD_UDP_PORT, checkUdpPort("0").error)
        assertEquals(FormError.BAD_UDP_PORT, checkUdpPort("65536").error)
        assertEquals(65535, checkUdpPort("65535").value)
    }

    @Test
    fun pairingCodeLengthIsSixToSixtyFour() {
        assertTrue(isValidCode("123456"))
        assertTrue(isValidCode("a".repeat(64)))
        assertTrue(isValidCode(" 123456 "))
        assertEquals(FormError.CODE_AND_HOST, checkCodeAndHost("12345", "0123456789abcdef").error)
        assertEquals(FormError.CODE_AND_HOST, checkCodeAndHost("a".repeat(65), "0123456789abcdef").error)
        assertEquals("123456" to "0123456789abcdef", checkCodeAndHost(" 123456 ", "0123456789abcdef").value)
    }

    @Test
    fun hostIdAcceptsUppercaseAndDashes() {
        assertTrue(isValidHostId("0123456789abcdef"))
        assertTrue(isValidHostId("0123456789ABCDEF"))
        assertTrue(isValidHostId("0123-4567-89ab-cdef"))
        assertTrue(!isValidHostId("0123456789abcde"))
        assertTrue(!isValidHostId("0123456789abcdeff"))
        assertTrue(!isValidHostId("0123456789abcdeg"))
        assertEquals("0123456789abcdef", cleanHostId(" 0123-4567-89AB-CDEF "))
        assertEquals(FormError.BAD_HOST_ID, checkCodeAndHost("123456", "0123456789abcdeg").error)
        assertEquals(FormError.BAD_HOST_ID, checkCodeAndHost("123456", "0123456789abcde").error)
        assertEquals("123456" to "0123456789abcdef", checkCodeAndHost("123456", "0123-4567-89AB-CDEF").value)
    }

    @Test
    fun relayAndRoomMustBeBothSetOrBothEmpty() {
        // Both set.
        val ok = checkRelay("203.0.113.5:47801", "room1")
        assertEquals(RelayForm("203.0.113.5", 47801, "room1"), ok.value)
        // Both empty.
        assertEquals(RelayForm("", 0, ""), checkRelay("", "  ").value)
        // Only one set.
        assertEquals(FormError.RELAY_PAIR, checkRelay("203.0.113.5:47801", "").error)
        assertEquals(FormError.RELAY_PAIR, checkRelay("", "room1").error)
        // Bad port or no port.
        assertEquals(FormError.RELAY_BAD, checkRelay("203.0.113.5:0", "room1").error)
        assertEquals(FormError.RELAY_BAD, checkRelay("203.0.113.5:70000", "room1").error)
        assertEquals(FormError.RELAY_BAD, checkRelay("203.0.113.5", "room1").error)
        assertEquals(FormError.RELAY_BAD, checkRelay(":47801", "room1").error)
        // A bad relay port is reported before a missing room.
        assertEquals(FormError.RELAY_BAD, checkRelay("203.0.113.5:abc", "").error)
    }

    @Test
    fun macIsEmptyOrTwelveHexCharacters() {
        assertEquals("", checkMac("  ").value)
        assertNull(checkMac("  ").error)
        assertEquals("aabbccddeeff", checkMac("AABBCCDDEEFF").value)
        assertNull(checkMac("aabbccddeeff").error)
        assertEquals(FormError.BAD_MAC, checkMac("aabbccddeef").error)
        assertEquals(FormError.BAD_MAC, checkMac("aabbccddeefff").error)
        assertEquals(FormError.BAD_MAC, checkMac("aabbccddeegg").error)
    }

    @Test
    fun helperPortZeroIsOffAndEmptyUsesDefault() {
        assertEquals(DEFAULT_HELPER_PORT, checkHelperPort("").value)
        assertEquals(DEFAULT_HELPER_PORT, checkHelperPort("abc").value)
        assertEquals(FormError.HELPER_OFF, checkHelperPort("0").error)
        assertNull(checkHelperPort("0").value)
        assertEquals(1, checkHelperPort("1").value)
        assertEquals(65535, checkHelperPort("65535").value)
        assertEquals(FormError.BAD_HELPER_PORT, checkHelperPort("65536").error)
        assertEquals(FormError.BAD_HELPER_PORT, checkHelperPort("-1").error)
    }

    @Test
    fun wakeAddressUsesTailscaleThenLaptopAddress() {
        assertEquals("100.64.0.2", checkWakeAddress("192.168.1.20", " 100.64.0.2 ").value)
        assertEquals("192.168.1.20", checkWakeAddress("192.168.1.20", "").value)
        assertEquals(FormError.WAKE_ADDRESS, checkWakeAddress("", "").error)
        assertEquals(FormError.WAKE_ADDRESS, checkWakeAddress("  ", "  ").error)
    }

    @Test
    fun savedLaptopUsesDefaultsAndCleansHostId() {
        val saved = savedFromForm(
            name = " Home PC ", host = " 192.168.1.20 ", portText = "", code = " 123456 ",
            hostId = " 0123-4567-89AB-CDEF ", mac = " AABBCCDDEEFF ",
            helperPortText = "", tailscale = " 100.64.0.2 ", lanFallback = true,
            relay = " 203.0.113.5:47801 ", room = " room1 ",
        )
        assertEquals("Home PC", saved.name)
        assertEquals("192.168.1.20", saved.host)
        assertEquals(DEFAULT_HOST_PORT, saved.port)
        assertEquals("123456", saved.code)
        assertEquals("0123456789abcdef", saved.hostId)
        assertEquals("aabbccddeeff", saved.mac)
        assertEquals(DEFAULT_HELPER_PORT, saved.helperPort)
        assertEquals("100.64.0.2", saved.tailscale)
        assertTrue(saved.lanFallback)
        assertEquals("203.0.113.5:47801", saved.relay)
        assertEquals("room1", saved.room)
        // Filled ports are kept, including helper off (0).
        val filled = savedFromForm(
            name = "", host = "10.0.0.5", portText = "47801", code = "123456",
            hostId = "fedcba9876543210", mac = "", helperPortText = "0",
            tailscale = "", lanFallback = false, relay = "", room = "",
        )
        assertEquals(47801, filled.port)
        assertEquals(0, filled.helperPort)
        assertEquals(FormError.HELPER_OFF, checkHelperPort(filled.helperPort.toString()).error)
    }

    @Test
    fun onboardingShowsOnlyWithoutSavedLaptop() {
        assertTrue(Onboarding.showFirstRun(false, false))
        assertFalse(Onboarding.showFirstRun(true, false))
        assertFalse(Onboarding.showFirstRun(false, true))
        assertFalse(Onboarding.showFirstRun(true, true))
    }

    @Test
    fun onboardingAddressUsesFilledHostAndPort() {
        assertEquals("192.168.1.20" to 47800, Onboarding.addressEntry(" 192.168.1.20 ", "47800"))
        assertEquals("192.168.1.20" to DEFAULT_HOST_PORT, Onboarding.addressEntry("192.168.1.20", ""))
        assertEquals("192.168.1.20" to DEFAULT_HOST_PORT, Onboarding.addressEntry("192.168.1.20", "0"))
        assertNull(Onboarding.addressEntry("  ", "47800"))
    }

    @Test
    fun oldSingleSavedEntryFillsTheForm() {
        // An old single saved entry has the defaults added by later versions.
        val old = Saved(host = "192.168.1.20", port = 47800, code = "abcdef", hostId = "0123456789abcdef")
        val f = formFields(old)
        assertEquals("", f.name)
        assertEquals("192.168.1.20", f.host)
        assertEquals("47800", f.port)
        assertEquals("abcdef", f.code)
        assertEquals("0123456789abcdef", f.hostId)
        assertEquals("", f.tailscale)
        assertEquals("", f.relay)
        assertEquals("", f.room)
        assertEquals("", f.mac)
        assertEquals("47822", f.helperPort)
        assertEquals(false, f.lanFallback)
        // Feeding those texts back gives the same saved laptop.
        assertEquals(
            old,
            savedFromForm(
                f.name, f.host, f.port, f.code, f.hostId, f.mac, f.helperPort,
                f.tailscale, f.lanFallback, f.relay, f.room,
            ),
        )
    }
}
