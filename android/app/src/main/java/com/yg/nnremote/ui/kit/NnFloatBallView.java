package com.yg.nnremote.ui.kit;

import android.animation.ValueAnimator;
import android.annotation.SuppressLint;
import android.content.Context;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.animation.AccelerateDecelerateInterpolator;
import android.widget.ImageView;

import com.yg.nnremote.R;

/**
 * 串流悬浮球。
 * 状态：0 待机变暗(alpha .45) / 1 活跃 / 2 拖动 / 3 吸附中。
 * 2000ms 无操作 1→0；raw 位移 >50px 进入拖动（带补偿，不跳）；抬手吸附四边最近者（400ms AccelerateDecelerate）；
 * 位置以 ratioX/ratioY + 边索引持久化；短按（< longPressTimeout）触发点击。
 */
public class NnFloatBallView extends ImageView {

    public interface Listener {
        void onBallClick();
        void onBallMoved(float ratioX, float ratioY, int edge);
    }

    private int state = 1;
    private float startX, startY, startRawX, startRawY, comp0, comp1;
    private long downTime;
    private ValueAnimator anim;
    private Listener listener;
    private float ratioX = -1f, ratioY = -1f;
    private int edge = 0; // 0 未吸附 1 左 2 上 3 右 4 下
    private final Runnable dimTask = () -> {
        if (state == 1) {
            setAlpha(0.45f);
            state = 0;
        }
    };

    public NnFloatBallView(Context c) {
        super(c);
        setImageResource(R.drawable.nn_ic_af);
        setLayoutParams(new ViewGroup.LayoutParams(Ui.dp(c, 40), Ui.dp(c, 40)));
        setContentDescription("操作");
    }

    public void setListener(Listener l) { this.listener = l; }

    public boolean hasSavedPosition() { return edge != 0 && ratioX >= 0f; }

    public void setSavedPosition(float rx, float ry, int e) {
        ratioX = rx;
        ratioY = ry;
        edge = e;
    }

    public void clearSavedPosition() {
        edge = 0;
        ratioX = ratioY = -1f;
    }

    private float minX() { View p = (View) getParent(); return p == null ? 0 : p.getPaddingStart(); }
    private float minY() { View p = (View) getParent(); return p == null ? 0 : p.getPaddingTop(); }
    private float maxX() { View p = (View) getParent(); return p == null ? 0 : p.getWidth() - p.getPaddingEnd() - size(); }
    private float maxY() { View p = (View) getParent(); return p == null ? 0 : p.getHeight() - p.getPaddingBottom() - size(); }
    private int size() { return Ui.dp(getContext(), 40); }

    /** 按保存的比例恢复位置；若未保存则放到 (defX, defY)。 */
    public void restorePosition(float defX, float defY) {
        if (hasSavedPosition()) {
            setX(minX() + (maxX() - minX()) * ratioX);
            setY(minY() + (maxY() - minY()) * ratioY);
        } else {
            setX(clamp(defX, minX(), maxX()));
            setY(clamp(defY, minY(), maxY()));
        }
    }

    /** 唤醒（alpha=1，2000ms 后变暗）。 */
    public void wake() {
        setAlpha(1f);
        removeCallbacks(dimTask);
        postDelayed(dimTask, 2000L);
        state = 1;
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent ev) {
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                if (anim != null) anim.cancel();
                removeCallbacks(dimTask);
                setAlpha(1f);
                startX = getX();
                startY = getY();
                startRawX = ev.getRawX();
                startRawY = ev.getRawY();
                downTime = System.currentTimeMillis();
                if (state == 3) {
                    state = 2;
                    comp0 = comp1 = 0f;
                }
                return true;
            case MotionEvent.ACTION_MOVE: {
                float dx = ev.getRawX() - startRawX, dy = ev.getRawY() - startRawY;
                if (state == 0 || state == 1) {
                    comp0 = dx;
                    comp1 = dy;
                    if (Math.abs(dx) > 50f || Math.abs(dy) > 50f) state = 2;
                } else if (state == 2) {
                    setX(clamp(startX + (dx - comp0), minX(), maxX()));
                    setY(clamp(startY + (dy - comp1), minY(), maxY()));
                }
                return true;
            }
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL: {
                boolean shortPress = System.currentTimeMillis() - downTime < ViewConfiguration.getLongPressTimeout();
                if (state == 2 || state == 3) {
                    snap();
                } else if (ev.getActionMasked() == MotionEvent.ACTION_UP && shortPress) {
                    if (state == 0) wake();
                    if (listener != null) listener.onBallClick();
                } else {
                    wake();
                }
                return true;
            }
            default:
                return true;
        }
    }

    private void snap() {
        final float x = getX(), y = getY();
        float mnX = minX(), mxX = maxX(), mnY = minY(), mxY = maxY();
        float dl = x - mnX, dr = mxX - x, dt = y - mnY, db = mxY - y;
        float m = Math.min(Math.min(dl, dr), Math.min(dt, db));
        float tx = x, ty = y;
        if (m == dl) { tx = mnX; edge = 1; }
        else if (m == dt) { ty = mnY; edge = 2; }
        else if (m == dr) { tx = mxX; edge = 3; }
        else { ty = mxY; edge = 4; }
        ratioX = (mxX - mnX) > 0 ? (tx - mnX) / (mxX - mnX) : 0f;
        ratioY = (mxY - mnY) > 0 ? (ty - mnY) / (mxY - mnY) : 0f;
        final float fx = tx, fy = ty;
        state = 3;
        anim = ValueAnimator.ofFloat(0f, 1f);
        anim.setDuration(400L);
        anim.setInterpolator(new AccelerateDecelerateInterpolator());
        anim.addUpdateListener(a -> {
            float f = (float) a.getAnimatedValue();
            setX(x + (fx - x) * f);
            setY(y + (fy - y) * f);
        });
        anim.addListener(new android.animation.AnimatorListenerAdapter() {
            boolean cancelled;
            @Override public void onAnimationCancel(android.animation.Animator a) { cancelled = true; }
            @Override public void onAnimationEnd(android.animation.Animator a) {
                if (cancelled) return;
                setX(fx);
                setY(fy);
                wake();
                if (listener != null) listener.onBallMoved(ratioX, ratioY, edge);
            }
        });
        anim.start();
    }

    private static float clamp(float v, float lo, float hi) {
        return Math.max(lo, Math.min(Math.max(lo, hi), v));
    }
}
