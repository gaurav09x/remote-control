package com.example.remotecontrol

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Bundle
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
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Keep the pairing token out of screenshots and the recents preview.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        setContentView(R.layout.activity_main)

        val hostInput = findViewById<EditText>(R.id.hostInput)
        val portInput = findViewById<EditText>(R.id.portInput)
        val codeInput = findViewById<EditText>(R.id.codeInput)
        val hostIdInput = findViewById<EditText>(R.id.hostIdInput)
        val tailscaleInput = findViewById<EditText>(R.id.tailscaleInput)
        val macInput = findViewById<EditText>(R.id.macInput)
        val helperPortInput = findViewById<EditText>(R.id.helperPortInput)
        val lanFallbackCheck = findViewById<CheckBox>(R.id.lanFallbackCheck)
        val connectButton = findViewById<Button>(R.id.connectButton)
        val findButton = findViewById<Button>(R.id.findButton)
        val wakeButton = findViewById<Button>(R.id.wakeButton)
        val statusText = findViewById<TextView>(R.id.statusText)
        var activeWake: WakeClient? = null

        // Do not write the pairing token into saved instance state.
        codeInput.isSaveEnabled = false
        hostIdInput.isSaveEnabled = false

        // Fill in the laptop details saved after the first connect.
        var hasSavedLaptop = false
        PairingStore.load(this)?.let { saved ->
            hostInput.setText(saved.host)
            portInput.setText(saved.port.toString())
            codeInput.setText(saved.code)
            hostIdInput.setText(saved.hostId)
            tailscaleInput.setText(saved.tailscale)
            macInput.setText(saved.mac)
            helperPortInput.setText(saved.helperPort.toString())
            lanFallbackCheck.isChecked = saved.lanFallback
            statusText.text = "Saved laptop loaded. Tap Connect or Find laptop."
            hasSavedLaptop = true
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
            PairingStore.save(
                this,
                PairingStore.Saved(
                    host = hostInput.text.toString().trim(),
                    port = portInput.text.toString().trim().toIntOrNull() ?: DEFAULT_HOST_PORT,
                    code = codeInput.text.toString().trim(),
                    hostId = hostIdInput.text.toString().trim().lowercase().replace("-", ""),
                    mac = macInput.text.toString().trim().lowercase(),
                    helperPort = helperPort,
                    tailscale = tailscaleInput.text.toString().trim(),
                    lanFallback = lanFallbackCheck.isChecked,
                )
            )
        }

        fun openSession() {
            val port = portInput.text.toString().trim().toIntOrNull() ?: 0
            statusText.text = "Opening session..."
            val intent = Intent(this, SessionActivity::class.java).apply {
                putExtra("host", reachHost())
                putExtra("port", port)
                putExtra("code", codeInput.text.toString().trim())
                putExtra("host_id", hostIdInput.text.toString().trim().lowercase().replace("-", ""))
            }
            startActivity(intent)
        }

        fun fillFromDiscovery(hit: BeaconHit) {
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

    override fun onDestroy() {
        super.onDestroy()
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
