package com.yg.nnremote.ui.kit;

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
import android.widget.TextView;

/** 串流界面的设计令牌与小工具。 */
public final class Ui {
    private Ui() {}

    // 品牌与状态色
    public static final int BRAND = 0xFF3A7BFC;        // Brand1 / brand6
    public static final int BRAND_PRESS = 0xFF275BD6;  // brand7
    public static final int BRAND_LIGHT = 0xFF639CFF;  // brand5（选中文字）
    public static final int GREEN = 0xFF33DD36;
    public static final int RED = 0xFFE63E24;

    // 串流深色层
    public static final int PANEL_BG = 0xE6242429;     // drawable/a5 控制中心面板
    public static final int TOOLBAR_BG = 0xB2000000;   // black_alpha_70 工具栏
    public static final int CARD = 0xE5626269;         // grey2_alpha_90 卡片/行底
    public static final int CARD_PRESS = 0xF231353C;
    public static final int CARD_DISABLED = 0xB2626269;
    public static final int DIVIDER = 0x4D86898E;
    public static final int HEADER_LINE = 0xCC3F3F3F;  // toolbar_item_area_header_line
    public static final int TEXT = 0xFFFFFFFF;
    public static final int TEXT_70 = 0xB2FFFFFF;
    public static final int TEXT_60 = 0x99FFFFFF;
    public static final int TEXT_50 = 0x80FFFFFF;
    public static final int TEXT_DISABLED = 0xFF8A8D91; // grey3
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

    public static Drawable rippleMaskOnly(int rippleColor) {
        return new RippleDrawable(ColorStateList.valueOf(rippleColor), null, new ColorDrawable(Color.WHITE));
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
