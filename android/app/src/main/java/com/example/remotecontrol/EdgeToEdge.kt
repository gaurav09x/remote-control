package com.example.remotecontrol

import android.os.Build
import android.view.View
import android.view.Window
import android.view.WindowInsets

/** Android glue for edge-to-edge layout (#175). Platform APIs only, no AndroidX. */
object EdgeToEdge {
    /** Let the app draw behind the status bar, the cutout and the navigation bar. */
    @Suppress("DEPRECATION")
    fun enable(window: Window) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION)
        }
    }

    /** System bar and cutout size in pixels for the current window. */
    fun insets(view: View): EdgeInsets {
        val rootInsets = view.rootWindowInsets ?: return EdgeInsets.NONE
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bars = rootInsets.getInsets(
                WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
            )
            EdgeInsets(bars.left, bars.top, bars.right, bars.bottom)
        } else {
            @Suppress("DEPRECATION")
            EdgeInsets(
                rootInsets.systemWindowInsetLeft,
                rootInsets.systemWindowInsetTop,
                rootInsets.systemWindowInsetRight,
                rootInsets.systemWindowInsetBottom,
            )
        }
    }

    /** Current padding of [view] as base insets. */
    fun paddingOf(view: View): EdgeInsets =
        EdgeInsets(view.paddingLeft, view.paddingTop, view.paddingRight, view.paddingBottom)

    /**
     * Keep [target] clear of the system bars. Its layout padding stays as the
     * base; the system insets for [edges] are added on every change.
     */
    fun padForSystemBars(root: View, target: View, edges: Int) {
        val base = paddingOf(target)
        root.setOnApplyWindowInsetsListener { v, windowInsets ->
            val raw = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = windowInsets.getInsets(
                    WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
                )
                EdgeInsets(bars.left, bars.top, bars.right, bars.bottom)
            } else {
                @Suppress("DEPRECATION")
                EdgeInsets(
                    windowInsets.systemWindowInsetLeft,
                    windowInsets.systemWindowInsetTop,
                    windowInsets.systemWindowInsetRight,
                    windowInsets.systemWindowInsetBottom,
                )
            }
            val p = WindowUi.pad(base, raw, edges)
            target.setPadding(p.left, p.top, p.right, p.bottom)
            v.onApplyWindowInsets(windowInsets)
        }
        root.requestApplyInsets()
    }
}
