package com.example.remotecontrol

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View
import kotlin.math.roundToInt

/**
 * Floating mouse shape for Virtual mouse mode (PR 3).
 *
 * A white mouse body on a dark edge: left and right buttons on top, a wheel
 * strip between them for smooth scrolling, and a lower body for relative
 * moves. The shape tells the activity which zone a finger is on. All hit
 * rules live in [SessionUi.mouseZone].
 */
class MouseShapeView @JvmOverloads constructor(context: Context, attrs: android.util.AttributeSet? = null) : View(context, attrs) {

    var onZoneDown: ((SessionUi.MouseZone) -> Unit)? = null
    var onZoneMove: ((SessionUi.MouseZone, Float, Float) -> Unit)? = null
    var onZoneUp: ((SessionUi.MouseZone) -> Unit)? = null

    private var activeZone = SessionUi.MouseZone.OUTSIDE
    private var pressedZone = SessionUi.MouseZone.OUTSIDE
    private var lastX = 0f
    private var lastY = 0f

    // Feedback colors: white at rest, blue for left, amber for right, green
    // for the wheel strip (middle button).
    private val idleColor = context.getColor(R.color.rc_text)
    private val leftColor = context.getColor(R.color.rc_accent)
    private val rightColor = context.getColor(R.color.rc_warn)
    private val wheelColor = context.getColor(R.color.rc_ok)

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = idleColor
        style = Paint.Style.FILL
    }
    private val edge = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.rc_bg)
        style = Paint.Style.STROKE
        strokeWidth = 2f * resources.displayMetrics.density
    }
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.rc_bg)
        style = Paint.Style.STROKE
        strokeWidth = 1.5f * resources.displayMetrics.density
    }
    private val rect = RectF()

    init {
        isClickable = true
        contentDescription = context.getString(R.string.cd_mouse_shape)
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        fill.color = when (pressedZone) {
            SessionUi.MouseZone.LEFT -> leftColor
            SessionUi.MouseZone.RIGHT -> rightColor
            SessionUi.MouseZone.WHEEL -> wheelColor
            else -> idleColor
        }
        val r = w * 0.42f
        // Body.
        rect.set(0f, 0f, w, h)
        canvas.drawRoundRect(rect, r, r, fill)
        // Button split line: the top area boundary.
        val topH = h * 0.62f
        canvas.drawLine(0f, topH, w, topH, line)
        // Wheel strip in the top centre: the middle button and smooth scroll.
        val wx = w * 0.5f
        val half = w * 0.10f
        rect.set(wx - half, h * 0.08f, wx + half, topH - h * 0.08f)
        canvas.drawRoundRect(rect, half, half, line)
        // Outline.
        rect.set(0f, 0f, w, h)
        canvas.drawRoundRect(rect, r, r, edge)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        val w = width.toFloat()
        val h = height.toFloat()
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val z = SessionUi.mouseZone(event.x, event.y, w, h)
                activeZone = z
                pressedZone = z
                invalidate()
                // Raw screen coordinates: the shape moves with the pointer, so
                // local coordinates would jump and make the pointer move wrong.
                lastX = event.rawX
                lastY = event.rawY
                onZoneDown?.invoke(z)
            }
            MotionEvent.ACTION_MOVE -> {
                val z = activeZone
                val dx = event.rawX - lastX
                val dy = event.rawY - lastY
                lastX = event.rawX
                lastY = event.rawY
                if (z != SessionUi.MouseZone.OUTSIDE) onZoneMove?.invoke(z, dx, dy)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                val z = activeZone
                activeZone = SessionUi.MouseZone.OUTSIDE
                pressedZone = SessionUi.MouseZone.OUTSIDE
                invalidate()
                onZoneUp?.invoke(z)
            }
        }
        return true
    }

    /** Move the shape to a container pixel position. */
    fun moveTo(x: Float, y: Float) {
        translationX = x.roundToInt().toFloat()
        translationY = y.roundToInt().toFloat()
    }
}
