package com.yg.nnremote.ui.kit;

import android.annotation.SuppressLint;
import android.content.Context;
import android.view.MotionEvent;
import android.widget.FrameLayout;
import android.widget.ImageView;

import com.yg.nnremote.R;

/**
 * 三键层的竖向滚轮条：24×100dp 圆角底 + 24×34dp 滑块。
 * 滑块沿轴跟手平移，位移每累计 ≥5px 发一次滚轮（-round(2.2·dy)），松手回中。
 */
public class NnRollerView extends FrameLayout {
    public interface Listener { void onWheel(int delta); }

    private final ImageView thumb;
    private Listener listener;
    private float lastY, accum;

    public NnRollerView(Context c) { this(c, null); }

    public NnRollerView(Context c, android.util.AttributeSet attrs) {
        super(c, attrs);
        setBackgroundResource(R.drawable.nn_ic_a0);
        thumb = new ImageView(c);
        thumb.setImageResource(R.drawable.nn_ic_ga);
        LayoutParams lp = new LayoutParams(Ui.dp(c, 24), Ui.dp(c, 34));
        lp.gravity = android.view.Gravity.CENTER;
        addView(thumb, lp);
    }

    public void setListener(Listener l) { this.listener = l; }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent ev) {
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                lastY = ev.getY();
                accum = 0f;
                thumb.setPressed(true);
                getParent().requestDisallowInterceptTouchEvent(true);
                return true;
            case MotionEvent.ACTION_MOVE: {
                float dy = ev.getY() - lastY;
                lastY = ev.getY();
                float range = (getHeight() - thumb.getHeight()) / 2f;
                thumb.setTranslationY(Math.max(-range, Math.min(range, thumb.getTranslationY() + dy)));
                accum += dy;
                if (Math.abs(accum) >= 5f) {
                    int v = -Math.round(2.2f * accum);
                    accum = 0f;
                    if (v != 0 && listener != null) listener.onWheel(v);
                }
                return true;
            }
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                thumb.setPressed(false);
                thumb.animate().translationY(0f).setDuration(150).start();
                return true;
            default:
                return true;
        }
    }
}
