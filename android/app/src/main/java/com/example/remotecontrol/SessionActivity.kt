package com.example.remotecontrol

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Remote screen + direct touch input, landscape.
 *
 * The video fills the whole screen and is centred and letterboxed to the
 * desktop aspect ratio. The control bar is a thin overlay at the bottom.
 *
 * Touch model (direct touch, absolute):
 *  - tap             : left click at that point of the laptop screen
 *  - press + drag    : left button held and dragged (select, move, sliders)
 *  - long press      : right click at that point
 *  - long press, then small move: drag lock (left button stays down until
 *    the next tap; a small drag marker shows)
 *  - Mid button      : middle click at the last touched point
 *  - pinch           : zoom the video (80% .. 400%) around the pinch point
 *  - two fingers drag: scroll wheel when not zoomed in, pan the zoomed view
 *  - zoom buttons    : - / + step the zoom around the screen centre
 * Touch coordinates are relative to the video view, so they stay correct at
 * any zoom and pan. Below 100% the video stays centred on the phone screen.
 * The control bar and stats hide after a few seconds without use. A swipe up
 * from the bottom edge or a double tap on the black side strip shows them
 * again; a double tap on the black side strip also hides them at once.
 */
class SessionActivity : Activity() {
    private lateinit var videoContainer: FrameLayout
    private lateinit var surfaceView: SurfaceView
    private lateinit var controls: View
    private lateinit var keyRow: LinearLayout
    // #59: sticky modifier bits for the next key from the keyboard row.
    private var activeModifiers = 0
    private val modifierButtons = ArrayList<Pair<Button, Int>>()
    private lateinit var statsText: TextView
    private lateinit var textInput: EditText
    private lateinit var zoomText: TextView
    private lateinit var session: RemoteSession
    private var qualityButton: Button? = null
    private var privateButton: Button? = null
    // #51: private mode switch state.
    private var privateWanted = false
    private val mainHandler = Handler(Looper.getMainLooper())

    // Connection details (kept for reconnects)
    private var host = ""
    private var port = 47800
    private var code = ""
    private var hostId = ""
    private var relayHost = ""
    private var relayPort = 0
    private var room = ""
    private var destroyed = false
    private var connected = false
    private var reconnectAttempt = 0
    private var reconnectScheduled = false
    private var pairingRejected = false
    private var qualityIndex = 2

    private var videoW = 16
    private var videoH = 9

    // Video geometry (container pixels)
    private var baseFitW = 0f
    private var baseFitH = 0f
    private var zoom = 1f
    private var panX = 0f
    private var panY = 0f

    // Touch state
    private var downX = 0f
    private var downY = 0f
    private var lastX = 0f
    private var lastY = 0f
    private var downTime = 0L
    private var movedDist = 0f
    private var dragging = false
    private var multiTouch = false
    private lateinit var dragMarker: View
    // #60: drag lock keeps the left button down until the next tap.
    private var dragLocked = false
    private var suppressTap = false
    private var gestureMode = MODE_NONE
    private var wheelAccum = 0f
    private var lastWheelY = 0f
    private var startDist = 0f
    private var startMidX = 0f
    private var startMidY = 0f
    private var startAvgY = 0f
    private var startZoom = 1f
    private var startPanX = 0f
    private var startPanY = 0f
    private var startViewLeft = 0f
    private var startViewTop = 0f
    private var startViewW = 1f
    private var startViewH = 1f
    private var stripDownX = 0f
    private var stripDownY = 0f
    private var lastStripTapMs = 0L
    private var lastStripTapX = 0f
    private var lastStripTapY = 0f
    @Volatile
    private var sessionStarted = false
    private var revealPending = false
    private val touchSlop by lazy { ViewConfiguration.get(this).scaledTouchSlop.toFloat() }
    private val doubleTapSlop by lazy { ViewConfiguration.get(this).scaledDoubleTapSlop.toFloat() }
    private val hideControlsRunnable = Runnable { hideControls() }

    private val reconnectRunnable = Runnable { reconnectNow() }

    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            // Wi-Fi <-> mobile data <-> VPN change: the old socket is dead.
            mainHandler.post {
                if (!destroyed && sessionStarted && !pairingRejected) {
                    reconnectAttempt = 0
                    reconnectNow()
                }
            }
        }
    }

    companion object {
        private const val MIN_ZOOM = 0.8f
        private const val MAX_ZOOM = 4f
        private const val ZOOM_STEP = 1.25f
        private const val HIDE_OVERLAYS_MS = 4000L
        private const val REVEAL_EDGE_PX = 40f
        private const val REVEAL_DISTANCE_PX = 48f
        private const val MODE_NONE = 0
        private const val MODE_UNDECIDED = 1
        private const val MODE_PINCH = 2
        private const val MODE_PAN = 3
        private const val MODE_SCROLL = 4
        // FPS values divide the host's 60 Hz video timer, so each preset is
        // really delivered: 60/3 = 20, 60/2 = 30, 60/1 = 60. The same steps
        // are used by the adaptive bitrate controller (QUALITY_STEPS).
        private val QUALITY_NAMES = arrayOf("Low", "Med", "High")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Block screenshots and screen recording of the remote desktop.
        // Debug builds skip this so testers can take screenshots.
        if ((applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) == 0) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
        setContentView(R.layout.activity_session)
        enterFullscreen()

        videoContainer = findViewById(R.id.videoContainer)
        surfaceView = findViewById(R.id.surfaceView)
        controls = findViewById(R.id.controls)
        keyRow = findViewById(R.id.keyRow)
        statsText = findViewById(R.id.statsText)
        textInput = findViewById(R.id.textInput)
        zoomText = findViewById(R.id.zoomText)
        dragMarker = findViewById(R.id.dragMarker)

        host = intent.getStringExtra("host") ?: ""
        port = intent.getIntExtra("port", 47800)
        code = intent.getStringExtra("code") ?: ""
        hostId = intent.getStringExtra("host_id") ?: ""
        relayHost = intent.getStringExtra("relay_host") ?: ""
        relayPort = intent.getIntExtra("relay_port", 0)
        room = intent.getStringExtra("room") ?: ""

        // Keep the video centred and letterboxed to the desktop aspect ratio.
        videoContainer.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> fitVideo() }

        try {
            session = createSession()
        } catch (e: Exception) {
            statsText.text = "Bad connection settings: ${e.message}\nGo back and check the address, code and host id."
            return
        }

        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.registerDefaultNetworkCallback(networkCallback)
        } catch (_: Exception) {
        }

        surfaceView.keepScreenOn = true

        surfaceView.holder.addCallback(object : SurfaceHolder.Callback {
            override fun surfaceCreated(holder: SurfaceHolder) {
                if (!sessionStarted) {
                    sessionStarted = true
                    startKeepAlive()
                    session.start(holder.surface)
                }
            }

            override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}
            override fun surfaceDestroyed(holder: SurfaceHolder) {
                // Session stops in onDestroy; the Activity is finishing.
            }
        })

        surfaceView.setOnTouchListener { _, event -> handleTouch(event); true }

        // The black strips beside the video belong to the container, so touches
        // there reach this listener. A double tap toggles the control bar and
        // the stats box.
        videoContainer.setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    stripDownX = event.x
                    stripDownY = event.y
                }
                MotionEvent.ACTION_POINTER_DOWN -> lastStripTapMs = 0L
                MotionEvent.ACTION_UP -> {
                    val tapMoved = hypot(event.x - stripDownX, event.y - stripDownY)
                    if (tapMoved < touchSlop) {
                        val now = SystemClock.uptimeMillis()
                        val sinceLast = now - lastStripTapMs
                        val fromLast = hypot(event.x - lastStripTapX, event.y - lastStripTapY)
                        if (sinceLast <= ViewConfiguration.getDoubleTapTimeout() && fromLast < doubleTapSlop) {
                            lastStripTapMs = 0L
                            toggleControls()
                        } else {
                            lastStripTapMs = now
                            lastStripTapX = event.x
                            lastStripTapY = event.y
                        }
                    }
                }
                MotionEvent.ACTION_CANCEL -> lastStripTapMs = 0L
            }
            true
        }

        findViewById<Button>(R.id.sendTextButton).setOnClickListener {
            val text = textInput.text.toString()
            if (text.isNotEmpty()) {
                session.sendText(text)
                textInput.setText("")
            }
        }
        buildKeyRow()
        // Paste: copy the phone clipboard text to the laptop clipboard.
        findViewById<Button>(R.id.pasteButton).setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            val text = cm?.primaryClip?.takeIf { it.itemCount > 0 }
                ?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
            if (text.isEmpty()) {
                Toast.makeText(this, "Phone clipboard is empty. Copy some text first, then try again.", Toast.LENGTH_SHORT).show()
            } else if (!connected) {
                Toast.makeText(this, "Not connected yet. Wait for the laptop screen, then try again.", Toast.LENGTH_LONG).show()
            } else {
                session.sendClipboardText(text)
                val tooLong = text.toByteArray(Charsets.UTF_8).size > CLIPBOARD_MAX_BYTES
                val note = if (tooLong) " (cut to $CLIPBOARD_MAX_BYTES bytes)" else ""
                Toast.makeText(this, "Sent phone clipboard to the laptop$note", Toast.LENGTH_SHORT).show()
            }
        }
        // Get clip: ask the laptop for its clipboard text and copy it here.
        findViewById<Button>(R.id.getClipboardButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, "Not connected yet. Wait for the laptop screen, then try again.", Toast.LENGTH_LONG).show()
            } else {
                session.requestClipboard()
                Toast.makeText(this, "Asking the laptop for its clipboard...", Toast.LENGTH_SHORT).show()
            }
        }
        // Rotate the pairing code on the laptop; the new code comes back here.
        findViewById<Button>(R.id.rotateCodeButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, "Not connected yet. Wait for the laptop screen, then try again.", Toast.LENGTH_LONG).show()
            } else {
                AlertDialog.Builder(this)
                    .setTitle("Rotate pairing code?")
                    .setMessage("The laptop will get a new code. The current session stays open, but new connections must use the new code. Continue?")
                    .setPositiveButton("Rotate") { _, _ ->
                        session.requestRotateCode()
                        Toast.makeText(this, "Rotating the pairing code...", Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        }
        // Power menu (#50): lock, sign out, sleep, restart. Each asks to confirm.
        findViewById<Button>(R.id.powerButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, "Not connected yet. Wait for the laptop screen, then try again.", Toast.LENGTH_LONG).show()
            } else {
                showPowerMenu()
            }
        }
        // Share screen (#64): list the laptop monitors and pick one.
        findViewById<Button>(R.id.shareScreenButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, "Not connected yet. Wait for the laptop screen, then try again.", Toast.LENGTH_LONG).show()
            } else {
                monitorPickerPending = true
                session.requestMonitors()
            }
        }
        findViewById<Button>(R.id.escButton).setOnClickListener {
            sendKeyWithModifiers(KEY_ESCAPE)
        }
        findViewById<Button>(R.id.tabButton).setOnClickListener {
            sendKeyWithModifiers(KEY_TAB)
        }
        findViewById<Button>(R.id.enterButton).setOnClickListener {
            sendKeyWithModifiers(KEY_RETURN)
        }
        findViewById<Button>(R.id.backButton).setOnClickListener {
            sendKeyWithModifiers(KEY_BACKSPACE)
        }
        findViewById<Button>(R.id.zoomOutButton).setOnClickListener {
            zoomAbout(1f / ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        findViewById<Button>(R.id.zoomInButton).setOnClickListener {
            zoomAbout(ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        findViewById<Button>(R.id.middleButton).setOnClickListener {
            val nx = normX(downX)
            val ny = normY(downY)
            session.sendMouseMove(nx, ny)
            session.sendMouseButton(MOUSE_MIDDLE, true, nx, ny)
            session.sendMouseButton(MOUSE_MIDDLE, false, nx, ny)
        }
        zoomText.setOnClickListener {
            zoom = 1f
            panX = 0f
            panY = 0f
            updateVideoLayout()
        }
        privateButton = findViewById(R.id.privateButton)
        privateButton?.setOnClickListener {
            privateWanted = !privateWanted
            updatePrivateLabel()
            if (connected) session.setPrivate(privateWanted)
        }
        updatePrivateLabel()
        qualityButton = findViewById(R.id.qualityButton)
        qualityButton?.setOnClickListener {
            qualityIndex = (qualityIndex + 1) % QUALITY_NAMES.size
            updateQualityLabel()
            if (connected) session.setManualQuality(qualityIndex)
        }
        updateQualityLabel()
        findViewById<Button>(R.id.reportButton).setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle("Connection report")
                .setMessage(session.connectionReport())
                .setPositiveButton("OK", null)
                .show()
        }

        // Any touch on the bar keeps it on screen a bit longer; the keyboard
        // (text field focused) also keeps it. A swipe up from the bottom edge
        // brings the bar and stats back when they are hidden.
        controls.setOnTouchListener { _, _ ->
            scheduleHideControls()
            false
        }
        textInput.setOnFocusChangeListener { _, hasFocus ->
            if (hasFocus) mainHandler.removeCallbacks(hideControlsRunnable) else scheduleHideControls()
        }
        showControls()
    }

    /** Copy the session numbers as plain text, to paste into an issue (#56). */
    private fun copyDiagnostics() {
        val text = diagnosticsText(
            appVersion = packageManager.getPackageInfo(packageName, 0).versionName ?: "?",
            androidVersion = "${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})",
            phoneModel = "${Build.MANUFACTURER} ${Build.MODEL}",
            host = host,
            port = port,
            n = session.numbers(),
        )
        val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("RemoteControl diagnostics", text))
        // Android 13 and later show their own message for a copy.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            Toast.makeText(this, "Diagnostics copied", Toast.LENGTH_SHORT).show()
        }
    }

    private fun showControls() {
        controls.visibility = View.VISIBLE
        statsText.visibility = View.VISIBLE
        scheduleHideControls()
    }

    private fun scheduleHideControls() {
        mainHandler.removeCallbacks(hideControlsRunnable)
        if (textInput.hasFocus()) return
        mainHandler.postDelayed(hideControlsRunnable, HIDE_OVERLAYS_MS)
    }

    private fun hideControls() {
        if (destroyed || textInput.hasFocus()) return
        controls.visibility = View.INVISIBLE
        // Keep the reconnect message on screen while not connected.
        if (connected) statsText.visibility = View.INVISIBLE
    }

    /** Double tap on the black side strip: show both overlays or hide both. */
    private fun toggleControls() {
        if (controls.visibility == View.VISIBLE) {
            textInput.clearFocus()
            mainHandler.removeCallbacks(hideControlsRunnable)
            controls.visibility = View.INVISIBLE
            statsText.visibility = View.INVISIBLE
        } else {
            showControls()
        }
    }

    private fun updatePrivateLabel() {
        privateButton?.text = if (privateWanted) "Priv:on" else "Priv:off"
    }

    private fun updateQualityLabel() {
        qualityButton?.text = "Q:" + QUALITY_NAMES[qualityIndex]
    }

    // -- keyboard row (#59) -------------------------------------------------

    /** Build the optional row: Ctrl, Alt, Shift, Win, F1..F12 and Copy info. */
    private fun buildKeyRow() {
        val mods = listOf(
            "Ctrl" to MOD_CTRL,
            "Alt" to MOD_ALT,
            "Shift" to MOD_SHIFT,
            "Win" to MOD_SUPER,
        )
        for ((label, bit) in mods) {
            val b = makeRowButton(label)
            b.setOnClickListener {
                activeModifiers = activeModifiers xor bit
                updateModifierButtons()
            }
            keyRow.addView(b)
            modifierButtons.add(b to bit)
        }
        for (i in 0 until 12) {
            val b = makeRowButton("F${i + 1}")
            b.setOnClickListener { sendKeyWithModifiers(KEY_F1 + i) }
            keyRow.addView(b)
        }
        // #56: here and not in the bar below, where it would push the text field off a small phone.
        val copy = makeRowButton("Copy info")
        copy.setOnClickListener { copyDiagnostics() }
        keyRow.addView(copy)
        updateModifierButtons()
    }

    private fun makeRowButton(label: String): Button {
        val b = Button(this)
        b.text = label
        b.textSize = 12f
        b.minWidth = 0
        b.minimumWidth = 0
        b.minimumHeight = 0
        b.setPadding(18, 4, 18, 4)
        b.layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        ).apply { marginEnd = 4 }
        return b
    }

    private fun updateModifierButtons() {
        for ((b, bit) in modifierButtons) {
            b.alpha = if ((activeModifiers and bit) != 0) 1f else 0.5f
        }
    }

    /** Send one key with the sticky modifiers, then clear them. */
    private fun sendKeyWithModifiers(keysym: Int) {
        val mods = activeModifiers
        session.sendKey(keysym, true, mods)
        session.sendKey(keysym, false, mods)
        if (activeModifiers != 0) {
            activeModifiers = 0
            updateModifierButtons()
        }
    }

    /** Power menu (#50): pick an action, confirm it, then send it. */
    private fun showPowerMenu() {
        val actions = intArrayOf(POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART)
        val labels = arrayOf("Lock", "Sign out", "Sleep", "Restart")
        AlertDialog.Builder(this)
            .setTitle("Laptop power")
            .setItems(labels) { _, which ->
                val action = actions[which]
                val warning = when (action) {
                    POWER_SIGNOUT -> "This closes all programs and signs out of Windows."
                    POWER_RESTART -> "This closes all programs and restarts the laptop."
                    POWER_SLEEP -> "The laptop goes to sleep. It may drop the connection."
                    else -> "The laptop screen locks."
                }
                AlertDialog.Builder(this)
                    .setTitle("${labels[which]} the laptop?")
                    .setMessage(warning)
                    .setPositiveButton(labels[which]) { _, _ ->
                        session.requestPower(action)
                        Toast.makeText(this, "Sending ${labels[which].lowercase()}...", Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    /** True while a "Screens" tap waits for the monitor list. */
    private var monitorPickerPending = false

    private val sessionListener = object : RemoteSession.Listener {
        override fun onConnected(width: Int, height: Int, fps: Int, handshakeMs: Double) {
            mainHandler.post {
                if (destroyed) return@post
                connected = true
                reconnectAttempt = 0
                if (width > 0 && height > 0) {
                    videoW = width
                    videoH = height
                    fitVideo()
                }
                // Apply the chosen quality preset to the new session.
                session.setManualQuality(qualityIndex)
                // The host leaves private mode on disconnect; restore the switch.
                if (privateWanted) session.setPrivate(true)
                statsText.text = "Connected ${width}x${height}@$fps  handshake %.1f ms".format(handshakeMs)
                showControls()
            }
        }

        override fun onStats(text: String) {
            mainHandler.post {
                if (!destroyed && connected) statsText.text = text
            }
        }

        override fun onClipboard(status: Int, text: String) {
            mainHandler.post {
                if (destroyed) return@post
                if (status != CLIPBOARD_STATUS_OK) {
                    Toast.makeText(
                        this@SessionActivity,
                        "Laptop clipboard is not available. On Linux, install xclip.",
                        Toast.LENGTH_LONG,
                    ).show()
                    return@post
                }
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText("laptop clipboard", text))
                val note = if (text.isEmpty()) "Laptop clipboard is empty. Copy some text on the laptop first."
                else "Laptop clipboard copied to the phone (${text.length} characters)."
                Toast.makeText(this@SessionActivity, note, Toast.LENGTH_SHORT).show()
            }
        }

        override fun onPowerResult(action: Int, status: Int) {
            mainHandler.post {
                if (destroyed) return@post
                val name = when (action) {
                    POWER_LOCK -> "Lock"
                    POWER_SIGNOUT -> "Sign out"
                    POWER_SLEEP -> "Sleep"
                    POWER_RESTART -> "Restart"
                    else -> "Power action"
                }
                val note = when (status) {
                    POWER_OK -> "$name sent to the laptop."
                    POWER_NOT_SUPPORTED -> "$name is not supported on the laptop's system. Try another action."
                    else -> "$name failed on the laptop. Check the laptop, then try again."
                }
                Toast.makeText(this@SessionActivity, note, Toast.LENGTH_LONG).show()
            }
        }

        override fun onMonitors(current: Int, monitors: List<MonitorInfo>) {
            mainHandler.post {
                if (destroyed) return@post
                val picked = monitors.getOrNull(current)
                if (picked != null && (picked.width != videoW || picked.height != videoH)) {
                    videoW = picked.width
                    videoH = picked.height
                    fitVideo()
                }
                if (!monitorPickerPending) {
                    Toast.makeText(
                        this@SessionActivity,
                        "Sharing monitor ${current + 1} (${picked?.width ?: 0}x${picked?.height ?: 0}).",
                        Toast.LENGTH_SHORT,
                    ).show()
                    return@post
                }
                monitorPickerPending = false
                val labels = monitors.map { m ->
                    val name = "Monitor ${m.index + 1} — ${m.width}x${m.height}" +
                        if (m.primary) " (main)" else "" +
                        if (m.index == current) "  ✓" else ""
                    name
                }.toTypedArray()
                AlertDialog.Builder(this@SessionActivity)
                    .setTitle("Share screen")
                    .setItems(labels) { _, which ->
                        if (which != current) session.selectMonitor(which)
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        }

        override fun onRotateCodeResult(newCode: String) {
            mainHandler.post {
                if (destroyed) return@post
                // #94: keep the saved laptop in step with the new code, so the
                // next connect and the next app start still pair.
                code = newCode
                try {
                    val key = hostId.ifBlank { "$host:$port" }
                    PairingStore.updateCode(this@SessionActivity, key, newCode)
                } catch (_: Exception) {
                }
                AlertDialog.Builder(this@SessionActivity)
                    .setTitle("New pairing code")
                    .setMessage("The laptop now uses this code. Write it down; the old code no longer works.\n\n$newCode")
                    .setPositiveButton("Copy") { _, _ ->
                        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                        cm?.setPrimaryClip(ClipData.newPlainText("pairing code", newCode))
                        Toast.makeText(this@SessionActivity, "Code copied.", Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton("OK", null)
                    .show()
            }
        }

        override fun onError(message: String, retryable: Boolean) {
            mainHandler.post {
                if (destroyed) return@post
                connected = false
                if (retryable) scheduleReconnect(message) else stopAutoRetry(message)
            }
        }
    }

    /** A wrong code or host id is not retried: go back so the user can fix
     *  the fields. Retrying would feed the host's lockout counter. */
    private fun stopAutoRetry(message: String) {
        pairingRejected = true
        reconnectScheduled = false
        mainHandler.removeCallbacks(reconnectRunnable)
        try {
            session.stop()
        } catch (_: Exception) {
        }
        stopKeepAlive()
        showControls()
        statsText.text = "$message\nGoing back to edit the laptop details..."
        mainHandler.postDelayed({
            if (!destroyed && !isFinishing) finish()
        }, 1800)
    }

    private fun createSession(): RemoteSession =
        RemoteSession(host, port, code, hostId, sessionListener, relayHost, relayPort, room)

    private fun scheduleReconnect(message: String) {
        if (destroyed || pairingRejected || reconnectScheduled) return
        reconnectScheduled = true
        val delayMs = minOf(10_000L, 1000L shl reconnectAttempt.coerceAtMost(3))
        reconnectAttempt++
        showControls()
        statsText.text = "Disconnected: $message\nReconnecting in %.0f s...".format(delayMs / 1000.0)
        mainHandler.postDelayed(reconnectRunnable, delayMs)
    }

    /** Rebuild the socket and handshake again on the current surface. */
    private fun reconnectNow() {
        if (destroyed || pairingRejected) return
        mainHandler.removeCallbacks(reconnectRunnable)
        reconnectScheduled = false
        connected = false
        try {
            session.stop()
        } catch (_: Exception) {
        }
        val surface = surfaceView.holder.surface
        if (!sessionStarted || surface == null || !surface.isValid) {
            scheduleReconnect("screen not ready. Keep the app open.")
            return
        }
        try {
            session = createSession()
        } catch (e: Exception) {
            statsText.text = "Bad connection settings: ${e.message}\nGo back and check the address, code and host id."
            return
        }
        statsText.text = "Reconnecting..."
        session.start(surface)
    }

    private fun enterFullscreen() {
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            window.attributes = window.attributes.apply {
                layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
        }
        window.statusBarColor = Color.BLACK
        window.navigationBarColor = Color.BLACK
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_FULLSCREEN
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            )
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) enterFullscreen()
    }

    // -- video geometry ------------------------------------------------------

    /** Recompute the 100% size and keep the video centred. */
    private fun fitVideo() {
        val cw = videoContainer.width
        val ch = videoContainer.height
        if (cw <= 0 || ch <= 0 || videoW <= 0 || videoH <= 0) return
        val scale = min(cw.toFloat() / videoW, ch.toFloat() / videoH)
        baseFitW = (videoW * scale).toFloat()
        baseFitH = (videoH * scale).toFloat()
        clampPan()
        updateVideoLayout()
    }

    private fun videoLeft(): Float = (videoContainer.width - baseFitW * zoom) / 2f + panX
    private fun videoTop(): Float = (videoContainer.height - baseFitH * zoom) / 2f + panY

    private fun clampPan() {
        val cw = videoContainer.width.toFloat()
        val ch = videoContainer.height.toFloat()
        val w = baseFitW * zoom
        val h = baseFitH * zoom
        val maxX = if (w > cw) (w - cw) / 2f else 0f
        val maxY = if (h > ch) (h - ch) / 2f else 0f
        panX = panX.coerceIn(-maxX, maxX)
        panY = panY.coerceIn(-maxY, maxY)
    }

    private fun updateVideoLayout() {
        val cw = videoContainer.width
        val ch = videoContainer.height
        if (cw <= 0 || ch <= 0 || baseFitW <= 0f) return
        val w = (baseFitW * zoom).roundToInt().coerceAtLeast(1)
        val h = (baseFitH * zoom).roundToInt().coerceAtLeast(1)
        val left = ((cw - w) / 2f + panX).roundToInt()
        val top = ((ch - h) / 2f + panY).roundToInt()
        val lp = FrameLayout.LayoutParams(w, h)
        lp.gravity = Gravity.TOP or Gravity.START
        lp.leftMargin = left
        lp.topMargin = top
        surfaceView.layoutParams = lp
        zoomText.text = "${(zoom * 100).roundToInt()}%"
    }

    /** Zoom to newZoom keeping the container point (focusX, focusY) fixed. */
    private fun zoomTo(newZoom: Float, focusX: Float, focusY: Float) {
        val cw = videoContainer.width.toFloat()
        val ch = videoContainer.height.toFloat()
        if (cw <= 0f || ch <= 0f || baseFitW <= 0f) return
        val oldZoom = zoom
        val z = newZoom.coerceIn(MIN_ZOOM, MAX_ZOOM)
        if (abs(z - oldZoom) < 0.0001f) return
        val oldW = baseFitW * oldZoom
        val oldH = baseFitH * oldZoom
        val oldLeft = (cw - oldW) / 2f + panX
        val oldTop = (ch - oldH) / 2f + panY
        val fx = (focusX - oldLeft) / oldW
        val fy = (focusY - oldTop) / oldH
        zoom = z
        val newW = baseFitW * zoom
        val newH = baseFitH * zoom
        panX = focusX - fx * newW - (cw - newW) / 2f
        panY = focusY - fy * newH - (ch - newH) / 2f
        clampPan()
        updateVideoLayout()
    }

    private fun zoomAbout(factor: Float, focusX: Float, focusY: Float) {
        zoomTo(zoom * factor, focusX, focusY)
    }

    // -- touch ---------------------------------------------------------------

    private fun normX(x: Float): Int =
        ((x / surfaceView.width) * 65535f).toInt().coerceIn(0, 65535)

    private fun normY(y: Float): Int =
        ((y / surfaceView.height) * 65535f).toInt().coerceIn(0, 65535)

    private fun pointerDistance(event: MotionEvent): Float {
        val dx = event.getX(0) - event.getX(1)
        val dy = event.getY(0) - event.getY(1)
        return hypot(dx, dy)
    }

    /** Average of the first two pointers, in container coordinates. */
    private fun pointerMidX(event: MotionEvent): Float =
        (event.getX(0) + event.getX(1)) / 2f + videoLeft()

    private fun pointerMidY(event: MotionEvent): Float =
        (event.getY(0) + event.getY(1)) / 2f + videoTop()

    private fun pointerAvgY(event: MotionEvent): Float {
        var y = 0f
        for (i in 0 until event.pointerCount) y += event.getY(i)
        return y / event.pointerCount
    }

    private fun handleTouch(event: MotionEvent) {
        if (!sessionStarted) return
        // #60: a tap while drag-locked releases the left button and does nothing else.
        if (dragLocked && event.actionMasked == MotionEvent.ACTION_DOWN) {
            val nx = normX(event.x)
            val ny = normY(event.y)
            session.sendMouseMove(nx, ny)
            session.sendMouseButton(MOUSE_LEFT, false, nx, ny)
            dragLocked = false
            dragMarker.visibility = View.GONE
            suppressTap = true
            downX = event.x
            downY = event.y
            lastX = event.x
            lastY = event.y
            return
        }
        if (suppressTap) {
            if (event.actionMasked == MotionEvent.ACTION_UP ||
                event.actionMasked == MotionEvent.ACTION_CANCEL
            ) {
                suppressTap = false
            }
            return
        }
        // A gesture that started in the bottom edge strip while the controls
        // are hidden: swipe up shows the controls, a plain tap still clicks.
        if (revealPending) {
            when (event.actionMasked) {
                MotionEvent.ACTION_MOVE -> {
                    movedDist += hypot(event.x - lastX, event.y - lastY)
                    lastX = event.x
                    lastY = event.y
                    if (downY - event.y > REVEAL_DISTANCE_PX) {
                        revealPending = false
                        showControls()
                    }
                }
                MotionEvent.ACTION_POINTER_DOWN -> revealPending = false
                MotionEvent.ACTION_UP -> {
                    revealPending = false
                    if (movedDist < touchSlop) {
                        val nx = normX(downX)
                        val ny = normY(downY)
                        session.sendMouseMove(nx, ny)
                        session.sendMouseButton(MOUSE_LEFT, true, nx, ny)
                        session.sendMouseButton(MOUSE_LEFT, false, nx, ny)
                    }
                }
                MotionEvent.ACTION_CANCEL -> revealPending = false
            }
            return
        }
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = event.x
                downY = event.y
                movedDist = 0f
                if (controls.visibility != View.VISIBLE && event.y >= surfaceView.height - REVEAL_EDGE_PX) {
                    revealPending = true
                    lastX = event.x
                    lastY = event.y
                    return
                }
                lastX = event.x
                lastY = event.y
                downTime = event.eventTime
                movedDist = 0f
                dragging = false
                multiTouch = false
                gestureMode = MODE_NONE
                wheelAccum = 0f
                // Put the laptop pointer at the touched point at once.
                session.sendMouseMove(normX(downX), normY(downY))
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                // Second finger: cancel a drag in progress and start a two-finger gesture.
                if (dragging) {
                    session.sendMouseButton(MOUSE_LEFT, false, normX(lastX), normY(lastY))
                    dragging = false
                }
                multiTouch = true
                if (event.pointerCount >= 2) {
                    startDist = pointerDistance(event).coerceAtLeast(1f)
                    startMidX = pointerMidX(event)
                    startMidY = pointerMidY(event)
                    startAvgY = pointerAvgY(event)
                    lastWheelY = startAvgY
                    wheelAccum = 0f
                    startZoom = zoom
                    startPanX = panX
                    startPanY = panY
                    startViewLeft = videoLeft()
                    startViewTop = videoTop()
                    startViewW = (baseFitW * zoom).coerceAtLeast(1f)
                    startViewH = (baseFitH * zoom).coerceAtLeast(1f)
                    gestureMode = MODE_UNDECIDED
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (multiTouch || event.pointerCount >= 2) {
                    if (event.pointerCount >= 2) handleTwoFingerMove(event)
                } else {
                    val dx = event.x - lastX
                    val dy = event.y - lastY
                    lastX = event.x
                    lastY = event.y
                    movedDist += hypot(dx, dy)
                    if (!dragging && !dragLocked && movedDist > touchSlop) {
                        val heldMs = event.eventTime - downTime
                        if (heldMs >= 500L && movedDist < touchSlop * 3f) {
                            // Long press then a small move: lock the left button down
                            // until the next tap, so long drags do not run out of screen.
                            dragLocked = true
                            dragMarker.visibility = View.VISIBLE
                        } else {
                            dragging = true
                        }
                        session.sendMouseButton(MOUSE_LEFT, true, normX(downX), normY(downY))
                    }
                    session.sendMouseMove(normX(event.x), normY(event.y))
                }
            }
            MotionEvent.ACTION_POINTER_UP -> {
                // Keep ignoring the last finger until it lifts, so a pinch or
                // scroll never turns into a click or drag.
                gestureMode = MODE_NONE
            }
            MotionEvent.ACTION_UP -> {
                if (dragLocked) {
                    // Keep the left button down until the next tap.
                } else if (!multiTouch && !dragging) {
                    val nx = normX(downX)
                    val ny = normY(downY)
                    val duration = event.eventTime - downTime
                    val button = if (duration >= 500L) MOUSE_RIGHT else MOUSE_LEFT
                    session.sendMouseMove(nx, ny)
                    session.sendMouseButton(button, true, nx, ny)
                    session.sendMouseButton(button, false, nx, ny)
                } else if (dragging) {
                    val nx = normX(event.x)
                    val ny = normY(event.y)
                    session.sendMouseButton(MOUSE_LEFT, false, nx, ny)
                }
                dragging = false
                multiTouch = false
                gestureMode = MODE_NONE
            }
            MotionEvent.ACTION_CANCEL -> {
                if (dragging || dragLocked) {
                    session.sendMouseButton(MOUSE_LEFT, false, normX(lastX), normY(lastY))
                }
                if (dragLocked) {
                    dragLocked = false
                    dragMarker.visibility = View.GONE
                }
                dragging = false
                multiTouch = false
                gestureMode = MODE_NONE
            }
        }
    }

    private fun handleTwoFingerMove(event: MotionEvent) {
        val dist = pointerDistance(event).coerceAtLeast(1f)
        val midX = pointerMidX(event)
        val midY = pointerMidY(event)
        if (gestureMode == MODE_UNDECIDED) {
            val ratio = dist / startDist
            // 15% finger-distance change = pinch; smaller changes with both
            // fingers moving together = scroll (100%) or pan (zoomed).
            if (abs(ratio - 1f) > 0.15f) {
                gestureMode = MODE_PINCH
            } else if (abs(midY - startMidY) > touchSlop) {
                gestureMode = if (zoom > 1.01f) MODE_PAN else MODE_SCROLL
            }
        }
        when (gestureMode) {
            MODE_PINCH -> {
                // Keep the video point that was under the first midpoint
                // under the current midpoint while the zoom changes.
                val fx = ((startMidX - startViewLeft) / startViewW).coerceIn(0f, 1f)
                val fy = ((startMidY - startViewTop) / startViewH).coerceIn(0f, 1f)
                val cw = videoContainer.width.toFloat()
                val ch = videoContainer.height.toFloat()
                val z = (startZoom * (dist / startDist)).coerceIn(MIN_ZOOM, MAX_ZOOM)
                val w = baseFitW * z
                val h = baseFitH * z
                zoom = z
                panX = midX - fx * w - (cw - w) / 2f
                panY = midY - fy * h - (ch - h) / 2f
                clampPan()
                updateVideoLayout()
            }
            MODE_PAN -> {
                panX = startPanX + (midX - startMidX)
                panY = startPanY + (midY - startMidY)
                clampPan()
                updateVideoLayout()
            }
            MODE_SCROLL -> {
                val y = pointerAvgY(event)
                val dy = y - lastWheelY
                lastWheelY = y
                wheelAccum += dy
                while (abs(wheelAccum) >= 24f) {
                    val step = if (wheelAccum > 0) 1 else -1
                    wheelAccum -= step * 24f
                    session.sendWheel(0, step)
                }
            }
        }
    }

    private fun startKeepAlive() {
        val i = Intent(this, SessionKeepAliveService::class.java)
        startForegroundService(i)
    }

    private fun stopKeepAlive() {
        stopService(Intent(this, SessionKeepAliveService::class.java))
    }

    override fun onDestroy() {
        super.onDestroy()
        destroyed = true
        mainHandler.removeCallbacksAndMessages(null)
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            cm.unregisterNetworkCallback(networkCallback)
        } catch (_: Exception) {
        }
        if (::session.isInitialized) {
            if (dragLocked) {
                try {
                    session.sendMouseButton(MOUSE_LEFT, false, normX(lastX), normY(lastY))
                } catch (_: Exception) {
                }
                dragLocked = false
            }
            // Remember the last ping and path for the main screen (#140).
            try {
                val ping = session.numbers().pingMs
                val path = session.path
                if (path.isNotEmpty() || !ping.isNaN()) {
                    val key = hostId.ifBlank { "$host:$port" }
                    PairingStore.updateLastLink(this, key, ping, path)
                }
            } catch (_: Exception) {
            }
            session.stop()
        }
        stopKeepAlive()
    }
}

/**
 * Stats overlay that never takes touches. Touches pass through to the video
 * surface under it, so a tap on the top-left corner clicks the laptop too.
 */
class PassThroughTextView(context: android.content.Context, attrs: android.util.AttributeSet?) :
    TextView(context, attrs) {
    override fun dispatchTouchEvent(event: MotionEvent?): Boolean = false
    override fun onTouchEvent(event: MotionEvent?): Boolean = false
}
