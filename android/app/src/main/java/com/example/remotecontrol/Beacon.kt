package com.example.remotecontrol

/**
 * LAN beacon data and parser. Mirrors agent/remotecontrol/beacon.py:
 *
 *   RC1 <host_id> <port> <hostname> <mac> <helper_port>
 *
 * Old beacons with only 3 or 4 fields still parse; mac and helperPort are
 * then empty and the default helper port. The MAC and helper port are LAN
 * data only and are not secrets.
 */
data class BeaconInfo(
    val hostId: String,
    val port: Int,
    val hostname: String,
    val mac: String,
    val helperPort: Int,
)

const val DEFAULT_HELPER_PORT = 47822
const val DEFAULT_HOST_PORT = 47800

private val MAC_RE = Regex("^[0-9a-f]{12}$")
private val HOST_ID_RE = Regex("^[0-9a-f]{16}$")

fun isValidMac(s: String): Boolean = MAC_RE.matches(s.trim().lowercase())

fun parseBeacon(text: String): BeaconInfo? {
    val parts = text.trim().split(Regex("\\s+"))
    if (parts.size < 3 || parts.size > 6 || parts[0] != "RC1") return null
    val hostId = parts[1].lowercase()
    if (!HOST_ID_RE.matches(hostId)) return null
    val port = parts[2].toIntOrNull() ?: return null
    if (port !in 0..65535) return null
    val hostname = if (parts.size >= 4) parts[3] else ""
    var mac = ""
    var helperPort = DEFAULT_HELPER_PORT
    if (parts.size >= 5) {
        mac = parts[4].lowercase()
        if (!MAC_RE.matches(mac)) return null
    }
    if (parts.size == 6) {
        helperPort = parts[5].toIntOrNull() ?: return null
        if (helperPort !in 0..65535) return null
    }
    return BeaconInfo(hostId, port, hostname, mac, helperPort)
}
