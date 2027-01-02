package com.example.remotecontrol

import android.content.Context
import android.text.InputType
import android.view.KeyEvent
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputConnectionWrapper
import android.widget.EditText

/**
 * Hidden text field for live typing (PR 2).
 *
 * The phone keyboard writes into this field. Only committed text leaves the
 * field: composing text (candidate word, pinyin, accent) waits until the
 * keyboard commits it. Backspace and Enter become key events, not text.
 */
class TypingEditText @JvmOverloads constructor(context: Context, attrs: android.util.AttributeSet? = null) : EditText(context, attrs) {

    var onCommit: ((String) -> Unit)? = null
    var onDelete: ((Int) -> Unit)? = null
    var onEnterKey: (() -> Unit)? = null
    var onBackKey: (() -> Unit)? = null

    init {
        inputType = InputType.TYPE_CLASS_TEXT or
            InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
            InputType.TYPE_TEXT_FLAG_MULTI_LINE
        imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN
        setSingleLine(false)
        isFocusable = true
        isFocusableInTouchMode = true
    }

    override fun onCreateInputConnection(outAttrs: EditorInfo): InputConnection? {
        val base = super.onCreateInputConnection(outAttrs) ?: return null
        return TypingConnection(base)
    }

    override fun onKeyPreIme(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK && event.action == KeyEvent.ACTION_UP) {
            val hide = onBackKey
            if (hide != null) {
                hide()
                return true
            }
        }
        return super.onKeyPreIme(keyCode, event)
    }

    private inner class TypingConnection(base: InputConnection) :
        InputConnectionWrapper(base, true) {

        override fun commitText(text: CharSequence?, newCursorPosition: Int): Boolean {
            val s = text?.toString() ?: ""
            if (s == "\n") onEnterKey?.invoke() else if (s.isNotEmpty()) onCommit?.invoke(s)
            return true
        }

        override fun setComposingText(text: CharSequence?, newCursorPosition: Int): Boolean = true

        override fun finishComposingText(): Boolean = true

        override fun deleteSurroundingText(beforeLength: Int, afterLength: Int): Boolean {
            // A backspace gesture: the keyboard may ask to remove the word or
            // a shortcut before the caret. Send one backspace for each unit.
            if (beforeLength > 0 || afterLength > 0) {
                onDelete?.invoke(beforeLength.coerceIn(1, 16))
            }
            return true
        }

        override fun deleteSurroundingTextInCodePoints(beforeLength: Int, afterLength: Int): Boolean {
            if (beforeLength > 0 || afterLength > 0) {
                onDelete?.invoke(beforeLength.coerceIn(1, 16))
            }
            return true
        }

        override fun sendKeyEvent(event: KeyEvent): Boolean {
            if (event.action != KeyEvent.ACTION_DOWN) return true
            when (event.keyCode) {
                KeyEvent.KEYCODE_DEL -> onDelete?.invoke(1)
                KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> onEnterKey?.invoke()
                else -> {}
            }
            return true
        }

        override fun performEditorAction(actionCode: Int): Boolean {
            onEnterKey?.invoke()
            return true
        }
    }
}
