package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the saved laptop list (#24). No Android framework. */
class LaptopListTest {
    private fun pc(name: String, hostId: String, host: String = "192.168.1.20") = Saved(
        name = name, host = host, port = 47800, code = "abcdef", hostId = hostId,
    )

    @Test
    fun upsertAddsAndReplacesByHostId() {
        val home = pc("Home PC", "0123456789abcdef")
        val work = pc("Work PC", "fedcba9876543210")
        var list = LaptopList().upsert(home).upsert(work)
        assertEquals(2, list.laptops.size)
        assertEquals("fedcba9876543210", list.active)
        assertEquals("Work PC", list.activeLaptop()?.name)

        // Same host id with a new address replaces the entry, not adds one.
        list = list.upsert(work.copy(host = "10.0.0.5"))
        assertEquals(2, list.laptops.size)
        assertEquals("10.0.0.5", list.laptops.first { it.hostId == work.hostId }.host)
        // A blank name keeps the old name.
        list = list.upsert(work.copy(name = "", port = 47801))
        assertEquals("Work PC", list.laptops.first { it.hostId == work.hostId }.name)
        assertEquals(47801, list.laptops.first { it.hostId == work.hostId }.port)
    }

    @Test
    fun selectRemoveAndRename() {
        val a = pc("A", "aaaaaaaaaaaaaaaa")
        val b = pc("B", "bbbbbbbbbbbbbbbb")
        var list = LaptopList().upsert(a).upsert(b)
        list = list.select(laptopKey(a))
        assertEquals("aaaaaaaaaaaaaaaa", list.active)
        assertEquals("A", list.activeLaptop()?.name)

        // Unknown key changes nothing.
        assertEquals(list, list.select("nope"))

        list = list.rename(laptopKey(a), "  Home  ")
        assertEquals("Home", list.activeLaptop()?.name)

        // Removing the active laptop picks the next one.
        list = list.remove(laptopKey(a))
        assertEquals(1, list.laptops.size)
        assertEquals("bbbbbbbbbbbbbbbb", list.active)
        // Removing the last laptop leaves an empty list.
        list = list.remove(laptopKey(b))
        assertTrue(list.laptops.isEmpty())
        assertEquals("", list.active)
        assertNull(list.activeLaptop())
    }

    @Test
    fun jsonRoundtripAndOldSingleMigration() {
        val old = Saved(
            host = "192.168.1.20", port = 47800, code = "abcdef",
            hostId = "0123456789abcdef", mac = "aabbccddeeff",
            helperPort = 47822, tailscale = "100.64.0.2", lanFallback = true,
            relay = "203.0.113.5:47801", room = "room1",
        )
        // Old single entry becomes the first list entry and stays active.
        val list = LaptopList.fromSingle(old)
        assertEquals(1, list.laptops.size)
        assertEquals(laptopKey(old), list.active)
        assertEquals("192.168.1.20", laptopName(list.activeLaptop()!!))
        val back = LaptopList.fromJson(list.toJson())!!
        assertEquals(list.activeLaptop(), back.activeLaptop())

        // Two laptops keep their own fields and the active key.
        val two = list.upsert(pc("Work", "fedcba9876543210", "10.0.0.5"))
        val parsed = LaptopList.fromJson(two.toJson())!!
        assertEquals(2, parsed.laptops.size)
        assertEquals("fedcba9876543210", parsed.active)
        assertEquals("Work", parsed.activeLaptop()?.name)
        assertEquals("192.168.1.20", parsed.laptops.first { it.hostId == old.hostId }.host)
        assertTrue(parsed.laptops.first { it.hostId == old.hostId }.lanFallback)

        // Bad text and an unknown active key fall back safely.
        assertNull(LaptopList.fromJson("not json"))
        assertNull(LaptopList.fromJson("{}"))
        assertEquals(list.laptops.first(), LaptopList.fromJson(list.toJson())!!.laptops.first())
    }

    @Test
    fun updateLastLinkStoresPingAndPath() {
        val a = pc("A", "aaaaaaaaaaaaaaaa")
        val b = pc("B", "bbbbbbbbbbbbbbbb", "10.0.0.5")
        val list = LaptopList().upsert(a).upsert(b)
        val next = list.updateLastLink(laptopKey(b), 23.4, "relay")
        val savedB = next.laptops.first { it.hostId == b.hostId }
        assertEquals(23.4, savedB.lastPingMs, 1e-9)
        assertEquals("relay", savedB.lastPath)
        assertTrue(next.laptops.first { it.hostId == a.hostId }.lastPingMs.isNaN())
        // The last link survives the JSON round trip.
        val back = LaptopList.fromJson(next.toJson())!!
        assertEquals(23.4, back.laptops.first { it.hostId == b.hostId }.lastPingMs, 1e-9)
        assertEquals("relay", back.laptops.first { it.hostId == b.hostId }.lastPath)
        // Bad values are cleared, not stored.
        val clean = next.updateLastLink(laptopKey(b), Double.NaN, "bogus")
        val cleaned = clean.laptops.first { it.hostId == b.hostId }
        assertTrue(cleaned.lastPingMs.isNaN())
        assertEquals("", cleaned.lastPath)
        // An unknown key changes nothing.
        assertEquals(clean, clean.updateLastLink("nope", 10.0, "direct"))
    }

    @Test
    fun updateCodeReplacesOnlyTheMatchingLaptop() {
        val a = pc("A", "aaaaaaaaaaaaaaaa")
        val b = pc("B", "bbbbbbbbbbbbbbbb", "10.0.0.5")
        val list = LaptopList().upsert(a).upsert(b)
        val next = list.updateCode(laptopKey(a), "123456")
        assertEquals("123456", next.laptops.first { it.hostId == a.hostId }.code)
        assertEquals("abcdef", next.laptops.first { it.hostId == b.hostId }.code)
        assertEquals(list.active, next.active)
        // The new code survives the JSON round trip.
        val back = LaptopList.fromJson(next.toJson())!!
        assertEquals("123456", back.laptops.first { it.hostId == a.hostId }.code)
        // An unknown key changes nothing.
        assertEquals(next, next.updateCode("nope", "999999"))
    }

    @Test
    fun updateMonitorStoresIndexPerLaptop() {
        val a = pc("A", "aaaaaaaaaaaaaaaa")
        val b = pc("B", "bbbbbbbbbbbbbbbb", "10.0.0.5")
        val list = LaptopList().upsert(a).upsert(b)
        val next = list.updateMonitor(laptopKey(b), 1)
        assertEquals(1, next.laptops.first { it.hostId == b.hostId }.monitor)
        assertEquals(0, next.laptops.first { it.hostId == a.hostId }.monitor)
        // The monitor survives the JSON round trip.
        val back = LaptopList.fromJson(next.toJson())!!
        assertEquals(1, back.laptops.first { it.hostId == b.hostId }.monitor)
        assertEquals(0, back.laptops.first { it.hostId == a.hostId }.monitor)
        // A bad index or an unknown key changes nothing.
        assertEquals(next, next.updateMonitor(laptopKey(b), -1))
        assertEquals(next, next.updateMonitor(laptopKey(b), 256))
        assertEquals(next, next.updateMonitor("nope", 2))
        // An out-of-range index in the file falls back to the main monitor.
        val odd = next.toJson().replace("\"monitor\":1", "\"monitor\":-4")
        assertEquals(0, LaptopList.fromJson(odd)!!.laptops.first { it.hostId == b.hostId }.monitor)
        // A laptop saved without a host id is matched by host and port.
        val plain = Saved(host = "192.168.1.30", port = 47800, code = "old", hostId = "")
        val keyed = LaptopList().upsert(plain).updateCode(laptopKey(plain), "new")
        assertEquals("new", keyed.activeLaptop()?.code)
    }

    @Test
    fun cardStatusUsesOnlineThenLastLinkThenOffline() {
        val fresh = pc("A", "aaaaaaaaaaaaaaaa")
        assertEquals(CardStatus.OFFLINE, cardStatus(fresh, false))
        assertEquals(CardStatus.ONLINE, cardStatus(fresh, true))
        // A stored last link shows Last connected when the laptop is not online.
        val linked = fresh.copy(lastPingMs = 23.0, lastPath = "direct")
        assertEquals(CardStatus.LAST_CONNECTED, cardStatus(linked, false))
        assertEquals(CardStatus.ONLINE, cardStatus(linked, true))
        // A path word alone is enough for the last link line.
        assertEquals(CardStatus.LAST_CONNECTED, cardStatus(fresh.copy(lastPath = "relay"), false))
    }

    @Test
    fun clearAllForgetsEveryLaptop() {
        val list = LaptopList().upsert(pc("A", "aaaaaaaaaaaaaaaa")).upsert(pc("B", "bbbbbbbbbbbbbbbb"))
        val cleared = list.clearAll()
        assertEquals(0, cleared.laptops.size)
        assertEquals("", cleared.active)
        assertNull(cleared.activeLaptop())
    }
}
