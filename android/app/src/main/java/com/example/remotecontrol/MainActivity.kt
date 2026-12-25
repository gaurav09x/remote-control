package com.example.remotecontrol

import android.Manifest
import android.app.Activity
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

        fun discover(timeoutMs: Int, onDone: (Boolean) -> Unit = {}) {
            statusText.text = "Looking for a laptop on this Wi-Fi..."
            Thread {
                var found = false
                var sock: DatagramSocket? = null
                try {
                    sock = DatagramSocket(null)
                    sock.reuseAddress = true
                    sock.bind(InetSocketAddress(47821))
                    sock.soTimeout = timeoutMs
                    val buf = ByteArray(256)
                    val packet = DatagramPacket(buf, buf.size)
                    sock.receive(packet)
                    val text = String(packet.data, 0, packet.length, Charsets.US_ASCII).trim()
                    val parts = text.split(" ")
                    if (parts.size >= 3 && parts[0] == "RC1") {
                        val ip = packet.address.hostAddress ?: ""
                        val port = parts[2].toIntOrNull() ?: 47800
                        val hostId = parts[1]
                        found = true
                        runOnUiThread { fillFromDiscovery(ip, port, hostId) }
                    }
                } catch (_: Exception) {
                    // Timeout or no beacon: keep the saved or typed values.
                } finally {
                    try { sock?.close() } catch (_: Exception) {}
                }
                runOnUiThread { onDone(found) }
            }.start()
        }

        findButton.setOnClickListener { discover(3000) }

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
            discover(1500) { found ->
                if (!found) {
                    statusText.text = "Not found on this Wi-Fi. Using saved address."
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