package com.example.remotecontrol

import org.json.JSONArray
import org.json.JSONObject

/**
 * One saved laptop (#24). No Android types here so JVM tests can cover the
 * list logic and the JSON form directly.
 */
data class Saved(
    val name: String = "",
    val host: String,
    val port: Int,
    val code: String,
    val hostId: String,
    val mac: String = "",
    val helperPort: Int = 47822,
    val tailscale: String = "",
    val lanFallback: Boolean = false,
    val relay: String = "",
    val room: String = "",
    // Last session numbers for the main screen (#140). NaN = no ping yet.
    val lastPingMs: Double = Double.NaN,
    val lastPath: String = "",
    // Chosen laptop monitor (#136). 0 = the main monitor.
    val monitor: Int = 0,
)

/** Stable key for a laptop: the host id when known, else host and port. */
fun laptopKey(s: Saved): String = s.hostId.ifBlank { "${s.host}:${s.port}" }

/** Name shown in the list: the user's name, else the address. */
fun laptopName(s: Saved): String = s.name.ifBlank { s.host.ifBlank { s.hostId } }

/** Status word on a saved laptop card (#265). */
enum class CardStatus { ONLINE, LAST_CONNECTED, OFFLINE }

/**
 * Pick the card status (#265). A laptop found by the LAN beacon is Online.
 * Else a stored last link shows Last connected. Else it is Offline.
 */
fun cardStatus(saved: Saved, online: Boolean): CardStatus = when {
    online -> CardStatus.ONLINE
    lastLinkText(saved.lastPingMs, saved.lastPath).isNotEmpty() -> CardStatus.LAST_CONNECTED
    else -> CardStatus.OFFLINE
}

/** Saved laptops and the key of the last used one. */
data class LaptopList(
    val laptops: List<Saved> = emptyList(),
    val active: String = "",
) {
    fun activeLaptop(): Saved? = laptops.firstOrNull { laptopKey(it) == active }
        ?: laptops.firstOrNull()

    /** Add or replace a laptop, keep its old name if the new name is blank. */
    fun upsert(s: Saved): LaptopList {
        val key = laptopKey(s)
        val old = laptops.firstOrNull { laptopKey(it) == key }
        val entry = if (s.name.isBlank() && old != null) s.copy(name = old.name) else s
        val rest = laptops.filter { laptopKey(it) != key }
        return copy(laptops = rest + entry, active = key)
    }

    /** Forget every saved laptop, including the active one. */
    fun clearAll(): LaptopList = LaptopList()

    fun remove(key: String): LaptopList {
        val left = laptops.filter { laptopKey(it) != key }
        val nextActive = if (active == key) left.firstOrNull()?.let { laptopKey(it) } ?: "" else active
        return LaptopList(left, nextActive)
    }

    fun rename(key: String, name: String): LaptopList =
        copy(laptops = laptops.map { if (laptopKey(it) == key) it.copy(name = name.trim()) else it })

    /** Pick a laptop as the last used one. Unknown keys change nothing. */
    fun select(key: String): LaptopList =
        if (laptops.any { laptopKey(it) == key }) copy(active = key) else this

    /** Replace the pairing code of a saved laptop (#94). Unknown keys change nothing. */
    fun updateCode(key: String, code: String): LaptopList =
        if (laptops.any { laptopKey(it) == key })
            copy(laptops = laptops.map { if (laptopKey(it) == key) it.copy(code = code) else it })
        else this

    /** Save the last ping and path of a session (#140). Bad values are cleared. */
    fun updateLastLink(key: String, pingMs: Double, path: String): LaptopList =
        if (laptops.any { laptopKey(it) == key })
            copy(laptops = laptops.map {
                if (laptopKey(it) == key)
                    it.copy(
                        lastPingMs = if (pingMs >= 0.0) pingMs else Double.NaN,
                        lastPath = if (path == "direct" || path == "relay") path else "",
                    )
                else it
            })
        else this

    /** Save the chosen monitor index of a saved laptop (#136). Unknown keys change nothing. */
    fun updateMonitor(key: String, index: Int): LaptopList =
        if (index in 0..255 && laptops.any { laptopKey(it) == key })
            copy(laptops = laptops.map { if (laptopKey(it) == key) it.copy(monitor = index) else it })
        else this

    fun toJson(): String {
        val arr = JSONArray()
        for (s in laptops) {
            arr.put(
                JSONObject().apply {
                    put("name", s.name)
                    put("host", s.host)
                    put("port", s.port)
                    put("code", s.code)
                    put("hostId", s.hostId)
                    put("mac", s.mac)
                    put("helperPort", s.helperPort)
                    put("tailscale", s.tailscale)
                    put("lanFallback", s.lanFallback)
                    put("relay", s.relay)
                    put("room", s.room)
                    // org.json refuses NaN, so a missing ping is left out.
                    if (!s.lastPingMs.isNaN()) put("lastPingMs", s.lastPingMs)
                    put("lastPath", s.lastPath)
                    put("monitor", s.monitor)
                }
            )
        }
        return JSONObject().apply {
            put("active", active)
            put("laptops", arr)
        }.toString()
    }

    companion object {
        /** Wrap an old single saved laptop (the 0.7/0.8 format) into a list. */
        fun fromSingle(s: Saved): LaptopList = LaptopList(listOf(s), laptopKey(s))

        /** Parse the list form. Returns null on bad text. */
        fun fromJson(text: String): LaptopList? {
            return try {
                val o = JSONObject(text)
                val arr = o.optJSONArray("laptops") ?: return null
                val list = ArrayList<Saved>()
                for (i in 0 until arr.length()) {
                    val p = arr.optJSONObject(i) ?: continue
                    val host = p.optString("host", "")
                    val hostId = p.optString("hostId", "")
                    if (host.isEmpty() && hostId.isEmpty()) continue
                    list.add(
                        Saved(
                            name = p.optString("name", ""),
                            host = host,
                            port = p.optInt("port", DEFAULT_HOST_PORT),
                            code = p.optString("code", ""),
                            hostId = hostId,
                            mac = p.optString("mac", ""),
                            helperPort = p.optInt("helperPort", DEFAULT_HELPER_PORT),
                            tailscale = p.optString("tailscale", ""),
                            lanFallback = p.optBoolean("lanFallback", false),
                            relay = p.optString("relay", ""),
                            room = p.optString("room", ""),
                            lastPingMs = p.optDouble("lastPingMs", Double.NaN),
                            lastPath = p.optString("lastPath", ""),
                            monitor = p.optInt("monitor", 0).coerceIn(0, 255),
                        )
                    )
                }
                if (list.isEmpty()) return null
                val active = o.optString("active", "")
                LaptopList(list).select(active)
            } catch (_: Exception) {
                null
            }
        }
    }
}
