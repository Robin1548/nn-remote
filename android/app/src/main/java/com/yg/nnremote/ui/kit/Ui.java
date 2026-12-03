package com.yg.nnremote.ui.kit;

import android.animation.AnimatorInflater;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.graphics.drawable.StateListDrawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.animation.AnimationUtils;
import android.view.animation.Interpolator;
import android.widget.TextView;

import com.yg.nnremote.R;

/** UI Moments 风格设计令牌与统一工具（覆盖浅色主界面与深炭串流界面）。 */
public final class Ui {
    private Ui() {}

    // 品牌与状态色（仅用于主动作 / 在线 / 选中 / 告警语义）
    public static final int BRAND = 0xFF3A7BFC;        // Brand1 / brand6
    public static final int BRAND_PRESS = 0xFF2463E6;  // brand7
    public static final int BRAND_LIGHT = 0xFF639CFF;  // brand5（深色下选中文字）
    public static final int BRAND_SOFT = 0xFFEBF2FF;   // 浅色品牌微底
    public static final int GREEN = 0xFF22C55E;
    public static final int AMBER = 0xFFE09A2B;
    public static final int AMBER_DARK = 0xFFFFC46B;
    public static final int RED = 0xFFF2555A;

    // 浅色单色层（#FAFAFA / #FFFFFF / #F2F2F3 / #18181B）
    public static final int LIGHT_BG = 0xFFEEF0F4;
    public static final int LIGHT_CARD = 0xFFFFFFFF;
    public static final int LIGHT_SURFACE = 0xFFF2F2F3;
    public static final int LIGHT_PILL = 0xFFE7E7E9;
    public static final int LIGHT_LINE = 0x1718181B;        // ~9% 发丝线
    public static final int LIGHT_LINE_STRONG = 0x3318181B; // ~20% 描边
    public static final int LIGHT_TEXT = 0xFF18181B;
    public static final int LIGHT_TEXT_2 = 0xFF45454B;
    public static final int LIGHT_TEXT_3 = 0xFF6B6B72;

    // 串流深炭单色层（#0B0B0C / #111113 / #161618 / #222225）
    public static final int DARK_BG = 0xFF0B0B0C;
    public static final int DARK_SURFACE = 0xFF161618;
    public static final int DARK_RAISED = 0xFF222225;
    public static final int DARK_LINE = 0x17FAFAFA;         // ~9% 发丝线
    public static final int DARK_LINE_STRONG = 0x33FAFAFA;  // ~20% 描边
    public static final int PANEL_BG = 0xE6242429;          // drawable/a5 控制中心面板
    public static final int TOOLBAR_BG = 0xB2000000;        // black_alpha_70 工具栏
    public static final int CARD = 0xE5626269;              // grey2_alpha_90 卡片/行底
    public static final int CARD_PRESS = 0xF231353C;
    public static final int CARD_DISABLED = 0xB2626269;
    public static final int DIVIDER = 0x4D86898E;
    public static final int HEADER_LINE = 0xCC3F3F3F;       // toolbar_item_area_header_line
    public static final int TEXT = 0xFFFAFAFA;
    public static final int TEXT_70 = 0xB8FAFAFA;
    public static final int TEXT_60 = 0x99FAFAFA;
    public static final int TEXT_50 = 0x80FAFAFA;
    public static final int TEXT_DISABLED = 0xFF96969D;     // grey3
    public static final int SWITCH_OFF = 0x99626269;
    public static final int SWITCH_OFF_BORDER = 0xB223272D;

    public static int dp(Context c, float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, c.getResources().getDisplayMetrics()));
    }

    public static float dpf(Context c, float v) {
        return TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, c.getResources().getDisplayMetrics());
    }

    public static GradientDrawable round(int color, float radiusPx) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(radiusPx);
        return g;
    }

    public static GradientDrawable roundStroke(int color, int strokeColor, int strokePx, float radiusPx) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(radiusPx);
        if (strokePx > 0 && strokeColor != 0) {
            g.setStroke(strokePx, strokeColor);
        }
        return g;
    }

    public static GradientDrawable topRoundStroke(int color, int strokeColor, int strokePx, float topRadiusPx) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadii(new float[]{
                topRadiusPx, topRadiusPx,
                topRadiusPx, topRadiusPx,
                0f, 0f,
                0f, 0f
        });
        if (strokePx > 0 && strokeColor != 0) {
            g.setStroke(strokePx, strokeColor);
        }
        return g;
    }

    /** 正常 / 按下 / 禁用 三态纯色背景（drawable/sp、qq 同款）。 */
    public static Drawable pressable(int normal, int pressed, int disabled, float radiusPx) {
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[]{-android.R.attr.state_enabled}, round(disabled, radiusPx));
        s.addState(new int[]{android.R.attr.state_pressed}, round(pressed, radiusPx));
        s.addState(new int[]{android.R.attr.state_selected, android.R.attr.state_pressed}, round(BRAND_PRESS, radiusPx));
        s.addState(new int[]{android.R.attr.state_selected}, round(BRAND, radiusPx));
        s.addState(new int[]{}, round(normal, radiusPx));
        return s;
    }

    public static Drawable ripple(int rippleColor, Drawable content, Drawable mask) {
        return new RippleDrawable(ColorStateList.valueOf(rippleColor), content, mask);
    }

    public static Drawable rippleRound(int rippleColor, int fillColor, int strokeColor, int strokePx, float radiusPx) {
        Drawable content = roundStroke(fillColor, strokeColor, strokePx, radiusPx);
        Drawable mask = round(Color.WHITE, radiusPx);
        return new RippleDrawable(ColorStateList.valueOf(rippleColor), content, mask);
    }

    public static Drawable rippleMaskOnly(int rippleColor) {
        return new RippleDrawable(ColorStateList.valueOf(rippleColor), null, new ColorDrawable(Color.WHITE));
    }

    public static void applyPressScale(View v) {
        if (v == null) return;
        try {
            v.setStateListAnimator(AnimatorInflater.loadStateListAnimator(v.getContext(), R.animator.nn_press_scale));
        } catch (Exception ignored) {}
    }

    public static Interpolator ease(Context c) {
        return AnimationUtils.loadInterpolator(c, R.interpolator.nn_ease);
    }

    public static Interpolator spring(Context c) {
        return AnimationUtils.loadInterpolator(c, R.interpolator.nn_spring);
    }

    public static TextView text(Context c, CharSequence s, float sp, int color) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        t.setIncludeFontPadding(false);
        return t;
    }

    public static TextView bold(TextView t) {
        t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    /** 等宽数字，防止 FPS / RTT / 计数跳动时排版抖动。 */
    public static TextView tnum(TextView t) {
        t.setFontFeatureSettings("tnum");
        return t;
    }

    /** 等宽字体 + 等宽数字，用于配对码 / IP / 端口 / 延迟等技术读数。 */
    public static TextView mono(TextView t) {
        t.setTypeface(Typeface.MONOSPACE);
        t.setFontFeatureSettings("tnum");
        return t;
    }

    public static View divider(Context c, int color, int heightPx) {
        View v = new View(c);
        v.setBackgroundColor(color);
        v.setMinimumHeight(heightPx);
        return v;
    }

    public static int gravityCenter() {
        return Gravity.CENTER;
    }
}
