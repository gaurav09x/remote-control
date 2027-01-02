package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the session screen helpers. No Android framework. */
class SessionUiTest {
    @Test
    fun eachEventSetsItsPill() {
        assertEquals(SessionPill.CONNECTING, SessionUi.pillFor(SessionEvent.STARTED))
        assertEquals(SessionPill.CONNECTED, SessionUi.pillFor(SessionEvent.CONNECTED))
        assertEquals(SessionPill.RECONNECTING, SessionUi.pillFor(SessionEvent.RETRY))
        assertEquals(SessionPill.OFFLINE, SessionUi.pillFor(SessionEvent.STOPPED))
    }

    @Test
    fun railCombosUseSuperAndAlt() {
        assertEquals(KeyCombo(KEY_D, MOD_SUPER), SessionUi.showDesktopCombo())
        assertEquals(KeyCombo(KEY_TAB, MOD_ALT), SessionUi.switchWindowsCombo())
        // PR 1: Expand All Windows sends Win+Tab (Task View).
        assertEquals(KeyCombo(KEY_TAB, MOD_SUPER), SessionUi.expandWindowsCombo())
    }

    @Test
    fun stripStaysVisibleOutsidePip() {
        // PR 1: the strip is always on in the session, hidden in PiP.
        assertTrue(SessionUi.stripVisible(false))
        assertFalse(SessionUi.stripVisible(true))
    }

    @Test
    fun panelHasFourPages() {
        // PR 1: Security merged into Tools, Keyboard removed.
        assertEquals(
            listOf(PanelPage.DISPLAY, PanelPage.INPUT, PanelPage.TOOLS, PanelPage.SHORTCUTS),
            PanelPage.values().toList(),
        )
    }

    @Test
    fun lockOnLeaveNeedsToggleAndConnection() {
        assertTrue(SessionUi.shouldLockOnLeave(true, true))
        assertFalse(SessionUi.shouldLockOnLeave(false, true))
        assertFalse(SessionUi.shouldLockOnLeave(true, false))
        assertEquals(POWER_LOCK, SessionUi.lockActionOnClose(true, true))
        assertNull(SessionUi.lockActionOnClose(false, true))
        assertNull(SessionUi.lockActionOnClose(true, false))
    }

    @Test
    fun shortcutActionsUseTheRightCombos() {
        assertEquals(13, ShortcutAction.values().size)
        assertEquals(KeyCombo(KEY_C, MOD_CTRL), KeyCombo(ShortcutAction.COPY.keysym, ShortcutAction.COPY.modifiers))
        assertEquals(KeyCombo(KEY_D, MOD_SUPER), KeyCombo(ShortcutAction.DESKTOP.keysym, ShortcutAction.DESKTOP.modifiers))
        assertEquals(KeyCombo(KEY_TAB, MOD_ALT), KeyCombo(ShortcutAction.SWITCH_WINDOWS.keysym, ShortcutAction.SWITCH_WINDOWS.modifiers))
        assertEquals(KeyCombo(KEY_L, MOD_SUPER), KeyCombo(ShortcutAction.LOCK_SCREEN.keysym, ShortcutAction.LOCK_SCREEN.modifiers))
        assertEquals(KeyCombo(KEY_F4, MOD_ALT), KeyCombo(ShortcutAction.CLOSE_WINDOW.keysym, ShortcutAction.CLOSE_WINDOW.modifiers))
        assertEquals(KeyCombo(KEY_S, MOD_SUPER or MOD_SHIFT), KeyCombo(ShortcutAction.SCREEN_SNIP.keysym, ShortcutAction.SCREEN_SNIP.modifiers))
        assertEquals(KeyCombo(KEY_SUPER_L, 0), KeyCombo(ShortcutAction.START.keysym, ShortcutAction.START.modifiers))
    }

    @Test
    fun frameRateMapsToQualityPreset() {
        assertEquals(0, SessionUi.presetForFps(20))
        assertEquals(1, SessionUi.presetForFps(30))
        assertEquals(2, SessionUi.presetForFps(60))
        assertEquals(-1, SessionUi.presetForFps(45))
    }

    @Test
    fun toggleSetsAndClearsOneModifier() {
        val ctrl = 1
        val alt = 2
        var mods = 0
        mods = SessionUi.toggleModifier(mods, ctrl)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertFalse(SessionUi.modifierOn(mods, alt))
        mods = SessionUi.toggleModifier(mods, ctrl)
        assertFalse(SessionUi.modifierOn(mods, ctrl))
    }

    @Test
    fun toggleKeepsOtherModifiers() {
        val ctrl = 1
        val alt = 2
        val shift = 4
        var mods = SessionUi.toggleModifier(0, ctrl)
        mods = SessionUi.toggleModifier(mods, alt)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertTrue(SessionUi.modifierOn(mods, alt))
        assertFalse(SessionUi.modifierOn(mods, shift))
        mods = SessionUi.toggleModifier(mods, alt)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertFalse(SessionUi.modifierOn(mods, alt))
    }

    @Test
    fun aTapOnDifferentKeyDoesNotChangeModifiers() {
        val ctrl = 1
        var mods = SessionUi.toggleModifier(0, ctrl)
        assertEquals(mods, SessionUi.toggleModifier(mods, 0))
        assertTrue(SessionUi.modifierOn(mods, ctrl))
    }

    @Test
    fun frameGateSkipsPFramesAfterGapUntilKeyframe() {
        val gate = SessionUi.FrameGate()
        assertTrue(gate.shouldSubmit(false))
        assertTrue(gate.shouldSubmit(true))
        gate.onGap()
        assertFalse(gate.shouldSubmit(false))
        assertFalse(gate.shouldSubmit(false))
        assertTrue(gate.waitingKey)
        // The next keyframe clears the wait, and later P-frames decode again.
        assertTrue(gate.shouldSubmit(true))
        assertFalse(gate.waitingKey)
        assertTrue(gate.shouldSubmit(false))
    }

    @Test
    fun captureSizePackAndResultRoundTrip() {
        assertEquals(4, packCaptureSize(1920, 0).size)
        assertEquals(4, packCaptureSize(1280, 720).size)
        val result = byteArrayOf(0x00, 0x05, 0xD0.toByte(), 0x02, 0x00)
        val (w, h, status) = unpackCaptureSizeResult(result)
        assertEquals(1280, w)
        assertEquals(720, h)
        assertEquals(CAPTURE_SIZE_OK, status)
        assertEquals(CAPTURE_SIZE_NOT_SUPPORTED, unpackCaptureSizeResult(byteArrayOf(0, 0, 0, 0, 1)).third)
    }

    @Test
    fun audioPanelStateFromHostByte() {
        assertEquals(AudioPanelState.ON, SessionUi.audioPanelState(AUDIO_STATE_ON))
        assertEquals(AudioPanelState.UNAVAILABLE, SessionUi.audioPanelState(AUDIO_STATE_UNAVAILABLE))
        assertEquals(AudioPanelState.OFF, SessionUi.audioPanelState(AUDIO_STATE_OFF))
        assertEquals(AudioPanelState.OFF, SessionUi.audioPanelState(9))
    }

    @Test
    fun virtualPointerFollowsCursorEcho() {
        // #262 D3: the T_CURSOR echo gives the dot centre in the video rect.
        val (x, y, visible) = unpackCursor(byteArrayOf(0x00, 0x80.toByte(), 0x00, 0x80.toByte(), 1))
        assertEquals(32768, x)
        assertEquals(32768, y)
        assertTrue(visible)
        assertFalse(unpackCursor(byteArrayOf(0, 0, 0, 0, 0)).third)
        // Centre of the video rect: the arrow tip sits at the point, 24 dp arrow.
        val (mx, my) = SessionUi.pointerPosition(32768, 32768, 0f, 0f, 1000f, 720f, 24f)
        assertEquals(500f, mx, 0.05f)
        assertEquals(360f, my, 0.05f)
        // Letterbox offset follows the video rect.
        val (ox, oy) = SessionUi.pointerPosition(32768, 32768, 100f, 40f, 800f, 600f, 24f)
        assertEquals(500f, ox, 0.05f)
        assertEquals(340f, oy, 0.05f)
        // The arrow box stays inside the video rect at the edges.
        assertEquals(0f to 0f, SessionUi.pointerPosition(0, 0, 0f, 0f, 1000f, 720f, 24f))
        assertEquals(976f to 696f, SessionUi.pointerPosition(65535, 65535, 0f, 0f, 1000f, 720f, 24f))
        // Out-of-range values clamp to the edges.
        assertEquals(0f to 696f, SessionUi.pointerPosition(-5, 70000, 0f, 0f, 1000f, 720f, 24f))
        // Shown only while connected and the host says visible.
        assertTrue(SessionUi.pointerShown(true, true))
        assertFalse(SessionUi.pointerShown(false, true))
        assertFalse(SessionUi.pointerShown(true, false))
    }

    @Test
    fun horizontalScrollStepsFromTwoFingerDrag() {
        // #262 D4: two-finger drag gives wheel steps on both axes, 24 px each.
        assertEquals(1 to 6f, SessionUi.wheelSteps(30f, 0f))
        assertEquals(-1 to -6f, SessionUi.wheelSteps(-30f, 0f))
        // Small moves add up; the remainder carries to the next event.
        assertEquals(0 to 10f, SessionUi.wheelSteps(10f, 0f))
        assertEquals(0 to 20f, SessionUi.wheelSteps(10f, 10f))
        assertEquals(1 to 6f, SessionUi.wheelSteps(10f, 20f))
        assertEquals(0 to 0f, SessionUi.wheelSteps(0f, 0f))
        // Large moves give more than one step.
        assertEquals(2 to 2f, SessionUi.wheelSteps(50f, 0f))
    }

    @Test
    fun viewOnlyDropsInputAndKeepsVideoAwake() {
        // #129: input is dropped while view-only is on.
        assertTrue(SessionUi.inputAllowed(false))
        assertFalse(SessionUi.inputAllowed(true))
        // #129: the idle timer does not pause video in view-only mode.
        val after = 30_000_000_000L
        val limit = 20_000_000_000L
        assertTrue(SessionUi.idleDue(false, false, 1L, after, limit))
        assertFalse(SessionUi.idleDue(true, false, 1L, after, limit))
        // Already idle, no input seen yet, or inside the window: no idle packet.
        assertFalse(SessionUi.idleDue(false, true, 1L, after, limit))
        assertFalse(SessionUi.idleDue(false, false, 0L, after, limit))
        assertFalse(SessionUi.idleDue(false, false, after, after + 1, limit))
    }

    @Test
    fun touchpadMovesAreRelativeAndClamped() {
        // #262 D1: a finger move adds a scaled relative move, no absolute jump.
        val (x1, y1) = SessionUi.touchpadMove(32768, 32768, 100f, 0f, 1000f, 1000f, 1f)
        assertEquals(32768 + 6553, x1)
        assertEquals(32768, y1)
        // The default gain scales the same move up.
        val (x2, _) = SessionUi.touchpadMove(32768, 32768, 100f, 0f, 1000f, 1000f)
        assertTrue(x2 > x1)
        // The pointer stays on the screen at the edges.
        assertEquals(0 to 0, SessionUi.touchpadMove(10, 10, -10000f, -10000f, 1000f, 1000f))
        assertEquals(65535 to 65535, SessionUi.touchpadMove(65530, 65530, 10000f, 10000f, 1000f, 1000f))
        // A zero size sends nothing.
        assertEquals(100 to 200, SessionUi.touchpadMove(100, 200, 50f, 50f, 0f, 0f))
    }

    @Test
    fun wheelStepFiresAtOneNotch() {
        assertEquals(0, SessionUi.wheelStep(23f))
        assertEquals(1, SessionUi.wheelStep(24f))
        assertEquals(-1, SessionUi.wheelStep(-24f))
        assertEquals(0, SessionUi.wheelStep(-10f))
    }

    @Test
    fun miniWindowRulesOnLeaveAndBlocked() {
        // #261: a live session moves to the small window only when the phone allows it.
        assertTrue(SessionUi.enterPipOnLeave(true, true, true))
        assertFalse(SessionUi.enterPipOnLeave(false, true, true))
        assertFalse(SessionUi.enterPipOnLeave(true, false, true))
        assertFalse(SessionUi.enterPipOnLeave(true, true, false))
    }

    @Test
    fun tabletTouchActiveOnlyWithInputAllowed() {
        // #262 D6: the bars map to the laptop only when the switch is on.
        assertTrue(SessionUi.tabletTouchActive(true, false))
        assertFalse(SessionUi.tabletTouchActive(false, false))
        assertFalse(SessionUi.tabletTouchActive(true, true))
    }

    @Test
    fun tabletTouchMapsToTheVideoRectNotTheWindow() {
        // 16:10 tablet (1280 x 800) with a 16:9 laptop video: the video is
        // 1280 x 720, centred, with a 40 px black bar on top and bottom (#174).
        val left = 640f - 1280f / 2f
        val top = 400f - 720f / 2f
        // The window centre lands on the laptop centre.
        assertEquals(32767, SessionUi.screenNorm(640f, left, 1280f))
        assertEquals(32767, SessionUi.screenNorm(400f, top, 720f))
        // A tap in the top black bar maps to the top laptop edge.
        assertEquals(0, SessionUi.screenNorm(10f, top, 720f))
    }

    @Test
    fun screenNormMapsVideoRectAndClampsBars() {
        // #262 D6: screen pixels map to the laptop through the video rect.
        assertEquals(0, SessionUi.screenNorm(100f, 100f, 400f))
        assertEquals(32767, SessionUi.screenNorm(300f, 100f, 400f))
        assertEquals(65535, SessionUi.screenNorm(500f, 100f, 400f))
        // A touch in the black bar clamps to the nearest laptop edge.
        assertEquals(0, SessionUi.screenNorm(20f, 100f, 400f))
        assertEquals(65535, SessionUi.screenNorm(800f, 100f, 400f))
        // A zoomed video rect is wider than the screen: the same maths holds.
        assertEquals(32767, SessionUi.screenNorm(0f, -400f, 800f))
        // Zero size sends nothing.
        assertEquals(0, SessionUi.screenNorm(50f, 0f, 0f))
    }

    @Test
    fun mouseShapeSitsNextToThePointerAndStaysInsideTheVideo() {
        // PR 3: the floating mouse sits lower right of the arrow tip.
        val (x, y) = SessionUi.mouseShapePosition(100f, 100f, 60f, 90f, 0f, 0f, 400f, 300f)
        assertEquals(106f, x, 0.01f)
        assertEquals(64f, y, 0.01f)
        // Near the right edge it flips to the left of the arrow.
        val (fx, _) = SessionUi.mouseShapePosition(380f, 100f, 60f, 90f, 0f, 0f, 400f, 300f)
        assertEquals(314f, fx, 0.01f)
        // Near the bottom edge it clamps inside the video rect.
        val (_, by) = SessionUi.mouseShapePosition(100f, 290f, 60f, 90f, 0f, 0f, 400f, 300f)
        assertEquals(210f, by, 0.01f)
        // A rect smaller than the shape keeps it at the rect origin.
        val (sx, sy) = SessionUi.mouseShapePosition(5f, 5f, 60f, 90f, 10f, 20f, 40f, 50f)
        assertEquals(10f, sx, 0.01f)
        assertEquals(20f, sy, 0.01f)
    }

    @Test
    fun mouseZoneSplitsButtonsWheelAndBody() {
        // PR 3: top third left and right buttons, centre wheel strip, rest body.
        assertEquals(SessionUi.MouseZone.LEFT, SessionUi.mouseZone(10f, 10f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.RIGHT, SessionUi.mouseZone(50f, 10f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.WHEEL, SessionUi.mouseZone(30f, 10f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.BODY, SessionUi.mouseZone(30f, 80f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.OUTSIDE, SessionUi.mouseZone(-1f, 10f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.OUTSIDE, SessionUi.mouseZone(60f, 10f, 60f, 90f))
        assertEquals(SessionUi.MouseZone.OUTSIDE, SessionUi.mouseZone(10f, 10f, 0f, 0f))
    }

    @Test
    fun twoFingerDragPansOnlyWhenZoomed() {
        // #262 D5: two fingers pan at zoom above 100%, else scroll.
        assertFalse(SessionUi.twoFingerPans(1f))
        assertFalse(SessionUi.twoFingerPans(0.8f))
        assertTrue(SessionUi.twoFingerPans(1.5f))
        assertTrue(SessionUi.twoFingerPans(4f))
    }

    @Test
    fun threeFingerDragSendsVerticalWheelOnly() {
        // #262 D5: a 3-finger drag sends wheel steps on the vertical axis only.
        val (dy, rem) = SessionUi.wheelSteps(60f, 0f)
        assertEquals(2, dy)
        assertEquals(12f, rem)
        // Small moves add up in the remainder (30 = 1 step + 6 px).
        val (dy2, rem2) = SessionUi.wheelSteps(30f, rem)
        assertEquals(1, dy2)
        assertEquals(18f, rem2)
        // A slow move under the step size sends nothing yet.
        assertEquals(0, SessionUi.wheelSteps(10f, 0f).first)
    }

    @Test
    fun deviceRowsKeepMissingDevicesOut() {
        // #263: only connected devices get a row; the microphone shows None.
        val none = SessionUi.deviceRows(null, null, null)
        assertEquals(listOf(DeviceKind.MICROPHONE to null), none)
        val all = SessionUi.deviceRows("K400", "MX Anywhere", "Xbox pad")
        assertEquals(listOf(
            DeviceKind.GAMEPAD to "Xbox pad",
            DeviceKind.KEYBOARD to "K400",
            DeviceKind.MOUSE to "MX Anywhere",
            DeviceKind.MICROPHONE to null,
        ), all)
        val kbOnly = SessionUi.deviceRows("K400", "", null)
        assertEquals(listOf(DeviceKind.KEYBOARD to "K400", DeviceKind.MICROPHONE to null), kbOnly)
    }

    @Test
    fun keyCodesMapToX11Keysyms() {
        // #263: external keyboard -> X11 keysym.
        assertEquals('a'.code, SessionUi.keyCodeToKeysym(29))
        assertEquals('z'.code, SessionUi.keyCodeToKeysym(54))
        assertEquals('0'.code, SessionUi.keyCodeToKeysym(7))
        assertEquals('9'.code, SessionUi.keyCodeToKeysym(16))
        assertEquals(0x20, SessionUi.keyCodeToKeysym(62))
        assertEquals(KEY_RETURN, SessionUi.keyCodeToKeysym(66))
        assertEquals(KEY_ESCAPE, SessionUi.keyCodeToKeysym(111))
        assertEquals(KEY_LEFT, SessionUi.keyCodeToKeysym(21))
        assertEquals(KEY_F1, SessionUi.keyCodeToKeysym(131))
        assertEquals(KEY_F12, SessionUi.keyCodeToKeysym(142))
        assertNull(SessionUi.keyCodeToKeysym(143))
    }

    @Test
    fun gamepadButtonsMapToKeys() {
        // #263: gamepad A -> Return, B -> Escape, DPAD -> arrows.
        assertEquals(KEY_RETURN, SessionUi.gamepadToKeysym(96))
        assertEquals(KEY_ESCAPE, SessionUi.gamepadToKeysym(97))
        assertEquals(0x20, SessionUi.gamepadToKeysym(99))
        assertEquals(KEY_UP, SessionUi.gamepadToKeysym(19))
        assertEquals(KEY_LEFT, SessionUi.gamepadToKeysym(21))
        assertNull(SessionUi.gamepadToKeysym(999))
    }

    @Test
    fun typingClosesOnDesktopTouchOnly() {
        // Android MotionEvent.ACTION_DOWN is 0; other actions do not close it.
        assertTrue(SessionUi.hideTypingOnTouch(true, 0))
        assertFalse(SessionUi.hideTypingOnTouch(true, 1))
        assertFalse(SessionUi.hideTypingOnTouch(true, 2))
        assertFalse(SessionUi.hideTypingOnTouch(false, 0))
    }

    @Test
    fun zoomButtonsDisableAtLimits() {
        // #193: Zoom out is off at 80% and Zoom in is off at 400%.
        assertFalse(SessionUi.zoomOutEnabled(SessionUi.MIN_ZOOM))
        assertTrue(SessionUi.zoomOutEnabled(1f))
        assertFalse(SessionUi.zoomInEnabled(SessionUi.MAX_ZOOM))
        assertTrue(SessionUi.zoomInEnabled(1f))
        assertTrue(SessionUi.zoomInEnabled(3.9f))
        assertFalse(SessionUi.zoomInEnabled(3.9995f))
    }

    @Test
    fun zoomResetNeedsZoomOrPan() {
        // #193: the 100% label is off when the view is not zoomed and not panned.
        assertFalse(SessionUi.zoomResetEnabled(1f, 0f, 0f))
        assertTrue(SessionUi.zoomResetEnabled(1.25f, 0f, 0f))
        assertTrue(SessionUi.zoomResetEnabled(1f, 30f, 0f))
        assertTrue(SessionUi.zoomResetEnabled(1f, 0f, -30f))
    }

    @Test
    fun edgePanPansRightAndBottomAtZoom() {
        // Zoom 2x: content 4000 x 2400 in a 2000 x 1200 view (max pan 1000).
        // A move to the right edge pans the view left by about 300 px.
        val right = SessionUi.padMoveWithEdgePan(
            49151, 32768, 100f, 0f, 2000f, 1200f, 4000f, 2400f, 0f, 0f,
        )
        assertEquals(54066, right.x)
        assertEquals(32768, right.y)
        assertEquals(-300f, right.panX, 0.1f)
        assertEquals(0f, right.panY, 0.1f)
        // A move to the far bottom pans the view up by about 300 px.
        val bottom = SessionUi.padMoveWithEdgePan(
            32768, 49151, 0f, 100f, 2000f, 1200f, 4000f, 2400f, 0f, 0f,
        )
        assertEquals(32768, bottom.x)
        assertEquals(57342, bottom.y)
        assertEquals(0f, bottom.panX, 0.1f)
        assertEquals(-300f, bottom.panY, 0.1f)
        // The bottom-right corner pans on both axes.
        val corner = SessionUi.padMoveWithEdgePan(
            49151, 49151, 100f, 100f, 2000f, 1200f, 4000f, 2400f, 0f, 0f,
        )
        assertEquals(54066, corner.x)
        assertEquals(57342, corner.y)
        assertEquals(-300f, corner.panX, 0.1f)
        assertEquals(-300f, corner.panY, 0.1f)
    }

    @Test
    fun edgePanPansLeftAndTopAtZoom() {
        // A move to the left edge pans the view right; same for the top edge.
        val moved = SessionUi.padMoveWithEdgePan(
            16384, 16384, -100f, -100f, 2000f, 1200f, 4000f, 2400f, 0f, 0f,
        )
        assertEquals(11468, moved.x)
        assertEquals(8192, moved.y)
        assertEquals(300f, moved.panX, 0.1f)
        assertEquals(300f, moved.panY, 0.1f)
    }

    @Test
    fun edgePanStopsAtPanLimit() {
        // Pan is at its limit (-1000) and the cursor is at the right edge:
        // the screen edge is the cursor limit, so nothing moves.
        val moved = SessionUi.padMoveWithEdgePan(
            65535, 32768, 100f, 0f, 2000f, 1200f, 4000f, 2400f, -1000f, 0f,
        )
        assertEquals(65535, moved.x)
        assertEquals(-1000f, moved.panX, 0.001f)
    }

    @Test
    fun edgePanAtFitHasNoPan() {
        // At fit (content == view on both axes) the pan limit is 0. The
        // cursor clamps to the screen edge and the view does not move.
        val moved = SessionUi.padMoveWithEdgePan(
            65535, 65535, 100f, 100f, 1000f, 600f, 1000f, 600f, 0f, 0f,
        )
        assertEquals(65535, moved.x)
        assertEquals(65535, moved.y)
        assertEquals(0f, moved.panX, 0.001f)
        assertEquals(0f, moved.panY, 0.001f)
        // A bad size returns the input unchanged.
        val bad = SessionUi.padMoveWithEdgePan(
            100, 200, 10f, 10f, 0f, 600f, 1000f, 600f, 0f, 0f,
        )
        assertEquals(100, bad.x)
        assertEquals(200, bad.y)
    }

    @Test
    fun edgePanRepeatStepsWithGainOne() {
        // One repeat step of 8 px moves the cursor 8 px worth of the view
        // (gain 1) and pans just enough to keep the cursor visible.
        val moved = SessionUi.edgePanRepeat(
            65000, 32768, 1, 0, 8f, 2000f, 1200f, 4000f, 2400f, 0f, 0f,
        )
        assertEquals(65262, moved.x)
        assertEquals(32768, moved.y)
        assertEquals(-983.3f, moved.panX, 0.1f)
        assertEquals(0f, moved.panY, 0.1f)
    }

    @Test
    fun resolutionPresetMatchesVideoSize() {
        assertEquals(1, SessionUi.resolutionPreset(1920, 1080))
        assertEquals(2, SessionUi.resolutionPreset(1280, 720))
        assertEquals(0, SessionUi.resolutionPreset(2560, 1440))
        assertEquals(0, SessionUi.resolutionPreset(0, 0))
    }
}
