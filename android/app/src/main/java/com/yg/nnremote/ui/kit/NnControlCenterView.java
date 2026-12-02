package com.yg.nnremote.ui.kit;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Outline;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.view.animation.DecelerateInterpolator;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

import com.yg.nnremote.R;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayDeque;
import java.util.Deque;

/**
 * 串流控制中心（底部弹出面板）。
 * 呈现：全屏透明点击拦截层（不压暗）+ 贴边面板 #E6242429，无圆角无描边。
 *   竖屏：贴底，宽满，高 = 容器高 × 0.38（平板 0.42）；横屏：贴右，整高，宽 = max(容器宽 × 0.34, 274dp)（平板 340dp）。
 *   容器 = 屏幕扣除工具栏所在一侧。
 * 动画：面板进入无动画、退出淡出 200ms；子页从右侧滑入 200ms，返回时淡出 200ms。
 */
public class NnControlCenterView extends FrameLayout {

    public interface Host {
        // 顶部动作行
        void quit();
        void rotate();
        boolean isAudioOn();
        void toggleAudio();
        void microphone();
        boolean isViewOnly();
        void toggleViewOnly();
        void floatWindow();
        boolean isFullscreen();
        void toggleFullscreen();
        // 操作
        String controlMode();
        void setControlMode(String mode);
        boolean isVkOn();
        void setVk(boolean on);
        boolean isThumbMouseOn();
        void setThumbMouse(boolean on);
        boolean isMouseButtonsOn();
        void setMouseButtons(boolean on);
        // 显示
        int fps();
        void setFps(int fps);
        int bitrateMbps();
        String qualityPreset(); // auto|hd|uhd|origin|custom
        void setQualityPreset(String preset);
        void setCustomBitrate(int mbps);
        JSONArray displays();
        int activeDisplay();
        void switchDisplay(int index);
        void adaptPhoneScreen();
        void restoreResolution();
        void resetZoom();
        // 安全
        boolean autoLockOnExit();
        void setAutoLockOnExit(boolean on);
        boolean privacyOn();
        void setPrivacy(boolean on);
        void pullClipboard();
        void pushClipboard();
        // 文件
        void listFiles(String path, java.util.function.Consumer<JSONObject> cb);
        void downloadFile(String remotePath, String name);
        void pickUpload(Runnable onDone);
        // 更多
        boolean hudOn();
        void setHud(boolean on);
        String statsText();
        int autoHideOption(); // 1 按键映射启用时隐藏 / 2 全局隐藏 / 0 不隐藏
        void setAutoHideOption(int option);
        void annotation();
        void gestureGuide();
        boolean autoIme();
        void setAutoIme(boolean on);
        void vkEditLayout();
        void vkResetLayout();
        int vkOpacity();
        void setVkOpacity(int pct, boolean commit);
        String engineName();
        void switchEngine();
        // 系统快捷操作
        void lockDesktop();
        void reboot();
        void shutdown();
        void sendShortcut(String action);
        // 生命周期
        void onControlCenterVisibilityChanged(boolean visible);
    }

    private final float d;
    private final FrameLayout container;
    private final FrameLayout pageStack;
    private final Deque<View> stack = new ArrayDeque<>();
    private Host host;
    private boolean portrait = true;
    private int insetBottom, insetEnd;
    private boolean showing;

    public NnControlCenterView(Context c) {
        super(c);
        d = Ui.dpf(c, 1);
        setVisibility(GONE);
        setClickable(true);
        setOnClickListener(v -> hide());

        container = new FrameLayout(c);
        container.setBackgroundResource(R.drawable.nn_ic_a5);
        container.setClickable(true);
        addView(container);
        pageStack = new FrameLayout(c);
        container.addView(pageStack, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT));
    }

    public void setHost(Host h) { this.host = h; }

    public boolean isShowing() { return showing; }

    /** 工具栏占据的区域：竖屏为底部高度，横屏为右侧宽度。 */
    public void applyLayout(boolean portrait, int toolbarBottomPx, int toolbarEndPx) {
        boolean rotated = this.portrait != portrait;
        this.portrait = portrait;
        insetBottom = toolbarBottomPx;
        insetEnd = toolbarEndPx;
        requestLayoutPanel();
        // 动作方砖尺寸随横竖屏变化（77dp / 53dp），旋转后等面板重新布局再重建主页
        if (rotated && showing) post(this::refresh);
    }

    private void requestLayoutPanel() {
        post(() -> {
            int w = getWidth(), h = getHeight();
            if (w <= 0 || h <= 0) return;
            boolean tablet = NnToolbarView.isTablet(getContext());
            LayoutParams lp = (LayoutParams) container.getLayoutParams();
            if (portrait) {
                int ch = h - insetBottom;
                lp.width = LayoutParams.MATCH_PARENT;
                lp.height = Math.round(ch * (tablet ? 0.42f : 0.38f));
                lp.gravity = Gravity.BOTTOM;
                lp.bottomMargin = insetBottom;
                lp.rightMargin = 0;
            } else {
                int cw = w - insetEnd;
                lp.width = tablet ? Math.round(340 * d) : Math.max(Math.round(cw * 0.34f), Math.round(274 * d));
                lp.height = LayoutParams.MATCH_PARENT;
                lp.gravity = Gravity.END;
                lp.rightMargin = insetEnd;
                lp.bottomMargin = 0;
            }
            container.setLayoutParams(lp);
        });
    }

    /** 与 requestLayoutPanel 相同的宽度规则（不依赖尚未完成的布局）。 */
    private int expectedPanelWidth() {
        int w = getWidth() > 0 ? getWidth() : getResources().getDisplayMetrics().widthPixels;
        if (portrait) return w;
        if (NnToolbarView.isTablet(getContext())) return Math.round(340 * d);
        return Math.max(Math.round((w - insetEnd) * 0.34f), Math.round(274 * d));
    }

    @Override
    protected void onSizeChanged(int w, int h, int ow, int oh) {
        super.onSizeChanged(w, h, ow, oh);
        requestLayoutPanel();
        if (showing && ow > 0 && w != ow) post(this::refresh);
    }

    public void show() {
        showing = true;
        animate().cancel();
        setAlpha(1f);
        pageStack.removeAllViews();
        stack.clear();
        View main = buildMainPage();
        stack.push(main);
        pageStack.addView(main);
        setVisibility(VISIBLE);
        requestLayoutPanel();
        if (host != null) host.onControlCenterVisibilityChanged(true);
    }

    public void hide() {
        if (!showing) return;
        showing = false;
        animate().cancel();
        animate().alpha(0f).setDuration(200).withEndAction(() -> {
            setVisibility(GONE);
            setAlpha(1f);
            pageStack.removeAllViews();
            stack.clear();
        }).start();
        if (host != null) host.onControlCenterVisibilityChanged(false);
    }

    public void hideImmediately() {
        showing = false;
        animate().cancel();
        setVisibility(GONE);
        pageStack.removeAllViews();
        stack.clear();
    }

    public void toggle() {
        if (showing) hide();
        else show();
    }

    /** 返回键：子页先回上一层，主页则关闭。 */
    public boolean onBack() {
        if (!showing) return false;
        if (stack.size() > 1) popPage();
        else hide();
        return true;
    }

    /** 重新构建当前主页（状态变化后调用）。 */
    public void refresh() {
        if (!showing) return;
        if (stack.size() == 1) {
            View old = stack.pop();
            int scroll = old instanceof ScrollView ? old.getScrollY() : 0;
            pageStack.removeView(old);
            View main = buildMainPage();
            stack.push(main);
            pageStack.addView(main, 0);
            if (main instanceof ScrollView) main.post(() -> main.scrollTo(0, scroll));
        }
    }

    // ================================================================ 页面导航

    private void pushPage(String title, View content) {
        LinearLayout page = new LinearLayout(getContext());
        page.setOrientation(LinearLayout.VERTICAL);
        page.setClickable(true);
        // 面板底色是半透明的 a5（由 container 提供），下层页必须隐藏，否则会透出来
        final View below = stack.isEmpty() ? null : stack.peek();
        if (below != null) {
            below.animate().cancel();
            below.animate().alpha(0f).setDuration(200).withEndAction(() -> {
                if (stack.peek() != below) below.setVisibility(INVISIBLE);
            }).start();
        }
        page.addView(header(title));
        ScrollView sv = new ScrollView(getContext());
        sv.setVerticalScrollBarEnabled(true);
        sv.setFillViewport(true);
        LinearLayout body = column();
        int ph = contentPaddingH();
        body.setPadding(ph, Math.round(2 * d), ph, Math.round(40 * d));
        body.setMinimumHeight(Math.round(300 * d));
        body.addView(content, new LinearLayout.LayoutParams(-1, -2));
        sv.addView(body, new ScrollView.LayoutParams(-1, -2));
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        stack.push(page);
        pageStack.addView(page, new LayoutParams(-1, -1));
        page.setTranslationX(container.getWidth() > 0 ? container.getWidth() : 400 * d);
        page.animate().translationX(0f).setDuration(200).setInterpolator(new DecelerateInterpolator()).start();
    }

    private void popPage() {
        if (stack.size() <= 1) return;
        View top = stack.pop();
        top.animate().alpha(0f).setDuration(200).withEndAction(() -> pageStack.removeView(top)).start();
        View below = stack.peek();
        if (below != null) {
            below.animate().cancel();
            below.setVisibility(VISIBLE);
            below.animate().alpha(1f).setDuration(200).start();
        }
        if (stack.size() == 1) refresh();
    }

    /** 子页内容替换（文件浏览进入子目录时用）。 */
    private void replaceTopPage(String title, View content) {
        if (stack.size() > 1) {
            View top = stack.pop();
            pageStack.removeView(top);
        }
        pushPageNoAnim(title, content);
    }

    private void pushPageNoAnim(String title, View content) {
        pushPage(title, content);
        View top = stack.peek();
        if (top != null) {
            top.animate().cancel();
            top.setTranslationX(0f);
        }
        for (View v : stack) {
            if (v != top) {
                v.animate().cancel();
                v.setAlpha(0f);
                v.setVisibility(INVISIBLE);
            }
        }
    }

    private View header(String title) {
        Context c = getContext();
        FrameLayout h = new FrameLayout(c);
        h.setLayoutParams(new LinearLayout.LayoutParams(-1, Math.round(36 * d) + 1));
        ImageView back = new ImageView(c);
        back.setImageResource(R.drawable.nn_ic_r2);
        int p = Math.round(6 * d);
        back.setPadding(p + Math.round(6 * d), p + Math.round(6 * d), p + Math.round(6 * d), p + Math.round(6 * d));
        back.setBackgroundResource(R.drawable.nn_ic_rq);
        back.setContentDescription("返回");
        back.setOnClickListener(v -> popPage());
        LayoutParams blp = new LayoutParams(Math.round(36 * d), Math.round(36 * d));
        blp.leftMargin = Math.round(4 * d);
        h.addView(back, blp);
        TextView t = Ui.bold(Ui.text(c, title, 12, Ui.TEXT));
        t.setGravity(Gravity.CENTER);
        h.addView(t, new LayoutParams(-1, Math.round(36 * d)));
        View line = new View(c);
        line.setBackgroundColor(Ui.HEADER_LINE);
        LayoutParams llp = new LayoutParams(-1, 1);
        llp.gravity = Gravity.BOTTOM;
        h.addView(line, llp);
        return h;
    }

    // ================================================================ 主页

    private int contentPaddingH() {
        if (!portrait) return Math.round(16 * d);
        int w = getWidth() > 0 ? getWidth() : getResources().getDisplayMetrics().widthPixels;
        return Math.round(w * 0.05f);
    }

    private View buildMainPage() {
        Context c = getContext();
        ScrollView sv = new ScrollView(c);
        sv.setVerticalScrollBarEnabled(true);
        sv.setClickable(true);
        LinearLayout col = column();
        int ph = contentPaddingH();
        col.setPadding(ph, Math.round(2 * d), ph, Math.round(40 * d));
        col.setClipToPadding(false);
        col.setClipChildren(false);
        sv.addView(col, new ScrollView.LayoutParams(-1, -2));
        if (host == null) return sv;

        // 1. 顶部动作行
        // 动作行横向滚动时出血到面板边缘：负外边距抵消内容内边距，再用内边距让首项对齐
        LinearLayout.LayoutParams arLp = lpMatchWrap(Math.round(12 * d));
        arLp.leftMargin = -contentPaddingH();
        arLp.rightMargin = -contentPaddingH();
        col.addView(actionRow(), arLp);

        // 2. 操作
        col.addView(sectionTitle("操作"));
        boolean viewOnly = host.isViewOnly();
        LinearLayout vkCard = card();
        NnSwitch[] vkSw = new NnSwitch[1];
        vkCard.addView(switchRow("按键映射", "启用后可在画面上使用游戏按键操作", host.isVkOn(), (s, on) -> {
            host.setVk(on);
            refresh();
        }, vkSw));
        if (viewOnly) vkSw[0].setEnabled(false);
        col.addView(vkCard, lpMatchWrap(0));

        LinearLayout mouseCard = card();
        String mode = host.controlMode();
        boolean touch = "touch_mode".equals(mode);
        View tabs = tabs(new String[]{"屏幕触控", "鼠标指针"}, touch ? 0 : 1, i -> {
            host.setControlMode(i == 0 ? "touch_mode" : "pointer_mode");
            refresh();
        }, !viewOnly && !host.isVkOn());
        mouseCard.addView(tabs);
        if (touch) {
            mouseCard.addView(switchRow("虚拟鼠标", null, host.isThumbMouseOn(), (s, on) -> host.setThumbMouse(on), null));
        } else {
            mouseCard.addView(switchRow("显示鼠标按键", null, host.isMouseButtonsOn(), (s, on) -> host.setMouseButtons(on), null));
        }
        col.addView(mouseCard, lpMatchWrap(Math.round(8 * d)));

        // 3. 一级入口
        LinearLayout entries = card();
        entries.addView(entryRow(R.drawable.nn_ic_lg, "显示", qualitySummary(), v -> openDisplay()));
        entries.addView(rowDivider());
        entries.addView(entryRow(R.drawable.nn_ic_re, "安全", null, v -> openSafety()));
        entries.addView(rowDivider());
        entries.addView(entryRow(R.drawable.nn_ic_gp, "外设与存储", null, v -> openFiles("")));
        entries.addView(rowDivider());
        entries.addView(entryRow(R.drawable.nn_ic_du, "更多", null, v -> openMore()));
        col.addView(entries, lpMatchWrap(Math.round(12 * d)));

        // 4. 系统快捷操作
        LinearLayout sc = card();
        sc.addView(entryRow(0, "系统快捷操作", null, v -> openShortcuts()));
        col.addView(sc, lpMatchWrap(Math.round(12 * d)));
        return sv;
    }

    private String qualitySummary() {
        String p = host.qualityPreset();
        String q;
        switch (p) {
            case "hd": q = "高清"; break;
            case "uhd": q = "超清"; break;
            case "origin": q = "原画"; break;
            case "custom": q = host.bitrateMbps() + " Mbps"; break;
            default: q = "自动"; break;
        }
        return q + " · " + host.fps() + "帧";
    }

    private View actionRow() {
        Context c = getContext();
        HorizontalScrollView hs = new HorizontalScrollView(c);
        hs.setHorizontalScrollBarEnabled(false);
        hs.setOverScrollMode(OVER_SCROLL_NEVER);
        hs.setClipToPadding(false);
        hs.setPadding(contentPaddingH(), 0, contentPaddingH(), 0);
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(LinearLayout.HORIZONTAL);
        hs.addView(row);

        boolean tablet = NnToolbarView.isTablet(c);
        int base = Math.round((tablet ? 68 : portrait ? 77 : 53) * d);
        int gap = Math.round(8 * d);
        int panelW = expectedPanelWidth();
        int avail = panelW - 2 * contentPaddingH();
        int size = Math.min(base, (avail - 3 * gap) / 4);
        if (size < Math.round(48 * d)) size = Math.round(48 * d);

        addTile(row, size, gap, R.drawable.nn_ic_es, "退出远控", false, v -> host.quit());
        addTile(row, size, gap, R.drawable.nn_ic_ew, "旋转屏幕", false, v -> host.rotate());
        addTile(row, size, gap, R.drawable.nn_ic_bz, "声音", host.isAudioOn(), v -> { host.toggleAudio(); refresh(); });
        addTile(row, size, gap, R.drawable.ic_nn_microphone, "麦克风", false, v -> host.microphone());
        addTile(row, size, gap, R.drawable.nn_ic_g1, "仅观看", host.isViewOnly(), v -> { host.toggleViewOnly(); refresh(); });
        addTile(row, size, gap, R.drawable.nn_ic_cq, "小窗模式", false, v -> host.floatWindow());
        addTile(row, size, 0, R.drawable.nn_ic_eb, "全屏窗口", host.isFullscreen(), v -> { host.toggleFullscreen(); refresh(); });
        return hs;
    }

    private void addTile(LinearLayout row, int size, int gapAfter, int icon, String title, boolean selected, OnClickListener l) {
        Context c = getContext();
        LinearLayout t = new LinearLayout(c);
        t.setOrientation(LinearLayout.VERTICAL);
        t.setGravity(Gravity.CENTER);
        t.setBackgroundResource(R.drawable.nn_ic_q5);
        t.setSelected(selected);
        ImageView iv = new ImageView(c);
        iv.setImageResource(icon);
        iv.setSelected(selected);
        iv.setDuplicateParentStateEnabled(true);
        t.addView(iv, new LinearLayout.LayoutParams(Math.round(24 * d), Math.round(24 * d)));
        TextView tv = Ui.text(c, title, 9, Color.WHITE);
        tv.setTextColor(getResources().getColorStateList(R.color.nn_ic_text_toolbar_button_selector, null));
        tv.setGravity(Gravity.CENTER);
        tv.setMaxLines(1);
        tv.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-2, -2);
        tlp.topMargin = Math.round(4 * d);
        t.addView(tv, tlp);
        t.setOnClickListener(l);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(size, size);
        lp.rightMargin = gapAfter;
        row.addView(t, lp);
    }

    // ================================================================ 子页：显示

    private void openDisplay() {
        pushPage("显示", buildDisplayContent());
    }

    private View buildDisplayContent() {
        LinearLayout col = column();
        col.addView(sectionTitle("帧率与画面"));
        LinearLayout card = card();
        int[] fpsVals = {30, 60, 90, 120, 144};
        String[] fpsLbl = new String[fpsVals.length];
        int fpsSel = 1;
        for (int i = 0; i < fpsVals.length; i++) {
            fpsLbl[i] = fpsVals[i] + " 帧";
            if (fpsVals[i] == host.fps()) fpsSel = i;
        }
        card.addView(tabs(fpsLbl, fpsSel, i -> {
            host.setFps(fpsVals[i]);
            rebuildTop("显示", buildDisplayContent());
        }, true));
        card.addView(rowDivider());
        boolean custom = "custom".equals(host.qualityPreset());
        card.addView(tabs(new String[]{"预设画质", "自定义码率"}, custom ? 1 : 0, i -> {
            if (i == 1 && !"custom".equals(host.qualityPreset())) host.setCustomBitrate(host.bitrateMbps());
            if (i == 0 && "custom".equals(host.qualityPreset())) host.setQualityPreset("auto");
            rebuildTop("显示", buildDisplayContent());
        }, true));
        card.addView(rowDivider());
        if (!custom) {
            String[] keys = {"auto", "hd", "uhd", "origin"};
            String[] lbl = {"自动", "高清", "超清", "原画"};
            int sel = 0;
            for (int i = 0; i < keys.length; i++) if (keys[i].equals(host.qualityPreset())) sel = i;
            card.addView(tabs(lbl, sel, i -> {
                host.setQualityPreset(keys[i]);
                rebuildTop("显示", buildDisplayContent());
            }, true));
        } else {
            card.addView(bitrateSlider());
        }
        col.addView(card, lpMatchWrap(0));

        // 多显示屏管理
        col.addView(sectionTitle("多显示屏管理"));
        TextView hint = Ui.text(getContext(), "Ctrl + Alt + ←/→ 快速切换屏幕", 11, Ui.TEXT_50);
        LinearLayout.LayoutParams hlp = lpMatchWrap(0);
        hlp.bottomMargin = Math.round(8 * d);
        col.addView(hint, hlp);
        LinearLayout list = card();
        JSONArray ds = host.displays();
        int n = Math.max(1, ds.length());
        for (int i = 0; i < n; i++) {
            final int idx = i;
            JSONObject o = ds.optJSONObject(i);
            String name = "屏幕" + (i + 1) + (o != null ? ("  " + o.optInt("width") + "×" + o.optInt("height")) : "");
            boolean active = i == host.activeDisplay();
            if (i > 0) list.addView(rowDivider());
            list.addView(checkRow(name, active, v -> {
                host.switchDisplay(idx);
                rebuildTop("显示", buildDisplayContent());
            }));
        }
        col.addView(list, lpMatchWrap(0));

        col.addView(sectionTitle("画面调整"));
        LinearLayout adj = card();
        adj.addView(entryRow(0, "适配手机屏幕比例", null, v -> host.adaptPhoneScreen()));
        adj.addView(rowDivider());
        adj.addView(entryRow(0, "恢复电脑分辨率", null, v -> host.restoreResolution()));
        adj.addView(rowDivider());
        adj.addView(entryRow(0, "重置画面缩放", null, v -> host.resetZoom()));
        col.addView(adj, lpMatchWrap(0));
        return col;
    }

    private static int seekToMbps(int p) {
        int[] s = {0, 19, 35, 45, 49, 50};
        int[] b = {1, 20, 100, 200, 400, 500};
        if (p <= 0) return b[0];
        if (p >= 50) return b[5];
        for (int i = 0; i < s.length - 1; i++) {
            if (p <= s[i + 1]) {
                float t = (p - s[i]) / (float) (s[i + 1] - s[i]);
                return Math.round(b[i] + t * (b[i + 1] - b[i]));
            }
        }
        return 20;
    }

    private static int mbpsToSeek(int mbps) {
        for (int p = 0; p <= 50; p++) if (seekToMbps(p) >= mbps) return p;
        return 50;
    }

    private View bitrateSlider() {
        Context c = getContext();
        LinearLayout box = column();
        box.setBackgroundResource(R.drawable.nn_ic_qq);
        int p = Math.round(12 * d);
        box.setPadding(p, p, p, p);
        TextView val = Ui.text(c, host.bitrateMbps() + " Mbps", 13, Ui.TEXT);
        box.addView(val);
        SeekBar sb = new SeekBar(c);
        sb.setMax(50);
        sb.setProgress(mbpsToSeek(host.bitrateMbps()));
        sb.setProgressTintList(android.content.res.ColorStateList.valueOf(Ui.BRAND));
        sb.setThumbTintList(android.content.res.ColorStateList.valueOf(Color.WHITE));
        sb.setProgressBackgroundTintList(android.content.res.ColorStateList.valueOf(0x33FFFFFF));
        sb.setPadding(0, Math.round(8 * d), 0, Math.round(8 * d));
        sb.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int pr, boolean f) { val.setText(seekToMbps(pr) + " Mbps"); }
            @Override public void onStartTrackingTouch(SeekBar s) {}
            @Override public void onStopTrackingTouch(SeekBar s) { host.setCustomBitrate(seekToMbps(s.getProgress())); }
        });
        box.addView(sb, lpMatchWrap(Math.round(4 * d)));
        FrameLayout ends = new FrameLayout(c);
        TextView l = Ui.text(c, "极致省流", 11, Ui.TEXT_60);
        TextView r = Ui.text(c, "超清画质", 11, Ui.TEXT_60);
        ends.addView(l, new LayoutParams(-2, -2, Gravity.START));
        ends.addView(r, new LayoutParams(-2, -2, Gravity.END));
        box.addView(ends, lpMatchWrap(0));
        return box;
    }

    // ================================================================ 子页：安全

    private void openSafety() {
        LinearLayout col = column();
        LinearLayout c1 = card();
        c1.addView(switchRow("远程结束后，被控端锁屏", null, host.autoLockOnExit(), (s, on) -> host.setAutoLockOnExit(on), null));
        col.addView(c1, lpMatchWrap(Math.round(5 * d)));
        LinearLayout c2 = card();
        c2.addView(switchRow("被控端防窥模式", "开启后，使被控端显示屏进入黑屏状态，更好地保护隐私。",
                host.privacyOn(), (s, on) -> host.setPrivacy(on), null));
        col.addView(c2, lpMatchWrap(Math.round(8 * d)));
        col.addView(sectionTitle("同步剪贴板"));
        LinearLayout c3 = card();
        c3.addView(entryRow(0, "获取电脑剪贴板到手机", null, v -> host.pullClipboard()));
        c3.addView(rowDivider());
        c3.addView(entryRow(0, "发送手机剪贴板到电脑", null, v -> host.pushClipboard()));
        col.addView(c3, lpMatchWrap(0));
        pushPage("安全", col);
    }

    // ================================================================ 子页：文件

    private void openFiles(String path) {
        LinearLayout col = column();
        TextView loading = Ui.text(getContext(), "正在读取电脑共享目录…", 12, Ui.TEXT_50);
        col.addView(loading, lpMatchWrap(Math.round(12 * d)));
        View cur = stack.peek();
        boolean onFilesPage = stack.size() > 1 && cur != null && "files".equals(cur.getTag());
        if (onFilesPage) replaceTopPage("外设与存储", col);
        else pushPage("外设与存储", col);
        View top = stack.peek();
        if (top != null) top.setTag("files");
        host.listFiles(path, data -> post(() -> fillFiles(col, data)));
    }

    private void fillFiles(LinearLayout col, JSONObject data) {
        col.removeAllViews();
        if (data == null) {
            col.addView(Ui.text(getContext(), "读取失败，请确认电脑端服务在线", 12, Ui.TEXT_50), lpMatchWrap(Math.round(12 * d)));
            return;
        }
        String cur = data.optString("path", "");
        String parent = data.optString("parent", "");
        col.addView(Ui.text(getContext(), cur.isEmpty() ? "电脑共享目录" : cur, 11, Ui.TEXT_50), lpMatchWrap(Math.round(10 * d)));
        LinearLayout ops = card();
        ops.addView(entryRow(0, "上传文件到电脑", null, v -> host.pickUpload(() -> post(() -> openFiles(cur)))));
        if (!parent.isEmpty() || !cur.isEmpty()) {
            ops.addView(rowDivider());
            ops.addView(entryRow(0, "返回上一级", null, v -> openFiles(parent)));
        }
        col.addView(ops, lpMatchWrap(Math.round(8 * d)));
        JSONArray entries = data.optJSONArray("entries");
        if (entries == null || entries.length() == 0) {
            col.addView(Ui.text(getContext(), "此目录为空", 12, Ui.TEXT_50), lpMatchWrap(Math.round(12 * d)));
            return;
        }
        LinearLayout list = card();
        int limit = Math.min(200, entries.length());
        for (int i = 0; i < limit; i++) {
            JSONObject it = entries.optJSONObject(i);
            if (it == null) continue;
            boolean dir = it.optBoolean("is_dir");
            String name = it.optString("name");
            String rp = it.optString("path");
            if (list.getChildCount() > 0) list.addView(rowDivider());
            list.addView(entryRow(dir ? R.drawable.ic_yellow_folder : R.drawable.icon_file_other, name,
                    dir ? null : "下载", v -> {
                        if (dir) openFiles(rp);
                        else host.downloadFile(rp, name);
                    }));
        }
        col.addView(list, lpMatchWrap(Math.round(8 * d)));
    }

    // ================================================================ 子页：更多

    private void openMore() {
        pushPage("更多", buildMoreContent());
    }

    private View buildMoreContent() {
        LinearLayout col = column();
        LinearLayout c1 = card();
        c1.addView(entryRow(0, "文件传输", null, v -> openFiles("")));
        c1.addView(rowDivider());
        c1.addView(entryRow(0, "网络状态", null, v -> openNetwork()));
        c1.addView(rowDivider());
        c1.addView(entryRow(0, "小窗模式", null, v -> host.floatWindow()));
        c1.addView(rowDivider());
        c1.addView(entryRow(0, "批注", null, v -> host.annotation()));
        col.addView(c1, lpMatchWrap(Math.round(5 * d)));

        col.addView(sectionTitle("自动隐藏工具栏"));
        LinearLayout c2 = card();
        int opt = host.autoHideOption();
        int[] opts = {1, 2, 0};
        String[] lbl = {"按键映射启用时隐藏", "全局隐藏", "不隐藏"};
        for (int i = 0; i < opts.length; i++) {
            final int o = opts[i];
            if (i > 0) c2.addView(rowDivider());
            c2.addView(checkRow(lbl[i], opt == o, v -> {
                host.setAutoHideOption(o);
                rebuildTop("更多", buildMoreContent());
            }));
        }
        col.addView(c2, lpMatchWrap(0));

        LinearLayout c3 = card();
        c3.addView(entryRow(0, "高级选项", null, v -> openAdvanced()));
        c3.addView(rowDivider());
        c3.addView(entryRow(0, "操控指南", null, v -> host.gestureGuide()));
        col.addView(c3, lpMatchWrap(Math.round(12 * d)));
        return col;
    }

    private void openNetwork() {
        LinearLayout col = column();
        LinearLayout c1 = card();
        c1.addView(switchRow("常驻显示网络状态", null, host.hudOn(), (s, on) -> host.setHud(on), null));
        col.addView(c1, lpMatchWrap(Math.round(5 * d)));
        TextView stats = Ui.text(getContext(), host.statsText(), 12, Ui.TEXT_70);
        stats.setLineSpacing(Math.round(4 * d), 1f);
        stats.setFontFeatureSettings("tnum");
        col.addView(stats, lpMatchWrap(Math.round(12 * d)));
        Runnable tick = new Runnable() {
            @Override public void run() {
                if (!stats.isAttachedToWindow()) return;
                stats.setText(host.statsText());
                stats.postDelayed(this, 1000);
            }
        };
        stats.postDelayed(tick, 1000);
        pushPage("网络状态", col);
    }

    private void openAdvanced() {
        pushPage("高级选项", buildAdvancedContent());
    }

    private View buildAdvancedContent() {
        LinearLayout col = column();
        LinearLayout c1 = card();
        c1.addView(switchRow("点击电脑输入框自动弹出键盘", "nn远程扩展：检测到电脑端文本框获得焦点时自动弹出手机键盘",
                host.autoIme(), (s, on) -> host.setAutoIme(on), null));
        col.addView(c1, lpMatchWrap(Math.round(5 * d)));

        col.addView(sectionTitle("按键映射"));
        LinearLayout c2 = card();
        c2.addView(entryRow(0, "调整按键位置", null, v -> host.vkEditLayout()));
        c2.addView(rowDivider());
        c2.addView(entryRow(0, "恢复默认按键", null, v -> host.vkResetLayout()));
        c2.addView(rowDivider());
        LinearLayout op = column();
        op.setBackgroundResource(R.drawable.nn_ic_qq);
        int p = Math.round(12 * d);
        op.setPadding(p, p, p, p);
        TextView ol = Ui.text(getContext(), "按键不透明度：" + host.vkOpacity() + "%", 13, Ui.TEXT);
        op.addView(ol);
        SeekBar sb = new SeekBar(getContext());
        sb.setMax(80);
        sb.setProgress(Math.max(0, Math.min(80, host.vkOpacity() - 20)));
        sb.setProgressTintList(android.content.res.ColorStateList.valueOf(Ui.BRAND));
        sb.setThumbTintList(android.content.res.ColorStateList.valueOf(Color.WHITE));
        sb.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int pr, boolean f) {
                ol.setText("按键不透明度：" + (20 + pr) + "%");
                host.setVkOpacity(20 + pr, false);
            }
            @Override public void onStartTrackingTouch(SeekBar s) {}
            @Override public void onStopTrackingTouch(SeekBar s) { host.setVkOpacity(20 + s.getProgress(), true); }
        });
        op.addView(sb, lpMatchWrap(Math.round(6 * d)));
        c2.addView(op);
        col.addView(c2, lpMatchWrap(0));

        col.addView(sectionTitle("串流"));
        LinearLayout c3 = card();
        c3.addView(entryRow(0, "切换串流引擎", host.engineName(), v -> {
            host.switchEngine();
            rebuildTop("高级选项", buildAdvancedContent());
        }));
        col.addView(c3, lpMatchWrap(0));
        return col;
    }

    // ================================================================ 子页：系统快捷操作

    private void openShortcuts() {
        LinearLayout col = column();
        LinearLayout c1 = card();
        c1.addView(entryRow(0, "锁定桌面", null, v -> host.lockDesktop()));
        c1.addView(rowDivider());
        c1.addView(entryRow(0, "重启电脑", null, v -> host.reboot()));
        c1.addView(rowDivider());
        c1.addView(entryRow(0, "关机", null, v -> host.shutdown()));
        col.addView(c1, lpMatchWrap(Math.round(5 * d)));
        LinearLayout c2 = card();
        c2.addView(entryRow(0, "任务管理器", null, v -> host.sendShortcut("task_manager")));
        col.addView(c2, lpMatchWrap(Math.round(12 * d)));
        col.addView(sectionTitle("常用快捷键"));
        LinearLayout c3 = card();
        String[][] items = {{"显示桌面", "win_d"}, {"展示所有窗口", "show_windows"}, {"切换窗口（Alt + Tab）", "alt_tab"},
                {"截图", "screenshot"}, {"关闭当前窗口", "close_window"}};
        for (int i = 0; i < items.length; i++) {
            final String act = items[i][1];
            if (i > 0) c3.addView(rowDivider());
            c3.addView(entryRow(0, items[i][0], null, v -> host.sendShortcut(act)));
        }
        col.addView(c3, lpMatchWrap(0));
        pushPage("系统快捷操作", col);
    }

    private void rebuildTop(String title, View content) {
        if (stack.size() > 1) {
            View top = stack.pop();
            pageStack.removeView(top);
        }
        pushPageNoAnim(title, content);
    }

    // ================================================================ 组件

    private LinearLayout column() {
        LinearLayout l = new LinearLayout(getContext());
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    private LinearLayout.LayoutParams lpMatchWrap(int topMargin) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = topMargin;
        return lp;
    }

    private TextView sectionTitle(String s) {
        TextView t = Ui.text(getContext(), s, 12, Ui.TEXT_50);
        LinearLayout.LayoutParams lp = lpMatchWrap(Math.round(16 * d));
        lp.bottomMargin = Math.round(8 * d);
        t.setLayoutParams(lp);
        return t;
    }

    /** 圆角 8dp 裁剪的卡片容器。 */
    private LinearLayout card() {
        LinearLayout l = column();
        final float r = 8 * d;
        l.setClipToOutline(true);
        l.setOutlineProvider(new ViewOutlineProvider() {
            @Override public void getOutline(View view, Outline outline) {
                outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), r);
            }
        });
        return l;
    }

    private View rowDivider() {
        FrameLayout f = new FrameLayout(getContext());
        f.setBackgroundColor(Ui.CARD);
        View line = new View(getContext());
        line.setBackgroundColor(Ui.DIVIDER);
        LayoutParams lp = new LayoutParams(-1, Math.max(1, Math.round(d)));
        lp.leftMargin = lp.rightMargin = Math.round(12 * d);
        f.addView(line, lp);
        f.setLayoutParams(new LinearLayout.LayoutParams(-1, Math.max(1, Math.round(d))));
        return f;
    }

    /** f1：标题 13sp + 可选描述 11sp + 右侧 GVSwitch，padding 12/16dp，底 drawable/qq。 */
    private View switchRow(String title, String desc, boolean checked, NnSwitch.OnChange l, NnSwitch[] out) {
        Context c = getContext();
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackgroundResource(R.drawable.nn_ic_qq);
        row.setPadding(Math.round(12 * d), Math.round(16 * d), Math.round(12 * d), Math.round(16 * d));
        LinearLayout texts = column();
        TextView t = Ui.text(c, title, 13, Ui.TEXT);
        t.setTextColor(getResources().getColorStateList(R.color.nn_ic_text_toolbar_title_selector, null));
        texts.addView(t);
        if (desc != null) {
            TextView dv = Ui.text(c, desc, 11, Ui.TEXT_50);
            dv.setTextColor(getResources().getColorStateList(R.color.nn_ic_text_toolbar_desc_selector, null));
            dv.setLineSpacing(Math.round(2 * d), 1f);
            LinearLayout.LayoutParams dlp = lpMatchWrap(Math.round(4 * d));
            texts.addView(dv, dlp);
        }
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(0, -2, 1f);
        tlp.rightMargin = Math.round(8 * d);
        row.addView(texts, tlp);
        NnSwitch sw = new NnSwitch(c);
        sw.setCheckedSilently(checked);
        sw.setOnChange(l);
        row.addView(sw);
        row.setOnClickListener(v -> sw.setChecked(!sw.isChecked(), true));
        if (out != null) out[0] = sw;
        return row;
    }

    /** e4：最小高 48dp，左右 12dp，图标+标题 13sp（间距 8dp），右侧 12sp 次要文字 + 箭头 a3，底 drawable/sp。 */
    private View entryRow(int icon, String title, String value, OnClickListener l) {
        Context c = getContext();
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(Math.round(48 * d));
        row.setBackgroundResource(R.drawable.nn_ic_sp);
        row.setPadding(Math.round(12 * d), 0, Math.round(12 * d), 0);
        TextView t = Ui.text(c, title, 13, Ui.TEXT);
        t.setTextColor(getResources().getColorStateList(R.color.nn_ic_text_toolbar_title_selector, null));
        t.setSingleLine(true);
        t.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        if (icon != 0) {
            Drawable dr = getResources().getDrawable(icon, null);
            int s = Math.round(20 * d);
            dr.setBounds(0, 0, s, s);
            t.setCompoundDrawablesRelative(dr, null, null, null);
            t.setCompoundDrawablePadding(Math.round(8 * d));
        }
        row.addView(t, new LinearLayout.LayoutParams(0, -2, 1f));
        TextView v = Ui.text(c, value == null ? "" : value, 12, Ui.TEXT_70);
        Drawable arrow = getResources().getDrawable(R.drawable.nn_ic_a3, null);
        arrow.setBounds(0, 0, arrow.getIntrinsicWidth(), arrow.getIntrinsicHeight());
        v.setCompoundDrawablesRelative(null, null, arrow, null);
        v.setCompoundDrawablePadding(Math.round(8 * d));
        LinearLayout.LayoutParams vlp = new LinearLayout.LayoutParams(-2, -2);
        vlp.leftMargin = Math.round(8 * d);
        row.addView(v, vlp);
        row.setOnClickListener(l);
        return row;
    }

    /** 单选行：选中时右侧显示品牌蓝 ✓。 */
    private View checkRow(String title, boolean checked, OnClickListener l) {
        Context c = getContext();
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(Math.round(48 * d));
        row.setBackgroundResource(R.drawable.nn_ic_sp);
        row.setPadding(Math.round(12 * d), 0, Math.round(12 * d), 0);
        TextView t = Ui.text(c, title, 13, checked ? Ui.BRAND_LIGHT : Ui.TEXT);
        row.addView(t, new LinearLayout.LayoutParams(0, -2, 1f));
        TextView mark = Ui.text(c, checked ? "✓" : "", 14, Ui.BRAND_LIGHT);
        mark.setTypeface(Typeface.DEFAULT_BOLD);
        row.addView(mark);
        row.setOnClickListener(l);
        return row;
    }

    public interface IntCallback { void on(int i); }

    /** TextTabLayout：48dp 高，等分页签，选中白色加粗 + 品牌蓝下划线（16×2dp），未选中 60% 白。 */
    private View tabs(String[] labels, int selected, IntCallback cb, boolean enabled) {
        Context c = getContext();
        LinearLayout row = new LinearLayout(c);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setBackgroundColor(Ui.CARD);
        row.setLayoutParams(new LinearLayout.LayoutParams(-1, Math.round(48 * d)));
        for (int i = 0; i < labels.length; i++) {
            final int idx = i;
            FrameLayout tab = new FrameLayout(c);
            tab.setBackground(Ui.rippleMaskOnly(0x14FFFFFF));
            TextView t = Ui.text(c, labels[i], 13, i == selected ? Ui.TEXT : Ui.TEXT_60);
            if (i == selected) t.setTypeface(Typeface.DEFAULT_BOLD);
            t.setGravity(Gravity.CENTER);
            t.setMaxLines(1);
            tab.addView(t, new LayoutParams(-1, -1));
            if (i == selected) {
                View ind = new View(c);
                GradientDrawable g = Ui.round(Ui.BRAND, d);
                ind.setBackground(g);
                LayoutParams ilp = new LayoutParams(Math.round(16 * d), Math.round(2 * d));
                ilp.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
                ilp.bottomMargin = Math.round(6 * d);
                tab.addView(ind, ilp);
            }
            tab.setEnabled(enabled);
            if (!enabled) tab.setAlpha(0.4f);
            tab.setOnClickListener(v -> { if (idx != selected) cb.on(idx); });
            row.addView(tab, new LinearLayout.LayoutParams(0, -1, 1f));
        }
        return row;
    }

    @SuppressWarnings("unused")
    private static void setSize(View v, int w, int h) {
        ViewGroup.LayoutParams lp = v.getLayoutParams();
        if (lp == null) lp = new ViewGroup.LayoutParams(w, h);
        lp.width = w;
        lp.height = h;
        v.setLayoutParams(lp);
    }

    @SuppressWarnings("unused")
    private float sp(float v) {
        return TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, v, getResources().getDisplayMetrics());
    }
}
