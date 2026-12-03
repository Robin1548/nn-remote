package com.yg.nnremote.ui;

import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.util.AttributeSet;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.Window;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.limelight.nvstream.NvConnection;
import com.limelight.nvstream.input.KeyboardPacket;
import com.yg.nnremote.R;
import com.yg.nnremote.core.NnConfig;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 串流页键盘面板（输入法 / 快捷键 / 电脑键盘三个 Tab）：
 * - 默认打开【输入法】Tab：直接唤起手机原生系统输入法，配合 InvisibleImeEditText 实时无感上屏中英文、
 *   退格、回车，彻底取消“先打进小文本框再点发送”的割裂步骤！
 * - 顶部 44dp 三 Tab 导航条（输入法 | 快捷键 | 电脑键盘 + 关闭 X），紧贴系统输入法上方。
 * - 【输入法】模式下紧贴一行 36dp 轻量化电脑辅助微条（Esc/Tab/Ctrl/Alt/Shift/Win/方向键/粘贴/全选）。
 * - 【快捷键】与【电脑键盘】Tab 切换时自动收起系统输入法，键位来自 assets/keyboard/*.json，支持三态粘滞修饰键。
 */
public class NnKeyboardView extends LinearLayout {
    public interface Callback {
        void onSendUnicodeText(String text);
        void onSendKey(int androidKeyCode, String fallbackName, boolean down, Set<String> modifiers);
        void onSendSystemShortcut(String action);
        void onVisibilityChanged(boolean visible);
    }

    private Callback callback;
    private NnConfig cfg;
    private final float density;

    private TextView topTabIme, topTabQuick, topTabFull;
    private View indIme, indQuick, indFull;
    private LinearLayout panelIme, panelQuick, panelFull, fullKbContainer;
    private LinearLayout rowImeAssist, rowMods, rowMacros, rowFuncs;
    private InvisibleImeEditText invisibleIme;
    private Window hostWindow;
    private Button subTabMain, subTabSym, subTabFn;

    private final Map<String, Integer> modStates = new HashMap<>();
    private final Map<String, List<Button>> modButtons = new HashMap<>();
    private final List<Button> mainShiftableButtons = new ArrayList<>();
    private String topTab = "ime"; // 默认进入输入法
    private String fullSubTab = "main"; // main | symbol | fn
    private boolean shiftVisual = false;
    private boolean capsLockOn = false;
    private boolean openedByAutoFocus = false;
    private String hostOsType = "";
    private final List<Button> winLabelButtons = new ArrayList<>();

    public NnKeyboardView(Context ctx) {
        this(ctx, null);
    }

    public NnKeyboardView(Context ctx, AttributeSet attrs) {
        super(ctx, attrs);
        setOrientation(VERTICAL);
        setBackgroundColor(0xF5161618);
        density = ctx.getResources().getDisplayMetrics().density;
        buildShell();
    }

    public void init(NnConfig cfg, Callback cb) {
        this.cfg = cfg;
        this.callback = cb;
    }

    /** 适配目标主机系统：Linux 主机下将 Win 键显示为 Super，并在快捷键区提供终端高频组合键。 */
    public void setHostOs(String osType) {
        this.hostOsType = osType == null ? "" : osType.trim().toLowerCase(java.util.Locale.ROOT);
        String label = "linux".equals(this.hostOsType) ? "Super" : "Win";
        for (Button b : winLabelButtons) {
            if (b != null) b.setText(label);
        }
    }

    /** 生命周期切后台/销毁时安全释放修饰键并清除所有延迟按键回调，防止远程主机卡键或回调泄漏。 */
    public void releaseForLifecycle() {
        removeCallbacks(null);
        releaseAllModifiers();
    }

    /** 销毁时解绑外部常驻 IME 桥，避免内存泄漏。 */
    public void detachImeBridge() {
        removeCallbacks(null);
        if (invisibleIme != null) {
            invisibleIme.setImeBridgeListener(null);
        }
        callback = null;
        hostWindow = null;
    }

    /**
     * 绑定常驻在 streamRoot 且始终 VISIBLE 的全局 InvisibleImeEditText（解决小米 HyperOS 拒弹问题）
     */
    public void bindExternalImeBridge(InvisibleImeEditText externalBridge, Window window) {
        this.hostWindow = window;
        if (externalBridge != null) {
            // 移除面板内置的兜底桥：两个可聚焦 EditText 并存会抢焦点，导致输入法连到错误的 InputConnection
            if (this.invisibleIme != null && this.invisibleIme != externalBridge
                    && this.invisibleIme.getParent() instanceof android.view.ViewGroup) {
                this.invisibleIme.setImeBridgeListener(null);
                ((android.view.ViewGroup) this.invisibleIme.getParent()).removeView(this.invisibleIme);
            }
            this.invisibleIme = externalBridge;
            attachImeBridgeListener(externalBridge);
        }
    }

    private void attachImeBridgeListener(InvisibleImeEditText bridge) {
        bridge.setImeBridgeListener(new InvisibleImeEditText.ImeBridgeListener() {
            @Override
            public void onCommitUnicodeText(String text) {
                if (callback == null || text == null || text.isEmpty()) return;
                Set<String> activeMods = getActiveModifiers();
                if (!activeMods.isEmpty() && text.length() == 1) {
                    char ch = Character.toUpperCase(text.charAt(0));
                    if ((ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9')) {
                        int kc = (ch >= 'A') ? (KeyEvent.KEYCODE_A + (ch - 'A')) : (KeyEvent.KEYCODE_0 + (ch - '0'));
                        emitTapKey(kc, String.valueOf(ch), false, bridge);
                        return;
                    }
                }
                callback.onSendUnicodeText(text);
            }

            @Override
            public void onSpecialKey(int androidKeyCode, String fallbackName) {
                emitTapKey(androidKeyCode, fallbackName, false, bridge);
            }
        });
    }

    private int dp(float v) {
        return Math.round(v * density);
    }

    private GradientDrawable rounded(int color, int radiusDp, int strokeColor) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(color);
        gd.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) gd.setStroke(Math.max(1, dp(0.75f)), strokeColor);
        return gd;
    }

    private void buildShell() {
        // 顶部 1dp 柔和发丝分隔线
        View topBorder = new View(getContext());
        topBorder.setBackgroundColor(0x1FFAFAFA);
        topBorder.setLayoutParams(new LayoutParams(LayoutParams.MATCH_PARENT, Math.max(1, dp(0.75f))));
        addView(topBorder);

        // 1. 正版 44dp 顶栏：输入法 | 快捷键 | 电脑键盘 + 关闭 X
        LinearLayout topBar = new LinearLayout(getContext());
        topBar.setOrientation(HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setBackgroundColor(0xFF161618);
        topBar.setPadding(dp(8), 0, dp(8), 0);
        topBar.setLayoutParams(new LayoutParams(LayoutParams.MATCH_PARENT, dp(44)));

        LinearLayout tabImeBox = makeTopTab("输入法", "ime");
        topTabIme = (TextView) tabImeBox.getChildAt(0);
        indIme = tabImeBox.getChildAt(1);

        LinearLayout tabQuickBox = makeTopTab("快捷键", "quick");
        topTabQuick = (TextView) tabQuickBox.getChildAt(0);
        indQuick = tabQuickBox.getChildAt(1);

        LinearLayout tabFullBox = makeTopTab("电脑键盘", "full");
        topTabFull = (TextView) tabFullBox.getChildAt(0);
        indFull = tabFullBox.getChildAt(1);

        topBar.addView(tabImeBox);
        topBar.addView(tabQuickBox);
        topBar.addView(tabFullBox);

        View spacer = new View(getContext());
        spacer.setLayoutParams(new LayoutParams(0, 1, 1f));
        topBar.addView(spacer);

        // 备用内置隐形桥（若未绑定外部常驻桥时兜底）
        invisibleIme = new InvisibleImeEditText(getContext());
        invisibleIme.setLayoutParams(new LayoutParams(dp(12), dp(12)));
        attachImeBridgeListener(invisibleIme);
        topBar.addView(invisibleIme);

        ImageView btnClose = new ImageView(getContext());
        btnClose.setImageResource(R.drawable.ic_touchpad_close);
        btnClose.setPadding(dp(10), dp(10), dp(10), dp(10));
        btnClose.setLayoutParams(new LayoutParams(dp(40), dp(40)));
        btnClose.setOnClickListener(v -> hide());
        topBar.addView(btnClose);
        addView(topBar);

        // 2. Panel IME（紧贴系统软键盘上方的极简电脑快捷辅助单行，无多余输入框）
        panelIme = new LinearLayout(getContext());
        panelIme.setOrientation(VERTICAL);
        panelIme.setBackgroundColor(0xFF111113);
        panelIme.setPadding(dp(8), dp(4), dp(8), dp(6));

        HorizontalScrollView imeAssistScroll = new HorizontalScrollView(getContext());
        imeAssistScroll.setHorizontalScrollBarEnabled(false);
        rowImeAssist = new LinearLayout(getContext());
        rowImeAssist.setOrientation(HORIZONTAL);
        rowImeAssist.setGravity(Gravity.CENTER_VERTICAL);
        imeAssistScroll.addView(rowImeAssist);
        panelIme.addView(imeAssistScroll);
        addView(panelIme);

        // 3. Panel Quick（快捷键面板）
        panelQuick = new LinearLayout(getContext());
        panelQuick.setOrientation(VERTICAL);
        panelQuick.setBackgroundColor(0xFF111113);
        panelQuick.setPadding(dp(8), dp(8), dp(8), dp(10));
        panelQuick.setVisibility(GONE);

        HorizontalScrollView sv1 = new HorizontalScrollView(getContext());
        sv1.setHorizontalScrollBarEnabled(false);
        rowMods = new LinearLayout(getContext());
        rowMods.setOrientation(HORIZONTAL);
        rowMods.setPadding(0, dp(2), 0, dp(4));
        sv1.addView(rowMods);
        panelQuick.addView(sv1);

        HorizontalScrollView sv2 = new HorizontalScrollView(getContext());
        sv2.setHorizontalScrollBarEnabled(false);
        rowMacros = new LinearLayout(getContext());
        rowMacros.setOrientation(HORIZONTAL);
        rowMacros.setPadding(0, dp(2), 0, dp(4));
        sv2.addView(rowMacros);
        panelQuick.addView(sv2);

        HorizontalScrollView sv3 = new HorizontalScrollView(getContext());
        sv3.setHorizontalScrollBarEnabled(false);
        rowFuncs = new LinearLayout(getContext());
        rowFuncs.setOrientation(HORIZONTAL);
        rowFuncs.setPadding(0, dp(2), 0, 0);
        sv3.addView(rowFuncs);
        panelQuick.addView(sv3);
        addView(panelQuick);

        // 4. Panel Full（电脑全键盘：主键盘 / 符号 / Fn）
        panelFull = new LinearLayout(getContext());
        panelFull.setOrientation(VERTICAL);
        panelFull.setBackgroundColor(0xFF111113);
        panelFull.setPadding(dp(6), dp(6), dp(6), dp(8));
        panelFull.setVisibility(GONE);

        LinearLayout subTabs = new LinearLayout(getContext());
        subTabs.setOrientation(HORIZONTAL);
        subTabs.setPadding(dp(4), 0, dp(4), dp(6));
        subTabMain = makeChip("主键盘", 0xFF3A7BFC, Color.WHITE, 64, 30);
        subTabSym = makeChip("符号", 0xFF222225, Color.WHITE, 52, 30);
        subTabFn = makeChip("Fn", 0xFF222225, Color.WHITE, 46, 30);
        subTabMain.setOnClickListener(v -> switchFullSubTab("main"));
        subTabSym.setOnClickListener(v -> switchFullSubTab("symbol"));
        subTabFn.setOnClickListener(v -> switchFullSubTab("fn"));
        subTabs.addView(subTabMain);
        subTabs.addView(subTabSym);
        subTabs.addView(subTabFn);
        panelFull.addView(subTabs);

        fullKbContainer = new LinearLayout(getContext());
        fullKbContainer.setOrientation(VERTICAL);
        panelFull.addView(fullKbContainer);
        addView(panelFull);

        populateImeAssistRow();
        populateQuickRows();
        updateTopTabVisuals("ime");
    }

    private LinearLayout makeTopTab(String title, String key) {
        LinearLayout box = new LinearLayout(getContext());
        box.setOrientation(VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(14), 0, dp(14), 0);
        box.setLayoutParams(new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.MATCH_PARENT));

        TextView tv = new TextView(getContext());
        tv.setText(title);
        tv.setTextSize(14f);
        tv.setSingleLine(true);
        tv.setTextColor(0xB8FAFAFA);
        tv.setLayoutParams(new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT));
        box.addView(tv);

        View ind = new View(getContext());
        LayoutParams ilp = new LayoutParams(dp(22), dp(2.5f));
        ilp.topMargin = dp(4);
        ind.setLayoutParams(ilp);
        ind.setBackgroundColor(0xFF3A7BFC);
        ind.setVisibility(INVISIBLE);
        box.addView(ind);

        box.setOnClickListener(v -> {
            openedByAutoFocus = false;
            switchTopTab(key, true);
        });
        return box;
    }

    private void updateTopTabVisuals(String key) {
        topTab = key;
        panelIme.setVisibility("ime".equals(key) ? VISIBLE : GONE);
        panelQuick.setVisibility("quick".equals(key) ? VISIBLE : GONE);
        panelFull.setVisibility("full".equals(key) ? VISIBLE : GONE);

        topTabIme.setTextColor("ime".equals(key) ? 0xFF3A7BFC : 0xB8FAFAFA);
        topTabQuick.setTextColor("quick".equals(key) ? 0xFF3A7BFC : 0xB8FAFAFA);
        topTabFull.setTextColor("full".equals(key) ? 0xFF3A7BFC : 0xB8FAFAFA);

        indIme.setVisibility("ime".equals(key) ? VISIBLE : INVISIBLE);
        indQuick.setVisibility("quick".equals(key) ? VISIBLE : INVISIBLE);
        indFull.setVisibility("full".equals(key) ? VISIBLE : INVISIBLE);
    }

    private void switchTopTab(String key, boolean driveSystemIme) {
        updateTopTabVisuals(key);
        if ("ime".equals(key)) {
            if (driveSystemIme) {
                showSystemIme();
            }
        } else {
            if (driveSystemIme) {
                hideSystemIme();
            }
            if ("full".equals(key) && fullKbContainer.getChildCount() == 0) {
                switchFullSubTab(fullSubTab);
            }
        }
        if (callback != null) post(() -> callback.onVisibilityChanged(getVisibility() == VISIBLE));
    }

    private void showSystemIme() {
        if (invisibleIme == null) return;
        invisibleIme.requestImeShow(hostWindow);
    }

    public void ensureSystemImeVisible() {
        if (invisibleIme != null && isImeTabActive()) {
            invisibleIme.requestImeForceRetry(hostWindow);
        }
    }

    private void hideSystemIme() {
        if (invisibleIme != null) {
            invisibleIme.requestImeHide(hostWindow);
            return;
        }
        InputMethodManager imm = (InputMethodManager) getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null && getWindowToken() != null) {
            imm.hideSoftInputFromWindow(getWindowToken(), 0);
        }
    }

    private Button makeChip(String label, int bg, int fg, int minWidthDp, int heightDp) {
        Button b = new Button(getContext());
        b.setText(label);
        b.setTextSize(12f);
        b.setAllCaps(false);
        b.setTextColor(fg);
        b.setPadding(dp(9), 0, dp(9), 0);
        b.setMinWidth(dp(minWidthDp));
        b.setMinimumWidth(dp(minWidthDp));
        b.setMinHeight(0);
        b.setMinimumHeight(0);
        b.setBackground(rounded(bg, 7, 0x17FAFAFA));
        LayoutParams lp = new LayoutParams(LayoutParams.WRAP_CONTENT, dp(heightDp));
        lp.rightMargin = dp(5);
        b.setLayoutParams(lp);
        return b;
    }

    private Button createStickyModButton(String m, int minW, int h) {
        if (!modStates.containsKey(m)) modStates.put(m, 0);
        String disp = ("WIN".equals(m) && "linux".equals(hostOsType))
                ? "Super"
                : (m.substring(0, 1) + m.substring(1).toLowerCase());
        Button b = makeChip(disp, 0xFF222225, Color.WHITE, minW, h);
        if ("WIN".equals(m)) winLabelButtons.add(b);
        List<Button> list = modButtons.get(m);
        if (list == null) {
            list = new ArrayList<>();
            modButtons.put(m, list);
        }
        list.add(b);
        final boolean[] locked = {false};
        final Runnable lockTask = () -> {
            locked[0] = true;
            int next = modStates.getOrDefault(m, 0) == 2 ? 0 : 2;
            modStates.put(m, next);
            refreshModifiers();
            haptic(b);
        };
        b.setOnTouchListener((v, ev) -> {
            if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) {
                locked[0] = false;
                postDelayed(lockTask, 300);
                return true;
            } else if (ev.getActionMasked() == MotionEvent.ACTION_UP || ev.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                removeCallbacks(lockTask);
                if (!locked[0]) {
                    modStates.put(m, modStates.getOrDefault(m, 0) > 0 ? 0 : 1);
                    refreshModifiers();
                    haptic(b);
                }
                return true;
            }
            return false;
        });
        return b;
    }

    private void populateImeAssistRow() {
        Button bEsc = makeChip("Esc", 0xFF222225, Color.WHITE, 42, 32);
        bEsc.setOnClickListener(v -> emitTapKey(KeyEvent.KEYCODE_ESCAPE, "ESC", false, bEsc));
        rowImeAssist.addView(bEsc);

        Button bTab = makeChip("Tab", 0xFF222225, Color.WHITE, 42, 32);
        bTab.setOnClickListener(v -> emitTapKey(KeyEvent.KEYCODE_TAB, "TAB", false, bTab));
        rowImeAssist.addView(bTab);

        for (String m : new String[]{"CTRL", "ALT", "SHIFT", "WIN"}) {
            rowImeAssist.addView(createStickyModButton(m, 44, 32));
        }

        String[][] arrows = {
                {"←", "LEFT", "21"}, {"↑", "UP", "19"}, {"↓", "DOWN", "20"}, {"→", "RIGHT", "22"}
        };
        for (String[] pair : arrows) {
            int kc = Integer.parseInt(pair[2]);
            Button b = makeChip(pair[0], 0xFF222225, Color.WHITE, 36, 32);
            b.setOnClickListener(v -> emitTapKey(kc, pair[1], false, b));
            rowImeAssist.addView(b);
        }

        String[][] quickMacros = {
                {"复制", "copy"}, {"粘贴", "paste"}, {"全选", "select_all"}, {"撤回", "undo"}, {"切中英", "switch_ime"}
        };
        for (String[] pair : quickMacros) {
            Button b = makeChip(pair[0], 0xFF222225, Color.WHITE, 48, 32);
            b.setOnClickListener(v -> emitShortcut(pair[1], b));
            rowImeAssist.addView(b);
        }

        // 终端/Linux 高频组合键（Ctrl+C 中断 / Ctrl+D EOF / Ctrl+L 清屏 / Ctrl+Shift+V 终端粘贴）
        Object[][] termCombos = {
                {"^C", KeyEvent.KEYCODE_C, "C", new String[]{"CTRL"}},
                {"^D", KeyEvent.KEYCODE_D, "D", new String[]{"CTRL"}},
                {"^L", KeyEvent.KEYCODE_L, "L", new String[]{"CTRL"}},
                {"终端复制", KeyEvent.KEYCODE_C, "C", new String[]{"CTRL", "SHIFT"}},
                {"终端粘贴", KeyEvent.KEYCODE_V, "V", new String[]{"CTRL", "SHIFT"}}
        };
        for (Object[] combo : termCombos) {
            String lbl = (String) combo[0];
            int kc = (Integer) combo[1];
            String name = (String) combo[2];
            String[] mods = (String[]) combo[3];
            Button b = makeChip(lbl, 0xFF222225, Color.WHITE, lbl.length() <= 2 ? 36 : 56, 32);
            b.setOnClickListener(v -> emitComboTap(kc, name, mods, b));
            rowImeAssist.addView(b);
        }
    }

    private void populateQuickRows() {
        for (String m : new String[]{"CTRL", "ALT", "SHIFT", "WIN"}) {
            rowMods.addView(createStickyModButton(m, 50, 34));
        }

        String[][] quickKeys = {
                {"Esc", "ESC", "111"}, {"Tab", "TAB", "61"}, {"Del", "DEL", "112"},
                {"⌫", "BACKSPACE", "67"}, {"↵", "ENTER", "66"}, {"Space", "SPACE", "62"}
        };
        for (String[] pair : quickKeys) {
            int kc = Integer.parseInt(pair[2]);
            Button b = makeChip(pair[0], 0xFF222225, Color.WHITE, 42, 34);
            b.setOnClickListener(v -> emitTapKey(kc, pair[1], false, b));
            rowMods.addView(b);
        }

        String[][] macros = {
                {"复制", "copy"}, {"粘贴", "paste"}, {"剪切", "cut"}, {"撤回", "undo"},
                {"全选", "select_all"}, {"切窗", "alt_tab"}, {"桌面", "win_d"},
                {"截图", "screenshot"}, {"任务管理器", "task_manager"}
        };
        for (String[] pair : macros) {
            Button b = makeChip(pair[0], 0xFF222225, Color.WHITE, 48, 34);
            b.setOnClickListener(v -> emitShortcut(pair[1], b));
            rowMacros.addView(b);
        }

        // Linux / 开发者终端高频快捷键
        Object[][] termQuick = {
                {"Ctrl+C", KeyEvent.KEYCODE_C, "C", new String[]{"CTRL"}},
                {"Ctrl+D", KeyEvent.KEYCODE_D, "D", new String[]{"CTRL"}},
                {"Ctrl+Z", KeyEvent.KEYCODE_Z, "Z", new String[]{"CTRL"}},
                {"Ctrl+L", KeyEvent.KEYCODE_L, "L", new String[]{"CTRL"}},
                {"终端复制", KeyEvent.KEYCODE_C, "C", new String[]{"CTRL", "SHIFT"}},
                {"终端粘贴", KeyEvent.KEYCODE_V, "V", new String[]{"CTRL", "SHIFT"}}
        };
        for (Object[] combo : termQuick) {
            String lbl = (String) combo[0];
            int kc = (Integer) combo[1];
            String name = (String) combo[2];
            String[] mods = (String[]) combo[3];
            Button b = makeChip(lbl, 0xFF222225, Color.WHITE, 54, 34);
            b.setOnClickListener(v -> emitComboTap(kc, name, mods, b));
            rowMacros.addView(b);
        }

        String[][] arrows = {
                {"←", "LEFT", "21"}, {"↑", "UP", "19"}, {"↓", "DOWN", "20"}, {"→", "RIGHT", "22"},
                {"Home", "HOME", "122"}, {"End", "END", "123"}
        };
        for (String[] pair : arrows) {
            int kc = Integer.parseInt(pair[2]);
            Button b = makeChip(pair[0], 0xFF222225, Color.WHITE, 40, 34);
            b.setOnClickListener(v -> emitTapKey(kc, pair[1], false, b));
            rowFuncs.addView(b);
        }
        for (int f = 1; f <= 12; f++) {
            final int kc = KeyEvent.KEYCODE_F1 + (f - 1);
            final String fk = "F" + f;
            Button b = makeChip(fk, 0xFF222225, Color.WHITE, 40, 34);
            b.setOnClickListener(v -> emitTapKey(kc, fk, false, b));
            rowFuncs.addView(b);
        }
    }

    private void switchFullSubTab(String tab) {
        fullSubTab = tab;
        subTabMain.setBackground(rounded("main".equals(tab) ? 0xFF3A7BFC : 0xFF222225, 6, 0));
        subTabSym.setBackground(rounded("symbol".equals(tab) ? 0xFF3A7BFC : 0xFF222225, 6, 0));
        subTabFn.setBackground(rounded("fn".equals(tab) ? 0xFF3A7BFC : 0xFF222225, 6, 0));

        String assetPath = "keyboard/remote_keyboard_main_win.json";
        if ("symbol".equals(tab)) assetPath = "keyboard/remote_keyboard_symbol_win.json";
        else if ("fn".equals(tab)) assetPath = "keyboard/remote_keyboard_fn.json";
        renderJsonKeyboard(assetPath);
        if (callback != null) post(() -> callback.onVisibilityChanged(getVisibility() == VISIBLE));
    }

    private void renderJsonKeyboard(String assetFile) {
        fullKbContainer.removeAllViews();
        mainShiftableButtons.clear();
        try (InputStream is = getContext().getAssets().open(assetFile)) {
            byte[] buf = new byte[is.available()];
            int read = is.read(buf);
            if (read <= 0) return;
            JSONObject root = new JSONObject(new String(buf, 0, read, StandardCharsets.UTF_8));
            JSONArray rows = root.optJSONArray("keyRowList");
            if (rows == null) return;

            for (int r = 0; r < rows.length(); r++) {
                JSONObject rowObj = rows.getJSONObject(r);
                JSONArray items = rowObj.optJSONArray("keyItemList");
                if (items == null) continue;

                LinearLayout rowView = new LinearLayout(getContext());
                rowView.setOrientation(HORIZONTAL);
                rowView.setGravity(Gravity.CENTER_VERTICAL);
                LayoutParams rlp = new LayoutParams(LayoutParams.MATCH_PARENT, dp(36));
                rlp.topMargin = dp(4);
                rowView.setLayoutParams(rlp);

                for (int c = 0; c < items.length(); c++) {
                    JSONObject item = items.getJSONObject(c);
                    String disp = item.optString("displayName", "");
                    String shiftDisp = item.optString("shiftDisplayName", "");
                    int kc = item.optInt("keyCode", 0);
                    double widthMul = item.optDouble("width", 1.0);
                    String style = item.optString("style", "");
                    if (disp.isEmpty()) disp = " ";
                    if (("Win".equalsIgnoreCase(disp) || kc == 117) && "linux".equals(hostOsType)) {
                        disp = "Super";
                    }

                    Button keyBtn = new Button(getContext());
                    keyBtn.setText(disp);
                    keyBtn.setAllCaps(false);
                    keyBtn.setTextSize(disp.length() > 3 ? 10f : 12f);
                    keyBtn.setTextColor(Color.WHITE);
                    keyBtn.setPadding(0, 0, 0, 0);
                    keyBtn.setMinWidth(0);
                    keyBtn.setMinimumWidth(0);
                    keyBtn.setMinHeight(0);
                    keyBtn.setMinimumHeight(0);
                    boolean isFunc = "functional".equals(style) || kc == 59 || kc == 113 || kc == 57 || kc == 115 || kc == 111;
                    keyBtn.setBackground(rounded(isFunc ? 0xFF2C2C32 : 0xFF1E1E22, 5, 0x17FAFAFA));

                    LayoutParams klp = new LayoutParams(0, LayoutParams.MATCH_PARENT, (float) Math.max(0.8, widthMul));
                    klp.leftMargin = dp(1.5f);
                    klp.rightMargin = dp(1.5f);
                    keyBtn.setLayoutParams(klp);

                    keyBtn.setTag(new String[]{disp, shiftDisp});
                    if (!shiftDisp.isEmpty() || (disp.length() == 1 && Character.isLetter(disp.charAt(0)))) {
                        mainShiftableButtons.add(keyBtn);
                    }

                    final int finalKc = kc;
                    final String finalDisp = disp;
                    final boolean finalForceShift = item.optBoolean("forceShift", false);
                    keyBtn.setOnClickListener(v -> handleJsonKeyClick(finalKc, finalDisp, keyBtn, finalForceShift));
                    rowView.addView(keyBtn);
                }
                fullKbContainer.addView(rowView);
            }
        } catch (Exception ignored) {}
    }

    private void handleJsonKeyClick(int kc, String disp, Button btn, boolean forceShift) {
        if (kc == 59 || kc == 60 || "Shift".equalsIgnoreCase(disp)) {
            shiftVisual = !shiftVisual;
            modStates.put("SHIFT", shiftVisual ? 1 : 0);
            refreshModifiers();
            refreshShiftLabels();
            haptic(btn);
            return;
        }
        if (kc == 113 || kc == 114 || "Ctrl".equalsIgnoreCase(disp)) {
            String target = (cfg != null && cfg.rightCtrlToWin && kc == 114) ? "WIN" : "CTRL";
            modStates.put(target, modStates.getOrDefault(target, 0) > 0 ? 0 : 1);
            refreshModifiers();
            haptic(btn);
            return;
        }
        if (kc == 57 || kc == 58 || "Alt".equalsIgnoreCase(disp)) {
            if (cfg != null && cfg.rightAltToEsc && kc == 58) {
                emitTapKey(KeyEvent.KEYCODE_ESCAPE, "ESC", false, btn);
            } else {
                modStates.put("ALT", modStates.getOrDefault("ALT", 0) > 0 ? 0 : 1);
                refreshModifiers();
                haptic(btn);
            }
            return;
        }
        if (kc == 115 || "Caps".equalsIgnoreCase(disp)) {
            if (cfg != null && cfg.capsToTab) {
                emitTapKey(KeyEvent.KEYCODE_TAB, "TAB", false, btn);
            } else {
                capsLockOn = !capsLockOn;
                refreshShiftLabels();
                emitTapKey(KeyEvent.KEYCODE_CAPS_LOCK, "CAPSLOCK", false, btn);
            }
            return;
        }
        if ("Win".equalsIgnoreCase(disp) || "Super".equalsIgnoreCase(disp) || kc == 117 || kc == 118) {
            modStates.put("WIN", modStates.getOrDefault("WIN", 0) > 0 ? 0 : 1);
            refreshModifiers();
            haptic(btn);
            return;
        }
        if ("←".equals(disp) && kc == 0) kc = KeyEvent.KEYCODE_DPAD_LEFT;
        else if ("→".equals(disp) && kc == 0) kc = KeyEvent.KEYCODE_DPAD_RIGHT;
        else if ("↑".equals(disp) && kc == 0) kc = KeyEvent.KEYCODE_DPAD_UP;
        else if ("↓".equals(disp) && kc == 0) kc = KeyEvent.KEYCODE_DPAD_DOWN;
        else if ("切换到主键盘".equals(disp) || "ABC".equals(disp)) { switchFullSubTab("main"); return; }
        else if ("切换到符号".equals(disp) || "符".equals(disp)) { switchFullSubTab("symbol"); return; }
        else if ("Fn".equals(disp)) { switchFullSubTab("fn"); return; }

        emitTapKey(kc, disp, shiftVisual || forceShift, btn);
    }

    private void refreshShiftLabels() {
        boolean upper = shiftVisual ^ capsLockOn;
        for (Button b : mainShiftableButtons) {
            Object tag = b.getTag();
            if (tag instanceof String[]) {
                String[] pair = (String[]) tag;
                if (upper && !pair[1].isEmpty()) b.setText(pair[1]);
                else b.setText(pair[0]);
            }
        }
    }

    private Set<String> getActiveModifiers() {
        Set<String> active = new HashSet<>();
        for (Map.Entry<String, Integer> e : modStates.entrySet()) {
            if (e.getValue() > 0) active.add(e.getKey());
        }
        return active;
    }

    /** 修饰键在电脑端的真实按下状态（Ctrl / Shift / Alt / Win 顺序按下，逆序抬起）。 */
    private final Set<String> modsPhysicallyDown = new HashSet<>();
    private static final String[] MOD_ORDER = {"CTRL", "SHIFT", "ALT", "WIN"};

    /** 让电脑端修饰键状态与面板一致：激活即发 down，取消即发 up，支持 Ctrl+鼠标点选等组合。 */
    private void syncModifierKeys() {
        if (callback == null) return;
        Set<String> none = new HashSet<>();
        for (String m : MOD_ORDER) {
            if (modStates.getOrDefault(m, 0) > 0 && !modsPhysicallyDown.contains(m)) {
                modsPhysicallyDown.add(m);
                callback.onSendKey(0, m, true, none);
            }
        }
        for (int i = MOD_ORDER.length - 1; i >= 0; i--) {
            String m = MOD_ORDER[i];
            if (modStates.getOrDefault(m, 0) <= 0 && modsPhysicallyDown.remove(m)) {
                callback.onSendKey(0, m, false, none);
            }
        }
    }

    /** 释放所有修饰键（键盘收起时调用，避免电脑端 Ctrl 卡住）。 */
    private void releaseAllModifiers() {
        for (String m : new ArrayList<>(modStates.keySet())) modStates.put(m, 0);
        if (shiftVisual) {
            shiftVisual = false;
            refreshShiftLabels();
        }
        refreshModifiers();
    }

    private void refreshModifiers() {
        syncModifierKeys();
        for (Map.Entry<String, List<Button>> e : modButtons.entrySet()) {
            int st = modStates.getOrDefault(e.getKey(), 0);
            for (Button b : e.getValue()) {
                if (st == 2) {
                    b.setBackground(rounded(0xFF3A7BFC, 7, 0));
                    b.setTextColor(Color.WHITE);
                } else if (st == 1) {
                    b.setBackground(rounded(0x4D3A7BFC, 7, 0xFF3A7BFC));
                    b.setTextColor(0xFF8CB8FF);
                } else {
                    b.setBackground(rounded(0xFF222225, 7, 0x17FAFAFA));
                    b.setTextColor(Color.WHITE);
                }
            }
        }
    }

    private void emitShortcut(String act, View anchor) {
        haptic(anchor);
        if (callback != null) callback.onSendSystemShortcut(act);
    }

    /** 原子发送带显式修饰键的终端/系统组合键（如 Ctrl+C / Ctrl+Shift+V），避免卡键。 */
    private void emitComboTap(int androidKeyCode, String fallbackName, String[] mods, View anchor) {
        haptic(anchor);
        final Callback cb = callback;
        if (cb == null) return;
        final Set<String> modSet = new HashSet<>();
        if (mods != null) {
            for (String m : mods) {
                if (m != null && !m.isEmpty()) modSet.add(m);
            }
        }
        cb.onSendKey(androidKeyCode, fallbackName, true, modSet);
        postDelayed(() -> {
            Callback cur = callback;
            if (cur != null) cur.onSendKey(androidKeyCode, fallbackName, false, modSet);
        }, 24L);
    }

    private void emitTapKey(int androidKeyCode, String fallbackName, boolean forceShift, View anchor) {
        haptic(anchor);
        // 修饰键已在电脑端真实按住（syncModifierKeys），按键本身不再附带 mods，
        // 否则主机会在按键后把 Ctrl 抬起，导致锁定态失效
        Set<String> extra = new HashSet<>();
        if (forceShift && !modsPhysicallyDown.contains("SHIFT")) extra.add("SHIFT");
        if (callback != null) {
            callback.onSendKey(androidKeyCode, fallbackName, true, extra);
            postDelayed(() -> {
                Callback cur = callback;
                if (cur != null) cur.onSendKey(androidKeyCode, fallbackName, false, extra);
            }, 22L);
        }
        // 单击激活（state 1）的修饰键在该键抬起之后再释放；长按锁定（state 2）保持
        postDelayed(() -> {
            boolean modChanged = false;
            for (String m : new ArrayList<>(modStates.keySet())) {
                if (modStates.getOrDefault(m, 0) == 1) {
                    modStates.put(m, 0);
                    modChanged = true;
                }
            }
            if (shiftVisual) {
                shiftVisual = false;
                refreshShiftLabels();
            }
            if (modChanged) refreshModifiers();
        }, 34L);
    }

    private void haptic(View v) {
        if (cfg == null || cfg.clickVibrate) {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
        }
    }

    /** 电脑端焦点进入输入框：自动弹起手机系统原生输入法（不打断已打开的电脑全键盘） */
    public void showImeAuto() {
        if (getVisibility() == VISIBLE && !"ime".equals(topTab)) {
            return;
        }
        openedByAutoFocus = true;
        setVisibility(VISIBLE);
        switchTopTab("ime", true);
    }

    /** 电脑端焦点离开输入框：仅当之前是自动弹起的输入法态时自动收起 */
    public void hideImeAuto() {
        if (openedByAutoFocus && getVisibility() == VISIBLE && "ime".equals(topTab)) {
            hide();
        }
    }

    /** 当用户按手机返回键或输入法自带收起键隐藏了系统键盘时同步收起顶部 44dp IME 条 */
    public void onSystemImeHiddenByUser() {
        if (getVisibility() == VISIBLE && "ime".equals(topTab)) {
            openedByAutoFocus = false;
            setVisibility(GONE);
            if (callback != null) callback.onVisibilityChanged(false);
        }
    }

    public boolean isImeTabActive() {
        return getVisibility() == VISIBLE && "ime".equals(topTab);
    }

    public void show() {
        openedByAutoFocus = false;
        setVisibility(VISIBLE);
        switchTopTab("ime", true);
    }

    public void hide() {
        openedByAutoFocus = false;
        releaseAllModifiers();
        setVisibility(GONE);
        hideSystemIme();
        if (callback != null) callback.onVisibilityChanged(false);
    }

    public void toggle() {
        if (getVisibility() == VISIBLE) hide();
        else show();
    }

    public static void dispatchKeyToNvConnection(NvConnection nvConn, int androidKeyCode, boolean down, Set<String> mods) {
        if (nvConn == null) return;
        short vk = androidKeyToMoonlightVk(androidKeyCode);
        if (vk == 0) return;
        byte modMask = 0;
        if (mods != null) {
            if (mods.contains("SHIFT")) modMask |= KeyboardPacket.MODIFIER_SHIFT;
            if (mods.contains("CTRL")) modMask |= KeyboardPacket.MODIFIER_CTRL;
            if (mods.contains("ALT")) modMask |= KeyboardPacket.MODIFIER_ALT;
            if (mods.contains("WIN")) modMask |= KeyboardPacket.MODIFIER_META;
        }
        if (down) {
            nvConn.sendKeyboardInput(vk, KeyboardPacket.KEY_DOWN, modMask, (byte) 0);
        } else {
            nvConn.sendKeyboardInput(vk, KeyboardPacket.KEY_UP, modMask, (byte) 0);
        }
    }

    private static short androidKeyToMoonlightVk(int code) {
        if (code >= KeyEvent.KEYCODE_A && code <= KeyEvent.KEYCODE_Z) {
            return (short) (0x41 + (code - KeyEvent.KEYCODE_A));
        }
        if (code >= KeyEvent.KEYCODE_0 && code <= KeyEvent.KEYCODE_9) {
            return (short) (0x30 + (code - KeyEvent.KEYCODE_0));
        }
        if (code >= KeyEvent.KEYCODE_F1 && code <= KeyEvent.KEYCODE_F12) {
            return (short) (0x70 + (code - KeyEvent.KEYCODE_F1));
        }
        switch (code) {
            case KeyEvent.KEYCODE_DEL: return 0x08;
            case KeyEvent.KEYCODE_TAB: return 0x09;
            case KeyEvent.KEYCODE_ENTER: return 0x0D;
            case KeyEvent.KEYCODE_ESCAPE: return 0x1B;
            case KeyEvent.KEYCODE_SPACE: return 0x20;
            case KeyEvent.KEYCODE_PAGE_UP: return 0x21;
            case KeyEvent.KEYCODE_PAGE_DOWN: return 0x22;
            case KeyEvent.KEYCODE_MOVE_END: return 0x23;
            case KeyEvent.KEYCODE_MOVE_HOME: return 0x24;
            case KeyEvent.KEYCODE_DPAD_LEFT: return 0x25;
            case KeyEvent.KEYCODE_DPAD_UP: return 0x26;
            case KeyEvent.KEYCODE_DPAD_RIGHT: return 0x27;
            case KeyEvent.KEYCODE_DPAD_DOWN: return 0x28;
            case KeyEvent.KEYCODE_SYSRQ: return 0x2C;
            case KeyEvent.KEYCODE_INSERT: return 0x2D;
            case KeyEvent.KEYCODE_FORWARD_DEL: return 0x2E;
            case KeyEvent.KEYCODE_CAPS_LOCK: return 0x14;
            case KeyEvent.KEYCODE_GRAVE: return (short) 0xC0;
            case KeyEvent.KEYCODE_MINUS: return (short) 0xBD;
            case KeyEvent.KEYCODE_EQUALS: return (short) 0xBB;
            case KeyEvent.KEYCODE_LEFT_BRACKET: return (short) 0xDB;
            case KeyEvent.KEYCODE_RIGHT_BRACKET: return (short) 0xDD;
            case KeyEvent.KEYCODE_BACKSLASH: return (short) 0xDC;
            case KeyEvent.KEYCODE_SEMICOLON: return (short) 0xBA;
            case KeyEvent.KEYCODE_APOSTROPHE: return (short) 0xDE;
            case KeyEvent.KEYCODE_COMMA: return (short) 0xBC;
            case KeyEvent.KEYCODE_PERIOD: return (short) 0xBE;
            case KeyEvent.KEYCODE_META_LEFT: return 0x5B;
            case KeyEvent.KEYCODE_META_RIGHT: return 0x5C;
            case KeyEvent.KEYCODE_SLASH: return (short) 0xBF;
            default: return 0;
        }
    }
}
