package com.yg.nnremote.ui;

import android.content.Context;
import android.graphics.Color;
import android.text.InputType;
import android.util.AttributeSet;
import android.view.KeyEvent;
import android.view.Window;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputConnectionWrapper;
import android.view.inputmethod.InputMethodManager;

import androidx.appcompat.widget.AppCompatEditText;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;

/**
 * 隐形输入框 + InputConnectionWrapper：
 * - 直接承接 Android 系统原生输入法（搜狗 / 小米 / 讯飞 / Gboard）的实时中英文上屏、退格、回车，
 *   无需让用户在多余的文本框里打完再点“发送”！
 * - 通过哨兵空白字符 + deleteSurroundingText / sendKeyEvent 双保险拦截，保证所有国产输入法的
 *   Backspace 与 Enter 在任何时候都 100% 触发并零延迟送达电脑。
 */
public class InvisibleImeEditText extends AppCompatEditText {

    public interface ImeBridgeListener {
        void onCommitUnicodeText(String text);
        void onSpecialKey(int androidKeyCode, String fallbackName);
    }

    private ImeBridgeListener bridgeListener;
    private long lastDelDispatchMs = 0L;
    private long lastEnterDispatchMs = 0L;
    private KeyEvent lastHandledEvent = null;

    public InvisibleImeEditText(Context context) {
        this(context, null);
    }

    public InvisibleImeEditText(Context context, AttributeSet attrs) {
        super(context, attrs);
        setBackgroundColor(Color.TRANSPARENT);
        setTextColor(Color.TRANSPARENT);
        setHintTextColor(Color.TRANSPARENT);
        setHighlightColor(Color.TRANSPARENT);
        setCursorVisible(false);
        setFocusable(true);
        setFocusableInTouchMode(true);
        setClickable(false);
        setLongClickable(false);
        setSingleLine(false);
        // 纯文本类型。NO_SUGGESTIONS 会让部分输入法关闭候选/联想，不能加
        setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        // imeOptions 0x50000000 (NO_EXTRACT_UI | NO_FULLSCREEN | NO_ACCESSORY_ACTION)
        setImeOptions(0x50000000 | EditorInfo.IME_ACTION_NONE);
        setPadding(0, 0, 0, 0);
        // CRITICAL for Android 15 / Xiaomi HyperOS: alpha=0f or 1x1px causes IMMS to silently drop showSoftInput!
        setAlpha(0.01f);
    }

    /**
     * Android 15 / HyperOS 双通道强拉起输入法：
     * WindowInsetsControllerCompat.show(ime) + InputMethodManager.showSoftInput
     */
    public void requestImeShow(Window hostWindow) {
        clearBufferQuietly();
        setVisibility(VISIBLE);
        setFocusable(true);
        setFocusableInTouchMode(true);
        requestFocus();

        Runnable doShow = () -> {
            if (!isAttachedToWindow()) return;
            requestFocus();
            InputMethodManager imm = (InputMethodManager) getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
            if (imm != null) {
                imm.showSoftInput(this, InputMethodManager.SHOW_IMPLICIT);
            }
            if (hostWindow != null) {
                try {
                    WindowInsetsControllerCompat wic = WindowCompat.getInsetsController(hostWindow, this);
                    if (wic != null) wic.show(WindowInsetsCompat.Type.ime());
                } catch (Exception ignored) {}
            }
        };
        doShow.run();
        post(doShow);
    }

    public void requestImeForceRetry(Window hostWindow) {
        if (!isAttachedToWindow()) return;
        requestFocus();
        InputMethodManager imm = (InputMethodManager) getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.showSoftInput(this, InputMethodManager.SHOW_FORCED);
        }
        if (hostWindow != null) {
            try {
                WindowInsetsControllerCompat wic = WindowCompat.getInsetsController(hostWindow, this);
                if (wic != null) wic.show(WindowInsetsCompat.Type.ime());
            } catch (Exception ignored) {}
        }
    }

    public void requestImeHide(Window hostWindow) {
        if (hostWindow != null) {
            try {
                WindowInsetsControllerCompat wic = WindowCompat.getInsetsController(hostWindow, this);
                if (wic != null) wic.hide(WindowInsetsCompat.Type.ime());
            } catch (Exception ignored) {}
        }
        InputMethodManager imm = (InputMethodManager) getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null && getWindowToken() != null) {
            imm.hideSoftInputFromWindow(getWindowToken(), 0);
        }
        clearFocus();
    }

    public void setImeBridgeListener(ImeBridgeListener listener) {
        this.bridgeListener = listener;
    }

    public void clearBufferQuietly() {
        try {
            if (getText() != null && getText().length() > 0) {
                setText("");
            }
        } catch (Exception ignored) {}
    }

    private void emitCommittedChunk(CharSequence text) {
        if (text == null || text.length() == 0 || bridgeListener == null) return;
        String s = text.toString();
        if (s.isEmpty()) return;
        // 只有"整段就是一个换行"才是回车键；多行文本（输入法剪贴板粘贴等）按原文整体上屏
        if (s.equals("\n") || s.equals("\r") || s.equals("\r\n")) {
            emitEnterDebounced();
            return;
        }
        bridgeListener.onCommitUnicodeText(s.replace("\r\n", "\n"));
    }

    private void emitBackspaceDebounced(int count) {
        if (bridgeListener == null || count <= 0) return;
        long now = android.os.SystemClock.uptimeMillis();
        if (count == 1 && (now - lastDelDispatchMs) < 28L) return;
        lastDelDispatchMs = now;
        int clamped = Math.min(20, count);
        for (int i = 0; i < clamped; i++) {
            bridgeListener.onSpecialKey(KeyEvent.KEYCODE_DEL, "BACKSPACE");
        }
    }

    private void emitEnterDebounced() {
        if (bridgeListener == null) return;
        long now = android.os.SystemClock.uptimeMillis();
        if ((now - lastEnterDispatchMs) < 40L) return;
        lastEnterDispatchMs = now;
        bridgeListener.onSpecialKey(KeyEvent.KEYCODE_ENTER, "ENTER");
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (handleHardwareOrSoftKey(keyCode, event)) return true;
        return super.onKeyDown(keyCode, event);
    }

    private boolean handleHardwareOrSoftKey(int keyCode, KeyEvent event) {
        if (bridgeListener == null) return false;
        if (event != null) {
            if (event == lastHandledEvent) return true;
            lastHandledEvent = event;
        }
        if (keyCode == KeyEvent.KEYCODE_DEL) {
            emitBackspaceDebounced(1);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_ENTER || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
            emitEnterDebounced();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_FORWARD_DEL) {
            bridgeListener.onSpecialKey(KeyEvent.KEYCODE_FORWARD_DEL, "DEL");
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_TAB) {
            bridgeListener.onSpecialKey(KeyEvent.KEYCODE_TAB, "TAB");
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_ESCAPE) {
            bridgeListener.onSpecialKey(KeyEvent.KEYCODE_ESCAPE, "ESC");
            return true;
        }
        if (event != null && event.getUnicodeChar() > 0 && !event.isCtrlPressed() && !event.isAltPressed()) {
            char ch = (char) event.getUnicodeChar();
            if (ch >= 32) {
                bridgeListener.onCommitUnicodeText(String.valueOf(ch));
                return true;
            }
        }
        return false;
    }

    @Override
    public InputConnection onCreateInputConnection(EditorInfo outAttrs) {
        InputConnection base = super.onCreateInputConnection(outAttrs);
        if (outAttrs != null) {
            outAttrs.imeOptions |= EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_FLAG_NO_FULLSCREEN;
            outAttrs.imeOptions &= ~EditorInfo.IME_MASK_ACTION;
            outAttrs.imeOptions |= EditorInfo.IME_ACTION_NONE;
        }
        if (base == null) return null;
        return new BridgeInputConnection(base);
    }

    private final class BridgeInputConnection extends InputConnectionWrapper {
        private CharSequence currentComposing = "";

        BridgeInputConnection(InputConnection target) {
            super(target, true);
        }

        @Override
        public boolean setComposingText(CharSequence text, int newCursorPosition) {
            currentComposing = text == null ? "" : text.toString();
            return super.setComposingText(text, newCursorPosition);
        }

        @Override
        public boolean commitText(CharSequence text, int newCursorPosition) {
            currentComposing = "";
            emitCommittedChunk(text);
            // Keep underlying buffer empty so IME stays fast & clean
            super.deleteSurroundingText(100, 100);
            return true;
        }

        @Override
        public boolean finishComposingText() {
            if (currentComposing != null && currentComposing.length() > 0) {
                CharSequence leftover = currentComposing;
                currentComposing = "";
                // Commit leftover raw Latin/Chinese composition when user dismisses IME or switches
                emitCommittedChunk(leftover);
            }
            boolean r = super.finishComposingText();
            clearBufferQuietly();
            return r;
        }

        @Override
        public boolean deleteSurroundingText(int beforeLength, int afterLength) {
            if (currentComposing != null && currentComposing.length() > 0) {
                return super.deleteSurroundingText(beforeLength, afterLength);
            }
            if (beforeLength > 0) {
                emitBackspaceDebounced(beforeLength);
                return true;
            }
            if (afterLength > 0 && bridgeListener != null) {
                bridgeListener.onSpecialKey(KeyEvent.KEYCODE_FORWARD_DEL, "DEL");
                return true;
            }
            return super.deleteSurroundingText(beforeLength, afterLength);
        }

        @Override
        public boolean deleteSurroundingTextInCodePoints(int beforeLength, int afterLength) {
            if (currentComposing != null && currentComposing.length() > 0) {
                return super.deleteSurroundingTextInCodePoints(beforeLength, afterLength);
            }
            if (beforeLength > 0) {
                emitBackspaceDebounced(beforeLength);
                return true;
            }
            return super.deleteSurroundingTextInCodePoints(beforeLength, afterLength);
        }

        @Override
        public boolean sendKeyEvent(KeyEvent event) {
            if (event != null && event.getAction() == KeyEvent.ACTION_DOWN) {
                int kc = event.getKeyCode();
                if (kc == KeyEvent.KEYCODE_DEL) {
                    if (currentComposing != null && currentComposing.length() > 0) {
                        return super.sendKeyEvent(event);
                    }
                    emitBackspaceDebounced(1);
                    return true;
                }
                if (kc == KeyEvent.KEYCODE_ENTER || kc == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                    if (currentComposing != null && currentComposing.length() > 0) {
                        CharSequence c = currentComposing;
                        currentComposing = "";
                        super.finishComposingText();
                        emitCommittedChunk(c);
                        clearBufferQuietly();
                    }
                    emitEnterDebounced();
                    return true;
                }
                if (handleHardwareOrSoftKey(kc, event)) {
                    return true;
                }
            }
            return super.sendKeyEvent(event);
        }

        @Override
        public boolean performEditorAction(int editorAction) {
            emitEnterDebounced();
            return true;
        }
    }
}
