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
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import kotlin.math.roundToInt

private data class BeaconHit(val ip: String, val info: BeaconInfo)

class MainActivity : Activity() {
    // Set by onCreate: redraws the saved laptop cards with the latest list.
    private var refreshSavedCards: () -> Unit = {}
    // #176: true while the first-run guide waits for the notification permission result.
    private var pendingGuide = false
    // Runs the saved-card online check while the main screen is in front (#265).
    private val beaconHandler = Handler(Looper.getMainLooper())
    private var onlineTick: Runnable? = null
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
        // #174: on a wide screen the form keeps a 560 dp column in the centre.
        val content = findViewById<View>(R.id.mainContent)
        val contentLp = content.layoutParams as FrameLayout.LayoutParams
        contentLp.width = (WindowUi.formWidthDp(resources.configuration.screenWidthDp) *
            resources.displayMetrics.density).roundToInt()
        contentLp.gravity = Gravity.CENTER_HORIZONTAL
        content.layoutParams = contentLp
        // #175: edge-to-edge; the scroll content stays clear of the system bars.
        EdgeToEdge.enable(window)
        EdgeToEdge.padForSystemBars(
            findViewById(R.id.mainScroll), findViewById(R.id.mainContent), EDGE_ALL
        )

        // Same light motion as the preview: title shine, page entrance and glare on the main buttons.
        UiMotion.blurIn(findViewById(R.id.welcomeTitle))
        UiMotion.staggerIn(listOf(
            findViewById(R.id.laptopsButton),
            findViewById(R.id.findButton),
            findViewById(R.id.wakeButton),
            findViewById(R.id.connectButton),
            findViewById(R.id.scanQrButton),
        ), 50L)
        UiMotion.attachGlare(findViewById(R.id.connectButton))
        UiMotion.attachGlare(findViewById(R.id.findButton))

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
        val aboutButton = findViewById<Button>(R.id.aboutButton)
        val helpButton = findViewById<Button>(R.id.helpButton)
        val laptopsButton = findViewById<Button>(R.id.laptopsButton)
        val findButton = findViewById<Button>(R.id.findButton)
        val wakeButton = findViewById<Button>(R.id.wakeButton)
        val statusText = findViewById<TextView>(R.id.statusText)
        val statusHelpButton = findViewById<Button>(R.id.statusHelpButton)
        val laptopSummary = findViewById<TextView>(R.id.laptopSummary)
        val scroll = findViewById<ScrollView>(R.id.mainScroll)
        val advancedSection = findViewById<View>(R.id.advancedSection)
        val advancedToggle = findViewById<Button>(R.id.advancedToggle)
        val savedChip = findViewById<TextView>(R.id.savedChip)
        val savedList = findViewById<LinearLayout>(R.id.savedList)
        val savedEmpty = findViewById<TextView>(R.id.savedEmpty)
        var activeWake: WakeClient? = null
        val errorFields = mutableListOf<EditText>()

        // Status line with an optional Show help button for errors and next steps (#176).
        fun setStatus(text: CharSequence, help: Boolean = false) {
            statusText.text = text
            statusHelpButton.visibility = if (help) View.VISIBLE else View.GONE
        }
        statusHelpButton.setOnClickListener { showHelp() }

        // Laptop address and port that are filled in, from a found host or a saved laptop (#176).
        fun updateSummary() {
            val entry = Onboarding.addressEntry(hostInput.text.toString(), portInput.text.toString())
            if (entry == null) {
                laptopSummary.visibility = View.GONE
            } else {
                laptopSummary.text = getString(R.string.laptop_summary, entry.first, entry.second)
                laptopSummary.visibility = View.VISIBLE
            }
        }

        // Put the plain input background back on every field that showed an error.
        fun clearErrors() {
            for (f in errorFields) {
                f.setBackgroundResource(R.drawable.bg_input)
                f.error = null
            }
            errorFields.clear()
        }

        val allFields = listOf(
            nameInput, hostInput, portInput, codeInput, hostIdInput, tailscaleInput,
            relayInput, roomInput, macInput, helperPortInput,
        )
        allFields.forEach { f ->
            f.addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) {
                    if (f in errorFields) {
                        f.setBackgroundResource(R.drawable.bg_input)
                        errorFields.remove(f)
                        if (f.error != null) f.error = null
                    }
                    if (f === hostInput || f === portInput) updateSummary()
                }
            })
        }

        // The advanced fields start folded. The toggle opens and closes them.
        advancedToggle.setOnClickListener {
            val open = advancedSection.visibility != View.VISIBLE
            advancedSection.visibility = if (open) View.VISIBLE else View.GONE
            advancedToggle.text = getString(
                if (open) R.string.action_hide_advanced else R.string.action_show_advanced
            )
        }

        // Show a field error under the field and in the status line, give the
        // field a red border, and bring it into view.
        fun fail(field: View, message: String) {
            setStatus(message, help = true)
            if (field is EditText) {
                if (field !in errorFields) errorFields.add(field)
                field.setBackgroundResource(R.drawable.bg_input_error)
                field.error = message
                field.requestFocus()
            }
        }

        // Do not write the pairing token into saved instance state.
        codeInput.isSaveEnabled = false
        hostIdInput.isSaveEnabled = false

        // Saved laptops (#24). The last used one is filled in and connected
        // automatically on a fresh launch.
        var laptops = PairingStore.loadList(this)
        var currentKey = laptops.active
        // Host ids seen on this Wi-Fi by the LAN beacon (#265).
        var onlineIds: Set<String> = emptySet()
        // True while discover() listens on the beacon port, so the online check waits.
        var discovering = false

        fun fillFromSaved(saved: Saved) {
            clearErrors()
            val f = formFields(saved)
            nameInput.setText(f.name)
            hostInput.setText(f.host)
            portInput.setText(f.port)
            codeInput.setText(f.code)
            hostIdInput.setText(f.hostId)
            tailscaleInput.setText(f.tailscale)
            relayInput.setText(f.relay)
            roomInput.setText(f.room)
            macInput.setText(f.mac)
            helperPortInput.setText(f.helperPort)
            lanFallbackCheck.isChecked = f.lanFallback
            // Last ping and path of this laptop (#140).
            showLastLink(saved)
        }

        val hasSavedLaptop = laptops.activeLaptop() != null
        laptops.activeLaptop()?.let { saved ->
            fillFromSaved(saved)
            setStatus(getString(R.string.status_saved_loaded))
        }

        // Address used to reach the laptop and the wake helper: the Tailscale
        // address if set, else the laptop address field.
        fun reachHost(): String = checkWakeAddress(
            hostInput.text.toString(), tailscaleInput.text.toString()
        ).value ?: ""

        fun saveCurrent() {
            val saved = savedFromForm(
                name = nameInput.text.toString(),
                host = hostInput.text.toString(),
                portText = portInput.text.toString(),
                code = codeInput.text.toString(),
                hostId = hostIdInput.text.toString(),
                mac = macInput.text.toString(),
                helperPortText = helperPortInput.text.toString(),
                tailscale = tailscaleInput.text.toString(),
                lanFallback = lanFallbackCheck.isChecked,
                relay = relayInput.text.toString(),
                room = roomInput.text.toString(),
            )
            laptops = laptops.upsert(saved)
            currentKey = laptopKey(saved)
            PairingStore.saveList(this, laptops)
        }

        // One card for each saved laptop. Tap a card to load that laptop.
        fun renderSavedCards() {
            laptops = PairingStore.loadList(this)
            currentKey = laptops.active
            savedList.removeAllViews()
            val list = laptops.laptops
            if (list.isEmpty()) {
                savedList.visibility = View.GONE
                savedChip.visibility = View.GONE
                savedEmpty.visibility = View.VISIBLE
                return
            }
            savedEmpty.visibility = View.GONE
            savedChip.visibility = View.VISIBLE
            savedChip.text = getString(R.string.saved_count, list.size)
            savedList.visibility = View.VISIBLE
            val inflater = LayoutInflater.from(this)
            // Load a card laptop into the form and mark it as the last used one.
            fun pickSavedCard(s: Saved) {
                if (laptopKey(s) != currentKey) PairingStore.resetQualityIndex(this@MainActivity)
                fillFromSaved(s)
                currentKey = laptopKey(s)
                laptops = laptops.select(currentKey)
                PairingStore.saveList(this@MainActivity, laptops)
                setStatus(getString(R.string.status_picked, laptopName(s)))
                renderSavedCards()
            }
            for (s in list) {
                val card = inflater.inflate(R.layout.item_laptop, savedList, false)
                card.findViewById<TextView>(R.id.laptopName).text = laptopName(s)
                val where = card.findViewById<TextView>(R.id.laptopWhere)
                when (MainForm.savedPlace(s)) {
                    PlaceKind.TAILSCALE ->
                        where.text = getString(R.string.laptop_where_tailscale, s.tailscale)
                    PlaceKind.HOST_PORT ->
                        where.text = getString(R.string.laptop_where_port, s.host, s.port)
                    PlaceKind.HOST_ID -> where.text = s.hostId
                }
                // Status chip: Online from the LAN beacon, else last link word (#265).
                val online = s.hostId.isNotBlank() &&
                    onlineIds.any { it.equals(s.hostId, ignoreCase = true) }
                val statusView = card.findViewById<TextView>(R.id.laptopStatus)
                statusView.text = when (cardStatus(s, online)) {
                    CardStatus.ONLINE -> getString(R.string.card_status_online)
                    CardStatus.LAST_CONNECTED -> lastLinkText(s.lastPingMs, s.lastPath)
                    CardStatus.OFFLINE -> getString(R.string.card_status_offline)
                }
                if (online) statusView.setTextColor(getColor(R.color.rc_ok))
                val isActive = laptopKey(s) == laptops.active
                UiMotion.attachSpotlight(card, isActive)
                card.setOnClickListener { pickSavedCard(s) }
                card.findViewById<Button>(R.id.laptopConnect).setOnClickListener {
                    pickSavedCard(s)
                    connectButton.performClick()
                }
                card.findViewById<Button>(R.id.laptopMore).setOnClickListener {
                    laptops = laptops.select(laptopKey(s))
                    currentKey = laptopKey(s)
                    PairingStore.saveList(this@MainActivity, laptops)
                    laptopsButton.performClick()
                }
                savedList.addView(card)
            }
        }
        // Listen for LAN beacons for a short time and refresh the status chips.
        fun checkOnline() {
            if (laptops.laptops.isEmpty() || discovering) return
            Thread {
                val seen = HashSet<String>()
                var sock: DatagramSocket? = null
                try {
                    sock = DatagramSocket(null)
                    sock.reuseAddress = true
                    sock.bind(InetSocketAddress(47821))
                    sock.soTimeout = 500
                    val deadline = System.currentTimeMillis() + 1200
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
                        parseBeacon(text)?.let { seen.add(it.hostId) }
                    }
                } catch (_: Exception) {
                } finally {
                    try { sock?.close() } catch (_: Exception) {}
                }
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    onlineIds = seen
                    renderSavedCards()
                }
            }.start()
        }
        refreshSavedCards = { renderSavedCards() }
        // Periodic online check while the main screen is in front.
        val tick = object : Runnable {
            override fun run() {
                checkOnline()
                beaconHandler.postDelayed(this, 5000)
            }
        }
        onlineTick = tick
        renderSavedCards()

        fun confirmForgetAll(count: Int) {
            AlertDialog.Builder(this@MainActivity, R.style.HostDialog)
                .setTitle(R.string.dlg_forget_all_title)
                .setMessage(getString(R.string.dlg_forget_all_msg, count))
                .setPositiveButton(R.string.action_forget_all) { _, _ ->
                    laptops = laptops.clearAll()
                    PairingStore.clearAll(this@MainActivity)
                    currentKey = ""
                    nameInput.setText("")
                    hostInput.setText("")
                    portInput.setText("47800")
                    codeInput.setText("")
                    hostIdInput.setText("")
                    setStatus(getString(R.string.status_all_forgotten))
                    renderSavedCards()
                }
                .setNegativeButton(R.string.action_cancel, null)
                .show()
        }

    fun showLaptops() {
            laptops = PairingStore.loadList(this)
            if (laptops.laptops.isEmpty()) {
                setStatus(getString(R.string.status_no_saved))
                return
            }
            val list = laptops.laptops
            val entries = list.map { s ->
                val who = laptopName(s)
                val where = if (s.host.isNotEmpty()) s.host else s.hostId
                val mark = if (laptopKey(s) == laptops.active) getString(R.string.saved_last_used) else ""
                getString(R.string.saved_entry, who, where, mark)
            }
        val labels = (entries + getString(R.string.action_forget_all_laptops)).toTypedArray()
            val dialog = AlertDialog.Builder(this@MainActivity, R.style.HostDialog)
                .setTitle(R.string.action_saved_laptops)
                .setItems(labels) { _, which ->
                    if (which == list.size) { confirmForgetAll(list.size); return@setItems }
                    val picked = list[which]
            if (laptopKey(picked) != currentKey) PairingStore.resetQualityIndex(this@MainActivity)
                    fillFromSaved(picked)
                    currentKey = laptopKey(picked)
                    laptops = laptops.select(currentKey)
                    PairingStore.saveList(this, laptops)
                    setStatus(getString(R.string.status_picked, laptopName(picked)))
                }
                .setPositiveButton(R.string.action_rename_current, null)
                .setNeutralButton(R.string.action_delete_current, null)
                .setNegativeButton(R.string.action_close, null)
            val shown = dialog.show()
            // Set the listeners after show() so a rename or delete does not
            // dismiss the list before it can be refreshed.
            shown.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val current = laptops.laptops.firstOrNull { laptopKey(it) == currentKey }
                if (current == null) {
                    setStatus(getString(R.string.status_pick_saved))
                    return@setOnClickListener
                }
                val edit = EditText(this@MainActivity).apply {
                    setText(current.name)
                    hint = getString(R.string.hint_laptop_name_short)
                    setSingleLine(true)
                }
                AlertDialog.Builder(this@MainActivity, R.style.HostDialog)
                    .setTitle(R.string.dlg_rename_title)
                    .setView(edit)
                    .setPositiveButton(R.string.action_save) { _, _ ->
                        val name = edit.text.toString().trim()
                        laptops = laptops.rename(currentKey, name)
                        PairingStore.saveList(this, laptops)
                        if (laptopKey(current) == currentKey) nameInput.setText(name)
                        setStatus(getString(R.string.status_renamed, laptopName(laptops.laptops.first { laptopKey(it) == currentKey })))
                        renderSavedCards()
                    }
                    .setNegativeButton(R.string.action_cancel, null)
                    .show()
                shown.dismiss()
            }
            shown.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener {
                val current = laptops.laptops.firstOrNull { laptopKey(it) == currentKey }
                if (current == null) {
                    setStatus(getString(R.string.status_pick_saved))
                    return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity, R.style.HostDialog)
                    .setTitle(getString(R.string.dlg_delete_title, laptopName(current)))
                    .setMessage(R.string.dlg_delete_msg)
                    .setPositiveButton(R.string.action_delete) { _, _ ->
                        laptops = laptops.remove(currentKey)
                        PairingStore.saveList(this, laptops)
                        val next = laptops.activeLaptop()
                        currentKey = laptops.active
                        if (next != null) {
                            fillFromSaved(next)
                            setStatus(getString(R.string.status_deleted_loaded, laptopName(current), laptopName(next)))
                        } else {
                            nameInput.setText("")
                            showLastLink(null)
                            setStatus(getString(R.string.status_deleted, laptopName(current)))
                        }
                        renderSavedCards()
                    }
                    .setNegativeButton(R.string.action_cancel, null)
                    .show()
                shown.dismiss()
            }
        }

        laptopsButton.setOnClickListener { showLaptops() }

        fun openSession() {
            val port = parsePort(portInput.text.toString()) ?: 0
            // Optional relay fallback: the direct path is tried first.
            val relay = checkRelay(relayInput.text.toString(), roomInput.text.toString())
            if (relay.error != null) {
                setStatus(formMessage(relay.error), help = true)
                return
            }
            val form = relay.value ?: return
            setStatus(getString(R.string.status_opening))
            val intent = Intent(this, SessionActivity::class.java).apply {
                putExtra("host", reachHost())
                putExtra("port", port)
                putExtra("code", codeInput.text.toString().trim())
                putExtra("host_id", cleanHostId(hostIdInput.text.toString()))
                putExtra("relay_host", form.host)
                putExtra("relay_port", form.port)
                putExtra("room", form.room)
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
                setStatus(getString(R.string.status_found_saved, laptopName(saved), hit.ip))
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
            setStatus(getString(R.string.status_found_new, hit.ip))
        }

        // Collect beacons for the full timeout. When a host id is typed or
        // saved, keep only that laptop so other laptops on the same network
        // are never picked. With no host id, let the user choose by name.
        fun discover(timeoutMs: Int, targetHostId: String, onDone: (BeaconHit?) -> Unit = {}) {
            discovering = true
            setStatus(getString(R.string.status_looking))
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
                    discovering = false
                    when {
                        list.isEmpty() -> onDone(null)
                        list.size == 1 -> onDone(list[0])
                        else -> {
                            val labels = list.map { b ->
                                val who = if (b.info.hostname.isNotEmpty()) getString(R.string.beacon_hostname_prefix, b.info.hostname) else ""
                                getString(R.string.beacon_entry, who, b.ip, b.info.hostId.take(8))
                            }.toTypedArray()
                            AlertDialog.Builder(this@MainActivity, R.style.HostDialog)
                                .setTitle(R.string.dlg_choose_laptop)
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
                    val message = if (target.isNotEmpty()) {
                        getString(R.string.status_no_host_found)
                    } else {
                        getString(R.string.status_no_laptop)
                    }
                    setStatus(message, help = true)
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

        aboutButton.setOnClickListener { showAbout() }
        helpButton.setOnClickListener { showGuide() }

        connectButton.setOnClickListener {
            val address = checkAddressPort(hostInput.text.toString(), portInput.text.toString())
            if (address.error != null) {
                val field = if (hostInput.text.toString().trim().isEmpty()) hostInput else portInput
                fail(field, formMessage(address.error))
                return@setOnClickListener
            }
            val codeHost = checkCodeAndHost(codeInput.text.toString(), hostIdInput.text.toString())
            if (codeHost.error != null) {
                val field = if (isValidCode(codeInput.text.toString())) hostIdInput else codeInput
                fail(field, formMessage(codeHost.error))
                return@setOnClickListener
            }
            clearErrors()
            saveCurrent()
            renderSavedCards()
            openSession()
        }

        wakeButton.setOnClickListener {
            val wakeCheck = checkWakeAddress(hostInput.text.toString(), tailscaleInput.text.toString())
            if (wakeCheck.error != null) {
                setStatus(formMessage(wakeCheck.error), help = true)
                return@setOnClickListener
            }
            val wakeAddress = wakeCheck.value ?: ""
            val codeHost = checkCodeAndHost(codeInput.text.toString(), hostIdInput.text.toString())
            if (codeHost.error != null) {
                setStatus(formMessage(codeHost.error), help = true)
                return@setOnClickListener
            }
            val helper = checkHelperPort(helperPortInput.text.toString())
            if (helper.error != null) {
                fail(helperPortInput, formMessage(helper.error))
                return@setOnClickListener
            }
            val helperPort = helper.value ?: DEFAULT_HELPER_PORT
            val macCheck = checkMac(macInput.text.toString())
            if (macCheck.error != null) {
                fail(macInput, formMessage(macCheck.error))
                return@setOnClickListener
            }
            val mac = macCheck.value ?: ""
            val udpCheck = checkUdpPort(portInput.text.toString())
            if (udpCheck.error != null) {
                fail(portInput, formMessage(udpCheck.error))
                return@setOnClickListener
            }
            clearErrors()
            saveCurrent()
            activeWake?.stop()
            wakeButton.isEnabled = false
            setStatus(getString(R.string.status_waking))
            val wake = WakeClient(
                helperAddress = wakeAddress,
                helperPort = helperPort,
                code = codeInput.text.toString().trim(),
                hostIdHex = hostIdInput.text.toString().trim(),
                listener = object : WakeClient.Listener {
                    override fun onState(state: Int) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            setStatus(when (state) {
                                WAKE_STATE_RUNNING -> getString(R.string.status_wake_running)
                                WAKE_STATE_STARTED -> getString(R.string.status_wake_started)
                                WAKE_STATE_STARTING -> getString(R.string.status_wake_starting)
                                else -> statusText.text
                            })
                        }
                    }

                    override fun onReady() {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            activeWake = null
                            wakeButton.isEnabled = true
                            setStatus(getString(R.string.status_wake_awake))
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
                            setStatus(if (canFallback) {
                                getString(R.string.status_wake_timeout_lan)
                            } else {
                                getString(R.string.status_wake_timeout)
                            }, help = true)
                        }
                        if (canFallback) Thread { sendWakeOnLan(mac, wakeAddress) }.start()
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
            setStatus(getString(R.string.status_looking_saved))
            discover(1500, hostIdInput.text.toString()) { hit ->
                if (hit == null) {
                    setStatus(getString(R.string.status_not_found_saved))
                } else {
                    fillFromDiscovery(hit)
                }
                connectButton.postDelayed({
                    if (!isFinishing && !isDestroyed) connectButton.performClick()
                }, 200)
            }
        }

        // #176: show the 3-step guide on the first run. A saved laptop bypasses it.
        // The guide waits for the notification permission result so the dialogs do not overlap.
        val guideSeen = PairingStore.loadGuideSeen(this)
        val firstRun = Onboarding.showFirstRun(hasSavedLaptop, guideSeen)
        if (!firstRun && !guideSeen) PairingStore.saveGuideSeen(this)
        pendingGuide = firstRun
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
        } else if (pendingGuide && savedInstanceState == null) {
            pendingGuide = false
            showGuide()
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_NOTIFICATIONS && pendingGuide) {
            pendingGuide = false
            if (!isFinishing && !isDestroyed) showGuide()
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
        statusText.text = getString(R.string.status_qr_scanned)
        findViewById<View>(R.id.statusHelpButton).visibility = View.GONE
        findViewById<Button>(R.id.connectButton).performClick()
    }

    override fun onStart() {
        super.onStart()
        // The callback says nothing while the phone has no network at all.
        showWifiNote(isOnWifi())
        // Refresh the last ping and path after a session (#140).
        showLastLink(PairingStore.loadList(this).activeLaptop())
        refreshSavedCards()
        onlineTick?.let { tick ->
            beaconHandler.removeCallbacks(tick)
            beaconHandler.post(tick)
        }
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.registerDefaultNetworkCallback(networkCallback, Handler(Looper.getMainLooper()))
        } catch (_: Exception) {
        }
    }

    override fun onStop() {
        beaconHandler.removeCallbacksAndMessages(null)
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
        private const val REQUEST_NOTIFICATIONS = 10
        private const val PROJECT_URL = "https://github.com/gaurav09x/remote-control"
    }

    /** Status message for a main-screen form error (#208). */
    private fun formMessage(error: FormError): String = getString(
        when (error) {
            FormError.BAD_ADDRESS_PORT -> R.string.status_bad_address_port
            FormError.CODE_AND_HOST -> R.string.status_enter_code_host
            FormError.BAD_HOST_ID -> R.string.status_bad_host_id
            FormError.RELAY_BAD -> R.string.status_relay_bad
            FormError.RELAY_PAIR -> R.string.status_relay_pair
            FormError.WAKE_ADDRESS -> R.string.status_enter_wake_addr
            FormError.HELPER_OFF -> R.string.status_helper_off
            FormError.BAD_HELPER_PORT -> R.string.status_bad_helper_port
            FormError.BAD_MAC -> R.string.status_bad_mac
            FormError.BAD_UDP_PORT -> R.string.status_bad_udp_port
        }
    )

    /** App version name from the package, which matches versionName in build.gradle.kts. */
    private fun appVersionName(): String = try {
        packageManager.getPackageInfo(packageName, 0).versionName ?: "?"
    } catch (_: Exception) {
        "?"
    }

    /** About dialog: version, license note, project link and the help link (#186). */
    private fun showAbout() {
        val view = layoutInflater.inflate(R.layout.dlg_about, null)
        view.findViewById<TextView>(R.id.aboutVersion).text =
            getString(R.string.about_version, appVersionName())
        view.findViewById<TextView>(R.id.aboutLicense).text = getString(R.string.about_license)
        view.findViewById<TextView>(R.id.aboutProject).text = getString(R.string.about_project)
        AlertDialog.Builder(this, R.style.HostDialog)
            .setTitle(R.string.about_title)
            .setView(view)
            .setPositiveButton(R.string.about_button_troubleshooting) { _, _ -> showHelp() }
            .setNeutralButton(R.string.about_button_project) { _, _ ->
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(PROJECT_URL)))
                } catch (_: Exception) {
                }
            }
            .setNegativeButton(R.string.action_close, null)
            .show()
    }

    /** First-run 3-step guide (#176). Text only. The Help button opens it again. */
    private fun showGuide() {
        PairingStore.saveGuideSeen(this)
        AlertDialog.Builder(this, R.style.HostDialog)
            .setTitle(R.string.onboarding_title)
            .setMessage(R.string.onboarding_steps)
            .setPositiveButton(R.string.action_got_it, null)
            .setNeutralButton(R.string.about_button_troubleshooting) { _, _ -> showHelp() }
            .show()
    }

    /** In-app help dialog with the troubleshooting text. Text only, no web request (#186). */
    private fun showHelp() {
        AlertDialog.Builder(this, R.style.HostDialog)
            .setTitle(R.string.help_title)
            .setMessage(R.string.help_text)
            .setPositiveButton(R.string.action_close, null)
            .show()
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
    private fun sendWakeOnLan(macHex: String, host: String = "") {
        try {
            val data = WakeClient.magicPacket(macHex)
            DatagramSocket().use { s ->
                s.broadcast = true
                // IPv4 LAN broadcast, and the laptop address itself. IPv6 has
                // no broadcast, so an IPv6 laptop needs the unicast packet.
                val targets = ArrayList<InetAddress>()
                targets.add(InetAddress.getByName("255.255.255.255"))
                if (host.isNotBlank()) {
                    try {
                        val addr = InetAddress.getByName(host)
                        if (addr.hostAddress != "255.255.255.255") targets.add(addr)
                    } catch (_: Exception) {
                    }
                }
                for (target in targets) {
                    val pkt = DatagramPacket(data, data.size, target, 9)
                    repeat(3) { s.send(pkt) }
                }
            }
        } catch (_: Exception) {
        }
    }
}
