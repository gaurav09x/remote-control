package com.example.remotecontrol

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View
import kotlin.math.roundToInt

/**
 * The Virtual mouse pad (PR 3, D8). The pad and the cursor are one object, as
 * in the StarDesk reference: the arrow cursor sits at the pad's left corner
 * with a small gap, and the object's top-left corner is the pointer tip. The
 * finger drags the pad 1:1 across the screen.
 *
 * A mouse body on a dark edge: left and right buttons on top, a wheel strip
 * between them, and a lower body for moves. The pad tells the activity which
 * zone a finger is on. All hit rules live in [SessionUi.mouseZone].
 */
class MouseShapeView @JvmOverloads constructor(context: Context, attrs: android.util.AttributeSet? = null) : View(context, attrs) {

    var onZoneDown: ((SessionUi.MouseZone) -> Unit)? = null
    var onZoneMove: ((SessionUi.MouseZone, Float, Float) -> Unit)? = null
    var onZoneUp: ((SessionUi.MouseZone) -> Unit)? = null

    private var activeZone = SessionUi.MouseZone.OUTSIDE
    private var pressedZone = SessionUi.MouseZone.OUTSIDE
    private var lastX = 0f
    private var lastY = 0f
    private val arrow = context.getDrawable(R.drawable.pointer_arrow)
    private val arrowSize = resources.getDimension(R.dimen.pointer_size)
    private val padW = resources.getDimension(R.dimen.mouse_shape_w)
    private val padPath = Path()
    private val glow = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.rc_accent)
        style = Paint.Style.FILL
    }

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = context.getColor(R.color.rc_text)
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
        // Arrow at the left corner; the pad body starts after the gap.
        val x0 = (w - padW).coerceAtLeast(0f)
        val r = padW * 0.42f
        // Body.
        rect.set(x0, 0f, w, h)
        canvas.drawRoundRect(rect, r, r, fill)
        // Keys: the top part holds left, wheel and right; the rest is the drag body.
        val topH = h * SessionUi.MOUSE_BUTTON_TOP
        val wx = x0 + padW * 0.5f
        val half = padW * SessionUi.MOUSE_WHEEL_HALF
        // Pressed key feedback: the pressed key glows in the accent color.
        if (pressedZone == SessionUi.MouseZone.LEFT ||
            pressedZone == SessionUi.MouseZone.RIGHT ||
            pressedZone == SessionUi.MouseZone.WHEEL
        ) {
            canvas.save()
            padPath.reset()
            padPath.addRoundRect(rect, r, r, Path.Direction.CW)
            canvas.clipPath(padPath)
            when (pressedZone) {
                SessionUi.MouseZone.LEFT -> rect.set(x0, 0f, wx - half, topH)
                SessionUi.MouseZone.RIGHT -> rect.set(wx + half, 0f, w, topH)
                else -> rect.set(wx - half, h * 0.08f, wx + half, topH - h * 0.08f)
            }
            canvas.drawRect(rect, glow)
            canvas.restore()
        }
        // Button split line: below the keys.
        canvas.drawLine(x0, topH, w, topH, line)
        // Wheel strip in the top centre.
        rect.set(wx - half, h * 0.08f, wx + half, topH - h * 0.08f)
        canvas.drawRoundRect(rect, half, half, line)
        // Outline.
        rect.set(x0, 0f, w, h)
        canvas.drawRoundRect(rect, r, r, edge)
        // Cursor arrow: tip at the object's top-left corner.
        val a = arrowSize.roundToInt()
        arrow?.let {
            it.setBounds(0, 0, a, a)
            it.draw(canvas)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        val w = width.toFloat()
        val h = height.toFloat()
        val padX0 = w - padW
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val z = SessionUi.mouseZone(event.x - padX0, event.y, padW, h)
                activeZone = z
                pressedZone = z
                invalidate()
                lastX = event.rawX
                lastY = event.rawY
                onZoneDown?.invoke(z)
            }
            MotionEvent.ACTION_MOVE -> {
                val z = activeZone
                // Raw screen coordinates: the shape moves under the finger,
                // so local event.x would feed the shape move back into the drag.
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
