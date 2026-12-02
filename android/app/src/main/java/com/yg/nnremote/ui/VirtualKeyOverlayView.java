package com.yg.nnremote.ui;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.drawable.GradientDrawable;
import android.util.AttributeSet;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.TextView;

import com.yg.nnremote.core.NnConfig;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;

/**
 * NN-Remote faithful Virtual Key (VK) overlay parsing assets/default_vk_plan.json:
 * - direction_swipehold (140dp 8-way WASD virtual joystick)
 * - single_key (18dp/22dp buttons supporting press-drag camera rotation for MOUSE_PRIMARY/SECONDARY)
 * - directional_mouse_scroll (scroll wheel strip)
 * - Quick Zoom Key (hold for 2x zoom aim, release restores 1x)
 * - Editable layout mode (drag any button to reposition and persist) & opacity adjustment
 */
public class VirtualKeyOverlayView extends FrameLayout {
    public interface Listener {
        void onVkKeyEvent(String label, boolean down);
        void onVkMouseButton(String which, boolean down);
        void onVkCameraDrag(float dx, float dy);
        void onVkScroll(int wheelDelta);
        void onVkQuickZoom(boolean active);
    }

    private static final String PREF_VK_POS = "nn_vk_positions";
    private Listener listener;
    private NnConfig cfg;
    private float density;
    private boolean editMode = false;
    private boolean built = false;
    private final Set<String> hiddenLabels = new HashSet<>();

    public VirtualKeyOverlayView(Context ctx) {
        this(ctx, null);
    }

    public VirtualKeyOverlayView(Context ctx, AttributeSet attrs) {
        super(ctx, attrs);
        density = ctx.getResources().getDisplayMetrics().density;
    }

    private int dp(float v) {
        return Math.round(v * density);
    }

    public void init(NnConfig cfg, Listener l) {
        this.cfg = cfg;
        this.listener = l;
        applyOpacity();
    }

    public void applyOpacity() {
        int pct = cfg != null ? Math.max(20, Math.min(100, cfg.vkOpacityPct)) : 65;
        setAlpha(pct / 100f);
    }

    public void setEditMode(boolean edit) {
        this.editMode = edit;
        for (int i = 0; i < getChildCount(); i++) {
            View child = getChildAt(i);
            if (child.getBackground() instanceof GradientDrawable) {
                ((GradientDrawable) child.getBackground()).setStroke(
                        dp(edit ? 1.5f : 1f), edit ? 0xFF3A7BFC : 0x4DFFFFFF);
            }
        }
    }

    public boolean isEditMode() {
        return editMode;
    }

    public void resetCustomPositions() {
        getContext().getSharedPreferences(PREF_VK_POS, Context.MODE_PRIVATE).edit().clear().apply();
        built = false;
        removeAllViews();
        ensureBuilt();
    }

    @Override
    protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        super.onSizeChanged(w, h, oldw, oldh);
        if (w > 0 && h > 0 && !built) {
            post(this::ensureBuilt);
        }
    }

    public void ensureBuilt() {
        if (built || getWidth() <= 0 || getHeight() <= 0) return;
        built = true;
        removeAllViews();
        int W = getWidth(), H = getHeight();
        SharedPreferences sp = getContext().getSharedPreferences(PREF_VK_POS, Context.MODE_PRIVATE);

        try (InputStream is = getContext().getAssets().open("default_vk_plan.json")) {
            byte[] buf = new byte[is.available()];
            int n = is.read(buf);
            if (n <= 0) return;
            JSONArray plans = new JSONArray(new String(buf, 0, n, StandardCharsets.UTF_8));
            JSONArray keys = plans.getJSONObject(0).getJSONArray("virtual_keys");

            for (int i = 0; i < keys.length(); i++) {
                JSONObject k = keys.getJSONObject(i);
                String type = k.optString("type");
                String label = k.optString("label");
                String disp = k.optString("display_name", label);
                JSONObject icon = k.getJSONObject("icon");
                JSONObject pos = icon.getJSONObject("position");
                int rDp = icon.optInt("radius", 18);

                float rx = sp.contains(label + "_x") ? sp.getFloat(label + "_x", (float) pos.getDouble("rel_x"))
                        : (float) pos.getDouble("rel_x");
                float ry = sp.contains(label + "_y") ? sp.getFloat(label + "_y", (float) pos.getDouble("rel_y"))
                        : (float) pos.getDouble("rel_y");

                if ("direction_swipehold".equals(type)) {
                    addJoystick(label, rx, ry, rDp, W, H, sp);
                } else if ("directional_mouse_scroll".equals(type)) {
                    addScrollKey(label, rx, ry, rDp, W, H, sp);
                } else if ("single_key".equals(type)) {
                    JSONObject extra = k.optJSONObject("extra");
                    boolean canDrag = extra != null && extra.optBoolean("press_can_be_dragged", false);
                    addSingleButton(label, disp, rx, ry, rDp, canDrag, W, H, sp);
                }
            }
            // Quick Zoom button (hold to 2x zoom aim, release to restore)
            float qx = sp.getFloat("QUICK_ZOOM_x", 88.3f);
            float qy = sp.getFloat("QUICK_ZOOM_y", 68.5f);
            addQuickZoomButton("QUICK_ZOOM", "倍镜", qx, qy, 20, W, H, sp);
        } catch (Exception ignored) {}
    }

    private void addJoystick(String label, float rx, float ry, int radiusDp, int W, int H, SharedPreferences sp) {
        int size = dp(radiusDp * 2);
        JoystickView pad = new JoystickView(getContext(), size, label, sp);
        LayoutParams lp = new LayoutParams(size, size);
        lp.leftMargin = Math.max(0, Math.min(W - size, Math.round(rx / 100f * W - size / 2f)));
        lp.topMargin = Math.max(0, Math.min(H - size, Math.round(ry / 100f * H - size / 2f)));
        pad.setLayoutParams(lp);
        addView(pad);
    }

    private void addSingleButton(String label, String disp, float rx, float ry, int radiusDp,
                                 boolean pressCanBeDragged, int W, int H, SharedPreferences sp) {
        int size = dp(radiusDp * 2);
        TextView tv = makeRoundBtn(disp, size);
        LayoutParams lp = new LayoutParams(size, size);
        lp.leftMargin = Math.max(0, Math.min(W - size, Math.round(rx / 100f * W - size / 2f)));
        lp.topMargin = Math.max(0, Math.min(H - size, Math.round(ry / 100f * H - size / 2f)));
        tv.setLayoutParams(lp);

        final float[] last = new float[2];
        final float[] editDown = new float[4];
        tv.setOnTouchListener((v, ev) -> {
            if (editMode) {
                return handleDragEdit(v, label, ev, editDown, W, H, sp);
            }
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    last[0] = ev.getRawX();
                    last[1] = ev.getRawY();
                    setBtnPressed(tv, true);
                    dispatchSingle(label, true);
                    return true;
                case MotionEvent.ACTION_MOVE:
                    if (pressCanBeDragged && listener != null) {
                        float dx = ev.getRawX() - last[0];
                        float dy = ev.getRawY() - last[1];
                        last[0] = ev.getRawX();
                        last[1] = ev.getRawY();
                        listener.onVkCameraDrag(dx, dy);
                    }
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    setBtnPressed(tv, false);
                    dispatchSingle(label, false);
                    return true;
            }
            return true;
        });
        addView(tv);
    }

    private void addScrollKey(String label, float rx, float ry, int radiusDp, int W, int H, SharedPreferences sp) {
        int w = dp(radiusDp * 2);
        int h = dp(radiusDp * 3.6f);
        TextView tv = new TextView(getContext());
        tv.setText("⇅\n滚轮");
        tv.setTextColor(Color.WHITE);
        tv.setTextSize(10f);
        tv.setGravity(Gravity.CENTER);
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(0xA6242429);
        gd.setCornerRadius(dp(12));
        gd.setStroke(dp(1), 0x4DFFFFFF);
        tv.setBackground(gd);
        LayoutParams lp = new LayoutParams(w, h);
        lp.leftMargin = Math.max(0, Math.min(W - w, Math.round(rx / 100f * W - w / 2f)));
        lp.topMargin = Math.max(0, Math.min(H - h, Math.round(ry / 100f * H - h / 2f)));
        tv.setLayoutParams(lp);

        final float[] lastY = new float[1];
        final float[] editDown = new float[4];
        tv.setOnTouchListener((v, ev) -> {
            if (editMode) return handleDragEdit(v, label, ev, editDown, W, H, sp);
            if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) {
                lastY[0] = ev.getRawY();
                return true;
            } else if (ev.getActionMasked() == MotionEvent.ACTION_MOVE) {
                float dy = ev.getRawY() - lastY[0];
                lastY[0] = ev.getRawY();
                if (listener != null) listener.onVkScroll(Math.round(-dy * 4f));
                return true;
            }
            return true;
        });
        addView(tv);
    }

    private void addQuickZoomButton(String label, String disp, float rx, float ry, int radiusDp, int W, int H, SharedPreferences sp) {
        int size = dp(radiusDp * 2);
        TextView tv = makeRoundBtn(disp, size);
        LayoutParams lp = new LayoutParams(size, size);
        lp.leftMargin = Math.max(0, Math.min(W - size, Math.round(rx / 100f * W - size / 2f)));
        lp.topMargin = Math.max(0, Math.min(H - size, Math.round(ry / 100f * H - size / 2f)));
        tv.setLayoutParams(lp);
        final float[] editDown = new float[4];
        tv.setOnTouchListener((v, ev) -> {
            if (editMode) return handleDragEdit(v, label, ev, editDown, W, H, sp);
            if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) {
                setBtnPressed(tv, true);
                if (listener != null) listener.onVkQuickZoom(true);
            } else if (ev.getActionMasked() == MotionEvent.ACTION_UP || ev.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                setBtnPressed(tv, false);
                if (listener != null) listener.onVkQuickZoom(false);
            }
            return true;
        });
        addView(tv);
    }

    private boolean handleDragEdit(View v, String label, MotionEvent ev, float[] st, int W, int H, SharedPreferences sp) {
        LayoutParams lp = (LayoutParams) v.getLayoutParams();
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                st[0] = ev.getRawX();
                st[1] = ev.getRawY();
                st[2] = lp.leftMargin;
                st[3] = lp.topMargin;
                return true;
            case MotionEvent.ACTION_MOVE:
                lp.leftMargin = Math.max(0, Math.min(W - v.getWidth(), Math.round(st[2] + ev.getRawX() - st[0])));
                lp.topMargin = Math.max(0, Math.min(H - v.getHeight(), Math.round(st[3] + ev.getRawY() - st[1])));
                v.setLayoutParams(lp);
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                float cxPct = (lp.leftMargin + v.getWidth() / 2f) * 100f / Math.max(1, W);
                float cyPct = (lp.topMargin + v.getHeight() / 2f) * 100f / Math.max(1, H);
                sp.edit().putFloat(label + "_x", cxPct).putFloat(label + "_y", cyPct).apply();
                return true;
        }
        return false;
    }

    private TextView makeRoundBtn(String text, int size) {
        TextView tv = new TextView(getContext());
        tv.setText(text);
        tv.setTextSize(text.length() >= 3 ? 10f : 12f);
        tv.setTextColor(Color.WHITE);
        tv.setGravity(Gravity.CENTER);
        setBtnPressed(tv, false);
        return tv;
    }

    private void setBtnPressed(TextView tv, boolean pressed) {
        GradientDrawable gd = new GradientDrawable();
        gd.setShape(GradientDrawable.OVAL);
        gd.setColor(pressed ? 0x993A7BFC : 0xA6242429);
        gd.setStroke(dp(1), pressed ? 0xFF8CB8FF : (editMode ? 0xFF3A7BFC : 0x4DFFFFFF));
        tv.setBackground(gd);
    }

    private void dispatchSingle(String label, boolean down) {
        if (listener == null) return;
        if ("MOUSE_PRIMARY".equals(label)) listener.onVkMouseButton("left", down);
        else if ("MOUSE_SECONDARY".equals(label)) listener.onVkMouseButton("right", down);
        else listener.onVkKeyEvent(label.replace("_LEFT", ""), down);
    }

    private class JoystickView extends View {
        private final int size;
        private final String label;
        private final SharedPreferences sp;
        private final Paint ringPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint knobPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float knobDx = 0f, knobDy = 0f;
        private final Set<String> heldKeys = new HashSet<>();
        private final float[] editDown = new float[4];

        JoystickView(Context ctx, int size, String label, SharedPreferences sp) {
            super(ctx);
            this.size = size;
            this.label = label;
            this.sp = sp;
            ringPaint.setStyle(Paint.Style.FILL);
            ringPaint.setColor(0x66242429);
            knobPaint.setStyle(Paint.Style.FILL);
            knobPaint.setColor(0xD93A7BFC);
            textPaint.setColor(0xCCFFFFFF);
            textPaint.setTextSize(dp(10));
            textPaint.setTextAlign(Paint.Align.CENTER);
        }

        @Override
        protected void onDraw(Canvas c) {
            float r = size / 2f;
            c.drawCircle(r, r, r - dp(2), ringPaint);
            ringPaint.setStyle(Paint.Style.STROKE);
            ringPaint.setStrokeWidth(dp(1.2f));
            ringPaint.setColor(0x55FFFFFF);
            c.drawCircle(r, r, r - dp(2), ringPaint);
            ringPaint.setStyle(Paint.Style.FILL);
            ringPaint.setColor(0x66242429);

            c.drawText("W", r, dp(16), textPaint);
            c.drawText("S", r, size - dp(8), textPaint);
            c.drawText("A", dp(12), r + dp(4), textPaint);
            c.drawText("D", size - dp(12), r + dp(4), textPaint);

            c.drawCircle(r + knobDx, r + knobDy, size * 0.22f, knobPaint);
        }

        @Override
        public boolean onTouchEvent(MotionEvent ev) {
            if (editMode) return handleDragEdit(this, label, ev, editDown, VirtualKeyOverlayView.this.getWidth(), VirtualKeyOverlayView.this.getHeight(), sp);
            float r = size / 2f;
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                case MotionEvent.ACTION_MOVE:
                    float dx = ev.getX() - r;
                    float dy = ev.getY() - r;
                    float dist = (float) Math.hypot(dx, dy);
                    float maxR = r * 0.65f;
                    if (dist > maxR && dist > 1f) {
                        dx = dx * maxR / dist;
                        dy = dy * maxR / dist;
                    }
                    knobDx = dx;
                    knobDy = dy;
                    updateHeld(dx, dy, dist);
                    invalidate();
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    knobDx = 0f;
                    knobDy = 0f;
                    updateHeld(0f, 0f, 0f);
                    invalidate();
                    return true;
            }
            return true;
        }

        private void updateHeld(float dx, float dy, float dist) {
            Set<String> next = new HashSet<>();
            float thresh = size * 0.12f;
            if (dist > thresh) {
                if (dy < -thresh * 0.8f) next.add("W");
                if (dy > thresh * 0.8f) next.add("S");
                if (dx < -thresh * 0.8f) next.add("A");
                if (dx > thresh * 0.8f) next.add("D");
            }
            if (listener != null) {
                for (String old : heldKeys) {
                    if (!next.contains(old)) listener.onVkKeyEvent(old, false);
                }
                for (String n : next) {
                    if (!heldKeys.contains(n)) listener.onVkKeyEvent(n, true);
                }
            }
            heldKeys.clear();
            heldKeys.addAll(next);
        }
    }
}
