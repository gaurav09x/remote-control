package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Test

/** JVM tests for the edge-to-edge layout rules (#175). No Android framework. */
class WindowUiTest {
    @Test
    fun padAddsInsetsOnTheChosenEdges() {
        val base = EdgeInsets(16, 8, 16, 24)
        val insets = EdgeInsets(10, 30, 10, 40)
        // All edges: base padding stays, inset is added.
        assertEquals(EdgeInsets(26, 38, 26, 64), WindowUi.pad(base, insets, EDGE_ALL))
        // Top only: other edges keep the base.
        assertEquals(EdgeInsets(16, 38, 16, 24), WindowUi.pad(base, insets, EDGE_TOP))
        // Bottom and sides, not the top.
        assertEquals(
            EdgeInsets(26, 8, 26, 64),
            WindowUi.pad(base, insets, EDGE_LEFT or EDGE_RIGHT or EDGE_BOTTOM),
        )
        // No edges: nothing changes.
        assertEquals(base, WindowUi.pad(base, insets, 0))
    }

    @Test
    fun formWidthCapsOnLargeScreens() {
        // Phone: the form takes the full width.
        assertEquals(360, WindowUi.formWidthDp(360))
        assertEquals(560, WindowUi.formWidthDp(560))
        // Tablet and unfolded foldable: the form stops growing at 560 dp (#174).
        assertEquals(560, WindowUi.formWidthDp(800))
        assertEquals(560, WindowUi.formWidthDp(1280))
    }

    @Test
    fun zeroInsetsKeepTheBasePadding() {
        val base = EdgeInsets(4, 4, 4, 4)
        assertEquals(base, WindowUi.pad(base, EdgeInsets.NONE, EDGE_ALL))
    }

    @Test
    fun sessionOverlayTakesInsetsOutsidePipOnly() {
        val insets = EdgeInsets(10, 30, 10, 40)
        assertEquals(insets, WindowUi.overlayInsets(insets, inPip = false))
        // The small window has no controls, so it takes no insets.
        assertEquals(EdgeInsets.NONE, WindowUi.overlayInsets(insets, inPip = true))
    }
}
