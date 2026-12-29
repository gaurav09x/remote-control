package com.example.remotecontrol

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.TextView
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException

private data class BeaconHit(val ip: String, val info: BeaconInfo)

class MainActivity : Activity() {
    // #61: keeps the "Not on Wi-Fi" note right while this screen shows.
    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
            showWifiNote(caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))
        }

        override fun onLost(network: Network) = showWifiNote(false)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Keep the pairing token out of screenshots and the recents preview.
        // Debug builds skip this so testers can take screenshots.
        if ((applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) == 0) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
        setContentView(R.layout.activity_main)

        val nameInput = findViewById<EditText>(R.id.nameInput)
        val hostInput = findViewById<EditText>(R.id.hostInput)
        val portInput = findViewById<EditText>(R.id.portInput)
        val codeInput = findViewById<EditText>(R.id.codeInput)
        val hostIdInput = findViewById<EditText>(R.id.hostIdInput)
        val tailscaleInput = findViewById<EditText>(R.id.tailscaleInput)
        val relayInput = findViewById<EditText>(R.id.relayInput)
        val roomInput = findViewById<EditText>(R.id.roomInput)
        val macInput = findViewById<EditText>(R.id.macInput)
        val helperPortInput = findViewById<EditText>(R.id.helperPortInput)
        val lanFallbackCheck = findViewById<CheckBox>(R.id.lanFallbackCheck)
        val connectButton = findViewById<Button>(R.id.connectButton)
        val scanQrButton = findViewById<Button>(R.id.scanQrButton)
        val laptopsButton = findViewById<Button>(R.id.laptopsButton)
        val findButton = findViewById<Button>(R.id.findButton)
        val wakeButton = findViewById<Button>(R.id.wakeButton)
        val statusText = findViewById<TextView>(R.id.statusText)
        var activeWake: WakeClient? = null

        // Do not write the pairing token into saved instance state.
        codeInput.isSaveEnabled = false
        hostIdInput.isSaveEnabled = false

        // Saved laptops (#24). The last used one is filled in and connected
        // automatically on a fresh launch.
        var laptops = PairingStore.loadList(this)
        var currentKey = laptops.active

        fun fillFromSaved(saved: Saved) {
            nameInput.setText(saved.name)
            hostInput.setText(saved.host)
            portInput.setText(saved.port.toString())
            codeInput.setText(saved.code)
            hostIdInput.setText(saved.hostId)
            tailscaleInput.setText(saved.tailscale)
            relayInput.setText(saved.relay)
            roomInput.setText(saved.room)
            macInput.setText(saved.mac)
            helperPortInput.setText(saved.helperPort.toString())
            lanFallbackCheck.isChecked = saved.lanFallback
            // Last ping and path of this laptop (#140).
            showLastLink(saved)
        }

        val hasSavedLaptop = laptops.activeLaptop() != null
        laptops.activeLaptop()?.let { saved ->
            fillFromSaved(saved)
            statusText.text = "Saved laptop loaded. Tap Connect or Find laptop."
        }

        fun validCodeAndHost(): Boolean {
            val code = codeInput.text.toString().trim()
            val hostId = hostIdInput.text.toString().trim().replace("-", "")
            if (code.length < 6 || code.length > 64) {
                statusText.text = "Enter the pairing token (or code) and the 16-character host id from the laptop agent."
                return false
            }
            if (hostId.length != 16 || hostId.any { it !in "0123456789abcdefABCDEF" }) {
                statusText.text = "Host id must contain 16 hex characters (0-9, a-f)."
                return false
            }
            return true
        }

        // Address used to reach the laptop and the wake helper: the Tailscale
        // address if set, else the laptop address field.
        fun reachHost(): String {
            val ts = tailscaleInput.text.toString().trim()
            return if (ts.isNotEmpty()) ts else hostInput.text.toString().trim()
        }

        fun saveCurrent() {
            val helperPort = helperPortInput.text.toString().trim().toIntOrNull() ?: DEFAULT_HELPER_PORT
            val saved = Saved(
                name = nameInput.text.toString().trim(),
                host = hostInput.text.toString().trim(),
                port = portInput.text.toString().trim().toIntOrNull() ?: DEFAULT_HOST_PORT,
                code = codeInput.text.toString().trim(),
                hostId = hostIdInput.text.toString().trim().lowercase().replace("-", ""),
                mac = macInput.text.toString().trim().lowercase(),
                helperPort = helperPort,
                tailscale = tailscaleInput.text.toString().trim(),
                lanFallback = lanFallbackCheck.isChecked,
                relay = relayInput.text.toString().trim(),
                room = roomInput.text.toString().trim(),
            )
            laptops = laptops.upsert(saved)
            currentKey = laptopKey(saved)
            PairingStore.saveList(this, laptops)
        }

        fun showLaptops() {
            laptops = PairingStore.loadList(this)
            if (laptops.laptops.isEmpty()) {
                statusText.text = "No saved laptops yet. Connect once to save one."
                return
            }
            val list = laptops.laptops
            val labels = list.map { s ->
                val who = laptopName(s)
                val where = if (s.host.isNotEmpty()) s.host else s.hostId
                val mark = if (laptopKey(s) == laptops.active) " (last used)" else ""
                "$who - $where$mark"
            }.toTypedArray()
            val dialog = AlertDialog.Builder(this@MainActivity)
                .setTitle("Saved laptops")
                .setItems(labels) { _, which ->
                    val picked = list[which]
                    fillFromSaved(picked)
                    currentKey = laptopKey(picked)
                    laptops = laptops.select(currentKey)
                    PairingStore.saveList(this, laptops)
                    statusText.text = "Picked ${laptopName(picked)}. Tap Connect or Find laptop."
                }
                .setPositiveButton("Rename current", null)
                .setNeutralButton("Delete current", null)
                .setNegativeButton("Close", null)
            val shown = dialog.show()
            // Set the listeners after show() so a rename or delete does not
            // dismiss the list before it can be refreshed.
            shown.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val current = laptops.laptops.firstOrNull { laptopKey(it) == currentKey }
                if (current == null) {
                    statusText.text = "Pick a saved laptop first."
                    return@setOnClickListener
                }
                val edit = EditText(this@MainActivity).apply {
                    setText(current.name)
                    hint = "Laptop name"
                    setSingleLine(true)
                }
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Rename laptop")
                    .setView(edit)
                    .setPositiveButton("Save") { _, _ ->
                        val name = edit.text.toString().trim()
                        laptops = laptops.rename(currentKey, name)
                        PairingStore.saveList(this, laptops)
                        if (laptopKey(current) == currentKey) nameInput.setText(name)
                        statusText.text = "Renamed to ${laptopName(laptops.laptops.first { laptopKey(it) == currentKey })}"
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
                shown.dismiss()
            }
            shown.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener {
                val current = laptops.laptops.firstOrNull { laptopKey(it) == currentKey }
                if (current == null) {
                    statusText.text = "Pick a saved laptop first."
                    return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Delete ${laptopName(current)}?")
                    .setMessage("The saved details for this laptop are removed from the phone.")
                    .setPositiveButton("Delete") { _, _ ->
                        laptops = laptops.remove(currentKey)
                        PairingStore.saveList(this, laptops)
                        val next = laptops.activeLaptop()
                        currentKey = laptops.active
                        if (next != null) {
                            fillFromSaved(next)
                            statusText.text = "Deleted ${laptopName(current)}. ${laptopName(next)} loaded."
                        } else {
                            nameInput.setText("")
                            showLastLink(null)
                            statusText.text = "Deleted ${laptopName(current)}."
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
                shown.dismiss()
            }
        }

        laptopsButton.setOnClickListener { showLaptops() }

        fun openSession() {
            val port = portInput.text.toString().trim().toIntOrNull() ?: 0
            // Optional relay fallback: the direct path is tried first.
            val relayText = relayInput.text.toString().trim()
            var relayHost = ""
            var relayPort = 0
            if (relayText.isNotEmpty()) {
                val idx = relayText.lastIndexOf(':')
                if (idx > 0) {
                    relayHost = relayText.substring(0, idx).trim()
                    relayPort = relayText.substring(idx + 1).trim().toIntOrNull() ?: 0
                }
                if (relayHost.isEmpty() || relayPort !in 1..65535) {
                    statusText.text = "Relay must be HOST:PORT, for example 203.0.113.5:47801, or leave it empty."
                    return
                }
            }
            val roomText = roomInput.text.toString().trim()
            if ((relayHost.isNotEmpty()) != roomText.isNotEmpty()) {
                statusText.text = "Enter both a relay address and a room code, or leave both empty."
                return
            }
            statusText.text = "Opening session..."
            val intent = Intent(this, SessionActivity::class.java).apply {
                putExtra("host", reachHost())
                putExtra("port", port)
                putExtra("code", codeInput.text.toString().trim())
                putExtra("host_id", hostIdInput.text.toString().trim().lowercase().replace("-", ""))
                putExtra("relay_host", relayHost)
                putExtra("relay_port", relayPort)
                putExtra("room", roomText)
            }
            startActivity(intent)
        }

        fun fillFromDiscovery(hit: BeaconHit) {
            // If this beacon is a saved laptop, load its saved name and code.
            laptops = PairingStore.loadList(this)
            val saved = laptops.laptops.firstOrNull { it.hostId.equals(hit.info.hostId, ignoreCase = true) }
            if (saved != null) {
                fillFromSaved(saved)
                currentKey = laptopKey(saved)
                laptops = laptops.select(currentKey)
                PairingStore.saveList(this, laptops)
                statusText.text = "Found ${laptopName(saved)} at ${hit.ip}. Tap Connect."
                return
            }
            nameInput.setText("")
            // A new laptop starts with the old optional fields empty so values
            // from the last laptop do not leak.
            tailscaleInput.setText("")
            relayInput.setText("")
            roomInput.setText("")
            lanFallbackCheck.isChecked = false
            hostInput.setText(hit.ip)
            portInput.setText(hit.info.port.toString())
            if (hostIdInput.text.isBlank()) hostIdInput.setText(hit.info.hostId)
            // MAC and helper port come from the new beacon fields. An old
            // host sends neither; keep what the user typed.
            if (hit.info.mac.isNotEmpty()) macInput.setText(hit.info.mac)
            if (hit.info.helperPort != DEFAULT_HELPER_PORT || helperPortInput.text.isBlank()) {
                helperPortInput.setText(hit.info.helperPort.toString())
            }
            statusText.text = "Found laptop at ${hit.ip}. Enter the code, then tap Connect."
        }

        // Collect beacons for the full timeout. When a host id is typed or
        // saved, keep only that laptop so other laptops on the same network
        // are never picked. With no host id, let the user choose by name.
        fun discover(timeoutMs: Int, targetHostId: String, onDone: (BeaconHit?) -> Unit = {}) {
            statusText.text = "Looking for a laptop on this Wi-Fi..."
            Thread {
                val wanted = targetHostId.trim().lowercase().replace("-", "")
                val found = LinkedHashMap<String, BeaconHit>()
                var sock: DatagramSocket? = null
                try {
                    sock = DatagramSocket(null)
                    sock.reuseAddress = true
                    sock.bind(InetSocketAddress(47821))
                    val deadline = System.currentTimeMillis() + timeoutMs
                    val buf = ByteArray(256)
                    while (true) {
                        val left = deadline - System.currentTimeMillis()
                        if (left <= 0) break
                        sock.soTimeout = left.toInt().coerceAtLeast(1)
                        val packet = DatagramPacket(buf, buf.size)
                        try {
                            sock.receive(packet)
                        } catch (_: SocketTimeoutException) {
                            break
                        }
                        val text = String(packet.data, 0, packet.length, Charsets.US_ASCII).trim()
                        val parsed = parseBeacon(text) ?: continue
                        val ip = packet.address.hostAddress ?: ""
                        if (ip.isEmpty()) continue
                        if (wanted.isNotEmpty() && parsed.hostId != wanted) continue
                        found[parsed.hostId + "@" + ip] =
                            BeaconHit(ip, parsed.copy(hostname = parsed.hostname.replace('_', ' ')))
                    }
                } catch (_: Exception) {
                    // No network or socket error: keep the saved or typed values.
                } finally {
                    try { sock?.close() } catch (_: Exception) {}
                }
                val list = found.values.toList()
                runOnUiThread {
                    when {
                        list.isEmpty() -> onDone(null)
                        list.size == 1 -> onDone(list[0])
                        else -> {
                            val labels = list.map { b ->
                                val who = if (b.info.hostname.isNotEmpty()) "${b.info.hostname} - " else ""
                                "$who${b.ip} (${b.info.hostId.take(8)})"
                            }.toTypedArray()
                            AlertDialog.Builder(this@MainActivity)
                                .setTitle("Choose your laptop")
                                .setItems(labels) { _, which -> onDone(list[which]) }
                                .setOnCancelListener { onDone(null) }
                                .show()
                        }
                    }
                }
            }.start()
        }

        findButton.setOnClickListener {
            val target = hostIdInput.text.toString().trim()
            discover(3000, target) { hit ->
                if (hit == null) {
                    statusText.text = if (target.isNotEmpty()) {
                        "No laptop with this host id found on this Wi-Fi. Check the host id and try again."
                    } else {
                        "No laptop found on this Wi-Fi. Type the address and port by hand."
                    }
                } else {
                    fillFromDiscovery(hit)
                }
            }
        }

        // QR pairing: scan the code shown by the host, fill the fields and
        // connect right away. A wrong or old code is rejected by the host the
        // same way as a wrong typed code (HELLO_REJECT).
        scanQrButton.setOnClickListener {
            @Suppress("DEPRECATION")
            startActivityForResult(Intent(this, QrScanActivity::class.java), REQUEST_QR_SCAN)
        }

        connectButton.setOnClickListener {
            val host = hostInput.text.toString().trim()
            val port = portInput.text.toString().trim().toIntOrNull() ?: 0
            if (host.isEmpty() || port <= 0 || port > 65535) {
                statusText.text = "Enter a valid laptop address and UDP port."
                return@setOnClickListener
            }
            if (!validCodeAndHost()) return@setOnClickListener
            saveCurrent()
            openSession()
        }

        wakeButton.setOnClickListener {
            val ts = tailscaleInput.text.toString().trim()
            val wakeAddress = if (ts.isNotEmpty()) ts else hostInput.text.toString().trim()
            if (wakeAddress.isEmpty()) {
                statusText.text = "Enter the laptop address, or a Tailscale address, then tap Wake laptop."
                return@setOnClickListener
            }
            if (!validCodeAndHost()) return@setOnClickListener
            val helperPort = helperPortInput.text.toString().trim().toIntOrNull() ?: DEFAULT_HELPER_PORT
            if (helperPort == 0) {
                statusText.text = "The wake helper is off on the laptop. Start it with: python -m remotecontrol helper"
                return@setOnClickListener
            }
            if (helperPort !in 1..65535) {
                statusText.text = "Wake helper port must be between 1 and 65535."
                return@setOnClickListener
            }
            val mac = macInput.text.toString().trim().lowercase()
            if (mac.isNotEmpty() && !isValidMac(mac)) {
                statusText.text = "MAC address must be 12 hex characters, for example aabbccddeeff."
                return@setOnClickListener
            }
            val port = portInput.text.toString().trim().toIntOrNull() ?: 0
            if (port <= 0 || port > 65535) {
                statusText.text = "Enter a valid UDP port for the laptop."
                return@setOnClickListener
            }
            saveCurrent()
            activeWake?.stop()
            wakeButton.isEnabled = false
            statusText.text = "Waking the laptop..."
            val wake = WakeClient(
                helperAddress = wakeAddress,
                helperPort = helperPort,
                code = codeInput.text.toString().trim(),
                hostIdHex = hostIdInput.text.toString().trim(),
                listener = object : WakeClient.Listener {
                    override fun onState(state: Int) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            statusText.text = when (state) {
                                WAKE_STATE_RUNNING -> "Laptop is awake and ready. Connecting..."
                                WAKE_STATE_STARTED -> "Laptop is starting. Waiting for it to be ready..."
                                WAKE_STATE_STARTING -> "Laptop is starting. This can take a moment..."
                                else -> statusText.text
                            }
                        }
                    }

                    override fun onReady() {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            activeWake = null
                            wakeButton.isEnabled = true
                            statusText.text = "Laptop is awake. Connecting..."
                            openSession()
                        }
                    }

                    override fun onTimeout() {
                        val fallback = lanFallbackCheck.isChecked
                        val canFallback = fallback && mac.isNotEmpty() && isValidMac(mac) && isOnWifi()
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            activeWake = null
                            wakeButton.isEnabled = true
                            statusText.text = if (canFallback) {
                                "Could not reach the laptop wake helper. Sent a LAN wake-up packet. This only works if the laptop is in sleep or hibernate."
                            } else {
                                "Could not reach the laptop. Check that the laptop is on, the wake helper is running, and try again."
                            }
                        }
                        if (canFallback) Thread { sendWakeOnLan(mac) }.start()
                    }
                }
            )
            activeWake = wake
            wake.start()
        }

        // On a fresh launch with a saved laptop, try to find it on this Wi-Fi
        // first. If it is here, use the local address. If not, fall back to
        // the saved address (for example a Tailscale address) and connect.
        if (hasSavedLaptop && savedInstanceState == null) {
            statusText.text = "Looking for laptop on this Wi-Fi..."
            discover(1500, hostIdInput.text.toString()) { hit ->
                if (hit == null) {
                    statusText.text = "Not found on this Wi-Fi. Using saved address."
                } else {
                    fillFromDiscovery(hit)
                }
                connectButton.postDelayed({
                    if (!isFinishing && !isDestroyed) connectButton.performClick()
                }, 200)
            }
        }

        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 10)
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_QR_SCAN || resultCode != RESULT_OK) return
        val intent = data ?: return
        // The scan screen already parsed the text with parseQrPairing().
        val code = intent.getStringExtra("code") ?: return
        val hostId = intent.getStringExtra("host_id") ?: return
        val host = intent.getStringExtra("host") ?: return
        val port = intent.getIntExtra("port", 0)
        if (port !in 1..65535) return
        val helperPort = intent.getIntExtra("helper_port", DEFAULT_HELPER_PORT)
        val mac = intent.getStringExtra("mac") ?: ""
        findViewById<EditText>(R.id.hostInput).setText(host)
        findViewById<EditText>(R.id.portInput).setText(port.toString())
        findViewById<EditText>(R.id.codeInput).setText(code)
        findViewById<EditText>(R.id.hostIdInput).setText(hostId)
        // Replace the saved MAC even when it is empty: a MAC from another
        // laptop must not stay after a scan.
        findViewById<EditText>(R.id.macInput).setText(mac)
        findViewById<EditText>(R.id.helperPortInput).setText(helperPort.toString())
        // A scanned code may be for a new laptop: clear the name field. A
        // known laptop keeps its saved name (upsert).
        findViewById<EditText>(R.id.nameInput).setText("")
        // Tailscale, relay, room and LAN fallback are not in the QR code. A
        // known laptop (same host id) keeps its saved values. A new laptop
        // starts with them empty so values from the last laptop do not leak.
        val saved = PairingStore.loadList(this).laptops
            .firstOrNull { it.hostId.equals(hostId, ignoreCase = true) }
        findViewById<EditText>(R.id.tailscaleInput).setText(saved?.tailscale ?: "")
        findViewById<EditText>(R.id.relayInput).setText(saved?.relay ?: "")
        findViewById<EditText>(R.id.roomInput).setText(saved?.room ?: "")
        findViewById<CheckBox>(R.id.lanFallbackCheck).isChecked = saved?.lanFallback ?: false
        showLastLink(saved)
        val statusText = findViewById<TextView>(R.id.statusText)
        statusText.text = "QR code scanned. Connecting..."
        findViewById<Button>(R.id.connectButton).performClick()
    }

    override fun onStart() {
        super.onStart()
        // The callback says nothing while the phone has no network at all.
        showWifiNote(isOnWifi())
        // Refresh the last ping and path after a session (#140).
        showLastLink(PairingStore.loadList(this).activeLaptop())
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.registerDefaultNetworkCallback(networkCallback, Handler(Looper.getMainLooper()))
        } catch (_: Exception) {
        }
    }

    override fun onStop() {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.unregisterNetworkCallback(networkCallback)
        } catch (_: Exception) {
        }
        super.onStop()
    }

    override fun onDestroy() {
        super.onDestroy()
    }

    companion object {
        private const val REQUEST_QR_SCAN = 42
    }

    /** Show the last ping and path of the given laptop, or hide the line (#140). */
    private fun showLastLink(saved: Saved?) {
        val view = findViewById<TextView>(R.id.lastLinkText) ?: return
        val text = if (saved == null) "" else lastLinkText(saved.lastPingMs, saved.lastPath)
        view.text = text
        view.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun showWifiNote(onWifi: Boolean) {
        findViewById<View>(R.id.wifiNote).visibility = if (onWifi) View.GONE else View.VISIBLE
    }

    private fun isOnWifi(): Boolean {
        return try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
            val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
        } catch (_: Exception) {
            false
        }
    }

    /** Send 3 magic packets to 255.255.255.255:9 (best effort). */
    private fun sendWakeOnLan(macHex: String) {
        try {
            val data = WakeClient.magicPacket(macHex)
            DatagramSocket().use { s ->
                s.broadcast = true
                val target = InetAddress.getByName("255.255.255.255")
                val pkt = DatagramPacket(data, data.size, target, 9)
                repeat(3) { s.send(pkt) }
            }
        } catch (_: Exception) {
        }
    }
}
