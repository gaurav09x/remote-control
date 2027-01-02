package com.example.remotecontrol

/** First bad field for Connect, in screen order. */
enum class MainError { NONE, HOST, PORT, CODE, HOST_ID }

/** How a saved laptop row shows its place. */
enum class PlaceKind { TAILSCALE, HOST_PORT, HOST_ID }

/** Pure form checks for the main screen. No Android framework, so JVM tests cover it. */
object MainForm {
    /** Pairing code or token length is in range. */
    fun codeOk(code: String): Boolean = isValidCode(code)

    /** Host id is 16 hex characters, with or without dashes. */
    fun hostIdOk(hostId: String): Boolean = isValidHostId(hostId)

    /** UDP port is in range. */
    fun portOk(port: Int): Boolean = parsePort(port.toString()) != null

    /** First bad field for Connect: host, port, code, host id, else NONE. */
    fun connectError(host: String, port: Int, code: String, hostId: String): MainError = when {
        host.trim().isEmpty() -> MainError.HOST
        !portOk(port) -> MainError.PORT
        !codeOk(code) -> MainError.CODE
        !hostIdOk(hostId) -> MainError.HOST_ID
        else -> MainError.NONE
    }

    /** Which place line a saved laptop row shows. */
    fun savedPlace(saved: Saved): PlaceKind = when {
        saved.tailscale.isNotBlank() -> PlaceKind.TAILSCALE
        saved.host.isNotBlank() -> PlaceKind.HOST_PORT
        else -> PlaceKind.HOST_ID
    }
}

/** First-run guide rules for the main screen (#176). No Android types here. */
object Onboarding {
    /** Show the first-run guide only when no laptop is saved and it was not seen yet. */
    fun showFirstRun(hasSavedLaptop: Boolean, guideSeen: Boolean): Boolean =
        !hasSavedLaptop && !guideSeen

    /** Host and port to show for a filled laptop, or null when the host is empty. */
    fun addressEntry(host: String, portText: String): Pair<String, Int>? {
        val h = host.trim()
        if (h.isEmpty()) return null
        return h to (parsePort(portText) ?: DEFAULT_HOST_PORT)
    }
}

/** Error kinds of the main-screen form. */
enum class FormError {
    BAD_ADDRESS_PORT,
    CODE_AND_HOST,
    BAD_HOST_ID,
    RELAY_BAD,
    RELAY_PAIR,
    WAKE_ADDRESS,
    HELPER_OFF,
    BAD_HELPER_PORT,
    BAD_MAC,
    BAD_UDP_PORT,
}

/** Result of one rule: a value, or an error for the status line. */
data class FormResult<T>(val value: T? = null, val error: FormError? = null)

/** Parsed relay and room values. */
data class RelayForm(val host: String, val port: Int, val room: String)

/** Field texts shown by the main screen for a saved laptop. */
data class FormFields(
    val name: String,
    val host: String,
    val port: String,
    val code: String,
    val hostId: String,
    val tailscale: String,
    val relay: String,
    val room: String,
    val mac: String,
    val helperPort: String,
    val lanFallback: Boolean,
)

const val CODE_MIN_LENGTH = 6
const val CODE_MAX_LENGTH = 64

/** UDP port 1..65535 from text; null for empty, zero, above 65535 or junk. */
fun parsePort(text: String): Int? = text.trim().toIntOrNull()?.takeIf { it in 1..65535 }

/** Host id text with dashes removed, in lowercase. */
fun cleanHostId(text: String): String = text.trim().lowercase().replace("-", "")

fun isValidCode(text: String): Boolean = text.trim().length in CODE_MIN_LENGTH..CODE_MAX_LENGTH

fun isValidHostId(text: String): Boolean {
    val id = cleanHostId(text)
    return id.length == 16 && id.all { it in '0'..'9' || it in 'a'..'f' }
}

/** Connect check: address not empty and port 1..65535. */
fun checkAddressPort(hostText: String, portText: String): FormResult<Pair<String, Int>> {
    val host = hostText.trim()
    val port = parsePort(portText)
    if (host.isEmpty() || port == null) return FormResult(error = FormError.BAD_ADDRESS_PORT)
    return FormResult(value = host to port)
}

/** Connect and Wake check for the pairing code and host id. */
fun checkCodeAndHost(codeText: String, hostIdText: String): FormResult<Pair<String, String>> {
    val code = codeText.trim()
    if (!isValidCode(code)) return FormResult(error = FormError.CODE_AND_HOST)
    if (!isValidHostId(hostIdText)) return FormResult(error = FormError.BAD_HOST_ID)
    return FormResult(value = code to cleanHostId(hostIdText))
}

/** Relay text HOST:PORT and room; both set or both empty. */
fun checkRelay(relayText: String, roomText: String): FormResult<RelayForm> {
    val text = relayText.trim()
    var host = ""
    var port = 0
    if (text.isNotEmpty()) {
        val idx = text.lastIndexOf(':')
        if (idx > 0) {
            host = text.substring(0, idx).trim()
            port = text.substring(idx + 1).trim().toIntOrNull() ?: 0
        }
        if (host.isEmpty() || port !in 1..65535) return FormResult(error = FormError.RELAY_BAD)
    }
    val room = roomText.trim()
    if ((host.isNotEmpty()) != room.isNotEmpty()) return FormResult(error = FormError.RELAY_PAIR)
    return FormResult(value = RelayForm(host, port, room))
}

/** Wake address: the Tailscale address if set, else the laptop address. */
fun checkWakeAddress(hostText: String, tailscaleText: String): FormResult<String> {
    val ts = tailscaleText.trim()
    val address = if (ts.isNotEmpty()) ts else hostText.trim()
    if (address.isEmpty()) return FormResult(error = FormError.WAKE_ADDRESS)
    return FormResult(value = address)
}

/** Wake helper port: empty uses the default; 0 is helper off; else 1..65535. */
fun checkHelperPort(text: String): FormResult<Int> {
    val port = text.trim().toIntOrNull() ?: DEFAULT_HELPER_PORT
    if (port == 0) return FormResult(error = FormError.HELPER_OFF)
    if (port !in 1..65535) return FormResult(error = FormError.BAD_HELPER_PORT)
    return FormResult(value = port)
}

/** MAC address: empty, or 12 hex characters. */
fun checkMac(text: String): FormResult<String> {
    val mac = text.trim().lowercase()
    if (mac.isNotEmpty() && !isValidMac(mac)) return FormResult(error = FormError.BAD_MAC)
    return FormResult(value = mac)
}

/** Wake UDP port: 1..65535. */
fun checkUdpPort(text: String): FormResult<Int> {
    val port = parsePort(text) ?: return FormResult(error = FormError.BAD_UDP_PORT)
    return FormResult(value = port)
}

/** Saved laptop from the form texts. Empty ports use the default ports. */
fun savedFromForm(
    name: String,
    host: String,
    portText: String,
    code: String,
    hostId: String,
    mac: String,
    helperPortText: String,
    tailscale: String,
    lanFallback: Boolean,
    relay: String,
    room: String,
): Saved = Saved(
    name = name.trim(),
    host = host.trim(),
    port = portText.trim().toIntOrNull() ?: DEFAULT_HOST_PORT,
    code = code.trim(),
    hostId = cleanHostId(hostId),
    mac = mac.trim().lowercase(),
    helperPort = helperPortText.trim().toIntOrNull() ?: DEFAULT_HELPER_PORT,
    tailscale = tailscale.trim(),
    lanFallback = lanFallback,
    relay = relay.trim(),
    room = room.trim(),
)

/** Field texts shown by the main screen for a saved laptop. */
fun formFields(saved: Saved): FormFields = FormFields(
    name = saved.name,
    host = saved.host,
    port = saved.port.toString(),
    code = saved.code,
    hostId = saved.hostId,
    tailscale = saved.tailscale,
    relay = saved.relay,
    room = saved.room,
    mac = saved.mac,
    helperPort = saved.helperPort.toString(),
    lanFallback = saved.lanFallback,
)
