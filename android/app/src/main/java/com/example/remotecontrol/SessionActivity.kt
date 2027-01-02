package com.example.remotecontrol

import android.app.Activity
import android.app.AlertDialog
import android.app.PictureInPictureParams
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.content.res.Configuration
import android.util.Rational
import android.view.Gravity
import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.CheckBox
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
 *  - two fingers drag: scroll wheel (both axes) when not zoomed in, pan the zoomed view
 *  - three fingers drag: vertical scroll wheel at any zoom (#262, D5)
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
    // #59: sticky modifier bits for the next key from the key buttons.
    private var activeModifiers = 0
    private val modifierButtons = ArrayList<Pair<Button, Int>>()
    private var lastKeyRow: LinearLayout? = null
    private var lastKeyRowCount = 0
    private lateinit var statsText: TextView
    private var linkQuality: TextView? = null
    private lateinit var session: RemoteSession
    // #177: full stats text for the report dialog; the overlay shows two short lines.
    private var fullStats = ""
    private var privateButton: Button? = null
    // #254: right rail and the panel sheet with four pages.
    private var sideStrip: View? = null
    private var stripMouseButton: View? = null
    private var mouseShape: MouseShapeView? = null
    private var panelSheet: View? = null
    private var panelScrim: View? = null
    private lateinit var panelZoomText: TextView
    private var zoomShown = 100
    private var panelOpen = false
    private var typingOn = false
    private var typingField: TypingEditText? = null
    // #138: Files bottom sheet and the active send row.
    private var filesSheet: View? = null
    private var filesScrim: View? = null
    private var filesOpen = false
    private var filesRow: View? = null
    private var filesNameText: TextView? = null
    private var filesStateText: TextView? = null
    private var filesBar: android.widget.ProgressBar? = null
    private var filesDetailText: TextView? = null
    private var filesCancelButton: Button? = null
    private var filesRetryButton: Button? = null
    private var filesSend: FileSend? = null
    private var filesStartNs = 0L
    private var filesSpeed = 0.0
    private var fullscreenOn = true
    // #261: the session is in the small window (picture-in-picture).
    private var inPip = false
    private val pipSupported by lazy {
        packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)
    }
    private var autoLockOnLeave = false
    // Step C: top bar and connection pill.
    private var sessionTopBar: View? = null
    private var sessionPill: TextView? = null
    // #183: connecting overlay with the laptop name, phase text and Retry.
    private lateinit var connectOverlay: View
    private lateinit var connectProgress: View
    private lateinit var connectName: TextView
    private lateinit var connectMessage: TextView
    private lateinit var connectRetry: Button
    private var sessionPath: TextView? = null
    // #51: private mode switch state.
    private var privateWanted = false
    // #129: view-only switch state.
    private var viewOnly = false
    // #262 D1: touchpad mode (relative pointer) and its pointer position.
    private var touchpadMode = false
    private var padX = 32768
    private var padY = 32768
    private var padTwoTap = false
    private var padTwoTapDone = false
    // #137: sound switch state and last host AUDIO_STATE byte.
    // #262 D2: show Left, Right and Middle buttons on the rail.
    private var audioWanted = false
    private var audioState = AUDIO_STATE_OFF
    private val mainHandler = Handler(Looper.getMainLooper())
    // #263: connected external device names shown in the Input page.
    private var mouseDownButton = MOUSE_LEFT
    private var extKeyboard: String? = null
    private var extMouse: String? = null
    private var extGamepad: String? = null
    private val inputDeviceListener = object : android.hardware.input.InputManager.InputDeviceListener {
        override fun onInputDeviceAdded(deviceId: Int) { refreshExternalDevices() }
        override fun onInputDeviceRemoved(deviceId: Int) { refreshExternalDevices() }
        override fun onInputDeviceChanged(deviceId: Int) { refreshExternalDevices() }
    }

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
    // #136: monitor saved for this laptop. 0 = main monitor.
    private var monitorIndex = 0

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
    // #262 D3: virtual mouse pointer dot from T_CURSOR echoes.
    private lateinit var pointerCursor: View
    private var cursorX = 0
    private var cursorY = 0
    private var cursorVisible = false
    // #60: drag lock keeps the left button down until the next tap.
    private var dragLocked = false
    private var suppressTap = false
    private var gestureMode = MODE_NONE
    private var wheelAccumX = 0f
    private var wheelAccumY = 0f
    private var lastWheelX = 0f
    // StarDesk-style edge-pan: while a finger stays at the touchpad edge, the
    // cursor keeps moving that way and the zoomed video pans with it.
    private var edgeDirX = 0
    private var edgeDirY = 0
    private val edgePanRunnable = object : Runnable {
        override fun run() {
            if (!touchpadMode || !connected || viewOnly || (edgeDirX == 0 && edgeDirY == 0)) return
            val r = SessionUi.edgePanRepeat(
                padX, padY, edgeDirX, edgeDirY, SessionUi.EDGE_PAN_STEP_PX,
                videoContainer.width.toFloat(), videoContainer.height.toFloat(),
                (baseFitW * zoom).coerceAtLeast(1f), (baseFitH * zoom).coerceAtLeast(1f),
                panX, panY, edgePanArea(),
            )
            padX = r.x
            padY = r.y
            if (r.panX != panX || r.panY != panY) {
                panX = r.panX
                panY = r.panY
                updateVideoLayout()
            }
            session.sendMouseMove(padX, padY)
            updatePointer()
            mainHandler.postDelayed(this, SessionUi.EDGE_PAN_REPEAT_MS)
        }
    }
    private var lastWheelY = 0f
    private var startDist = 0f
    private var startMidX = 0f
    private var startMidY = 0f
    private var startAvgX = 0f
    private var startAvgY = 0f
    private var startZoom = 1f
    private var startPanX = 0f
    private var startPanY = 0f
    private var startViewLeft = 0f
    private var startViewTop = 0f
    private var startViewW = 1f
    private var startViewH = 1f
    // #262 D6: tablet touch mode and the bar offset of the current gesture.
    private var tabletTouchMode = false
    private var barOffX = 0f
    private var barOffY = 0f
    @Volatile
    private var sessionStarted = false
    private var revealPending = false
    private val touchSlop by lazy { ViewConfiguration.get(this).scaledTouchSlop.toFloat() }
    private val hideControlsRunnable = Runnable { hideControls() }

    private val reconnectRunnable = Runnable { reconnectNow() }

    private val networkCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            // Wi-Fi <-> mobile data <-> VPN change: the old socket is dead.
            mainHandler.post {
                // Only a live session is moved to the new network. At start the
                // callback fires at once, while the first handshake is running;
                // that retry would cancel the good session that follows (#258).
                if (!destroyed && sessionStarted && !pairingRejected && connected) {
                    reconnectAttempt = 0
                    reconnectNow()
                }
            }
        }
    }

    companion object {
        private const val MIN_ZOOM = SessionUi.MIN_ZOOM
        private const val MAX_ZOOM = SessionUi.MAX_ZOOM
        private const val ZOOM_STEP = 1.25f
        private const val HIDE_OVERLAYS_MS = 4000L
        private const val REVEAL_EDGE_PX = 40f
        private const val REVEAL_DISTANCE_PX = 48f
        private const val PAD_DRAG_HOLD_MS = 150L
        private const val MODE_NONE = 0
        private const val MODE_UNDECIDED = 1
        private const val MODE_PINCH = 2
        private const val MODE_PAN = 3
        private const val MODE_SCROLL = 4
        private const val MODE_THREE_SCROLL = 5
        private const val REQUEST_PICK_FILE = 43
        // FPS values divide the host's 60 Hz video timer, so each preset is
        // really delivered: 60/3 = 20, 60/2 = 30, 60/1 = 60. The same steps
        // are used by the adaptive bitrate controller (QUALITY_STEPS).
        private val QUALITY_NAMES = intArrayOf(
            R.string.quality_low, R.string.quality_med, R.string.quality_high
        )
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
        setupSystemInsets()

        videoContainer = findViewById(R.id.videoContainer)
        surfaceView = findViewById(R.id.surfaceView)
        statsText = findViewById(R.id.statsText)
        linkQuality = findViewById(R.id.linkQuality)
        linkQuality?.contentDescription = getString(R.string.cd_link_quality)
        panelZoomText = findViewById(R.id.panelZoomText)
        sideStrip = findViewById(R.id.sideStrip)
        stripMouseButton = findViewById(R.id.stripMouseButton)
        panelSheet = findViewById(R.id.panelSheet)
        panelScrim = findViewById(R.id.panelScrim)
        dragMarker = findViewById(R.id.dragMarker)
        pointerCursor = findViewById(R.id.pointerCursor)
        mouseShape = findViewById(R.id.mouseShape)
        setupMouseShape()
        typingField = findViewById(R.id.typingField)
        setupTypingField()
        sessionTopBar = findViewById(R.id.sessionTopBar)
        sessionPill = findViewById(R.id.sessionPill)
        connectOverlay = findViewById(R.id.connectOverlay)
        connectProgress = findViewById(R.id.connectProgress)
        connectName = findViewById(R.id.connectName)
        connectMessage = findViewById(R.id.connectMessage)
        connectRetry = findViewById(R.id.connectRetry)
        connectRetry.setOnClickListener {
            pairingRejected = false
            reconnectAttempt = 0
            startKeepAlive()
            reconnectNow()
        }
        sessionPath = findViewById(R.id.sessionPath)

        host = intent.getStringExtra("host") ?: ""
        port = intent.getIntExtra("port", 47800)
        code = intent.getStringExtra("code") ?: ""
        hostId = intent.getStringExtra("host_id") ?: ""
        relayHost = intent.getStringExtra("relay_host") ?: ""
        relayPort = intent.getIntExtra("relay_port", 0)
        room = intent.getStringExtra("room") ?: ""
        // #136: load the monitor saved for this laptop. Also show its name in the top bar.
        var laptopLabel = host
        try {
            val active = PairingStore.loadList(this).activeLaptop()
            monitorIndex = active?.monitor ?: 0
            if (active != null) laptopLabel = laptopName(active)
        } catch (_: Exception) {
        }
        val laptopTitle = laptopLabel.ifBlank { getString(R.string.app_name) }
        findViewById<TextView>(R.id.sessionName).text = laptopTitle
        connectName.text = laptopTitle

        // Keep the video centred and letterboxed to the desktop aspect ratio.
        // Refit only when the container size changes: a pan or zoom sets new
        // layout params on the surface view, which runs a layout pass, and a
        // fitVideo() on every pass would clamp the edge pan back to 0.
        videoContainer.addOnLayoutChangeListener { _, l, t, r, b, ol, ot, or, ob ->
            if (r - l != or - ol || b - t != ob - ot) fitVideo()
        }

        try {
            session = createSession()
        } catch (e: Exception) {
            showConnect(getString(R.string.status_bad_settings, e.message.orEmpty()), error = true)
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

            override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
                // #174: a tablet or foldable can change its window size; keep the video fit and the touch map right.
                fitVideo()
            }
            override fun surfaceDestroyed(holder: SurfaceHolder) {
                // Session stops in onDestroy; the Activity is finishing.
            }
        })

        surfaceView.setOnTouchListener { _, event -> handleTouch(event); true }

        // The black strips beside the video belong to the container, so touches
        // there reach this listener (PR 1: the double tap handler is gone).
        videoContainer.setOnTouchListener { _, event ->
            // #262 D6: tablet touch mode maps the black bars to the laptop
            // screen, so a touch there goes to the same touch handler.
            if (SessionUi.tabletTouchActive(tabletTouchMode, viewOnly)) {
                if (event.actionMasked == MotionEvent.ACTION_DOWN) {
                    barOffX = -videoLeft().roundToInt().toFloat()
                    barOffY = -videoTop().roundToInt().toFloat()
                }
                event.offsetLocation(barOffX, barOffY)
                handleTouch(event)
                return@setOnTouchListener true
            }
            true
        }

        buildKeyRow()
        setupRailAndPanel()
        setupFilesSheet()
        // Paste: copy the phone clipboard text to the laptop clipboard.
        findViewById<Button>(R.id.pasteButton).setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            val text = cm?.primaryClip?.takeIf { it.itemCount > 0 }
                ?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
            if (text.isEmpty()) {
                Toast.makeText(this, R.string.toast_phone_clip_empty, Toast.LENGTH_SHORT).show()
            } else if (!connected) {
                Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
            } else {
                session.sendClipboardText(text)
                val tooLong = text.toByteArray(Charsets.UTF_8).size > CLIPBOARD_MAX_BYTES
                val note = if (tooLong) getString(R.string.clipboard_cut_note, CLIPBOARD_MAX_BYTES) else ""
                Toast.makeText(this, getString(R.string.toast_sent_clipboard, note), Toast.LENGTH_SHORT).show()
            }
        }
        // Get clip: ask the laptop for its clipboard text and copy it here.
        findViewById<Button>(R.id.getClipboardButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
            } else {
                session.requestClipboard()
                Toast.makeText(this, R.string.toast_asking_clipboard, Toast.LENGTH_SHORT).show()
            }
        }
        // Rotate the pairing code on the laptop; the new code comes back here.
        findViewById<Button>(R.id.rotateCodeButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
            } else {
                AlertDialog.Builder(this, R.style.HostDialog)
                    .setTitle(R.string.dlg_rotate_title)
                    .setMessage(R.string.dlg_rotate_msg)
                    .setPositiveButton(R.string.action_rotate) { _, _ ->
                        session.requestRotateCode()
                        Toast.makeText(this, R.string.toast_rotating, Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton(R.string.action_cancel, null)
                    .show()
            }
        }
        // Power menu (#50): lock, sign out, sleep, restart. Each asks to confirm.
        findViewById<Button>(R.id.powerButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
            } else {
                showPowerMenu()
            }
        }
        // Share screen (#64): list the laptop monitors and pick one.
        findViewById<Button>(R.id.shareScreenButton).setOnClickListener {
            if (!connected) {
                Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
            } else {
                monitorPickerPending = true
                session.requestMonitors()
            }
        }
        panelZoomText.setOnClickListener {
            zoom = 1f
            panX = 0f
            panY = 0f
            updateVideoLayout()
        }
        val touchpadSwitch = findViewById<CheckBox>(R.id.touchpadSwitch)
        touchpadSwitch.isChecked = touchpadMode
        touchpadSwitch.setOnCheckedChangeListener { _, checked ->
            if (touchpadMode && !checked && dragging) {
                session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
            }
            touchpadMode = checked
            dragging = false
            multiTouch = false
            padTwoTap = false
            padTwoTapDone = false
            revealPending = false
            gestureMode = MODE_NONE
            updateTouchpadLabel()
            updateMouseButtons()
        }
        updateTouchpadLabel()
        val tabletSwitch = findViewById<CheckBox>(R.id.tabletTouchSwitch)
        tabletSwitch.isChecked = tabletTouchMode
        tabletSwitch.setOnCheckedChangeListener { _, checked ->
            tabletTouchMode = checked
            updateTouchpadLabel()
        }
        findViewById<Button>(R.id.panelViewOnlyButton).setOnClickListener {
            viewOnly = !viewOnly
            session.viewOnly = viewOnly
            updateViewOnlyLabel()
            updateMouseButtons()
        }
        updateViewOnlyLabel()
        updateMouseButtons()
        refreshExternalDevices()
        privateButton = findViewById(R.id.privateButton)
        privateButton?.setOnClickListener {
            privateWanted = !privateWanted
            updatePrivateLabel()
            if (connected) session.setPrivate(privateWanted)
        }
        updatePrivateLabel()
        findViewById<Button>(R.id.audioButton).setOnClickListener {
            audioWanted = !audioWanted
            audioState = if (audioWanted) AUDIO_STATE_ON else AUDIO_STATE_OFF
            updateAudioLabel()
            if (connected) session.setAudio(audioWanted)
        }
        updateAudioLabel()
        autoLockOnLeave = PairingStore.loadAutoLockOnLeave(this)
        findViewById<Button>(R.id.panelAutoLockButton).setOnClickListener {
            autoLockOnLeave = !autoLockOnLeave
            PairingStore.saveAutoLockOnLeave(this, autoLockOnLeave)
            updateAutoLockLabel()
        }
        updateAutoLockLabel()
        updateQualityLabel()
        updateActionStates()
        findViewById<Button>(R.id.reportButton).setOnClickListener {
            val report = session.connectionReport() +
                if (fullStats.isNotEmpty()) "\n\n" + fullStats else ""
            AlertDialog.Builder(this, R.style.HostDialog)
                .setTitle(R.string.dlg_report_title)
                .setMessage(report)
                .setPositiveButton(R.string.action_ok, null)
                .show()
        }

        setPill(SessionEvent.STARTED)
        showConnect(getString(R.string.connect_phase_finding))
        showControls()
    }

    /** Centered connecting view: a spinner and phase text, or the error and Retry (#183). */
    private fun showConnect(message: String, error: Boolean = false) {
        connectProgress.visibility = if (error) View.GONE else View.VISIBLE
        connectMessage.text = message
        connectMessage.setTextColor(getColor(if (error) R.color.rc_danger else R.color.rc_dim))
        connectRetry.visibility = if (error) View.VISIBLE else View.GONE
        // The overlay is the only status text; clear any old stats or countdown line.
        statsText.text = ""
        linkQuality?.visibility = View.GONE
        connectOverlay.visibility = View.VISIBLE
    }

    /** Set the top bar pill text for a session event. */
    private fun setPill(event: SessionEvent) {
        val res = when (SessionUi.pillFor(event)) {
            SessionPill.CONNECTING -> R.string.status_connecting
            SessionPill.CONNECTED -> R.string.pill_connected
            SessionPill.RECONNECTING -> R.string.pill_reconnecting
            SessionPill.OFFLINE -> R.string.pill_offline
        }
        sessionPill?.text = getString(res)
        if (event != SessionEvent.CONNECTED) sessionPath?.visibility = View.GONE
    }

    /** Show the link path (direct or relay) in the top bar once connected (#182). */
    private fun updatePathLabel() {
        val view = sessionPath ?: return
        view.text = when (session.path) {
            "relay" -> getString(R.string.pill_path_relay)
            "direct" -> getString(R.string.pill_path_direct)
            else -> {
                view.visibility = View.GONE
                return
            }
        }
        view.visibility = View.VISIBLE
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
            Toast.makeText(this, R.string.toast_diagnostics_copied, Toast.LENGTH_SHORT).show()
        }
    }

    /** PR 1: the top bar and stats show and hide. The right strip stays on. */
    private fun showControls() {
        // #261: the small window shows video only, no strip and no buttons.
        if (inPip) return
        statsText.visibility = View.VISIBLE
        sessionTopBar?.visibility = View.VISIBLE
        scheduleHideControls()
    }

    private fun scheduleHideControls() {
        mainHandler.removeCallbacks(hideControlsRunnable)
        mainHandler.postDelayed(hideControlsRunnable, HIDE_OVERLAYS_MS)
    }

    private fun hideControls() {
        if (destroyed || panelOpen) return
        // Keep the reconnect message and the top bar on screen while not connected.
        if (connected) {
            statsText.visibility = View.INVISIBLE
            sessionTopBar?.visibility = View.INVISIBLE
        }
    }

    private fun updateTouchpadLabel() {
        findViewById<TextView>(R.id.panelInputMode).text = getString(
            if (touchpadMode) R.string.panel_input_mode_virtual else R.string.panel_input_mode,
        )
        findViewById<TextView>(R.id.panelInputHint).text = getString(
            when {
                touchpadMode -> R.string.panel_input_touchpad_hint
                tabletTouchMode -> R.string.panel_input_tablet_hint
                else -> R.string.panel_input_hint
            },
        )
        updateMouseButtons()
        updatePointer()
    }

    private fun updateViewOnlyLabel() {
        findViewById<Button>(R.id.panelViewOnlyButton).text =
            getString(if (viewOnly) R.string.panel_view_only_on else R.string.panel_view_only_off)
    }

    /** PR 3: the strip mouse circle is the Virtual mouse switch; it is bright while on. */
    private fun updateMouseButtons() {
        val on = SessionUi.mouseShapeShown(touchpadMode, viewOnly)
        stripMouseButton?.alpha = if (on) 1f else 0.5f
        if (on && touchpadMode) {
            // Virtual mouse on: bring the pad and the pointer into the pad area
            // (the pointer may be anywhere from direct touch mode).
            val cw = videoContainer.width.toFloat()
            val ch = videoContainer.height.toFloat()
            if (cw > 0f && ch > 0f && baseFitW > 0f) {
                val moved = SessionUi.padMoveWithEdgePan(
                    padX, padY, 0f, 0f, cw, ch,
                    (baseFitW * zoom).coerceAtLeast(1f), (baseFitH * zoom).coerceAtLeast(1f),
                    panX, panY, edgePanArea(), gain = 1f,
                )
                padX = moved.x
                padY = moved.y
                if (moved.panX != panX || moved.panY != panY) {
                    panX = moved.panX
                    panY = moved.panY
                    updateVideoLayout()
                }
            }
        }
        updateMouseShape()
    }

    /** PR 3 / D8: show, hide or move the mouse pad. The pad is the pointer: its
     *  top-left is the pointer tip, and the arrow is drawn in the pad. */
    private fun updateMouseShape() {
        val shape = mouseShape ?: return
        val on = SessionUi.mouseShapeShown(touchpadMode, viewOnly)
        if (!on) {
            if (shape.visibility == View.VISIBLE) hideMouseShape()
            return
        }
        if (shape.visibility != View.VISIBLE) showMouseShape(shape)
        val cw = videoContainer.width.toFloat()
        val ch = videoContainer.height.toFloat()
        val w = (baseFitW * zoom).coerceAtLeast(1f)
        val h = (baseFitH * zoom).coerceAtLeast(1f)
        val (mx, my) = SessionUi.padTipPosition(padX, padY, cw, ch, w, h, panX, panY, edgePanArea())
        shape.moveTo(mx, my)
    }

    /** PR 3: grow and fade the mouse shape in. No animation when motion is off. */
    private fun showMouseShape(shape: View) {
        shape.visibility = View.VISIBLE
        if (!UiMotion.motionOn(this)) {
            shape.scaleX = 1f
            shape.scaleY = 1f
            shape.alpha = 1f
            return
        }
        shape.scaleX = 0.4f
        shape.scaleY = 0.4f
        shape.alpha = 0f
        shape.animate().scaleX(1f).scaleY(1f).alpha(1f)
            .setDuration(180L).start()
    }

    /** PR 3: shrink and fade the mouse shape back to the circle. */
    private fun hideMouseShape() {
        val shape = mouseShape ?: return
        if (!UiMotion.motionOn(this)) {
            shape.visibility = View.GONE
            return
        }
        shape.animate().scaleX(0.4f).scaleY(0.4f).alpha(0f)
            .setDuration(140L)
            .withEndAction { shape.visibility = View.GONE }
            .start()
    }

    /** PR 3: touches on the mouse shape: drag body = move, tap button = click,
     *  drag wheel = wheel. The arrow cursor follows the move. */
    private fun setupMouseShape() {
        val shape = mouseShape ?: return
        shape.onZoneDown = { zone ->
            when (zone) {
                SessionUi.MouseZone.LEFT, SessionUi.MouseZone.RIGHT -> {
                    val btn = if (zone == SessionUi.MouseZone.LEFT) MOUSE_LEFT else MOUSE_RIGHT
                    if (connected && !viewOnly) session.sendMouseButton(btn, true, padX, padY)
                }
                else -> {}
            }
        }
        shape.onZoneMove = { zone, dx, dy ->
            if (connected && !viewOnly) when (zone) {
                SessionUi.MouseZone.BODY -> {
                    // Pad drag: the pad follows the finger 1:1 and the tip is
                    // the pointer, so gain 1 (StarDesk reference).
                    val moved = SessionUi.padMoveWithEdgePan(
                        padX, padY, dx, dy,
                        videoContainer.width.toFloat(), videoContainer.height.toFloat(),
                        (baseFitW * zoom).coerceAtLeast(1f), (baseFitH * zoom).coerceAtLeast(1f),
                        panX, panY, edgePanArea(), gain = 1f,
                    )
                    padX = moved.x
                    padY = moved.y
                    if (moved.panX != panX || moved.panY != panY) {
                        panX = moved.panX
                        panY = moved.panY
                        updateVideoLayout()
                    }
                    session.sendMouseMove(padX, padY)
                    updatePointer()
                    updateMouseShape()
                }
                SessionUi.MouseZone.WHEEL -> {
                    val (steps, rem) = SessionUi.wheelSteps(-dy, wheelAccumY)
                    wheelAccumY = rem
                    if (steps != 0) session.sendWheel(0, steps)
                }
                else -> {}
            }
        }
        shape.onZoneUp = { zone ->
            if (connected && !viewOnly) when (zone) {
                SessionUi.MouseZone.LEFT -> session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                SessionUi.MouseZone.RIGHT -> session.sendMouseButton(MOUSE_RIGHT, false, padX, padY)
                else -> {}
            }
        }
    }

    /** #263: read the connected external devices and redraw the Input page rows. */
    private fun refreshExternalDevices() {
        var keyboard: String? = null
        var mouse: String? = null
        var gamepad: String? = null
        for (id in InputDevice.getDeviceIds()) {
            val d = InputDevice.getDevice(id) ?: continue
            val src = d.sources
            if ((src and InputDevice.SOURCE_KEYBOARD) != 0 && keyboard == null) keyboard = d.name.toString()
            if ((src and InputDevice.SOURCE_MOUSE) != 0 && mouse == null) mouse = d.name.toString()
            if ((src and InputDevice.SOURCE_GAMEPAD) != 0 && gamepad == null) gamepad = d.name.toString()
        }
        extKeyboard = keyboard
        extMouse = mouse
        extGamepad = gamepad
        updateDeviceRows()
    }

    /** #263: rows for the Input device card. Missing devices stay out. */
    private fun updateDeviceRows() {
        val list = findViewById<LinearLayout>(R.id.panelDeviceList)
        list.removeAllViews()
        val rows = SessionUi.deviceRows(extKeyboard, extMouse, extGamepad)
        for ((kind, name) in rows) {
            val label = getString(when (kind) {
                DeviceKind.GAMEPAD -> R.string.device_gamepad
                DeviceKind.KEYBOARD -> R.string.device_keyboard
                DeviceKind.MOUSE -> R.string.device_mouse
                DeviceKind.MICROPHONE -> R.string.device_microphone
            })
            val line = LinearLayout(this)
            line.orientation = LinearLayout.HORIZONTAL
            line.minimumHeight = resources.getDimensionPixelSize(R.dimen.target_min)
            val left = TextView(this)
            left.text = label
            left.textSize = 14f
            left.setTextColor(getColor(R.color.rc_text))
            left.layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            val right = TextView(this)
            right.text = name ?: getString(R.string.device_none)
            right.textSize = 14f
            right.setTextColor(getColor(if (name == null) R.color.rc_dim else R.color.rc_text))
            right.gravity = Gravity.END
            line.addView(left)
            line.addView(right)
            list.addView(line)
        }
    }

    /** #263: external keyboard keys go to the laptop, not to the phone UI. */
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val d = event.device
        if (d != null && event.deviceId >= 0) {
            val src = d.sources
            val keysym = when {
                (src and InputDevice.SOURCE_KEYBOARD) != 0 -> {
                    // Keep phone text entry: keys typed in the text field stay local.
                    if (currentFocus is EditText) return super.dispatchKeyEvent(event)
                    SessionUi.keyCodeToKeysym(event.keyCode)
                }
                (src and InputDevice.SOURCE_GAMEPAD) != 0 -> SessionUi.gamepadToKeysym(event.keyCode)
                else -> null
            }
            if (keysym != null && connected && !viewOnly) {
                var mods = 0
                if (event.isShiftPressed) mods = mods or MOD_SHIFT
                if (event.isCtrlPressed) mods = mods or MOD_CTRL
                if (event.isAltPressed) mods = mods or MOD_ALT
                if (event.isMetaPressed) mods = mods or MOD_SUPER
                when (event.action) {
                    KeyEvent.ACTION_DOWN -> session.sendKey(keysym, true, mods)
                    KeyEvent.ACTION_UP -> session.sendKey(keysym, false, mods)
                }
                return true
            }
        }
        return super.dispatchKeyEvent(event)
    }

    /** #263: external mouse clicks go to the laptop, not to the touch handlers. */
    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        val d = event.device
        if (d != null && (d.sources and InputDevice.SOURCE_MOUSE) != 0 &&
            (d.sources and InputDevice.SOURCE_TOUCHSCREEN) == 0 && connected && !viewOnly
        ) {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    val nx = normX(event.x)
                    val ny = normY(event.y)
                    session.sendMouseMove(nx, ny)
                    val btn = when {
                        event.buttonState and MotionEvent.BUTTON_SECONDARY != 0 -> MOUSE_RIGHT
                        event.buttonState and MotionEvent.BUTTON_TERTIARY != 0 -> MOUSE_MIDDLE
                        else -> MOUSE_LEFT
                    }
                    mouseDownButton = btn
                    session.sendMouseButton(btn, true, nx, ny)
                }
                MotionEvent.ACTION_MOVE -> session.sendMouseMove(normX(event.x), normY(event.y))
                MotionEvent.ACTION_UP -> {
                    val nx = normX(event.x)
                    val ny = normY(event.y)
                    session.sendMouseButton(mouseDownButton, false, nx, ny)
                    mouseDownButton = MOUSE_LEFT
                }
            }
            return true
        }
        return super.dispatchTouchEvent(event)
    }

    /** #263: external mouse hover and wheel go to the laptop. */
    override fun dispatchGenericMotionEvent(event: MotionEvent): Boolean {
        val d = event.device
        if (d != null && event.deviceId >= 0 && (d.sources and InputDevice.SOURCE_MOUSE) != 0 && connected && !viewOnly) {
            when (event.action) {
                MotionEvent.ACTION_HOVER_MOVE -> {
                    session.sendMouseMove(normX(event.x), normY(event.y))
                    return true
                }
                MotionEvent.ACTION_SCROLL -> {
                    // X11 buttons 4/5 are up/down, so a positive scroll y moves the page down.
                    val vy = event.getAxisValue(MotionEvent.AXIS_VSCROLL)
                    val vx = event.getAxisValue(MotionEvent.AXIS_HSCROLL)
                    val dx = if (vx > 0.5f) 1 else if (vx < -0.5f) -1 else 0
                    val dy = if (vy > 0.5f) 1 else if (vy < -0.5f) -1 else 0
                    if (dx != 0 || dy != 0) session.sendWheel(dx, dy)
                    return true
                }
            }
        }
        return super.dispatchGenericMotionEvent(event)
    }

    private fun updatePrivateLabel() {
        privateButton?.text = getString(if (privateWanted) R.string.key_private_on else R.string.key_private_off)
    }

    /** Text state for the sound switch: On, Off or Not available (#137). */
    private fun updateAudioLabel() {
        val button = findViewById<Button>(R.id.audioButton)
        val text = if (audioState == AUDIO_STATE_UNAVAILABLE) {
            getString(R.string.panel_audio_unavailable)
        } else if (audioWanted) {
            getString(R.string.panel_audio_on)
        } else {
            getString(R.string.panel_audio_off)
        }
        button.text = text
    }

    private fun updateAutoLockLabel() {
        val state = getString(if (autoLockOnLeave) R.string.state_on else R.string.state_off)
        findViewById<Button>(R.id.panelAutoLockButton).text =
            getString(R.string.panel_autolock_state, state)
    }

    private fun updateQualityLabel() {
        updatePanelQualitySelection()
    }

    /** #193: disable actions that cannot work, with a reason in the content description. */
    private fun updateActionStates() {
        val needConn = intArrayOf(
            R.id.pasteButton, R.id.getClipboardButton, R.id.rotateCodeButton,
            R.id.powerButton, R.id.shareScreenButton, R.id.panelMuteButton,
            R.id.filesButton, R.id.reportButton,
            R.id.panelQualityLow, R.id.panelQualityMed, R.id.panelQualityHigh,
            R.id.panelFps20, R.id.panelFps30, R.id.panelFps60,
            R.id.panelResNative, R.id.panelRes1080, R.id.panelRes720,
        )
        for (id in needConn) {
            val view = findViewById<TextView>(id) ?: continue
            val label = view.contentDescription?.toString()?.substringBefore(" (")
                ?: view.text?.toString() ?: ""
            setActionEnabled(view, connected, getString(R.string.cd_needs_connection, label))
        }
        val out = findViewById<View>(R.id.panelZoomOutButton)
        val inBtn = findViewById<View>(R.id.panelZoomInButton)
        if (out != null) {
            setActionEnabled(
                out, SessionUi.zoomOutEnabled(zoom),
                getString(R.string.cd_zoom_out_off, out.contentDescription?.toString()?.substringBefore(" (") ?: ""),
            )
        }
        if (inBtn != null) {
            setActionEnabled(
                inBtn, SessionUi.zoomInEnabled(zoom),
                getString(R.string.cd_zoom_in_off, inBtn.contentDescription?.toString()?.substringBefore(" (") ?: ""),
            )
        }
        val resetOn = SessionUi.zoomResetEnabled(zoom, panX, panY)
        panelZoomText.alpha = if (resetOn) 1f else 0.5f
        panelZoomText.isEnabled = resetOn
        panelZoomText.contentDescription = if (resetOn) null
        else getString(R.string.cd_zoom_reset_off, getString(R.string.zoom_percent, (zoom * 100).roundToInt()))
    }

    /** Set the enabled state and dim the view when it is off (#193). */
    private fun setActionEnabled(view: View, on: Boolean, offReason: String) {
        if (view.getTag(R.id.action_base_alpha) == null) {
            view.setTag(R.id.action_base_alpha, view.alpha)
        }
        val baseAlpha = view.getTag(R.id.action_base_alpha) as Float
        val label = view.contentDescription?.toString()?.substringBefore(" (") ?: ""
        view.isEnabled = on
        view.alpha = if (on) baseAlpha else baseAlpha * 0.4f
        view.contentDescription = if (on) label.ifEmpty { null } else offReason
    }

    /** Link indicator in the top bar: word and shape from `summarizeConnection` (#200). */
    private fun updateLinkQuality() {
        val view = linkQuality ?: return
        if (!connected) {
            view.visibility = View.GONE
            return
        }
        val r = session.linkSummary()
        view.text = linkQualityMark(r.score)
        view.setTextColor(
            getColor(
                when (r.score) {
                    "Good" -> R.color.rc_ok
                    "Fair" -> R.color.rc_warn
                    else -> R.color.rc_danger
                },
            ),
        )
        view.visibility = View.VISIBLE
    }

    /** The stats overlay shows two short lines; the report dialog shows the full text (#177). */
    private fun shortStats(text: String): String = text.lines().take(2).joinToString("\n")

    // -- keyboard row (#59) -------------------------------------------------

    /** Build the optional row: Modifiers, F1-F12, F13-F24, Media and Copy info groups (#194). */
    private fun buildKeyRow() {
        addEditKeys()
        val modsRow = addKeyGroup(R.string.key_group_modifiers)
        val mods = listOf(
            getString(R.string.label_ctrl) to MOD_CTRL,
            getString(R.string.label_alt) to MOD_ALT,
            getString(R.string.label_shift) to MOD_SHIFT,
            getString(R.string.label_win) to MOD_SUPER,
        )
        for ((label, bit) in mods) {
            val b = makeRowButton(label, modsRow)
            b.setOnClickListener {
                activeModifiers = SessionUi.toggleModifier(activeModifiers, bit)
                updateModifierButtons()
            }
            modifierButtons.add(b to bit)
        }
        // F1..F24: one keysym range (KEY_F1 + i) covers all of them (#139).
        // Two labelled groups keep F1 and F13 apart (#194).
        val f1Row = addKeyGroup(R.string.key_group_f1_f12)
        val f2Row = addKeyGroup(R.string.key_group_f13_f24)
        for (i in 0 until 24) {
            val row = if (i < 12) f1Row else f2Row
            val b = makeRowButton(getString(R.string.f_key_label, i + 1), row)
            b.setOnClickListener { sendKeyWithModifiers(KEY_F1 + i) }
        }
        // Media keys (#139): keysyms above 0xFFFF, sent as EV_KEY_EXT.
        val mediaRow = addKeyGroup(R.string.key_group_media)
        val media = listOf(
            getString(R.string.media_play) to KEY_MEDIA_PLAY_PAUSE,
            getString(R.string.media_prev) to KEY_MEDIA_PREV,
            getString(R.string.media_next) to KEY_MEDIA_NEXT,
            getString(R.string.media_stop) to KEY_MEDIA_STOP,
            getString(R.string.media_mute) to KEY_MEDIA_MUTE,
            getString(R.string.media_vol_down) to KEY_MEDIA_VOLUME_DOWN,
            getString(R.string.media_vol_up) to KEY_MEDIA_VOLUME_UP,
        )
        for ((label, keysym) in media) {
            val b = makeRowButton(label, mediaRow)
            b.setOnClickListener { sendMediaKey(keysym) }
        }
        val infoRow = addKeyGroup(R.string.key_group_info)
        // #56: here and not in the bar below, where it would push the text field off a small phone.
        val copy = makeRowButton(getString(R.string.action_copy_info), infoRow)
        copy.setOnClickListener { copyDiagnostics() }
        updateModifierButtons()
    }

    /** Add one labelled group to the Shortcuts page key list and return its button row (#194). */
    private fun addKeyGroup(labelRes: Int): LinearLayout {
        val list = findViewById<LinearLayout>(R.id.panelKeysList)
        val label = TextView(this)
        label.setText(labelRes)
        label.setTextColor(getColor(R.color.rc_dim))
        label.setTextSize(android.util.TypedValue.COMPLEX_UNIT_PX, resources.getDimension(R.dimen.text_cap))
        label.gravity = Gravity.CENTER
        val top = resources.getDimensionPixelSize(R.dimen.space_3)
        if (list.childCount > 0) label.setPadding(0, top, 0, 0)
        list.addView(label)
        // Keys wrap into rows of four inside the vertical list.
        lastKeyRow = null
        lastKeyRowCount = 0
        return nextKeyRow()
    }

    /** The current row for key buttons; a new row starts after four keys. */
    private fun nextKeyRow(): LinearLayout {
        val row = lastKeyRow
        if (row != null && lastKeyRowCount < 4) {
            lastKeyRowCount++
            return row
        }
        val fresh = LinearLayout(this)
        fresh.orientation = LinearLayout.HORIZONTAL
        fresh.gravity = Gravity.CENTER_VERTICAL
        val lp = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        )
        lp.topMargin = resources.getDimensionPixelSize(R.dimen.space_1)
        fresh.layoutParams = lp
        findViewById<LinearLayout>(R.id.panelKeysList).addView(fresh)
        lastKeyRow = fresh
        lastKeyRowCount = 1
        return fresh
    }

    /** Make a key button and add it to the current key row. */
    private fun makeRowButton(label: String, row: LinearLayout): Button {
        val target = if (row.childCount >= 4) nextKeyRow() else row
        val b = layoutInflater.inflate(R.layout.item_key, target, false) as Button
        b.text = label
        b.contentDescription = label
        val lp = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        lp.marginEnd = resources.getDimensionPixelSize(R.dimen.space_1) / 2
        b.layoutParams = lp
        target.addView(b)
        return b
    }

    private fun updateModifierButtons() {
        for ((b, bit) in modifierButtons) {
            val on = SessionUi.modifierOn(activeModifiers, bit)
            b.setBackgroundResource(if (on) R.drawable.bg_btn_primary else R.drawable.bg_btn_key)
            b.setTextColor(getColor(if (on) R.color.rc_on_accent else R.color.rc_text))
            b.contentDescription = b.text.toString() + " " +
                getString(if (on) R.string.mod_on else R.string.mod_off)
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

    /** Send one media key as EV_KEY_EXT, then clear the sticky modifiers. */
    private fun sendMediaKey(keysym: Int) {
        val mods = activeModifiers
        session.sendKeyExt(keysym, true, mods)
        session.sendKeyExt(keysym, false, mods)
        if (activeModifiers != 0) {
            activeModifiers = 0
            updateModifierButtons()
        }
    }

    /** Power menu (#50): pick an action, confirm it, then send it. */
    private fun showPowerMenu() {
        val actions = intArrayOf(POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART)
        val labels = arrayOf(
            getString(R.string.power_lock),
            getString(R.string.power_signout),
            getString(R.string.power_sleep),
            getString(R.string.power_restart),
        )
        AlertDialog.Builder(this, R.style.HostDialog)
            .setTitle(R.string.dlg_power_title)
            .setItems(labels) { _, which ->
                val action = actions[which]
                val warning = when (action) {
                    POWER_SIGNOUT -> getString(R.string.power_warn_signout)
                    POWER_RESTART -> getString(R.string.power_warn_restart)
                    POWER_SLEEP -> getString(R.string.power_warn_sleep)
                    else -> getString(R.string.power_warn_lock)
                }
                AlertDialog.Builder(this, R.style.HostDialog)
                    .setTitle(getString(R.string.dlg_power_confirm, labels[which]))
                    .setMessage(warning)
                    .setPositiveButton(labels[which]) { _, _ ->
                        session.requestPower(action)
                        Toast.makeText(this, getString(R.string.toast_sending_action, labels[which].lowercase()), Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton(R.string.action_cancel, null)
                    .show()
            }
            .setNegativeButton(R.string.action_cancel, null)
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
                // A timeout from an earlier attempt may have queued a retry.
                // This session is live now, so drop that stale retry.
                reconnectScheduled = false
                mainHandler.removeCallbacks(reconnectRunnable)
                if (width > 0 && height > 0) {
                    videoW = width
                    videoH = height
                    fitVideo()
                }
                // Apply the chosen quality preset to the new session.
                session.setManualQuality(qualityIndex)
                // #129: keep view-only across a reconnect.
                session.viewOnly = viewOnly
                // The host leaves private mode on disconnect; restore the switch.
                if (privateWanted) session.setPrivate(true)
                // Sound is off by default on the host; restore a chosen switch.
                if (audioWanted) session.setAudio(true)
                setPill(SessionEvent.CONNECTED)
                showConnect(getString(R.string.connect_phase_waiting))
                updatePathLabel()
                updateQualityLabel()
                updateActionStates()
                showControls()
            }
        }

        override fun onHandshake() {
            mainHandler.post {
                if (!destroyed) showConnect(getString(R.string.connect_phase_handshake))
            }
        }

        override fun onApprovalPending() {
            mainHandler.post {
                if (!destroyed) showConnect(getString(R.string.connect_phase_approval))
            }
        }

        override fun onFirstFrame() {
            mainHandler.post {
                if (!destroyed) connectOverlay.visibility = View.GONE
            }
        }

        override fun onCodecFallback() {
            // PR 4: next session to this laptop lists H.264 only.
            PairingStore.saveSkipHevc(this@SessionActivity, laptopKey(), true)
        }

        override fun onStats(text: String) {
            mainHandler.post {
                if (!destroyed && connected) {
                    fullStats = text
                    statsText.text = shortStats(text)
                    updateLinkQuality()
                    updateQualityLabel()
                }
            }
        }

        override fun onClipboard(status: Int, text: String) {
            mainHandler.post {
                if (destroyed) return@post
                if (status != CLIPBOARD_STATUS_OK) {
                    Toast.makeText(
                        this@SessionActivity,
                        getString(R.string.clip_laptop_unavailable),
                        Toast.LENGTH_LONG,
                    ).show()
                    return@post
                }
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText("laptop clipboard", text))
                val note = if (text.isEmpty()) getString(R.string.clip_laptop_empty)
                else getString(R.string.clip_laptop_copied, text.length)
                Toast.makeText(this@SessionActivity, note, Toast.LENGTH_SHORT).show()
            }
        }

        override fun onClipboardAck(status: Int) {
            if (status == CLIPBOARD_STATUS_OK) return
            mainHandler.post {
                if (destroyed) return@post
                Toast.makeText(
                    this@SessionActivity,
                    getString(R.string.clip_laptop_unavailable),
                    Toast.LENGTH_LONG,
                ).show()
            }
        }

        override fun onPowerResult(action: Int, status: Int) {
            mainHandler.post {
                if (destroyed) return@post
                val name = when (action) {
                    POWER_LOCK -> getString(R.string.power_lock)
                    POWER_SIGNOUT -> getString(R.string.power_signout)
                    POWER_SLEEP -> getString(R.string.power_sleep)
                    POWER_RESTART -> getString(R.string.power_restart)
                    else -> getString(R.string.power_action_generic)
                }
                val note = when (status) {
                    POWER_OK -> getString(R.string.power_sent, name)
                    POWER_NOT_SUPPORTED -> getString(R.string.power_not_supported, name)
                    else -> getString(R.string.power_failed, name)
                }
                Toast.makeText(this@SessionActivity, note, Toast.LENGTH_LONG).show()
            }
        }

        override fun onFileState(state: FileSendState, sent: Long, total: Long, message: String) {
            mainHandler.post {
                if (!destroyed) showFileState(state, sent, total, message)
            }
        }

        override fun onAudioState(state: Int, reason: Int) {
            mainHandler.post {
                if (destroyed) return@post
                audioState = state
                if (state == AUDIO_STATE_UNAVAILABLE) {
                    audioWanted = false
                    Toast.makeText(
                        this@SessionActivity,
                        getString(R.string.toast_audio_unavailable),
                        Toast.LENGTH_LONG,
                    ).show()
                } else if (state == AUDIO_STATE_ON) {
                    audioWanted = true
                }
                updateAudioLabel()
            }
        }

        override fun onCaptureSize(width: Int, height: Int, status: Int) {
            mainHandler.post {
                if (destroyed) return@post
                if (status == CAPTURE_SIZE_OK && width > 0 && height > 0) {
                    videoW = width
                    videoH = height
                    fitVideo()
                    updatePanelResolutionSelection()
                    Toast.makeText(
                        this@SessionActivity,
                        getString(R.string.toast_capture_size_ok, width, height),
                        Toast.LENGTH_SHORT,
                    ).show()
                } else {
                    val msg = if (status == CAPTURE_SIZE_NOT_SUPPORTED) {
                        R.string.toast_capture_size_unsupported
                    } else {
                        R.string.toast_capture_size_failed
                    }
                    Toast.makeText(this@SessionActivity, msg, Toast.LENGTH_LONG).show()
                }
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
                // #136: save the monitor the host now shares with this laptop.
                if (current != monitorIndex) {
                    monitorIndex = current
                    try {
                        val key = hostId.ifBlank { "$host:$port" }
                        PairingStore.updateMonitor(this@SessionActivity, key, current)
                    } catch (_: Exception) {
                    }
                }
                if (!monitorPickerPending) {
                    Toast.makeText(
                        this@SessionActivity,
                        getString(R.string.toast_sharing_monitor, current + 1, picked?.width ?: 0, picked?.height ?: 0),
                        Toast.LENGTH_SHORT,
                    ).show()
                    return@post
                }
                monitorPickerPending = false
                val labels = monitors.map { m ->
                    getString(R.string.monitor_entry, m.index + 1, m.width, m.height) +
                        (if (m.primary) getString(R.string.monitor_main) else "") +
                        (if (m.index == current) getString(R.string.monitor_current) else "")
                }.toTypedArray()
                AlertDialog.Builder(this@SessionActivity, R.style.HostDialog)
                    .setTitle(R.string.dlg_share_screen)
                    .setItems(labels) { _, which ->
                        if (which != current) session.selectMonitor(which)
                    }
                    .setNegativeButton(R.string.action_cancel, null)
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
                AlertDialog.Builder(this@SessionActivity, R.style.HostDialog)
                    .setTitle(R.string.dlg_new_code_title)
                    .setMessage(getString(R.string.dlg_new_code_msg, newCode))
                    .setPositiveButton(R.string.action_copy) { _, _ ->
                        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                        cm?.setPrimaryClip(ClipData.newPlainText("pairing code", newCode))
                        Toast.makeText(this@SessionActivity, R.string.toast_code_copied, Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton(R.string.action_ok, null)
                    .show()
            }
        }

        override fun onCursor(x: Int, y: Int, visible: Boolean) {
            mainHandler.post {
                if (destroyed) return@post
                cursorX = x
                cursorY = y
                cursorVisible = visible
                updatePointer()
            }
        }

        override fun onError(message: String, retryable: Boolean) {
            mainHandler.post {
                if (destroyed) return@post
                connected = false
                updatePointer()
                updateActionStates()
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
        setPill(SessionEvent.STOPPED)
        showControls()
        showConnect(message, error = true)
    }

    private fun createSession(): RemoteSession =
        RemoteSession(
            host, port, code, hostId, sessionListener, relayHost, relayPort, room,
            PairingStore.phoneIdHex(this),
        ).also {
            it.preferredMonitor = monitorIndex
            // PR 4: skip HEVC for a laptop that fell back to H.264 before.
            it.skipHevc = PairingStore.loadSkipHevc(this, laptopKey())
        }

    /** Key for per-laptop settings: host id, or host:port for an old entry. */
    private fun laptopKey(): String = hostId.ifBlank { "$host:$port" }

    private fun scheduleReconnect(message: String) {
        if (destroyed || pairingRejected || reconnectScheduled) return
        reconnectScheduled = true
        val delayMs = minOf(10_000L, 1000L shl reconnectAttempt.coerceAtMost(3))
        reconnectAttempt++
        setPill(SessionEvent.RETRY)
        showControls()
        showConnect(getString(R.string.status_reconnecting))
        statsText.text = getString(R.string.status_reconnecting_in, message, delayMs / 1000.0)
        mainHandler.postDelayed(reconnectRunnable, delayMs)
    }

    /** Rebuild the socket and handshake again on the current surface. */
    private fun reconnectNow() {
        if (destroyed || pairingRejected) return
        mainHandler.removeCallbacks(reconnectRunnable)
        reconnectScheduled = false
        connected = false
        cursorVisible = false
        updatePointer()
        updateActionStates()
        try {
            session.stop()
        } catch (_: Exception) {
        }
        val surface = surfaceView.holder.surface
        if (!sessionStarted || surface == null || !surface.isValid) {
            scheduleReconnect(getString(R.string.status_screen_not_ready))
            return
        }
        try {
            session = createSession()
        } catch (e: Exception) {
            showConnect(getString(R.string.status_bad_settings, e.message.orEmpty()), error = true)
            return
        }
        setPill(SessionEvent.STARTED)
        showConnect(getString(R.string.connect_phase_finding))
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
        applyFullscreenFlags()
    }

    // #175: edge-to-edge. The video stays full screen; the controls take the
    // system bar and cutout size as padding, so no control sits under a bar.
    private fun setupSystemInsets() {
        EdgeToEdge.enable(window)
        val root = findViewById<View>(android.R.id.content)
        val targets = listOf(
            findViewById<View>(R.id.sessionTopBar) to (EDGE_TOP or EDGE_LEFT or EDGE_RIGHT),
            findViewById<View>(R.id.sideStrip) to EDGE_ALL,
            findViewById<View>(R.id.panelSheet) to EDGE_ALL,
            findViewById<View>(R.id.filesSheet) to (EDGE_BOTTOM or EDGE_LEFT or EDGE_RIGHT),
            findViewById<View>(R.id.statsText) to (EDGE_TOP or EDGE_RIGHT),
            findViewById<View>(R.id.dragMarker) to EDGE_TOP,
            findViewById<View>(R.id.connectOverlay) to EDGE_ALL,
        )
        val base = targets.map { it.first to EdgeToEdge.paddingOf(it.first) }
        root.setOnApplyWindowInsetsListener { v, insets ->
            val raw = WindowUi.overlayInsets(EdgeToEdge.insets(v), inPip)
            targets.forEachIndexed { i, (view, edges) ->
                val p = WindowUi.pad(base[i].second, raw, edges)
                view.setPadding(p.left, p.top, p.right, p.bottom)
            }
            v.onApplyWindowInsets(insets)
        }
        root.requestApplyInsets()
    }

    /** Full screen on hides the system bars; off shows them for the panel and keyboard. */
    private fun applyFullscreenFlags() {
        if (inPip) return
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = if (fullscreenOn) {
            (View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_FULLSCREEN
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY)
        } else {
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        }
    }

    private fun setFullscreenOn(on: Boolean) {
        fullscreenOn = on
        updateFullscreenLabel()
        applyFullscreenFlags()
    }

    private fun updateFullscreenLabel() {
        val state = getString(if (fullscreenOn) R.string.state_on else R.string.state_off)
        findViewById<Button>(R.id.panelFullscreenButton).text =
            getString(R.string.panel_fullscreen_state, state)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) applyFullscreenFlags()
    }

    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        if (filesOpen) {
            closeFilesSheet()
        } else if (panelOpen) {
            closePanel()
        } else if (SessionUi.enterPipOnLeave(connected, pipSupported, true) && enterPip()) {
            // #261: Back moves the live session to the small window.
        } else {
            super.onBackPressed()
        }
    }

    // -- small window (picture-in-picture, #261) -----------------------------

    /** Home or app switch: move a live session to the small window. */
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        if (SessionUi.enterPipOnLeave(connected, pipSupported, true)) enterPip()
    }

    /** Enter the small window with the desktop aspect ratio. False if the phone says no. */
    private fun enterPip(): Boolean {
        if (inPip) return true
        if (!pipSupported) {
            Toast.makeText(this, R.string.toast_pip_unavailable, Toast.LENGTH_SHORT).show()
            return false
        }
        return try {
            val params = PictureInPictureParams.Builder()
                .setAspectRatio(Rational(videoW.coerceAtLeast(1), videoH.coerceAtLeast(1)))
                .build()
            enterPictureInPictureMode(params)
        } catch (_: Exception) {
            Toast.makeText(this, R.string.toast_pip_unavailable, Toast.LENGTH_SHORT).show()
            false
        }
    }

    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean, newConfig: Configuration) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        inPip = isInPictureInPictureMode
        if (inPip) {
            // Video only in the small window: hide the panel, rail, bar and stats.
            if (typingOn) hideTyping()
            if (panelOpen) {
                panelOpen = false
                panelSheet?.visibility = View.GONE
                panelScrim?.visibility = View.GONE
            }
            if (filesOpen) {
                filesOpen = false
                filesSheet?.visibility = View.GONE
                filesScrim?.visibility = View.GONE
            }
            mainHandler.removeCallbacks(hideControlsRunnable)
            statsText.visibility = View.INVISIBLE
            sessionTopBar?.visibility = View.INVISIBLE
            sideStrip?.visibility = View.INVISIBLE
        } else if (connected) {
            // Back on the full screen: the strip and controls come back.
            if (SessionUi.stripVisible(inPip)) sideStrip?.visibility = View.VISIBLE
            showControls()
        }
    }

    // -- live typing through the phone keyboard (PR 2) ----------------------

    /** Open the phone keyboard. Committed text goes to the laptop as EV_TEXT. */
    private fun showTyping() {
        if (typingField == null) return
        typingOn = true
        typingField?.setText("")
        typingField?.requestFocus()
        // Post: the field needs focus before the keyboard can open.
        mainHandler.post {
            // INPUT_METHOD_SERVICE, not INPUT_SERVICE: INPUT_SERVICE is the
            // InputManager and the cast is a ClassCastException (crash on typing).
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
            typingField?.let { imm.showSoftInput(it, InputMethodManager.SHOW_IMPLICIT) }
        }
        sideStrip?.findViewById<View>(R.id.stripKeyboardButton)?.isSelected = true
        if (panelOpen) closePanel()
    }

    /** Close the phone keyboard and drop the hidden field focus. */
    private fun hideTyping() {
        typingOn = false
        val field = typingField ?: return
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        imm.hideSoftInputFromWindow(field.windowToken, 0)
        field.setText("")
        field.clearFocus()
        sideStrip?.findViewById<View>(R.id.stripKeyboardButton)?.isSelected = false
    }

    private fun setupTypingField() {
        val field = typingField ?: return
        field.onCommit = { text ->
            if (connected && !viewOnly) session.sendText(text)
        }
        field.onDelete = { count ->
            if (connected && !viewOnly) {
                repeat(count) {
                    session.sendKey(KEY_BACKSPACE, true)
                    session.sendKey(KEY_BACKSPACE, false)
                }
            }
        }
        field.onEnterKey = {
            if (connected && !viewOnly) {
                session.sendKey(KEY_RETURN, true)
                session.sendKey(KEY_RETURN, false)
            }
        }
        field.onBackKey = { hideTyping() }
    }

    // -- right strip and panel (#254, PR 1) ---------------------------------

    private fun setupRailAndPanel() {
        sideStrip?.findViewById<View>(R.id.stripPanelButton)?.setOnClickListener {
            if (panelOpen) closePanel() else openPanel(PanelPage.DISPLAY)
        }
        sideStrip?.findViewById<View>(R.id.stripKeyboardButton)?.setOnClickListener {
            // PR 2: live typing through the phone keyboard, no panel page.
            if (typingOn) hideTyping() else showTyping()
        }
        // PR 3: the mouse circle turns Virtual mouse on and off.
        sideStrip?.findViewById<View>(R.id.stripMouseButton)?.setOnClickListener {
            if (viewOnly) return@setOnClickListener
            touchpadMode = !touchpadMode
            dragging = false
            multiTouch = false
            padTwoTap = false
            padTwoTapDone = false
            revealPending = false
            gestureMode = MODE_NONE
            findViewById<CheckBox>(R.id.touchpadSwitch).isChecked = touchpadMode
            updateTouchpadLabel()
            updateMouseButtons()
        }
        sideStrip?.findViewById<View>(R.id.stripDesktopButton)?.setOnClickListener {
            sendCombo(SessionUi.showDesktopCombo())
        }
        sideStrip?.findViewById<View>(R.id.stripWindowsButton)?.setOnClickListener {
            sendCombo(SessionUi.expandWindowsCombo())
        }
        panelScrim?.setOnClickListener { closePanel() }
        findViewById<Button>(R.id.panelCloseButton).setOnClickListener { closePanel() }
        findViewById<Button>(R.id.panelTabDisplay).setOnClickListener {
            showPanelPage(PanelPage.DISPLAY)
        }
        findViewById<Button>(R.id.panelTabInput).setOnClickListener {
            showPanelPage(PanelPage.INPUT)
        }
        findViewById<Button>(R.id.panelTabTools).setOnClickListener {
            showPanelPage(PanelPage.TOOLS)
        }
        findViewById<Button>(R.id.panelTabShortcuts).setOnClickListener {
            showPanelPage(PanelPage.SHORTCUTS)
        }
        setupShortcuts()
        findViewById<Button>(R.id.filesButton).setOnClickListener { openFilesSheet() }
        findViewById<Button>(R.id.panelZoomOutButton).setOnClickListener {
            zoomAbout(1f / ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        findViewById<Button>(R.id.panelZoomInButton).setOnClickListener {
            zoomAbout(ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        findViewById<Button>(R.id.panelFullscreenButton).setOnClickListener {
            setFullscreenOn(!fullscreenOn)
        }
        findViewById<Button>(R.id.panelMuteButton).setOnClickListener {
            sendMediaKey(KEY_MEDIA_MUTE)
        }
        setupDisplayQuality()
        setupDisplayResolution()
        updateFullscreenLabel()
    }

    /** Capture resolution buttons on the Display page (#259). */
    private fun setupDisplayResolution() {
        val ids = intArrayOf(R.id.panelResNative, R.id.panelRes1080, R.id.panelRes720)
        val sizes = arrayOf(Pair(0, 0), Pair(1920, 1080), Pair(1280, 720))
        ids.forEachIndexed { i, id ->
            findViewById<Button>(id).setOnClickListener {
                if (connected) session.requestCaptureSize(sizes[i].first, sizes[i].second)
            }
        }
        updatePanelResolutionSelection()
    }

    private fun updatePanelResolutionSelection() {
        val ids = intArrayOf(R.id.panelResNative, R.id.panelRes1080, R.id.panelRes720)
        val selected = SessionUi.resolutionPreset(videoW, videoH)
        ids.forEachIndexed { i, id -> styleChoiceButton(findViewById<Button>(id), i == selected) }
    }

    // -- Files sheet (#138) -------------------------------------------------

    private fun setupFilesSheet() {
        filesSheet = findViewById(R.id.filesSheet)
        // #174: on a large screen the Files sheet stops at 520 dp and stays centred.
        val sheet = filesSheet
        if (sheet != null) {
            val sw = resources.configuration.screenWidthDp
            val w = WindowUi.filesWidthDp(sw)
            if (w < sw) {
                val lp = sheet.layoutParams as FrameLayout.LayoutParams
                lp.width = (w * resources.displayMetrics.density).roundToInt()
                lp.gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL
                sheet.layoutParams = lp
            }
        }
        filesScrim = findViewById(R.id.filesScrim)
        filesScrim?.setOnClickListener { closeFilesSheet() }
        findViewById<Button>(R.id.filesCloseButton).setOnClickListener { closeFilesSheet() }
        findViewById<Button>(R.id.filesSendButton).setOnClickListener { pickFile() }
    }

    private fun openFilesSheet() {
        filesOpen = true
        mainHandler.removeCallbacks(hideControlsRunnable)
        if (panelOpen) closePanel()
        filesScrim?.visibility = View.VISIBLE
        filesSheet?.visibility = View.VISIBLE
        limitFilesSheetHeight()
        if (!connected) {
            Toast.makeText(this, R.string.toast_not_connected, Toast.LENGTH_LONG).show()
        } else if (!session.fileTransferSupported()) {
            Toast.makeText(this, R.string.files_unsupported, Toast.LENGTH_LONG).show()
        }
    }

    /** Stop the sheet at 70% of the screen height. The list scrolls inside. */
    private fun limitFilesSheetHeight() {
        val sheet = filesSheet ?: return
        val max = (resources.displayMetrics.heightPixels * 0.70f).toInt()
        sheet.post {
            if (sheet.height > max) {
                sheet.layoutParams = sheet.layoutParams.also { it.height = max }
                sheet.requestLayout()
            }
        }
    }

    private fun closeFilesSheet() {
        if (!filesOpen) return
        filesOpen = false
        filesSheet?.visibility = View.GONE
        filesScrim?.visibility = View.GONE
        showControls()
    }

    private fun pickFile() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        try {
            startActivityForResult(intent, REQUEST_PICK_FILE)
        } catch (_: Exception) {
            Toast.makeText(this, R.string.files_pick_failed, Toast.LENGTH_SHORT).show()
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_PICK_FILE || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        val send = try {
            buildFileSend(uri)
        } catch (_: Exception) {
            null
        }
        if (send == null) {
            Toast.makeText(this, R.string.files_pick_failed, Toast.LENGTH_SHORT).show()
            return
        }
        filesSend = send
        filesStartNs = System.nanoTime()
        filesSpeed = 0.0
        buildFileRow(send)
        session.sendFile(send)
    }

    /** Copy the picked file into the app cache and compute its crc32.
     *  The copy gives a stable name and size while the transfer runs. */
    private fun buildFileSend(uri: android.net.Uri): FileSend? {
        val resolver = contentResolver
        var name = "file"
        resolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { c ->
                if (c.moveToFirst()) {
                    val n = c.getString(0)
                    if (!n.isNullOrBlank()) name = n
                }
            }
        name = name.substringAfterLast('/').substringAfterLast('\\')
        if (name.isEmpty() || name == "." || name == "..") name = "file"
        if (name.length > FILE_NAME_MAX) name = name.take(FILE_NAME_MAX)
        val dir = java.io.File(cacheDir, "files").apply { mkdirs() }
        val local = java.io.File(dir, name)
        val crc = java.util.zip.CRC32()
        resolver.openInputStream(uri)?.use { input ->
            local.outputStream().use { out ->
                val buf = ByteArray(1 shl 16)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    out.write(buf, 0, n)
                    crc.update(buf, 0, n)
                }
            }
        } ?: return null
        val crc32 = crc.value.toInt()
        if (local.length() > FILE_MAX_SIZE) return null
        return FileSend(local, name, crc32)
    }

    /** Build the one transfer row: name, state, 4 dp bar, speed, time left, buttons. */
    private fun buildFileRow(send: FileSend) {
        val list = findViewById<LinearLayout>(R.id.filesList)
        list.removeAllViews()
        val pad = resources.getDimensionPixelSize(R.dimen.space_3)
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_card)
            setPadding(pad, pad, pad, pad)
        }
        val nameText = TextView(this).apply {
            text = send.name
            setTextColor(getColor(R.color.rc_text))
            textSize = 14f
        }
        val stateText = TextView(this).apply {
            setTextColor(getColor(R.color.rc_dim))
            textSize = 12f
            setPadding(0, resources.getDimensionPixelSize(R.dimen.space_1), 0, 0)
        }
        val bar = android.widget.ProgressBar(
            this, null, android.R.attr.progressBarStyleHorizontal
        ).apply {
            max = 1000
            progress = 0
            progressDrawable = getDrawable(R.drawable.file_progress)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                resources.getDimensionPixelSize(R.dimen.file_progress_height),
            ).apply { topMargin = resources.getDimensionPixelSize(R.dimen.space_2) }
        }
        val detail = TextView(this).apply {
            setTextColor(getColor(R.color.rc_dim))
            textSize = 12f
            setPadding(0, resources.getDimensionPixelSize(R.dimen.space_1), 0, 0)
        }
        val buttons = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, resources.getDimensionPixelSize(R.dimen.space_2), 0, 0)
        }
        val cancel = Button(this, null, 0, R.style.ButtonSecondary).apply {
            text = getString(R.string.files_cancel)
            setOnClickListener { session.cancelFileSend() }
        }
        val retry = Button(this, null, 0, R.style.ButtonSecondary).apply {
            text = getString(R.string.files_retry)
            setOnClickListener {
                filesStartNs = System.nanoTime()
                filesSpeed = 0.0
                session.retryFileSend()
            }
        }
        buttons.addView(cancel)
        buttons.addView(retry)
        row.addView(nameText)
        row.addView(stateText)
        row.addView(bar)
        row.addView(detail)
        row.addView(buttons)
        list.addView(row)
        filesRow = row
        filesNameText = nameText
        filesStateText = stateText
        filesBar = bar
        filesDetailText = detail
        filesCancelButton = cancel
        filesRetryButton = retry
        showFileState(FileSendState.WAITING, 0L, send.file.length(), "")
    }

    /** Update the transfer row from the session callback. */
    private fun showFileState(state: FileSendState, sent: Long, total: Long, message: String) {
        val row = filesRow ?: return
        val now = System.nanoTime()
        val elapsed = (now - filesStartNs) / 1e9
        if (state == FileSendState.SENDING && sent > 0 && elapsed > 0.2) {
            filesSpeed = sent / elapsed
        }
        filesStateText?.text = if (message.isNotEmpty()) message else FileTransfer.stateLabel(state)
        filesBar?.progress = FileTransfer.barProgress(sent, total)
        filesBar?.visibility = if (FileTransfer.isActive(state)) View.VISIBLE else View.GONE
        val parts = ArrayList<String>()
        parts.add(FileTransfer.formatSize(total))
        if (state == FileSendState.SENDING) {
            parts.add(FileTransfer.percent(sent, total).toString() + "%")
            parts.add(FileTransfer.formatSpeed(filesSpeed))
            val left = FileTransfer.formatTimeLeft(FileTransfer.secondsLeft(total - sent, filesSpeed))
            if (left.isNotEmpty()) parts.add(left + " left")
        }
        filesDetailText?.text = parts.joinToString("  ·  ")
        filesDetailText?.visibility = if (parts.isEmpty()) View.GONE else View.VISIBLE
        filesCancelButton?.visibility = if (FileTransfer.isActive(state)) View.VISIBLE else View.GONE
        filesRetryButton?.visibility = if (FileTransfer.canRetry(state)) View.VISIBLE else View.GONE
        row.visibility = if (state == FileSendState.IDLE) View.GONE else View.VISIBLE
        if (!FileTransfer.isActive(state)) filesSpeed = 0.0
    }

    /** Build the Windows shortcuts grid once from ShortcutAction (#256). */
    private fun setupShortcuts() {
        populateShortcuts(findViewById(R.id.panelShortcutsList))
    }

    private fun populateShortcuts(list: LinearLayout) {
        for (action in ShortcutAction.values()) {
            val label = getString(shortcutLabel(action))
            val button = layoutInflater.inflate(R.layout.item_key, list, false) as Button
            button.text = label
            button.contentDescription = label
            val lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
            lp.bottomMargin = resources.getDimensionPixelSize(R.dimen.space_1)
            button.layoutParams = lp
            button.setOnClickListener { sendCombo(KeyCombo(action.keysym, action.modifiers)) }
            list.addView(button)
        }
    }

    /** Esc, Tab, Backspace, Enter and Space keys at the top of the Shortcuts keys (PR 1). */
    private fun addEditKeys() {
        val row = addKeyGroup(R.string.key_group_edit)
        val keys = listOf(
            getString(R.string.action_esc) to KEY_ESCAPE,
            getString(R.string.action_tab) to KEY_TAB,
            getString(R.string.action_bksp) to KEY_BACKSPACE,
            getString(R.string.action_enter) to KEY_RETURN,
            getString(R.string.kb_space) to 0x20,
        )
        for ((label, keysym) in keys) {
            val b = makeRowButton(label, row)
            b.setOnClickListener { sendKeyWithModifiers(keysym) }
        }
    }

    private fun shortcutLabel(action: ShortcutAction): Int = when (action) {
        ShortcutAction.COPY -> R.string.shortcut_copy
        ShortcutAction.PASTE -> R.string.shortcut_paste
        ShortcutAction.CUT -> R.string.shortcut_cut
        ShortcutAction.SELECT_ALL -> R.string.shortcut_select_all
        ShortcutAction.UNDO -> R.string.shortcut_undo
        ShortcutAction.SAVE -> R.string.shortcut_save
        ShortcutAction.START -> R.string.shortcut_start
        ShortcutAction.DESKTOP -> R.string.shortcut_desktop
        ShortcutAction.SWITCH_WINDOWS -> R.string.shortcut_switch_windows
        ShortcutAction.LOCK_SCREEN -> R.string.shortcut_lock
        ShortcutAction.CLOSE_WINDOW -> R.string.shortcut_close_window
        ShortcutAction.SCREEN_SNIP -> R.string.shortcut_screen_snip
        ShortcutAction.ESCAPE -> R.string.shortcut_escape
    }

    /** Quality preset buttons and frame rate buttons on the Display page (#255). */
    private fun setupDisplayQuality() {
        val presetIds = intArrayOf(
            R.id.panelQualityLow, R.id.panelQualityMed, R.id.panelQualityHigh
        )
        presetIds.forEachIndexed { index, id ->
            findViewById<Button>(id).setOnClickListener { setQualityPreset(index) }
        }
        val fpsIds = intArrayOf(R.id.panelFps20, R.id.panelFps30, R.id.panelFps60)
        fpsIds.forEachIndexed { index, id ->
            findViewById<Button>(id).setOnClickListener {
                if (index in QUALITY_STEPS.indices) setQualityPreset(index)
            }
        }
    }

    private fun setQualityPreset(index: Int) {
        qualityIndex = index.coerceIn(0, QUALITY_NAMES.lastIndex)
        PairingStore.saveQualityIndex(this, qualityIndex)
        updateQualityLabel()
        if (connected) session.setManualQuality(qualityIndex)
    }

    private fun updatePanelQualitySelection() {
        val presetIds = intArrayOf(
            R.id.panelQualityLow, R.id.panelQualityMed, R.id.panelQualityHigh
        )
        for (i in presetIds.indices) {
            styleChoiceButton(findViewById(presetIds[i]), i == qualityIndex)
        }
        val fpsIds = intArrayOf(R.id.panelFps20, R.id.panelFps30, R.id.panelFps60)
        for (i in fpsIds.indices) {
            val on = i < QUALITY_STEPS.size &&
                QUALITY_STEPS[i].fps == QUALITY_STEPS[qualityIndex.coerceIn(0, QUALITY_STEPS.lastIndex)].fps
            styleChoiceButton(findViewById(fpsIds[i]), on)
        }
        updatePanelResolutionSelection()
    }

    private fun styleChoiceButton(button: Button, on: Boolean) {
        button.setBackgroundResource(if (on) R.drawable.bg_btn_primary else R.drawable.bg_btn_key)
        button.setTextColor(getColor(if (on) R.color.rc_on_accent else R.color.rc_text))
        button.isSelected = on
    }

    private fun openPanel(page: PanelPage) {
        if (typingOn) hideTyping()
        panelOpen = true
        mainHandler.removeCallbacks(hideControlsRunnable)
        panelScrim?.visibility = View.VISIBLE
        panelSheet?.visibility = View.VISIBLE
        showPanelPage(page)
    }

    private fun closePanel() {
        if (!panelOpen) return
        panelOpen = false
        panelSheet?.visibility = View.GONE
        panelScrim?.visibility = View.GONE
        showControls()
    }

    private fun showPanelPage(page: PanelPage) {
        val pages = mapOf(
            PanelPage.DISPLAY to R.id.panelPageDisplay,
            PanelPage.INPUT to R.id.panelPageInput,
            PanelPage.TOOLS to R.id.panelPageTools,
            PanelPage.SHORTCUTS to R.id.panelPageShortcuts,
        )
        for ((item, id) in pages) {
            findViewById<View>(id).visibility = if (item == page) View.VISIBLE else View.GONE
        }
        val tabs = mapOf(
            PanelPage.DISPLAY to R.id.panelTabDisplay,
            PanelPage.INPUT to R.id.panelTabInput,
            PanelPage.TOOLS to R.id.panelTabTools,
            PanelPage.SHORTCUTS to R.id.panelTabShortcuts,
        )
        for ((item, id) in tabs) {
            val tab = findViewById<Button>(id)
            val on = item == page
            tab.setBackgroundResource(if (on) R.drawable.bg_btn_primary else R.drawable.bg_btn_key)
            tab.setTextColor(getColor(if (on) R.color.rc_on_accent else R.color.rc_text))
            tab.isSelected = on
        }
    }

    private fun sendCombo(combo: KeyCombo) {
        if (!sessionStarted) return
        session.sendKey(combo.keysym, true, combo.modifiers)
        session.sendKey(combo.keysym, false, combo.modifiers)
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

    /** D8 edge-pan pointer area: the pad tip stays on screen, left of the right
     *  strip and above the bottom, with room for the whole mouse pad. */
    private fun edgePanArea(): SessionUi.PointerArea {
        val cw = videoContainer.width.toFloat()
        val ch = videoContainer.height.toFloat()
        val pointer = resources.getDimension(R.dimen.pointer_size)
        // Pad with the arrow at its left corner (mouse_shape_total_w).
        val shapeW = resources.getDimension(R.dimen.mouse_shape_total_w)
        val shapeH = resources.getDimension(R.dimen.mouse_shape_h)
        val margin = resources.getDimension(R.dimen.space_2)
        val stripLeft = sideStrip?.let { v ->
            val loc = IntArray(2)
            v.getLocationInWindow(loc)
            if (v.width > 0) loc[0].toFloat() else cw
        } ?: cw
        // The pad is the pointer: its top-left is the tip. Keep the whole pad
        // left of the strip and above the bottom.
        val right = (stripLeft - shapeW - margin).coerceAtLeast(pointer)
        val bottom = (ch - shapeH - margin).coerceAtLeast(pointer)
        return SessionUi.PointerArea(0f, 0f, right.coerceAtMost(cw), bottom.coerceAtMost(ch))
    }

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
        // Reuse the layout params when the size is unchanged: a new object on
        // every upload would run a full layout pass for nothing.
        val cur = surfaceView.layoutParams as? FrameLayout.LayoutParams
        val sameSize = cur != null && cur.width == w && cur.height == h
        if (!sameSize || cur!!.leftMargin != left || cur.topMargin != top) {
            val lp = if (sameSize) cur!! else FrameLayout.LayoutParams(w, h).also {
                it.gravity = Gravity.TOP or Gravity.START
            }
            lp.leftMargin = left
            lp.topMargin = top
            surfaceView.layoutParams = lp
        }
        updatePointer()
        updateMouseShape()
        // CountUp for the zoom percent, the only motion on the session screen.
        val pct = (zoom * 100).roundToInt()
        UiMotion.countUp(panelZoomText, zoomShown, pct, { p -> getString(R.string.zoom_percent, p) })
        zoomShown = pct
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
        updateActionStates()
    }

    /** Place the cursor arrow: at the finger pointer in Virtual mouse mode, else at the last T_CURSOR echo (#262, D3). */
    private fun updatePointer() {
        if (touchpadMode) {
            // Virtual mouse: the pad is the pointer, and it draws the arrow at
            // its tip. The separate cursor arrow is not used.
            pointerCursor.visibility = View.GONE
            updateMouseShape()
            return
        }
        if (!SessionUi.pointerShown(connected, cursorVisible)) {
            pointerCursor.visibility = View.GONE
            updateMouseShape()
            return
        }
        val size = resources.getDimension(R.dimen.pointer_size)
        val left = videoLeft().roundToInt().toFloat()
        val top = videoTop().roundToInt().toFloat()
        val w = (baseFitW * zoom).roundToInt().coerceAtLeast(1).toFloat()
        val h = (baseFitH * zoom).roundToInt().coerceAtLeast(1).toFloat()
        val (x, y) = SessionUi.pointerPosition(cursorX, cursorY, left, top, w, h, size)
        val lp = pointerCursor.layoutParams as FrameLayout.LayoutParams
        lp.leftMargin = x.roundToInt()
        lp.topMargin = y.roundToInt()
        pointerCursor.layoutParams = lp
        pointerCursor.visibility = View.VISIBLE
        updateMouseShape()
    }

    private fun zoomAbout(factor: Float, focusX: Float, focusY: Float) {
        zoomTo(zoom * factor, focusX, focusY)
    }

    // -- touch ---------------------------------------------------------------

    private fun normX(x: Float): Int = SessionUi.screenNorm(x, 0f, surfaceView.width.toFloat())

    private fun normY(y: Float): Int = SessionUi.screenNorm(y, 0f, surfaceView.height.toFloat())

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

    private fun pointerAvgX(event: MotionEvent): Float {
        var x = 0f
        for (i in 0 until event.pointerCount) x += event.getX(i)
        return x / event.pointerCount
    }

    private fun pointerAvgY(event: MotionEvent): Float {
        var y = 0f
        for (i in 0 until event.pointerCount) y += event.getY(i)
        return y / event.pointerCount
    }

    private fun handleTouch(event: MotionEvent) {
        // #261: the small window shows video only, so touch does nothing.
        if (inPip) return
        if (!sessionStarted) return
        // #184: a new touch on the desktop closes the phone keyboard.
        if (SessionUi.hideTypingOnTouch(typingOn, event.actionMasked)) hideTyping()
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
        // #262 D1: touchpad mode sends relative mouse moves and handles the
        // edge reveal itself, so it runs before the direct touch reveal.
        if (touchpadMode) {
            handleTouchpad(event)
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
                if (sessionTopBar?.visibility != View.VISIBLE && event.y >= surfaceView.height - REVEAL_EDGE_PX) {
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
                wheelAccumX = 0f
                wheelAccumY = 0f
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
                if (event.pointerCount >= 3) {
                    // #262 D5: three fingers scroll vertically at any zoom.
                    lastWheelY = pointerAvgY(event)
                    wheelAccumY = 0f
                    gestureMode = MODE_THREE_SCROLL
                } else if (event.pointerCount >= 2) {
                    startDist = pointerDistance(event).coerceAtLeast(1f)
                    startMidX = pointerMidX(event)
                    startMidY = pointerMidY(event)
                    startAvgX = pointerAvgX(event)
                    startAvgY = pointerAvgY(event)
                    lastWheelX = startAvgX
                    lastWheelY = startAvgY
                    wheelAccumX = 0f
                    wheelAccumY = 0f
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

    /** #262 D1: relative pointer touchpad. Tap = left, two-finger tap = right,
     *  hold then drag = left drag, two-finger vertical drag = wheel. */
    private fun handleTouchpad(event: MotionEvent) {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = event.x
                downY = event.y
                lastX = event.x
                lastY = event.y
                downTime = event.eventTime
                movedDist = 0f
                dragging = false
                multiTouch = false
                padTwoTap = false
                padTwoTapDone = false
                gestureMode = MODE_NONE
                wheelAccumX = 0f
                wheelAccumY = 0f
                revealPending = sessionTopBar?.visibility != View.VISIBLE &&
                    event.y >= surfaceView.height - REVEAL_EDGE_PX
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                if (dragging) {
                    session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                    dragging = false
                }
                revealPending = false
                stopEdgePan()
                // A third finger is no longer a two-finger tap.
                if (event.pointerCount > 2) padTwoTap = false
                multiTouch = true
                if (event.pointerCount >= 2) {
                    startDist = pointerDistance(event).coerceAtLeast(1f)
                    startMidX = pointerMidX(event)
                    startMidY = pointerMidY(event)
                    startAvgX = pointerAvgX(event)
                    startAvgY = pointerAvgY(event)
                    lastWheelX = startAvgX
                    lastWheelY = startAvgY
                    wheelAccumX = 0f
                    wheelAccumY = 0f
                    startZoom = zoom
                    startPanX = panX
                    startPanY = panY
                    startViewLeft = videoLeft()
                    startViewTop = videoTop()
                    startViewW = (baseFitW * zoom).coerceAtLeast(1f)
                    startViewH = (baseFitH * zoom).coerceAtLeast(1f)
                    gestureMode = MODE_UNDECIDED
                    padTwoTap = true
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (multiTouch || event.pointerCount >= 2) {
                    padTwoTap = false
                    if (event.pointerCount >= 2) handleTwoFingerMove(event)
                } else {
                    val dx = event.x - lastX
                    val dy = event.y - lastY
                    lastX = event.x
                    lastY = event.y
                    movedDist += hypot(dx, dy)
                    if (revealPending) {
                        if (downY - event.y > REVEAL_DISTANCE_PX) {
                            revealPending = false
                            showControls()
                        }
                        return
                    }
                    if (!dragging && movedDist > touchSlop) {
                        if (event.eventTime - downTime >= PAD_DRAG_HOLD_MS) {
                            dragging = true
                            session.sendMouseButton(MOUSE_LEFT, true, padX, padY)
                        }
                    }
                    val moved = SessionUi.padMoveWithEdgePan(
                        padX, padY, dx, dy,
                        videoContainer.width.toFloat(), videoContainer.height.toFloat(),
                        (baseFitW * zoom).coerceAtLeast(1f), (baseFitH * zoom).coerceAtLeast(1f),
                        panX, panY, edgePanArea(),
                    )
                    padX = moved.x
                    padY = moved.y
                    if (moved.panX != panX || moved.panY != panY) {
                        panX = moved.panX
                        panY = moved.panY
                        updateVideoLayout()
                    }
                    session.sendMouseMove(padX, padY)
                    updatePointer()
                    // Edge repeat: finger inside an edge band of the view.
                    val cw = videoContainer.width.toFloat()
                    val ch = videoContainer.height.toFloat()
                    val fx = event.x + videoLeft()
                    val fy = event.y + videoTop()
                    val band = touchSlop
                    edgeDirX = when {
                        event.x >= 0f && fx <= band -> -1
                        event.x < surfaceView.width && fx >= cw - band -> 1
                        else -> 0
                    }
                    edgeDirY = when {
                        event.y >= 0f && fy <= band -> -1
                        event.y < surfaceView.height && fy >= ch - band -> 1
                        else -> 0
                    }
                    mainHandler.removeCallbacks(edgePanRunnable)
                    if (edgeDirX != 0 || edgeDirY != 0) {
                        mainHandler.postDelayed(edgePanRunnable, SessionUi.EDGE_PAN_REPEAT_MS)
                    }
                }
            }
            MotionEvent.ACTION_POINTER_UP -> {
                // Wait for the last finger up before a right click.
                if (padTwoTap && gestureMode == MODE_UNDECIDED && !dragging) {
                    padTwoTapDone = true
                }
                padTwoTap = false
                gestureMode = MODE_NONE
            }
            MotionEvent.ACTION_UP -> {
                stopEdgePan()
                if (revealPending) {
                    revealPending = false
                    if (movedDist < touchSlop) {
                        session.sendMouseButton(MOUSE_LEFT, true, padX, padY)
                        session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                    }
                } else if (multiTouch && padTwoTapDone && !dragging) {
                    // Two-finger tap, last finger up: right click at the pointer.
                    session.sendMouseButton(MOUSE_RIGHT, true, padX, padY)
                    session.sendMouseButton(MOUSE_RIGHT, false, padX, padY)
                } else if (!multiTouch && dragging) {
                    session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                } else if (!multiTouch && !dragging) {
                    session.sendMouseButton(MOUSE_LEFT, true, padX, padY)
                    session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                }
                dragging = false
                multiTouch = false
                padTwoTap = false
                padTwoTapDone = false
                gestureMode = MODE_NONE
            }
            MotionEvent.ACTION_CANCEL -> {
                stopEdgePan()
                if (dragging) {
                    session.sendMouseButton(MOUSE_LEFT, false, padX, padY)
                }
                dragging = false
                multiTouch = false
                padTwoTap = false
                padTwoTapDone = false
                gestureMode = MODE_NONE
            }
        }
    }

    private fun stopEdgePan() {
        edgeDirX = 0
        edgeDirY = 0
        mainHandler.removeCallbacks(edgePanRunnable)
    }

    private fun handleTwoFingerMove(event: MotionEvent) {
        if (gestureMode == MODE_THREE_SCROLL) {
            // #262 D5: three-finger vertical drag sends wheel steps at any zoom.
            val y = pointerAvgY(event)
            val (stepsY, remY) = SessionUi.wheelSteps(y - lastWheelY, wheelAccumY)
            lastWheelY = y
            wheelAccumY = remY
            if (stepsY != 0) session.sendWheel(0, stepsY)
            return
        }
        val dist = pointerDistance(event).coerceAtLeast(1f)
        val midX = pointerMidX(event)
        val midY = pointerMidY(event)
        if (gestureMode == MODE_UNDECIDED) {
            val ratio = dist / startDist
            // 15% finger-distance change = pinch; smaller changes with both
            // fingers moving together = scroll (100%) or pan (zoomed).
            if (abs(ratio - 1f) > 0.15f) {
                gestureMode = MODE_PINCH
            } else if (abs(midY - startMidY) > touchSlop || abs(midX - startMidX) > touchSlop) {
                gestureMode = if (SessionUi.twoFingerPans(zoom)) MODE_PAN else MODE_SCROLL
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
                // #262 D4: both axes, dx is horizontal scroll.
                val x = pointerAvgX(event)
                val y = pointerAvgY(event)
                val (stepsX, remX) = SessionUi.wheelSteps(x - lastWheelX, wheelAccumX)
                lastWheelX = x
                wheelAccumX = remX
                val (stepsY, remY) = SessionUi.wheelSteps(y - lastWheelY, wheelAccumY)
                lastWheelY = y
                wheelAccumY = remY
                if (stepsX != 0 || stepsY != 0) session.sendWheel(stepsX, stepsY)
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

    override fun onResume() {
        super.onResume()
        val im = getSystemService(Context.INPUT_SERVICE) as android.hardware.input.InputManager
        im.registerInputDeviceListener(inputDeviceListener, mainHandler)
        refreshExternalDevices()
    }

    override fun onPause() {
        val im = getSystemService(Context.INPUT_SERVICE) as android.hardware.input.InputManager
        im.unregisterInputDeviceListener(inputDeviceListener)
        super.onPause()
    }

    override fun onDestroy() {
        super.onDestroy()
        destroyed = true
        stopEdgePan()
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
            val lockAction = SessionUi.lockActionOnClose(autoLockOnLeave, connected)
            if (lockAction != null) {
                session.sendPowerBeforeClose(lockAction)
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
