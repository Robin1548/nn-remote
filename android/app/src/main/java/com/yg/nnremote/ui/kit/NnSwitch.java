package com.yg.nnremote.ui.kit;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * 小号开关：32×20dp，滑块 12dp（白），轨道内距 3dp，描边 1dp。
 * 开：轨道 #3A7BFC / 描边 #275BD6；关：轨道 #99626269 / 描边 #B223272D。
 */
public class NnSwitch extends View {
    public interface OnChange { void onChange(NnSwitch s, boolean checked); }

    private boolean checked;
    private float pos; // 0..1
    private OnChange onChange;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF rect = new RectF();
    private ValueAnimator anim;

    public NnSwitch(Context c) {
        super(c);
        setClickable(true);
        setOnClickListener(v -> setChecked(!checked, true));
    }

    public boolean isChecked() { return checked; }

    public void setOnChange(OnChange l) { this.onChange = l; }

    /** 仅更新显示，不回调。 */
    public void setCheckedSilently(boolean c) {
        checked = c;
        if (anim != null) anim.cancel();
        pos = c ? 1f : 0f;
        invalidate();
    }

    public void setChecked(boolean c, boolean notify) {
        if (checked == c) return;
        checked = c;
        if (anim != null) anim.cancel();
        anim = ValueAnimator.ofFloat(pos, c ? 1f : 0f);
        anim.setDuration(150);
        anim.addUpdateListener(a -> {
            pos = (float) a.getAnimatedValue();
            invalidate();
        });
        anim.start();
        if (notify && onChange != null) onChange.onChange(this, c);
    }

    @Override
    public void setEnabled(boolean enabled) {
        super.setEnabled(enabled);
        setAlpha(enabled ? 1f : 0.4f);
    }

    @Override
    protected void onMeasure(int w, int h) {
        setMeasuredDimension(Ui.dp(getContext(), 32), Ui.dp(getContext(), 20));
    }

    @Override
    protected void onDraw(Canvas canvas) {
        float d = Ui.dpf(getContext(), 1);
        float w = getWidth(), h = getHeight();
        float r = h / 2f;
        int track = blend(Ui.SWITCH_OFF, Ui.BRAND, pos);
        int border = blend(Ui.SWITCH_OFF_BORDER, Ui.BRAND_PRESS, pos);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(track);
        rect.set(0, 0, w, h);
        canvas.drawRoundRect(rect, r, r, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(d);
        paint.setColor(border);
        rect.set(d / 2, d / 2, w - d / 2, h - d / 2);
        canvas.drawRoundRect(rect, r - d / 2, r - d / 2, paint);
        float thumb = 12 * d, pad = 3 * d + d;
        float cx = pad + thumb / 2f + (w - 2 * pad - thumb) * pos;
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFFFFFFFF);
        canvas.drawCircle(cx, h / 2f, thumb / 2f, paint);
    }

    private static int blend(int a, int b, float t) {
        int aa = (a >>> 24), ar = (a >> 16) & 0xFF, ag = (a >> 8) & 0xFF, ab = a & 0xFF;
        int ba = (b >>> 24), br = (b >> 16) & 0xFF, bg = (b >> 8) & 0xFF, bb = b & 0xFF;
        return ((int) (aa + (ba - aa) * t) << 24) | ((int) (ar + (br - ar) * t) << 16)
                | ((int) (ag + (bg - ag) * t) << 8) | (int) (ab + (bb - ab) * t);
    }
}
