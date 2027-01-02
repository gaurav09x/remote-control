package com.example.remotecontrol

/** Pixels that the system bars and the camera cutout take on each screen edge (#175). */
data class EdgeInsets(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    companion object {
        val NONE = EdgeInsets(0, 0, 0, 0)
    }
}

/** Edge bits for [WindowUi.pad]. */
const val EDGE_LEFT = 1
const val EDGE_TOP = 2
const val EDGE_RIGHT = 4
const val EDGE_BOTTOM = 8
const val EDGE_ALL = 15

/** Edge-to-edge layout rules for the phone screens (#175). No Android framework. */
object WindowUi {
    /**
     * Add the system insets to a view's base padding. [edges] picks which
     * edges take their inset. A view keeps its base padding on every edge.
     */
    fun pad(base: EdgeInsets, insets: EdgeInsets, edges: Int): EdgeInsets = EdgeInsets(
        base.left + if (edges and EDGE_LEFT != 0) insets.left else 0,
        base.top + if (edges and EDGE_TOP != 0) insets.top else 0,
        base.right + if (edges and EDGE_RIGHT != 0) insets.right else 0,
        base.bottom + if (edges and EDGE_BOTTOM != 0) insets.bottom else 0,
    )

    /** Widest the main screen form grows in dp. Wider screens centre it (#174). */
    const val FORM_MAX_WIDTH_DP = 560

    /** Widest the Files sheet grows in dp on a large screen (#174). */
    const val FILES_MAX_WIDTH_DP = 520

    /**
     * Width in dp of a column that holds the full screen width on a phone
     * and stops at [maxDp] on a tablet or an unfolded foldable (#174).
     */
    fun cappedWidthDp(screenWidthDp: Int, maxDp: Int): Int =
        if (screenWidthDp <= 0) maxDp else screenWidthDp.coerceAtMost(maxDp)

    /** Main screen form width for a screen that is [screenWidthDp] wide (#174). */
    fun formWidthDp(screenWidthDp: Int): Int = cappedWidthDp(screenWidthDp, FORM_MAX_WIDTH_DP)

    /** Files sheet width for a screen that is [screenWidthDp] wide (#174). */
    fun filesWidthDp(screenWidthDp: Int): Int = cappedWidthDp(screenWidthDp, FILES_MAX_WIDTH_DP)

    /**
     * Insets for the session controls. The video stays full screen; the
     * controls move clear of the system bars. The small window (PiP) has no
     * controls, so it takes no insets.
     */
    fun overlayInsets(insets: EdgeInsets, inPip: Boolean): EdgeInsets =
        if (inPip) EdgeInsets.NONE else insets
}
