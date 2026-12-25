package com.example.remotecontrol

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import java.net.DatagramSocket
import android.os.Bundle
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import java.net.DatagramPacket
import java.net.InetSocketAddress
import java.net.SocketTimeoutException

private data class Beacon(val ip: String, val port: Int, val hostId: String, val name: String)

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
        val connectButton = findViewById<Button>(R.id.connectButton)
        val findButton = findViewById<Button>(R.id.findButton)
        val statusText = findViewById<TextView>(R.id.statusText)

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
            statusText.text = "Saved laptop loaded. Tap Connect or Find laptop."
            hasSavedLaptop = true
        }

        fun fillFromDiscovery(ip: String, port: Int, hostId: String) {
            hostInput.setText(ip)
            portInput.setText(port.toString())
            if (hostIdInput.text.isBlank()) hostIdInput.setText(hostId)
            statusText.text = "Found laptop at $ip. Enter the code, then tap Connect."
        }

        // Collect beacons for the full timeout. When a host id is typed or
        // saved, keep only that laptop so other laptops on the same network
        // are never picked. With no host id, let the user choose by name.
        fun discover(timeoutMs: Int, targetHostId: String, onDone: (Beacon?) -> Unit = {}) {
            statusText.text = "Looking for a laptop on this Wi-Fi..."
            Thread {
                val wanted = targetHostId.trim().lowercase().replace("-", "")
                val found = LinkedHashMap<String, Beacon>()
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
                        val parts = text.split(" ")
                        if (parts.size >= 3 && parts[0] == "RC1") {
                            val ip = packet.address.hostAddress ?: ""
                            val port = parts[2].toIntOrNull() ?: 47800
                            val hostId = parts[1].lowercase()
                            if (ip.isEmpty() || hostId.isEmpty()) continue
                            if (wanted.isNotEmpty() && hostId != wanted) continue
                            val name = if (parts.size >= 4) parts[3].replace('_', ' ') else ""
                            found[hostId + "@" + ip] = Beacon(ip, port, hostId, name)
                        }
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
                                val who = if (b.name.isNotEmpty()) "${b.name} - " else ""
                                "$who${b.ip} (${b.hostId.take(8)})"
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
            discover(3000, target) { beacon ->
                if (beacon == null) {
                    statusText.text = if (target.isNotEmpty()) {
                        "No laptop with this host id found on this Wi-Fi. Check the host id and try again."
                    } else {
                        "No laptop found on this Wi-Fi. Type the address and port by hand."
                    }
                } else {
                    fillFromDiscovery(beacon.ip, beacon.port, beacon.hostId)
                }
            }
        }

        connectButton.setOnClickListener {
            val host = hostInput.text.toString().trim()
            val port = portInput.text.toString().trim().toIntOrNull() ?: 0
            val code = codeInput.text.toString().trim()
            val hostId = hostIdInput.text.toString().trim()
            if (host.isEmpty() || port <= 0 || port > 65535) {
                statusText.text = "Enter a valid laptop address and UDP port."
                return@setOnClickListener
            }
            if (code.length < 6 || code.length > 64) {
                statusText.text = "Enter the pairing token (or code) and the 16-character host id from the laptop agent."
                return@setOnClickListener
            }
            if (hostId.any { it !in "0123456789abcdefABCDEF" }) {
                statusText.text = "Host id must contain only hex characters (0-9, a-f)."
                return@setOnClickListener
            }
            // Remember the laptop details for the next time.
            PairingStore.save(this, PairingStore.Saved(host, port, code, hostId))
            statusText.text = "Opening session..."
            val intent = Intent(this, SessionActivity::class.java).apply {
                putExtra("host", host)
                putExtra("port", port)
                putExtra("code", code)
                putExtra("host_id", hostId)
            }
            startActivity(intent)
        }

        // On a fresh launch with a saved laptop, try to find it on this Wi-Fi
        // first. If it is here, use the local address. If not, fall back to
        // the saved address (for example a Tailscale address) and connect.
        if (hasSavedLaptop && savedInstanceState == null) {
            statusText.text = "Looking for laptop on this Wi-Fi..."
            discover(1500, hostIdInput.text.toString()) { beacon ->
                if (beacon == null) {
                    statusText.text = "Not found on this Wi-Fi. Using saved address."
                } else {
                    fillFromDiscovery(beacon.ip, beacon.port, beacon.hostId)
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
}