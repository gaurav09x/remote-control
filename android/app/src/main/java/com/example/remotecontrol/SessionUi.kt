package com.example.remotecontrol

import kotlin.math.abs

/** Connection state shown in the session top bar. */
enum class SessionPill { CONNECTING, CONNECTED, RECONNECTING, OFFLINE }

/** Sound switch state shown in the session panel (#137). */
enum class AudioPanelState { OFF, ON, UNAVAILABLE }

/** Session events that change the top bar pill. */
enum class SessionEvent { STARTED, CONNECTED, RETRY, STOPPED }

/** Pages in the session panel (PR 1: Security merged into Tools, Keyboard removed). */
enum class PanelPage { DISPLAY, INPUT, TOOLS, SHORTCUTS }

/** Windows shortcuts sent from the shortcuts page (#256). */
enum class ShortcutAction(val keysym: Int, val modifiers: Int) {
    COPY(KEY_C, MOD_CTRL),
    PASTE(KEY_V, MOD_CTRL),
    CUT(KEY_X, MOD_CTRL),
    SELECT_ALL(KEY_A, MOD_CTRL),
    UNDO(KEY_Z, MOD_CTRL),
    SAVE(KEY_S, MOD_CTRL),
    START(KEY_SUPER_L, 0),
    DESKTOP(KEY_D, MOD_SUPER),
    SWITCH_WINDOWS(KEY_TAB, MOD_ALT),
    LOCK_SCREEN(KEY_L, MOD_SUPER),
    CLOSE_WINDOW(KEY_F4, MOD_ALT),
    SCREEN_SNIP(KEY_S, MOD_SUPER or MOD_SHIFT),
    ESCAPE(KEY_ESCAPE, 0),
}

/** One key and the modifiers held around it. */
data class KeyCombo(val keysym: Int, val modifiers: Int)

/** Device kinds shown in the Input page device card (#263). */
enum class DeviceKind { GAMEPAD, KEYBOARD, MOUSE, MICROPHONE }

/** Pure session screen helpers. No Android framework, so JVM tests cover them. */
object SessionUi {
    fun pillFor(event: SessionEvent): SessionPill = when (event) {
        SessionEvent.STARTED -> SessionPill.CONNECTING
        SessionEvent.CONNECTED -> SessionPill.CONNECTED
        SessionEvent.RETRY -> SessionPill.RECONNECTING
        SessionEvent.STOPPED -> SessionPill.OFFLINE
    }

    /** Sticky modifier state after a tap on a modifier key. */
    fun toggleModifier(current: Int, bit: Int): Int = current xor bit

    /** True when a modifier bit is on. */
    fun modifierOn(current: Int, bit: Int): Boolean = (current and bit) != 0

    /** Win+D: show the laptop desktop. */
    fun showDesktopCombo(): KeyCombo = KeyCombo(KEY_D, MOD_SUPER)

    /** Alt+Tab: switch windows on the laptop. */
    fun switchWindowsCombo(): KeyCombo = KeyCombo(KEY_TAB, MOD_ALT)

    /** Win+Tab: expand all windows (Task View) on the laptop (PR 1). */
    fun expandWindowsCombo(): KeyCombo = KeyCombo(KEY_TAB, MOD_SUPER)

    /** True when the right strip shows: in the session only, not in PiP (PR 1). */
    fun stripVisible(inPip: Boolean): Boolean = !inPip

    /** True when the black bars act as touch area: tablet mode on and input allowed (#262 D6). */
    fun tabletTouchActive(on: Boolean, viewOnly: Boolean): Boolean = on && inputAllowed(viewOnly)

    /** Normalized laptop coordinate (0..65535) from one screen axis point.
     *  [origin] and [size] give the video rect in screen pixels. A point in the
     *  black bar clamps to the nearest laptop edge (#262 D6). */
    fun screenNorm(pos: Float, origin: Float, size: Float): Int =
        if (size <= 0f) 0 else (((pos - origin) / size) * 65535f).toInt().coerceIn(0, 65535)

    /** True when the phone may send input: touch, mouse, wheel and keys (#129). */
    fun inputAllowed(viewOnly: Boolean): Boolean = !viewOnly

    /** True when the floating mouse shape shows: Virtual mouse on and input allowed (PR 3). */
    fun mouseShapeShown(virtualMouse: Boolean, viewOnly: Boolean): Boolean =
        virtualMouse && inputAllowed(viewOnly)

    /**
     * Rows for the Input device card (#263). [keyboard], [mouse] and
     * [gamepad] hold the connected device name, or null when there is none.
     * Missing devices stay out. The microphone row shows only `None` until
     * the audio work is done.
     */
    fun deviceRows(keyboard: String?, mouse: String?, gamepad: String?): List<Pair<DeviceKind, String?>> {
        val rows = ArrayList<Pair<DeviceKind, String?>>()
        if (!gamepad.isNullOrBlank()) rows.add(DeviceKind.GAMEPAD to gamepad)
        if (!keyboard.isNullOrBlank()) rows.add(DeviceKind.KEYBOARD to keyboard)
        if (!mouse.isNullOrBlank()) rows.add(DeviceKind.MOUSE to mouse)
        rows.add(DeviceKind.MICROPHONE to null)
        return rows
    }

    /**
     * X11 keysym for an Android key code from an external keyboard (#263).
     * Null when the key has no mapping. Codes match android.view.KeyEvent.
     */
    fun keyCodeToKeysym(code: Int): Int? = when (code) {
        in 29..54 -> 'a'.code + (code - 29)
        in 7..16 -> '0'.code + (code - 7)
        62 -> 0x20
        61 -> KEY_TAB
        66 -> KEY_RETURN
        67 -> KEY_BACKSPACE
        111 -> KEY_ESCAPE
        19 -> KEY_UP
        20 -> KEY_DOWN
        21 -> KEY_LEFT
        22 -> KEY_RIGHT
        in 131..142 -> KEY_F1 + (code - 131)
        else -> null
    }

    /** X11 keysym for a gamepad button code (#263). Null when unmapped. */
    fun gamepadToKeysym(button: Int): Int? = when (button) {
        96 -> KEY_RETURN      // A
        97 -> KEY_ESCAPE      // B
        98 -> KEY_BACKSPACE   // C
        99 -> 0x20            // X: space
        100 -> KEY_TAB        // Y
        102 -> KEY_LEFT       // L1
        103 -> KEY_RIGHT      // R1
        108 -> KEY_RETURN     // Start
        19 -> KEY_UP
        20 -> KEY_DOWN
        21 -> KEY_LEFT
        22 -> KEY_RIGHT
        else -> null
    }

    /** True when the idle timer may pause the host video stream (#129).
     *  In view-only mode no input arrives, so the timer would stop the video. */
    fun idleDue(viewOnly: Boolean, idle: Boolean, lastInputNs: Long, nowNs: Long, idleAfterNs: Long): Boolean =
        !viewOnly && !idle && lastInputNs > 0 && nowNs - lastInputNs > idleAfterNs

    /** Touchpad mode (#262, D1): fixed gain for one-finger relative moves. */
    const val TOUCHPAD_GAIN = 1.5f

    /** Wheel step size in screen pixels: one notch per 24 px. */
    const val WHEEL_STEP_PX = 24f

    /**
     * Touchpad move: add a finger move (in screen pixels) to the pointer
     * position (normalized 0..65535) and clamp it to the screen.
     */
    fun touchpadMove(
        x: Int,
        y: Int,
        dxPx: Float,
        dyPx: Float,
        width: Float,
        height: Float,
        gain: Float = TOUCHPAD_GAIN,
    ): Pair<Int, Int> {
        if (width <= 0f || height <= 0f) return x to y
        val nx = (x + (dxPx / width) * 65535f * gain).toInt().coerceIn(0, 65535)
        val ny = (y + (dyPx / height) * 65535f * gain).toInt().coerceIn(0, 65535)
        return nx to ny
    }

    /** Cursor and view pan after a touchpad move with the edge-pan rule. */
    data class PadMove(val x: Int, val y: Int, val panX: Float, val panY: Float)

    /** Screen rect (container pixels) where the pad tip (pointer tip) may sit during edge pan. */
    data class PointerArea(val left: Float, val top: Float, val right: Float, val bottom: Float)

    /** Repeat interval while the finger stays on the touchpad edge (ms). */
    const val EDGE_PAN_REPEAT_MS = 50L

    /** Cursor step for one edge-pan repeat, in view pixels. */
    const val EDGE_PAN_STEP_PX = 8f

    /**
     * Move with edge-pan (D8, StarDesk reference). The pad and the pointer are
     * one object: the pad tip is the pointer tip, drawn at `base + pan +
     * cursor` on each axis, where `base = (view - content) / 2` and
     * `cursor = n / 65535 * content`. [dxPx]/[dyPx] move that tip on screen: the
     * pad drag uses gain 1 (the tip stays under the finger), the touchpad uses
     * [TOUCHPAD_GAIN].
     * The tip stays inside [area]. When a move would take it out of [area], the
     * pan absorbs the excess: the video slides under the pad until the laptop
     * edge (65535) reaches the area edge. There is no other pan limit, so the
     * view slides at fit too, and black shows beyond the laptop edge at the
     * stop. [viewW]/[viewH] is the container size, [contentW]/[contentH] the
     * zoomed video size, [panX]/[panY] the current pan. [area] defaults to the
     * whole view (pad tip stays on screen).
     */
    fun padMoveWithEdgePan(
        x: Int,
        y: Int,
        dxPx: Float,
        dyPx: Float,
        viewW: Float,
        viewH: Float,
        contentW: Float,
        contentH: Float,
        panX: Float,
        panY: Float,
        area: PointerArea = PointerArea(0f, 0f, viewW, viewH),
        gain: Float = TOUCHPAD_GAIN,
    ): PadMove {
        if (viewW <= 0f || viewH <= 0f || contentW <= 0f || contentH <= 0f) {
            return PadMove(x, y, panX, panY)
        }
        val px = edgePanAxis(x, panX, viewW, contentW, area.left, area.right, dxPx * gain)
        val py = edgePanAxis(y, panY, viewH, contentH, area.top, area.bottom, dyPx * gain)
        return PadMove(px.first, py.first, px.second, py.second)
    }

    /** One axis of the edge-pan rule: pointer value and new pan. [lo]/[hi] is the pad tip area. */
    private fun edgePanAxis(
        n: Int, pan: Float, view: Float, content: Float, lo: Float, hi: Float, delta: Float,
    ): Pair<Int, Float> {
        val base = (view - content) / 2f
        val tip = base + pan + n / 65535f * content
        val want = tip + delta
        val newTip = want.coerceIn(lo, hi)
        val over = want - newTip
        // Only the overshoot of the tip past the area edge moves the pan, and
        // only toward its limit: the laptop edge on the area edge.
        val newPan = when {
            over > 0f -> minOf(pan, maxOf(pan - over, hi - base - content))
            over < 0f -> maxOf(pan, minOf(pan - over, lo - base))
            else -> pan
        }
        val nn = ((newTip - base - newPan) / content * 65535f).toInt().coerceIn(0, 65535)
        return nn to newPan
    }

    /**
     * Pad tip in container pixels: the pointer tip at `base + pan + cursor`,
     * kept inside [area]. The pad is drawn with its top-left at this point and
     * the arrow at the same corner (one object).
     */
    fun padTipPosition(
        nx: Int,
        ny: Int,
        viewW: Float,
        viewH: Float,
        contentW: Float,
        contentH: Float,
        panX: Float,
        panY: Float,
        area: PointerArea,
    ): Pair<Float, Float> {
        val x = ((viewW - contentW) / 2f + panX + nx.coerceIn(0, 65535) / 65535f * contentW)
            .coerceIn(area.left, area.right)
        val y = ((viewH - contentH) / 2f + panY + ny.coerceIn(0, 65535) / 65535f * contentH)
            .coerceIn(area.top, area.bottom)
        return x to y
    }

    /**
     * One repeat step while the finger stays on the touchpad edge. [dirX] and
     * [dirY] are -1, 0 or 1. The pad tip moves [stepPx] in that direction
     * (gain 1) and the view pans with the same edge-pan rule.
     */
    fun edgePanRepeat(
        x: Int,
        y: Int,
        dirX: Int,
        dirY: Int,
        stepPx: Float,
        viewW: Float,
        viewH: Float,
        contentW: Float,
        contentH: Float,
        panX: Float,
        panY: Float,
        area: PointerArea = PointerArea(0f, 0f, viewW, viewH),
    ): PadMove = padMoveWithEdgePan(
        x, y, dirX * stepPx, dirY * stepPx,
        viewW, viewH, contentW, contentH, panX, panY, area = area, gain = 1f,
    )

    /** Resolution preset index for the video size: 1080p -> 1, 720p -> 2, else 0 (native). */
    fun resolutionPreset(videoW: Int, videoH: Int): Int = when {
        videoW == 1920 && videoH == 1080 -> 1
        videoW == 1280 && videoH == 720 -> 2
        else -> 0
    }

    /** Wheel step for the current scroll sum: -1, 0 or 1. */
    fun wheelStep(accum: Float, stepPx: Float = WHEEL_STEP_PX): Int = when {
        accum >= stepPx -> 1
        accum <= -stepPx -> -1
        else -> 0
    }

    /** Zoom limits for the session video (#193). */
    const val MIN_ZOOM = 0.8f
    const val MAX_ZOOM = 4f

    /** True when Zoom out can still zoom out (#193): disabled at 80%. */
    fun zoomOutEnabled(zoom: Float): Boolean = zoom > MIN_ZOOM + 0.001f

    /** True when Zoom in can still zoom in (#193): disabled at 400%. */
    fun zoomInEnabled(zoom: Float): Boolean = zoom < MAX_ZOOM - 0.001f

    /** True when the reset-zoom label can do something (#193). */
    fun zoomResetEnabled(zoom: Float, panX: Float, panY: Float): Boolean =
        abs(zoom - 1f) > 0.001f || abs(panX) > 0.5f || abs(panY) > 0.5f

    /** True when a new touch on the desktop must close the phone keyboard (#184). */
    fun hideTypingOnTouch(typingOn: Boolean, actionMasked: Int): Boolean =
        typingOn && actionMasked == 0

    /** True when Back or Home may move the live session to the small window (#261). */
    fun enterPipOnLeave(connected: Boolean, pipSupported: Boolean, pipOn: Boolean): Boolean =
        connected && pipSupported && pipOn

    /** True when the phone should send a lock action on a clean session end (#258). */
    fun shouldLockOnLeave(enabled: Boolean, connected: Boolean): Boolean = enabled && connected

    /** Power action to send before close, or null when no lock is wanted. */
    fun lockActionOnClose(enabled: Boolean, connected: Boolean): Int? =
        if (shouldLockOnLeave(enabled, connected)) POWER_LOCK else null

    /** Sound switch state from the host AUDIO_STATE byte (#137). */
    fun audioPanelState(state: Int): AudioPanelState = when (state) {
        AUDIO_STATE_ON -> AudioPanelState.ON
        AUDIO_STATE_UNAVAILABLE -> AudioPanelState.UNAVAILABLE
        else -> AudioPanelState.OFF
    }

    /** Quality preset index for a frame rate: 20 -> Low, 30 -> Med, 60 -> High, else -1. */
    fun presetForFps(fps: Int): Int = when (fps) {
        20 -> 0
        30 -> 1
        60 -> 2
        else -> -1
    }

    /** True when the pointer dot shows: connected and the host says visible (#262, D3). */
    fun pointerShown(connected: Boolean, visible: Boolean): Boolean = connected && visible

    /**
     * Top-left of the cursor arrow in container pixels. [nx] and [ny] are the
     * normalized T_CURSOR values (0..65535). The arrow tip sits at the point
     * in the video rect given by [left], [top], [width] and [height], and the
     * arrow box stays inside that rect. [size] is the arrow size in pixels.
     */
    fun pointerPosition(
        nx: Int, ny: Int, left: Float, top: Float, width: Float, height: Float, size: Float,
    ): Pair<Float, Float> {
        val x = nx.coerceIn(0, 65535) / 65535f
        val y = ny.coerceIn(0, 65535) / 65535f
        val px = left + x * width
        val py = top + y * height
        val maxX = (left + width - size).coerceAtLeast(left)
        val maxY = (top + height - size).coerceAtLeast(top)
        return px.coerceIn(left, maxX) to py.coerceIn(top, maxY)
    }

    /** Zones of the floating mouse shape (PR 3). */
    enum class MouseZone { BODY, LEFT, RIGHT, WHEEL, OUTSIDE }

    /**
     * Zone of a touch in the floating mouse shape (PR 3). [x], [y] are touch
     * pixels relative to the shape's top-left; [w], [h] the shape size. The
     * top third is split into left and right buttons, the wheel is a narrow
     * strip in the top centre, the rest is the body (relative move).
     */
    fun mouseZone(x: Float, y: Float, w: Float, h: Float): MouseZone {
        if (x < 0f || y < 0f || x >= w || y >= h || w <= 0f || h <= 0f) return MouseZone.OUTSIDE
        val topH = h * MOUSE_BUTTON_TOP
        if (y < topH) {
            val wx = w * 0.5f
            val half = w * MOUSE_WHEEL_HALF
            if (x >= wx - half && x <= wx + half) return MouseZone.WHEEL
            return if (x < wx) MouseZone.LEFT else MouseZone.RIGHT
        }
        return MouseZone.BODY
    }

    /** Top part of the mouse pad with the left, wheel and right keys (part of the pad height). */
    const val MOUSE_BUTTON_TOP = 0.5f

    /** Half width of the wheel strip (part of the pad width). */
    const val MOUSE_WHEEL_HALF = 0.12f

    /**
     * True when a two-finger drag pans the view (#262, D5). False when it
     * sends wheel steps. Three fingers scroll at any zoom.
     */
    fun twoFingerPans(zoom: Float): Boolean = zoom > 1.01f

    /**
     * Wheel steps for a scroll drag (#262, D4). [delta] is the finger move
     * since the last event, [accum] the remainder from earlier moves. Return
     * the step count and the new remainder. One step is [step] pixels.
     */
    fun wheelSteps(delta: Float, accum: Float, step: Float = 24f): Pair<Int, Float> {
        val total = accum + delta
        val steps = (total / step).toInt()
        return steps to (total - steps * step)
    }

    /**
     * Decoder gate for the session. A frame gap breaks the reference
     * frames, so after a gap skip frames until the next keyframe. Do not
     * give P-frames after a gap to the decoder.
     */
    class FrameGate {
        var waitingKey = false
            private set

        /** Note a frame gap. The decoder must wait for a keyframe. */
        fun onGap() {
            waitingKey = true
        }

        /** True when a frame with this keyframe flag may go to the decoder. */
        fun shouldSubmit(keyframe: Boolean): Boolean {
            if (!waitingKey) return true
            if (!keyframe) return false
            waitingKey = false
            return true
        }
    }
}
