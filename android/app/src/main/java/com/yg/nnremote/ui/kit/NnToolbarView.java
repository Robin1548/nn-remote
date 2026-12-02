package com.yg.nnremote.ui.kit;

import android.content.Context;
import android.content.res.Configuration;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.yg.nnremote.R;

import java.util.ArrayList;
import java.util.List;

/**
 * 串流贴边工具栏。
 * 竖屏：贴底，高 60dp，横排且 RTL（第 1 槽"操作"在最右）；横屏：贴右，宽 72dp（平板 64dp），竖排。
 * 底色 #B2000000；单项：ripple #4DA0A0A0（4dp）、图标 24dp alpha .7、文字 9sp 最多 2 行、左右内距 18dp；
 * 文字色 启用 #B2FFFFFF / 禁用 #8A8D91 / 选中 #639CFF。
 */
public class NnToolbarView extends LinearLayout {

    public static final String CONTROL = "control", KEYBOARD = "keyboard", DESKTOP = "desktop",
            WINDOWS = "windows", ANNOTATION = "annotation", AUDIO = "audio";

    public enum Mode { NORMAL, GAME, VIEW_ONLY }

    public interface Listener { void onToolbarItem(String key); }

    private static final class Item {
        String key;
        LinearLayout root;
        ImageView icon;
        TextView title;
    }

    private final List<Item> items = new ArrayList<>();
    private Listener listener;
    private boolean portrait = true;
    private Mode mode = Mode.NORMAL;
    private int navInset = 0;

    public NnToolbarView(Context c) {
        super(c);
        setBackgroundColor(Ui.TOOLBAR_BG);
        setClickable(true);
        for (int i = 0; i < 4; i++) items.add(createItem());
        setMode(Mode.NORMAL);
        applyOrientation(true);
    }

    public void setListener(Listener l) { this.listener = l; }

    public static boolean isTablet(Context c) {
        Configuration cfg = c.getResources().getConfiguration();
        int size = cfg.screenLayout & Configuration.SCREENLAYOUT_SIZE_MASK;
        return size >= Configuration.SCREENLAYOUT_SIZE_LARGE && cfg.smallestScreenWidthDp >= 600;
    }

    /** 横屏宽度（px）。 */
    public int barWidthPx() { return Ui.dp(getContext(), isTablet(getContext()) ? 64 : 72); }

    /** 竖屏高度（px，不含导航栏）。 */
    public int barHeightPx() { return Ui.dp(getContext(), 60); }

    public void setNavInset(int px) {
        navInset = Math.max(0, px);
        applyOrientation(portrait);
    }

    private Item createItem() {
        Context c = getContext();
        Item it = new Item();
        it.root = new LinearLayout(c);
        it.root.setOrientation(VERTICAL);
        it.root.setGravity(Gravity.CENTER);
        it.root.setBackgroundResource(R.drawable.nn_ic_hj);
        it.icon = new ImageView(c);
        it.icon.setAlpha(0.7f);
        it.root.addView(it.icon, new LayoutParams(Ui.dp(c, 24), Ui.dp(c, 24)));
        it.title = new TextView(c);
        it.title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 9);
        it.title.setMaxLines(2);
        it.title.setEllipsize(android.text.TextUtils.TruncateAt.END);
        it.title.setGravity(Gravity.CENTER);
        it.title.setIncludeFontPadding(false);
        int ph = Ui.dp(c, 18);
        it.title.setPadding(ph, Ui.dp(c, 3), ph, 0);
        it.root.addView(it.title, new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT));
        it.root.setOnClickListener(v -> {
            if (listener != null && it.key != null && v.isEnabled()) listener.onToolbarItem(it.key);
        });
        addView(it.root);
        return it;
    }

    public void applyOrientation(boolean portrait) {
        this.portrait = portrait;
        setOrientation(portrait ? HORIZONTAL : VERTICAL);
        setLayoutDirection(portrait ? LAYOUT_DIRECTION_RTL : LAYOUT_DIRECTION_LTR);
        setPadding(0, 0, 0, portrait ? navInset : 0);
        for (Item it : items) {
            LayoutParams lp = portrait
                    ? new LayoutParams(0, LayoutParams.MATCH_PARENT, 1f)
                    : new LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f);
            it.root.setLayoutParams(lp);
        }
        android.widget.FrameLayout.LayoutParams flp = new android.widget.FrameLayout.LayoutParams(
                portrait ? android.widget.FrameLayout.LayoutParams.MATCH_PARENT : barWidthPx(),
                portrait ? barHeightPx() + navInset : android.widget.FrameLayout.LayoutParams.MATCH_PARENT);
        flp.gravity = portrait ? Gravity.BOTTOM : Gravity.END;
        setLayoutParams(flp);
    }

    /** 各形态的槽位：NORMAL/GAME = 操作、键盘、显示桌面、展示所有窗口；VIEW_ONLY = 操作、批注。 */
    public void setMode(Mode m) {
        mode = m;
        String[] keys;
        switch (m) {
            case VIEW_ONLY: keys = new String[]{CONTROL, ANNOTATION, null, null}; break;
            case GAME:
            case NORMAL:
            default: keys = new String[]{CONTROL, KEYBOARD, DESKTOP, WINDOWS}; break;
        }
        for (int i = 0; i < items.size(); i++) bind(items.get(i), keys[i]);
    }

    public Mode getMode() { return mode; }

    private void bind(Item it, String key) {
        // 同一槽位重新绑定同一功能时保留选中/禁用态（旋转、模式刷新不应丢失"操作"高亮）
        boolean same = key != null && key.equals(it.key);
        boolean keepSel = same && it.root.isSelected();
        boolean keepEn = !same || it.root.isEnabled();
        it.key = key;
        if (key == null) {
            it.root.setVisibility(GONE);
            return;
        }
        it.root.setVisibility(VISIBLE);
        int icon;
        String title;
        switch (key) {
            case CONTROL: icon = R.drawable.nn_ic_ri; title = "操作"; break;
            case KEYBOARD: icon = R.drawable.nn_ic_fb; title = "键盘"; break;
            case DESKTOP: icon = R.drawable.nn_ic_su; title = "显示桌面"; break;
            case WINDOWS: icon = R.drawable.nn_ic_hp; title = "展示所有窗口"; break;
            case ANNOTATION: icon = R.drawable.nn_ic_os; title = "批注"; break;
            case AUDIO: icon = R.drawable.nn_ic_bz; title = "声音"; break;
            default: icon = 0; title = key; break;
        }
        it.icon.setImageResource(icon);
        it.title.setText(title);
        setItemState(it, keepEn, keepSel);
    }

    public void setItemEnabled(String key, boolean enabled) {
        for (Item it : items) if (key.equals(it.key)) setItemState(it, enabled, it.root.isSelected());
    }

    public void setItemSelected(String key, boolean selected) {
        for (Item it : items) if (key.equals(it.key)) setItemState(it, it.root.isEnabled(), selected);
    }

    private void setItemState(Item it, boolean enabled, boolean selected) {
        it.root.setEnabled(enabled);
        it.root.setSelected(selected);
        it.icon.setSelected(selected);
        it.icon.setEnabled(enabled);
        int color = !enabled ? Ui.TEXT_DISABLED : selected ? Ui.BRAND_LIGHT : Ui.TEXT_70;
        it.title.setTextColor(color);
    }

    /** 第 1 槽（操作）图标在父容器中的位置，用于悬浮球初始定位。 */
    public float[] firstItemIconPos(View parent) {
        Item it = items.get(0);
        int[] a = new int[2], b = new int[2];
        it.icon.getLocationInWindow(a);
        parent.getLocationInWindow(b);
        return new float[]{a[0] - b[0], a[1] - b[1]};
    }

    public boolean isPortraitLayout() { return portrait; }
}
