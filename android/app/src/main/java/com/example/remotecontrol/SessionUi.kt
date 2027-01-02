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

    /** Gap between the cursor arrow and the mouse shape, in pixels. */
    const val MOUSE_CURSOR_GAP = 8f

    /** Scroll step for a drag on the shape wheel: small for smooth scrolling. */
    const val MOUSE_SCROLL_STEP = 8f

    /**
     * Top-left of the floating mouse shape (PR 3). The cursor arrow box top-left
     * is [ax], [ay] in container pixels, and the arrow stays on the pointer.
     * The shape sits to the lower right of the arrow with [gap] pixels of
     * space. Near the right or bottom edge of the video rect it flips to the
     * left or above the arrow, so the arrow keeps tracking the pointer. The
     * shape stays inside the video rect.
     */
    fun mouseShapePosition(
        ax: Float, ay: Float, arrowSize: Float, mouseW: Float, mouseH: Float,
        gap: Float, left: Float, top: Float, width: Float, height: Float,
    ): Pair<Float, Float> {
        val maxX = (left + width - mouseW).coerceAtLeast(left)
        val maxY = (top + height - mouseH).coerceAtLeast(top)
        var x = ax + arrowSize + gap
        if (x > maxX) x = ax - gap - mouseW
        var y = ay + arrowSize + gap
        if (y > maxY) y = ay - gap - mouseH
        return x.coerceIn(left, maxX) to y.coerceIn(top, maxY)
    }

    /**
     * Zone of a touch in the floating mouse shape (PR 3). [x], [y] are touch
     * pixels relative to the shape's top-left; [w], [h] the shape size. The
     * top 62% holds the left and right buttons with the wheel strip between
     * them (middle button, smooth scroll); the rest is the body (relative move).
     */
    fun mouseZone(x: Float, y: Float, w: Float, h: Float): MouseZone {
        if (x < 0f || y < 0f || x >= w || y >= h || w <= 0f || h <= 0f) return MouseZone.OUTSIDE
        val topH = h * 0.62f
        if (y < topH) {
            val wx = w * 0.5f
            val half = w * 0.10f
            if (x >= wx - half && x <= wx + half) return MouseZone.WHEEL
            return if (x < wx) MouseZone.LEFT else MouseZone.RIGHT
        }
        return MouseZone.BODY
    }

    /**
     * True when a tap on the wheel strip is a middle button click (PR 3): the
     * finger did not scroll ([scrolled] false) and moved no more than [slop]
     * pixels in total ([moved]). A drag scrolls the wheel instead.
     */
    fun mouseWheelClick(moved: Float, scrolled: Boolean, slop: Float): Boolean =
        !scrolled && moved <= slop

    /** Result of an edge overscroll move in Virtual mouse mode. */
    data class EdgePan(val panX: Float, val panY: Float, val dx: Float, val dy: Float)

    /**
     * Edge overscroll on one axis for Virtual mouse (PR 3). The cursor stays
     * inside the remote picture. When the finger pushes past the picture limit,
     * the rest of the move slides the picture, until the picture border reaches
     * the screen border ([maxPan] is the black strip width). [roomNeg] and
     * [roomPos] are the pointer room left to the low and high edge. Returns the
     * new slide and the pointer move that is left after the slide.
     */
    private fun mouseEdgeAxis(
        pan: Float, delta: Float, roomNeg: Float, roomPos: Float, maxPan: Float,
    ): Pair<Float, Float> {
        val max = maxPan.coerceAtLeast(0f)
        val p = pan.coerceIn(-max, max)
        if (delta > 0f) {
            if (p < 0f) {
                val back = minOf(delta, -p)
                return (p + back) to (delta - back)
            }
            val extra = delta - roomPos.coerceAtLeast(0f)
            if (extra > 0f) {
                val np = (p + extra).coerceAtMost(max)
                return np to (delta - (np - p))
            }
        } else if (delta < 0f) {
            if (p > 0f) {
                val back = minOf(-delta, p)
                return (p - back) to (delta + back)
            }
            val extra = -delta - roomNeg.coerceAtLeast(0f)
            if (extra > 0f) {
                val np = (p - extra).coerceAtLeast(-max)
                return np to (delta + (p - np))
            }
        }
        return p to delta
    }

    /**
     * Edge overscroll for Virtual mouse (PR 3), both axes. At any picture edge
     * a further push slides the picture by the overflow so the desktop pans to
     * follow the cursor; a corner push slides on both axes. [maxX], [maxY] are
     * the black strip widths; the picture stops when its border reaches the
     * screen border.
     */
    fun mouseEdgePan(
        panX: Float, panY: Float, dxPx: Float, dyPx: Float,
        roomLeft: Float, roomRight: Float, roomTop: Float, roomBottom: Float,
        maxX: Float, maxY: Float,
    ): EdgePan {
        val (px, mx) = mouseEdgeAxis(panX, dxPx, roomLeft, roomRight, maxX)
        val (py, my) = mouseEdgeAxis(panY, dyPx, roomTop, roomBottom, maxY)
        return EdgePan(px, py, mx, my)
    }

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
