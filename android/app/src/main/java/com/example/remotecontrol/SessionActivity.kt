package com.example.remotecontrol

import android.app.Activity
import android.content.Context
import android.content.Intent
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
import android.widget.TextView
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
    private lateinit var statsText: TextView
    private lateinit var textInput: EditText
    private lateinit var zoomText: TextView
    private lateinit var session: RemoteSession
    private var qualityButton: Button? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    // Connection details (kept for reconnects)
    private var host = ""
    private var port = 47800
    private var code = ""
    private var hostId = ""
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
        private val QUALITY_NAMES = arrayOf("Low", "Med", "High")
        // Divisors of the host's 60 Hz video timer, so each preset is really
        // delivered: 60/3 = 20, 60/2 = 30, 60/1 = 60. A 45 fps target would
        // land on every second tick (30 fps).
        private val QUALITY_FPS = intArrayOf(20, 30, 60)
        private val QUALITY_BITRATE = intArrayOf(1_500_000, 2_500_000, 4_000_000)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Block screenshots and screen recording of the remote desktop.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        setContentView(R.layout.activity_session)
        enterFullscreen()

        videoContainer = findViewById(R.id.videoContainer)
        surfaceView = findViewById(R.id.surfaceView)
        controls = findViewById(R.id.controls)
        statsText = findViewById(R.id.statsText)
        textInput = findViewById(R.id.textInput)
        zoomText = findViewById(R.id.zoomText)

        host = intent.getStringExtra("host") ?: ""
        port = intent.getIntExtra("port", 47800)
        code = intent.getStringExtra("code") ?: ""
        hostId = intent.getStringExtra("host_id") ?: ""

        // Keep the video centred and letterboxed to the desktop aspect ratio.
        videoContainer.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> fitVideo() }

        try {
            session = createSession()
        } catch (e: Exception) {
            statsText.text = "Bad connection settings: ${e.message}"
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
        findViewById<Button>(R.id.escButton).setOnClickListener {
            session.sendKey(KEY_ESCAPE, true); session.sendKey(KEY_ESCAPE, false)
        }
        findViewById<Button>(R.id.tabButton).setOnClickListener {
            session.sendKey(KEY_TAB, true); session.sendKey(KEY_TAB, false)
        }
        findViewById<Button>(R.id.enterButton).setOnClickListener {
            session.sendKey(KEY_RETURN, true); session.sendKey(KEY_RETURN, false)
        }
        findViewById<Button>(R.id.backButton).setOnClickListener {
            session.sendKey(KEY_BACKSPACE, true); session.sendKey(KEY_BACKSPACE, false)
        }
        findViewById<Button>(R.id.zoomOutButton).setOnClickListener {
            zoomAbout(1f / ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        findViewById<Button>(R.id.zoomInButton).setOnClickListener {
            zoomAbout(ZOOM_STEP, videoContainer.width / 2f, videoContainer.height / 2f)
        }
        zoomText.setOnClickListener {
            zoom = 1f
            panX = 0f
            panY = 0f
            updateVideoLayout()
        }
        qualityButton = findViewById(R.id.qualityButton)
        qualityButton?.setOnClickListener {
            qualityIndex = (qualityIndex + 1) % QUALITY_NAMES.size
            updateQualityLabel()
            if (connected) session.sendQuality(QUALITY_FPS[qualityIndex], QUALITY_BITRATE[qualityIndex])
        }
        updateQualityLabel()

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

    private fun updateQualityLabel() {
        qualityButton?.text = "Q:" + QUALITY_NAMES[qualityIndex]
    }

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
                session.sendQuality(QUALITY_FPS[qualityIndex], QUALITY_BITRATE[qualityIndex])
                statsText.text = "Connected ${width}x${height}@$fps  handshake %.1f ms".format(handshakeMs)
                showControls()
            }
        }

        override fun onStats(text: String) {
            mainHandler.post {
                if (!destroyed && connected) statsText.text = text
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

    private fun createSession(): RemoteSession = RemoteSession(host, port, code, hostId, sessionListener)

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
            scheduleReconnect("screen not ready")
            return
        }
        try {
            session = createSession()
        } catch (e: Exception) {
            statsText.text = "Bad connection settings: ${e.message}"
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
                    if (!dragging && movedDist > touchSlop) {
                        // Pressed and moved: start a left-button drag at the down point.
                        dragging = true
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
                if (!multiTouch && !dragging) {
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
                if (dragging) {
                    session.sendMouseButton(MOUSE_LEFT, false, normX(lastX), normY(lastY))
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
        if (::session.isInitialized) session.stop()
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
