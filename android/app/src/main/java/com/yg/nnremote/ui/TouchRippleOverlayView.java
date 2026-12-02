package com.yg.nnremote.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.os.SystemClock;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;

/**
 * Renders NN-Remote style touch ripple feedback (blue/white rings on touch_mode taps)
 * and optional screen annotation brush strokes.
 */
public class TouchRippleOverlayView extends View {
    private static class Ripple {
        final float x, y;
        final long startMs;
        final boolean rightClick;
        final float maxRadius;

        Ripple(float x, float y, boolean rightClick, float maxRadius) {
            this.x = x;
            this.y = y;
            this.startMs = SystemClock.uptimeMillis();
            this.rightClick = rightClick;
            this.maxRadius = maxRadius;
        }
    }

    private final List<Ripple> ripples = new ArrayList<>();
    private final List<Path> annotationPaths = new ArrayList<>();
    private Path currentStroke = null;
    private boolean annotationMode = false;

    private final Paint ripplePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint drawPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;

    public TouchRippleOverlayView(Context ctx) {
        this(ctx, null);
    }

    public TouchRippleOverlayView(Context ctx, AttributeSet attrs) {
        super(ctx, attrs);
        density = ctx.getResources().getDisplayMetrics().density;
        ripplePaint.setStyle(Paint.Style.STROKE);
        ripplePaint.setStrokeWidth(2.2f * density);

        drawPaint.setStyle(Paint.Style.STROKE);
        drawPaint.setStrokeCap(Paint.Cap.ROUND);
        drawPaint.setStrokeJoin(Paint.Join.ROUND);
        drawPaint.setStrokeWidth(3.5f * density);
        drawPaint.setColor(0xFF3A7BFC);
    }

    public void addRipple(float x, float y, boolean rightClick) {
        ripples.add(new Ripple(x, y, rightClick, (rightClick ? 38f : 28f) * density));
        postInvalidateOnAnimation();
    }

    public void setAnnotationMode(boolean enabled) {
        this.annotationMode = enabled;
        setClickable(enabled);
    }

    public boolean isAnnotationMode() {
        return annotationMode;
    }

    public void clearAnnotations() {
        annotationPaths.clear();
        currentStroke = null;
        invalidate();
    }

    @Override
    public boolean onTouchEvent(MotionEvent ev) {
        if (!annotationMode) return false;
        float x = ev.getX(), y = ev.getY();
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                currentStroke = new Path();
                currentStroke.moveTo(x, y);
                annotationPaths.add(currentStroke);
                invalidate();
                return true;
            case MotionEvent.ACTION_MOVE:
                if (currentStroke != null) {
                    currentStroke.lineTo(x, y);
                    invalidate();
                }
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                currentStroke = null;
                return true;
        }
        return false;
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        for (Path p : annotationPaths) {
            canvas.drawPath(p, drawPaint);
        }

        if (ripples.isEmpty()) return;
        long now = SystemClock.uptimeMillis();
        boolean more = false;
        Iterator<Ripple> it = ripples.iterator();
        while (it.hasNext()) {
            Ripple rp = it.next();
            long elapsed = now - rp.startMs;
            float dur = rp.rightClick ? 460f : 340f;
            if (elapsed >= dur) {
                it.remove();
                continue;
            }
            more = true;
            float t = elapsed / dur;
            int alpha = Math.max(0, Math.min(255, Math.round((1f - t) * 230f)));
            ripplePaint.setColor(rp.rightClick ? (0x003A7BFC | (alpha << 24)) : (0x00FFFFFF | (alpha << 24)));
            float r = (6f * density) + t * rp.maxRadius;
            canvas.drawCircle(rp.x, rp.y, r, ripplePaint);
            if (rp.rightClick && t > 0.25f) {
                float r2 = (3f * density) + (t - 0.25f) * rp.maxRadius * 0.7f;
                ripplePaint.setColor(0x00FFFFFF | ((alpha / 2) << 24));
                canvas.drawCircle(rp.x, rp.y, r2, ripplePaint);
            }
        }
        if (more) postInvalidateOnAnimation();
    }
}
