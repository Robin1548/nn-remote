package com.yg.nnremote.ui;

import android.app.Dialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Outline;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.view.inputmethod.EditorInfo;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.RadioButton;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;

import com.yg.nnremote.R;
import com.yg.nnremote.core.DownloadHelper;
import com.yg.nnremote.core.HostAgentClient;
import com.yg.nnremote.core.NnConfig;
import com.yg.nnremote.core.P2PRouteManager;
import com.yg.nnremote.core.PhysicalNetHelper;
import com.yg.nnremote.core.PrePairedCryptoProvider;
import com.yg.nnremote.ui.kit.NnSheetDialog;
import com.yg.nnremote.ui.kit.Ui;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;

public class MainActivity extends AppCompatActivity {
    private static final int MAX_CLIPBOARD_PAIR_LEN = 16384;

    private static final class DeviceRuntime {
        int state = 0; // 0=checking, 1=online, 2=offline
        String routeLabel = "";
        int rttMs = -1;
        String resolution = "";
        Bitmap previewBmp;
        JSONObject info;
        P2PRouteManager.RouteResult route;
    }

    private NnConfig cfg;
    private final HostAgentClient agent = new HostAgentClient();
    private final ExecutorService ioExec = Executors.newCachedThreadPool();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final AtomicLong probeGeneration = new AtomicLong(0L);
    private final Map<String, DeviceRuntime> runtimeMap = new HashMap<>();

    private volatile P2PRouteManager.RouteResult activeRoute;
    private volatile JSONObject latestHostInfo;
    private volatile String currentDir = "";
    private volatile String parentDir = "";
    private volatile String termCwd = "";
    private volatile boolean privacyState = false;
    private String currentTermOs = "";

    private final List<JSONObject> fileEntries = new ArrayList<>();
    private ArrayAdapter<JSONObject> fileAdapter;

    // Pages & Navigation
    private View viewDeviceList, viewDeviceDetail, viewDetailMore, viewTerminal, viewFilesPage, tabAssist, tabSettings;
    private View bottomNavContainer, navDevice, navAssist, navSettings;
    private ImageView navDeviceIcon, navAssistIcon, navSettingsIcon;
    private TextView navDeviceText, navAssistText, navSettingsText;

    // Page tracking: 0=list, 1=assist, 2=mine, 10=detail, 11=more, 12=terminal, 13=files
    private int currentPage = 0;
    private int filesReturnPage = 10;

    // Clipboard auto-import banner
    private View clipboardBanner;
    private TextView tvClipTitle, tvClipSub, btnClipIgnore, btnClipImport;
    private String pendingClipCode = "";
    private NnConfig.DeviceProfile pendingClipPreview = null;
    private final Runnable clipCheckTask = this::checkClipboardForPairCode;

    // Device list & detail views
    private TextView deviceGroupHeader;
    private LinearLayout deviceListContainer;
    private TextView detailStatusBadge, detailHostTitle, detailHostMeta, mineHostBadge, filePathTv, tvDiagLog, tvTermOutput;
    private TextView qaExplorerTv, qaTaskMgrTv, qaCmdTv;
    private View detailStatusDot;
    private ImageView detailPreviewIv;
    private LinearLayout fileShortcutsRow, termShortcutsRow;
    private ScrollView termOutputScroll;
    private EditText etTermCmd, etAssistIp, etAssistToken, etCustomHost, etCustomToken;

    private Dialog activeDialog;

    private final ActivityResultLauncher<String[]> filePickerLauncher =
            registerForActivityResult(new ActivityResultContracts.OpenDocument(), this::handlePickedFile);

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        PhysicalNetHelper.init(this);
        cfg = NnConfig.load(this);

        bindViews();
        bindActions();
        syncDeviceFieldsToInputs();
        renderDeviceList();
        showPage(0);
        runRouteProbe(true);
    }

    @Override
    protected void onResume() {
        super.onResume();
        scheduleClipboardCheck();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            scheduleClipboardCheck();
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        ui.removeCallbacksAndMessages(null);
        dismissActiveDialog();
        ioExec.shutdownNow();
        for (DeviceRuntime rt : runtimeMap.values()) {
            if (rt != null && rt.previewBmp != null && !rt.previewBmp.isRecycled()) {
                rt.previewBmp = null;
            }
        }
        runtimeMap.clear();
    }

    private void dismissActiveDialog() {
        Dialog d = activeDialog;
        activeDialog = null;
        if (d != null && d.isShowing()) {
            try { d.dismiss(); } catch (Exception ignored) {}
        }
    }

    private boolean isUiDead() {
        return isFinishing() || isDestroyed();
    }

    private void bindViews() {
        clipboardBanner = findViewById(R.id.clipboardBanner);
        tvClipTitle = findViewById(R.id.tvClipTitle);
        tvClipSub = findViewById(R.id.tvClipSub);
        btnClipIgnore = findViewById(R.id.btnClipIgnore);
        btnClipImport = findViewById(R.id.btnClipImport);
        if (clipboardBanner != null) {
            clipboardBanner.setBackground(Ui.roundStroke(
                    getColor(R.color.nn_light_card),
                    getColor(R.color.nn_brand_alpha_30),
                    Math.max(1, Ui.dp(this, 1)),
                    Ui.dpf(this, 14)));
        }

        viewDeviceList = findViewById(R.id.viewDeviceList);
        viewDeviceDetail = findViewById(R.id.viewDeviceDetail);
        viewDetailMore = findViewById(R.id.viewDetailMore);
        viewTerminal = findViewById(R.id.viewTerminal);
        viewFilesPage = findViewById(R.id.viewFilesPage);
        tabAssist = findViewById(R.id.tabAssist);
        tabSettings = findViewById(R.id.tabSettings);

        bottomNavContainer = findViewById(R.id.bottomNavContainer);
        navDevice = findViewById(R.id.navDevice);
        navAssist = findViewById(R.id.navAssist);
        navSettings = findViewById(R.id.navSettings);
        navDeviceIcon = findViewById(R.id.navDeviceIcon);
        navAssistIcon = findViewById(R.id.navAssistIcon);
        navSettingsIcon = findViewById(R.id.navSettingsIcon);
        navDeviceText = findViewById(R.id.navDeviceText);
        navAssistText = findViewById(R.id.navAssistText);
        navSettingsText = findViewById(R.id.navSettingsText);

        deviceGroupHeader = findViewById(R.id.deviceGroupHeader);
        deviceListContainer = findViewById(R.id.deviceListContainer);
        Ui.tnum(deviceGroupHeader);

        detailStatusDot = findViewById(R.id.detailStatusDot);
        detailStatusBadge = findViewById(R.id.detailStatusBadge);
        detailHostTitle = findViewById(R.id.detailHostTitle);
        detailHostMeta = findViewById(R.id.detailHostMeta);
        detailPreviewIv = findViewById(R.id.detailPreviewIv);
        mineHostBadge = findViewById(R.id.mineHostBadge);
        qaExplorerTv = findViewById(R.id.qaExplorerTv);
        qaTaskMgrTv = findViewById(R.id.qaTaskMgrTv);
        qaCmdTv = findViewById(R.id.qaCmdTv);

        filePathTv = findViewById(R.id.filePathTv);
        fileShortcutsRow = findViewById(R.id.fileShortcutsRow);
        tvDiagLog = findViewById(R.id.tvDiagLog);
        termShortcutsRow = findViewById(R.id.termShortcutsRow);
        termOutputScroll = findViewById(R.id.termOutputScroll);
        tvTermOutput = findViewById(R.id.tvTermOutput);
        etTermCmd = findViewById(R.id.etTermCmd);
        etAssistIp = findViewById(R.id.etAssistIp);
        etAssistToken = findViewById(R.id.etAssistToken);
        etCustomHost = findViewById(R.id.etCustomHost);
        etCustomToken = findViewById(R.id.etCustomToken);

        applyRoundClip(findViewById(R.id.detailPreviewBox), 12f);

        ListView fileLv = findViewById(R.id.fileListView);
        fileAdapter = new ArrayAdapter<JSONObject>(this, 0, fileEntries) {
            @Override
            public View getView(int pos, View convertView, ViewGroup parent) {
                LinearLayout row;
                ImageView iconIv;
                TextView t1, t2;
                if (convertView instanceof LinearLayout && convertView.getTag() instanceof Object[]) {
                    row = (LinearLayout) convertView;
                    Object[] h = (Object[]) row.getTag();
                    iconIv = (ImageView) h[0];
                    t1 = (TextView) h[1];
                    t2 = (TextView) h[2];
                } else {
                    row = new LinearLayout(MainActivity.this);
                    row.setOrientation(LinearLayout.HORIZONTAL);
                    row.setGravity(Gravity.CENTER_VERTICAL);
                    row.setMinimumHeight(Ui.dp(MainActivity.this, 56));
                    row.setPadding(Ui.dp(MainActivity.this, 14), Ui.dp(MainActivity.this, 10),
                            Ui.dp(MainActivity.this, 14), Ui.dp(MainActivity.this, 10));
                    row.setBackgroundColor(getColor(R.color.nn_light_card));

                    FrameLayout iconBox = new FrameLayout(MainActivity.this);
                    iconBox.setBackground(Ui.round(getColor(R.color.nn_light_input), Ui.dpf(MainActivity.this, 10)));
                    LinearLayout.LayoutParams iblp = new LinearLayout.LayoutParams(
                            Ui.dp(MainActivity.this, 36), Ui.dp(MainActivity.this, 36));
                    iblp.rightMargin = Ui.dp(MainActivity.this, 12);
                    iconIv = new ImageView(MainActivity.this);
                    FrameLayout.LayoutParams ivlp = new FrameLayout.LayoutParams(
                            Ui.dp(MainActivity.this, 18), Ui.dp(MainActivity.this, 18), Gravity.CENTER);
                    iconBox.addView(iconIv, ivlp);
                    row.addView(iconBox, iblp);

                    LinearLayout col = new LinearLayout(MainActivity.this);
                    col.setOrientation(LinearLayout.VERTICAL);
                    t1 = Ui.text(MainActivity.this, "", 14f, getColor(R.color.nn_text_primary));
                    t1.setSingleLine(true);
                    t1.setEllipsize(TextUtils.TruncateAt.MIDDLE);
                    t2 = Ui.text(MainActivity.this, "", 11.5f, getColor(R.color.nn_text_secondary));
                    Ui.tnum(t2);
                    LinearLayout.LayoutParams t2lp = new LinearLayout.LayoutParams(
                            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                    t2lp.topMargin = Ui.dp(MainActivity.this, 3);
                    col.addView(t1);
                    col.addView(t2, t2lp);
                    row.addView(col, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                    row.setTag(new Object[]{iconIv, t1, t2});
                }

                JSONObject item = getItem(pos);
                boolean isDir = item != null && item.optBoolean("is_dir");
                iconIv.setImageResource(isDir ? R.drawable.ic_nn_folder_18 : R.drawable.ic_nn_file_18);
                iconIv.setColorFilter(isDir ? getColor(R.color.nn_brand_1) : getColor(R.color.nn_text_secondary));
                t1.setText(item != null ? item.optString("name") : "");
                long sz = item != null ? item.optLong("size", 0) : 0;
                t2.setText(isDir ? "文件夹 · 点击进入" : formatSize(sz) + " · 点击下载到手机");
                return row;
            }
        };
        fileLv.setAdapter(fileAdapter);
        fileLv.setOnItemClickListener((p, v, pos, id) -> {
            if (pos < 0 || pos >= fileEntries.size()) return;
            JSONObject item = fileEntries.get(pos);
            if (item.optBoolean("is_dir")) {
                loadDirectory(item.optString("path"));
            } else {
                downloadRemoteFile(item.optString("path"), item.optString("name"));
            }
        });

        buildTerminalShortcuts("");
    }

    private void applyRoundClip(View v, float radiusDp) {
        if (v == null) return;
        v.setClipToOutline(true);
        v.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View view, Outline outline) {
                float r = radiusDp * getResources().getDisplayMetrics().density;
                outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), r);
            }
        });
    }

    private void bindActions() {
        navDevice.setOnClickListener(v -> showPage(0));
        navAssist.setOnClickListener(v -> showPage(1));
        navSettings.setOnClickListener(v -> showPage(2));

        btnClipIgnore.setOnClickListener(v -> hideClipboardBanner());
        btnClipImport.setOnClickListener(v -> {
            String code = pendingClipCode;
            hideClipboardBanner();
            if (!code.isEmpty()) {
                importPairCodeAndConnect(code);
            }
        });

        findViewById(R.id.btnAddDevice).setOnClickListener(v -> showAddDeviceSheet());
        findViewById(R.id.mineQuickFilesIcon).setOnClickListener(v -> showAddDeviceSheet());
        findViewById(R.id.btnTopRefresh).setOnClickListener(v -> {
            if (cfg.devices.isEmpty()) {
                showAddDeviceSheet();
                return;
            }
            toast("正在刷新全部设备状态...");
            runRouteProbe(true);
        });

        findViewById(R.id.btnDetailBack).setOnClickListener(v -> showPage(0));
        findViewById(R.id.btnDetailMoreMenu).setOnClickListener(v -> showPage(11));

        // 进入桌面：默认跟随手机当前方向，不强锁横屏
        findViewById(R.id.detailPreviewBox).setOnClickListener(v -> launchRemoteDesktop(false));

        findViewById(R.id.btnToolFiles).setOnClickListener(v -> openFilesPage(10));
        findViewById(R.id.btnToolViewOnly).setOnClickListener(v -> launchRemoteDesktop(true));
        findViewById(R.id.btnToolTerminal).setOnClickListener(v -> showPage(12));
        findViewById(R.id.btnToolMore).setOnClickListener(v -> showPage(11));

        // 快速启动常用电脑应用
        findViewById(R.id.qaExplorer).setOnClickListener(v -> triggerHostApp("explorer", isLinuxActive() ? "文件管理器" : "文件资源管理器"));
        findViewById(R.id.qaBrowser).setOnClickListener(v -> triggerHostApp("browser", "默认浏览器"));
        findViewById(R.id.qaTaskMgr).setOnClickListener(v -> triggerHostApp("taskmgr", isLinuxActive() ? "系统监控" : "任务管理器"));
        findViewById(R.id.qaCmd).setOnClickListener(v -> triggerHostApp("cmd", isLinuxActive() ? "终端" : "PowerShell"));
        findViewById(R.id.qaNotepad).setOnClickListener(v -> triggerHostApp("notepad", "文本编辑器"));
        findViewById(R.id.qaCalc).setOnClickListener(v -> triggerHostApp("calc", "计算器"));

        // 更多工具子页
        findViewById(R.id.btnMoreBack).setOnClickListener(v -> showPage(10));
        findViewById(R.id.moreRowFiles).setOnClickListener(v -> openFilesPage(11));
        findViewById(R.id.moreRowViewOnly).setOnClickListener(v -> launchRemoteDesktop(true));
        findViewById(R.id.moreRowTerminal).setOnClickListener(v -> showPage(12));
        findViewById(R.id.moreRowPrivacy).setOnClickListener(v -> toggleHostPrivacy());
        findViewById(R.id.moreRowLock).setOnClickListener(v -> {
            if (!agent.isConfigured()) { toast("设备未在线"); return; }
            agent.sendSystemAction("lock_screen");
            toast("已锁定电脑屏幕");
        });
        findViewById(R.id.moreRowReboot).setOnClickListener(v -> confirmDangerousAction("确认重启电脑？", "确定重启", "reboot"));
        findViewById(R.id.moreRowShutdown).setOnClickListener(v -> confirmDangerousAction("确认关闭电脑？", "确定关机", "shutdown"));

        // 终端子页
        findViewById(R.id.btnTermBack).setOnClickListener(v -> showPage(10));
        findViewById(R.id.btnTermClear).setOnClickListener(v -> tvTermOutput.setText(""));
        findViewById(R.id.btnTermRun).setOnClickListener(v -> executeTermCmd(etTermCmd.getText().toString()));
        etTermCmd.setOnEditorActionListener((tv, actionId, ev) -> {
            if (actionId == EditorInfo.IME_ACTION_SEND || actionId == EditorInfo.IME_ACTION_DONE) {
                executeTermCmd(etTermCmd.getText().toString());
                return true;
            }
            return false;
        });

        // 文件传输子页
        findViewById(R.id.btnFilesBack).setOnClickListener(v -> showPage(filesReturnPage));
        findViewById(R.id.btnFileUpDir).setOnClickListener(v -> {
            if (parentDir != null && !parentDir.isEmpty()) loadDirectory(parentDir);
        });
        findViewById(R.id.btnUploadFile).setOnClickListener(v -> filePickerLauncher.launch(new String[]{"*/*"}));
        findViewById(R.id.mineRowFiles).setOnClickListener(v -> openFilesPage(2));

        // 远程协助页
        findViewById(R.id.btnAssistConnect).setOnClickListener(v -> {
            String ip = etAssistIp.getText().toString().trim();
            String tk = etAssistToken.getText().toString().trim();
            if (tk.startsWith("nn1:")) {
                importPairCodeAndConnect(tk);
                return;
            }
            if (ip.isEmpty() && tk.isEmpty() && cfg.devices.isEmpty()) {
                toast("请先输入设备 IP/密钥或粘贴 nn1: 配对码");
                return;
            }
            if (!ip.isEmpty() || !tk.isEmpty()) {
                cfg.upsertManualDevice("", ip, tk.isEmpty() ? cfg.agentToken : tk);
                cfg.save(this);
                syncDeviceFieldsToInputs();
                renderDeviceList();
            }
            toast("正在连接目标设备...");
            showPage(0);
            runRouteProbe(false);
        });
        findViewById(R.id.btnRunDiag).setOnClickListener(v -> {
            toast("正在检测...");
            runRouteProbe(false);
        });
        findViewById(R.id.btnCopyWebUrl).setOnClickListener(v -> {
            try {
                String base = cfg.relayUrl != null && !cfg.relayUrl.trim().isEmpty()
                        ? cfg.relayUrl.trim()
                        : (activeRoute != null && activeRoute.agentBaseUrl != null ? activeRoute.agentBaseUrl : "");
                if (base.isEmpty() || cfg.agentToken == null || cfg.agentToken.isEmpty()) {
                    toast("当前设备未配置中继或令牌");
                    return;
                }
                while (base.endsWith("/")) base = base.substring(0, base.length() - 1);
                // 使用 #token= fragment，避免令牌进入 HTTP Query 日志与 Referer
                String url = base + "/#token=" + URLEncoder.encode(cfg.agentToken, StandardCharsets.UTF_8.name());
                ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("nn远程 网页链接", url));
                toast("已复制安全网页控制链接");
            } catch (Exception ignored) {}
        });

        // 我的设置页
        RadioButton rbPointer = findViewById(R.id.rbPointer);
        RadioButton rbTouch = findViewById(R.id.rbTouch);
        if ("pointer_mode".equals(cfg.defaultControlMode)) rbPointer.setChecked(true);
        else rbTouch.setChecked(true);

        SeekBar sbSens = findViewById(R.id.sbSensitivity);
        TextView tvSens = findViewById(R.id.tvSensLabel);
        Ui.tnum(tvSens);
        int prog = Math.max(0, Math.min(25, Math.round((cfg.pointerSensitivity - 0.5f) * 10f)));
        sbSens.setProgress(prog);
        tvSens.setText(String.format(Locale.US, "指针移动灵敏度: %.2fx", cfg.pointerSensitivity));
        sbSens.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int p, boolean fromUser) {
                tvSens.setText(String.format(Locale.US, "指针移动灵敏度: %.2fx", 0.5f + p * 0.1f));
            }
            @Override public void onStartTrackingTouch(SeekBar s) {}
            @Override public void onStopTrackingTouch(SeekBar s) {}
        });

        Switch swPreferPortrait = findViewById(R.id.swPreferPortrait);
        Switch swPinch = findViewById(R.id.swPinchZoom);
        Switch swFollow = findViewById(R.id.swScrollFollow);
        Switch swVibrate = findViewById(R.id.swClickVibrate);
        Switch swAutoAdapt = findViewById(R.id.swAutoAdapt);
        Switch swHud = findViewById(R.id.swDefaultHud);
        Switch swLockExit = findViewById(R.id.swAutoLockExit);
        Switch swHideTb = findViewById(R.id.swAutoHideTb);
        Switch swRcWin = findViewById(R.id.swRightCtrlWin);
        Switch swRaEsc = findViewById(R.id.swRightAltEsc);
        Switch swCapsTab = findViewById(R.id.swCapsTab);
        RadioButton rbAuto = findViewById(R.id.rbEngineAuto);
        RadioButton rbSun = findViewById(R.id.rbEngineSunshine);
        RadioButton rbRtc = findViewById(R.id.rbEngineWebRtc);

        swPreferPortrait.setChecked(cfg.preferPortrait);
        swPinch.setChecked(cfg.pinchToZoom);
        swFollow.setChecked(cfg.scrollFollowFinger);
        swVibrate.setChecked(cfg.clickVibrate);
        swAutoAdapt.setChecked(cfg.autoAdaptPhone);
        swHud.setChecked(cfg.showHud);
        swLockExit.setChecked(cfg.autoLockOnExit);
        swHideTb.setChecked(cfg.autoHideToolbarMode > 0);
        swRcWin.setChecked(cfg.rightCtrlToWin);
        swRaEsc.setChecked(cfg.rightAltToEsc);
        swCapsTab.setChecked(cfg.capsToTab);
        if ("sunshine".equals(cfg.preferredEngine)) rbSun.setChecked(true);
        else if ("webrtc".equals(cfg.preferredEngine)) rbRtc.setChecked(true);
        else rbAuto.setChecked(true);

        findViewById(R.id.btnSaveSettings).setOnClickListener(v -> {
            cfg.preferPortrait = swPreferPortrait.isChecked();
            cfg.preferredEngine = rbSun.isChecked() ? "sunshine" : rbRtc.isChecked() ? "webrtc" : "auto";
            cfg.defaultControlMode = rbPointer.isChecked() ? "pointer_mode" : "touch_mode";
            cfg.pointerSensitivity = 0.5f + sbSens.getProgress() * 0.1f;
            cfg.pinchToZoom = swPinch.isChecked();
            cfg.scrollFollowFinger = swFollow.isChecked();
            cfg.clickVibrate = swVibrate.isChecked();
            cfg.autoAdaptPhone = swAutoAdapt.isChecked();
            cfg.showHud = swHud.isChecked();
            cfg.autoLockOnExit = swLockExit.isChecked();
            cfg.autoHideToolbarMode = swHideTb.isChecked() ? 1 : 0;
            cfg.rightCtrlToWin = swRcWin.isChecked();
            cfg.rightAltToEsc = swRaEsc.isChecked();
            cfg.capsToTab = swCapsTab.isChecked();

            String customHost = etCustomHost.getText().toString().trim();
            String tk = etCustomToken.getText().toString().trim();
            String pairName = null;
            if (tk.startsWith("nn1:")) {
                try {
                    pairName = cfg.applyPairCode(tk);
                } catch (IllegalArgumentException e) {
                    toast(e.getMessage());
                    return;
                }
            } else {
                cfg.customHostIp = customHost;
                if (!tk.isEmpty()) cfg.agentToken = tk;
            }
            cfg.save(this);
            syncDeviceFieldsToInputs();
            renderDeviceList();
            toast(pairName != null ? "已配对：" + (pairName.isEmpty() ? "电脑" : pairName) : "设置已保存");
            if (pairName != null) uploadClientCertToHosts();
            showPage(0);
            runRouteProbe(false);
        });
    }

    private void syncDeviceFieldsToInputs() {
        if (etAssistIp != null) etAssistIp.setText(cfg.customHostIp);
        if (etAssistToken != null) etAssistToken.setText(cfg.agentToken);
        if (etCustomHost != null) etCustomHost.setText(cfg.customHostIp);
        if (etCustomToken != null) etCustomToken.setText(cfg.agentToken);
        NnConfig.DeviceProfile active = cfg.getActiveDevice();
        if (active != null) {
            detailHostTitle.setText(active.displayName());
            mineHostBadge.setText(active.displayName());
            updateOsAdaptiveUi(active.osType);
        } else {
            detailHostTitle.setText("未添加设备");
            mineHostBadge.setText("nn远程");
            updateOsAdaptiveUi("");
        }
    }

    // ====== 剪贴板温和自动检测 nn1: 配对码 ======

    private void scheduleClipboardCheck() {
        ui.removeCallbacks(clipCheckTask);
        ui.postDelayed(clipCheckTask, 240L);
    }

    private String readClipboardTextQuiet() {
        try {
            ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            if (cm == null || !cm.hasPrimaryClip()) return "";
            ClipData clip = cm.getPrimaryClip();
            if (clip == null || clip.getItemCount() <= 0) return "";
            CharSequence seq = clip.getItemAt(0).coerceToText(this);
            if (seq == null || seq.length() > MAX_CLIPBOARD_PAIR_LEN) return "";
            return seq.toString().trim();
        } catch (Exception ignored) {
            return "";
        }
    }

    private void checkClipboardForPairCode() {
        if (isUiDead() || !hasWindowFocus()) return;
        String text = readClipboardTextQuiet();
        if (text.isEmpty() || !text.startsWith("nn1:")) return;
        NnConfig.DeviceProfile preview;
        try {
            preview = NnConfig.parsePairCodePreview(text);
        } catch (Exception ignored) {
            return;
        }
        if (preview == null || preview.token.isEmpty()) return;
        // 已导入过则不再提示
        if (cfg.hasDeviceWithToken(preview.token)) return;
        // 防重复提示：同一令牌已经弹过一次后不再反复打扰
        if (preview.token.equals(cfg.lastPromptedToken)) return;

        cfg.lastPromptedToken = preview.token;
        NnConfig.saveLastPromptedToken(this, preview.token);
        pendingClipCode = text;
        pendingClipPreview = preview;
        showClipboardBanner(preview);
    }

    private void showClipboardBanner(NnConfig.DeviceProfile preview) {
        if (clipboardBanner == null || preview == null) return;
        StringBuilder sub = new StringBuilder();
        sub.append(preview.displayName());
        if (!preview.lanIp.isEmpty()) sub.append(" · ").append(preview.lanIp);
        else if (!preview.relayHost.isEmpty()) sub.append(" · ").append(preview.relayHost);
        if (preview.requireSecureCtrl) sub.append(" · AES-GCM");
        tvClipTitle.setText("检测到新的 nn1 配对码");
        tvClipSub.setText(sub.toString() + " — 是否立即导入并连接？");

        clipboardBanner.animate().cancel();
        clipboardBanner.setVisibility(View.VISIBLE);
        clipboardBanner.setAlpha(0f);
        clipboardBanner.setTranslationY(-Ui.dpf(this, 18));
        clipboardBanner.animate()
                .alpha(1f)
                .translationY(0f)
                .setDuration(280L)
                .setInterpolator(Ui.spring(this))
                .start();
    }

    private void hideClipboardBanner() {
        pendingClipCode = "";
        pendingClipPreview = null;
        if (clipboardBanner == null || clipboardBanner.getVisibility() != View.VISIBLE) return;
        clipboardBanner.animate().cancel();
        clipboardBanner.animate()
                .alpha(0f)
                .translationY(-Ui.dpf(this, 12))
                .setDuration(180L)
                .setInterpolator(Ui.ease(this))
                .withEndAction(() -> {
                    if (!isUiDead()) clipboardBanner.setVisibility(View.GONE);
                })
                .start();
    }

    private void importPairCodeAndConnect(String code) {
        try {
            NnConfig.DeviceProfile dev = cfg.upsertDeviceFromPairCode(code);
            cfg.lastPromptedToken = dev.token;
            cfg.save(this);
            syncDeviceFieldsToInputs();
            renderDeviceList();
            toast("已导入设备：" + dev.displayName());
            uploadClientCertToHosts();
            showPage(0);
            runRouteProbe(false);
        } catch (IllegalArgumentException e) {
            toast(e.getMessage());
        }
    }

    // ====== 多设备簿卡片渲染与静奢底部交互 ======

    private void renderDeviceList() {
        if (deviceListContainer == null) return;
        deviceListContainer.removeAllViews();

        int total = cfg.devices.size();
        int onlineCount = 0;
        for (NnConfig.DeviceProfile d : cfg.devices) {
            DeviceRuntime rt = runtimeMap.get(d.id);
            if (rt != null && rt.state == 1) onlineCount++;
        }

        if (total == 0) {
            deviceGroupHeader.setText("尚未添加设备");
            deviceListContainer.addView(buildEmptyDevicesCard());
            return;
        }

        deviceGroupHeader.setText(String.format(Locale.US, "我的设备 %d · 在线 %d", total, onlineCount));
        for (int i = 0; i < total; i++) {
            NnConfig.DeviceProfile dev = cfg.devices.get(i);
            View card = buildDeviceCard(dev);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            if (i > 0) lp.topMargin = Ui.dp(this, 10);
            deviceListContainer.addView(card, lp);
        }
    }

    private View buildEmptyDevicesCard() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        card.setPadding(Ui.dp(this, 24), Ui.dp(this, 34), Ui.dp(this, 24), Ui.dp(this, 28));
        card.setBackground(Ui.roundStroke(
                getColor(R.color.nn_light_card),
                getColor(R.color.nn_light_line),
                Math.max(1, Ui.dp(this, 0.75f)),
                Ui.dpf(this, 16)));

        FrameLayout iconBox = new FrameLayout(this);
        iconBox.setBackground(Ui.round(getColor(R.color.nn_brand_light), Ui.dpf(this, 16)));
        ImageView iv = new ImageView(this);
        iv.setImageResource(R.drawable.ic_nn_clipboard_16);
        iv.setColorFilter(getColor(R.color.nn_brand_1));
        iconBox.addView(iv, new FrameLayout.LayoutParams(Ui.dp(this, 24), Ui.dp(this, 24), Gravity.CENTER));
        card.addView(iconBox, new LinearLayout.LayoutParams(Ui.dp(this, 52), Ui.dp(this, 52)));

        TextView title = Ui.bold(Ui.text(this, "添加你的第一台电脑", 16, getColor(R.color.nn_text_primary)));
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tlp.topMargin = Ui.dp(this, 14);
        card.addView(title, tlp);

        TextView desc = Ui.text(this, "复制电脑端 /pair 页面生成的 nn1: 配对码，\n即可一键安全导入局域网、中继与 AES-GCM 加密配置。",
                12.5f, getColor(R.color.nn_text_secondary));
        desc.setGravity(Gravity.CENTER);
        desc.setLineSpacing(Ui.dpf(this, 4), 1f);
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        dlp.topMargin = Ui.dp(this, 8);
        card.addView(desc, dlp);

        TextView btn = NnSheetDialog.makeButton(this, "粘贴配对码添加设备", false, true, false);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(this, 46));
        blp.topMargin = Ui.dp(this, 20);
        btn.setOnClickListener(v -> showAddDeviceSheet());
        card.addView(btn, blp);
        return card;
    }

    private View buildDeviceCard(NnConfig.DeviceProfile dev) {
        final boolean isActive = dev.id.equals(cfg.activeDeviceId);
        DeviceRuntime rt = runtimeMap.get(dev.id);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.HORIZONTAL);
        card.setGravity(Gravity.CENTER_VERTICAL);
        card.setClickable(true);
        card.setFocusable(true);
        card.setPadding(Ui.dp(this, 10), Ui.dp(this, 10), Ui.dp(this, 6), Ui.dp(this, 10));
        int strokeCol = isActive ? getColor(R.color.nn_brand_1) : getColor(R.color.nn_light_line);
        int strokePx = isActive ? Math.max(2, Ui.dp(this, 1.4f)) : Math.max(1, Ui.dp(this, 0.75f));
        card.setBackground(Ui.rippleRound(0x1218181B, getColor(R.color.nn_light_card),
                strokeCol, strokePx, Ui.dpf(this, 14)));
        Ui.applyPressScale(card);

        // 1. 左侧桌面预览缩略图 + 状态点胶囊（92×62dp 为 360dp 窄屏释放充足信息宽度）
        FrameLayout previewBox = new FrameLayout(this);
        previewBox.setBackgroundColor(0xFFD9E2EF);
        LinearLayout.LayoutParams pblp = new LinearLayout.LayoutParams(Ui.dp(this, 92), Ui.dp(this, 62));
        applyRoundClip(previewBox, 10f);

        ImageView previewIv = new ImageView(this);
        previewIv.setScaleType(ImageView.ScaleType.CENTER_CROP);
        if (rt != null && rt.previewBmp != null && !rt.previewBmp.isRecycled()) {
            previewIv.setImageBitmap(rt.previewBmp);
        } else {
            previewIv.setImageResource(R.drawable.wallpaper_windows);
        }
        previewBox.addView(previewIv, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        LinearLayout statusPill = new LinearLayout(this);
        statusPill.setOrientation(LinearLayout.HORIZONTAL);
        statusPill.setGravity(Gravity.CENTER_VERTICAL);
        statusPill.setBackgroundResource(R.drawable.bg_nn_pill_dark);
        statusPill.setPadding(Ui.dp(this, 5), Ui.dp(this, 2), Ui.dp(this, 6), Ui.dp(this, 2));
        FrameLayout.LayoutParams splp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP | Gravity.START);
        splp.setMargins(Ui.dp(this, 5), Ui.dp(this, 5), 0, 0);

        View dot = new View(this);
        LinearLayout.LayoutParams dtlp = new LinearLayout.LayoutParams(Ui.dp(this, 5.5f), Ui.dp(this, 5.5f));
        dtlp.rightMargin = Ui.dp(this, 4);
        int state = rt != null ? rt.state : (dev.lastRtt >= 0 ? 1 : 0);
        int dotCol = state == 1 ? getColor(R.color.nn_green_online)
                : (state == 2 ? getColor(R.color.nn_red_alert) : getColor(R.color.nn_grey_3));
        setDot(dot, dotCol);
        statusPill.addView(dot, dtlp);

        String stLabel = state == 1 ? "在线" : (state == 2 ? "离线" : "检测中");
        TextView stTv = Ui.text(this, stLabel, 9.5f, getColor(R.color.nn_white));
        statusPill.addView(stTv);
        previewBox.addView(statusPill, splp);
        card.addView(previewBox, pblp);

        // 2. 中间信息列（设备名 + OS/选路/RTT 徽标行 + 副元信息）
        LinearLayout mid = new LinearLayout(this);
        mid.setOrientation(LinearLayout.VERTICAL);
        mid.setPadding(Ui.dp(this, 12), 0, Ui.dp(this, 4), 0);

        LinearLayout titleRow = new LinearLayout(this);
        titleRow.setOrientation(LinearLayout.HORIZONTAL);
        titleRow.setGravity(Gravity.CENTER_VERTICAL);

        TextView nameTv = Ui.bold(Ui.text(this, dev.displayName(), 15f, getColor(R.color.nn_text_primary)));
        nameTv.setSingleLine(true);
        nameTv.setEllipsize(TextUtils.TruncateAt.END);
        titleRow.addView(nameTv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        if (isActive) {
            TextView defPill = Ui.bold(Ui.text(this, "当前", 10f, getColor(R.color.nn_brand_2)));
            defPill.setBackground(Ui.round(getColor(R.color.nn_brand_light), Ui.dpf(this, 99)));
            defPill.setPadding(Ui.dp(this, 7), Ui.dp(this, 2), Ui.dp(this, 7), Ui.dp(this, 2));
            LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            dlp.leftMargin = Ui.dp(this, 6);
            titleRow.addView(defPill, dlp);
        }
        mid.addView(titleRow);

        // 徽标行：OS 徽标 + 自适应宽度选路与 RTT（防窄屏挤掉加密锁） + 加密图标
        LinearLayout badgeRow = new LinearLayout(this);
        badgeRow.setOrientation(LinearLayout.HORIZONTAL);
        badgeRow.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams brlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        brlp.topMargin = Ui.dp(this, 6);

        badgeRow.addView(buildOsBadgeView(dev.osType, dev.displayPlatform(), true));

        String routeLbl = rt != null && !rt.routeLabel.isEmpty() ? rt.routeLabel : dev.lastRouteLabel;
        int rttVal = rt != null ? rt.rttMs : dev.lastRtt;
        String netText;
        if (state == 1 && !routeLbl.isEmpty()) {
            netText = rttVal > 0 ? (routeLbl + " · " + rttVal + "ms") : routeLbl;
        } else if (state == 2) {
            netText = "离线";
        } else if (!routeLbl.isEmpty()) {
            netText = rttVal > 0 ? (routeLbl + " · " + rttVal + "ms") : routeLbl;
        } else {
            netText = "正在探测";
        }

        FrameLayout routeWrap = new FrameLayout(this);
        LinearLayout.LayoutParams rwlp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        rwlp.leftMargin = Ui.dp(this, 5);
        TextView routePill = Ui.tnum(Ui.text(this, netText, 10.5f,
                state == 2 ? getColor(R.color.nn_red_alert) : getColor(R.color.nn_text_secondary)));
        routePill.setSingleLine(true);
        routePill.setEllipsize(TextUtils.TruncateAt.END);
        routePill.setBackground(Ui.round(getColor(R.color.nn_light_input), Ui.dpf(this, 6)));
        routePill.setPadding(Ui.dp(this, 6), Ui.dp(this, 2), Ui.dp(this, 6), Ui.dp(this, 2));
        routeWrap.addView(routePill, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.START | Gravity.CENTER_VERTICAL));
        badgeRow.addView(routeWrap, rwlp);

        if (dev.requireSecureCtrl) {
            ImageView lockIv = new ImageView(this);
            lockIv.setImageResource(R.drawable.ic_nn_lock_14);
            lockIv.setColorFilter(getColor(R.color.nn_brand_2));
            LinearLayout.LayoutParams lklp = new LinearLayout.LayoutParams(Ui.dp(this, 13), Ui.dp(this, 13));
            lklp.leftMargin = Ui.dp(this, 5);
            badgeRow.addView(lockIv, lklp);
        }
        mid.addView(badgeRow, brlp);

        // 第三行：分辨率 / IP / 操作提示
        String res = (rt != null && !rt.resolution.isEmpty()) ? rt.resolution : dev.lastResolution;
        String addr = !dev.lanIp.isEmpty() ? dev.lanIp : (!dev.relayHost.isEmpty() ? dev.relayHost : "未设置地址");
        String meta = !res.isEmpty() ? (res + " · " + addr) : addr;
        if (!isActive) meta = meta + " · 点此切换";
        TextView metaTv = Ui.tnum(Ui.text(this, meta, 11f, getColor(R.color.nn_text_hint)));
        metaTv.setSingleLine(true);
        metaTv.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams mtlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mtlp.topMargin = Ui.dp(this, 5);
        mid.addView(metaTv, mtlp);

        card.addView(mid, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        // 3. 右侧 44dp 菜单热区
        FrameLayout menuBtn = new FrameLayout(this);
        menuBtn.setClickable(true);
        menuBtn.setFocusable(true);
        menuBtn.setBackground(Ui.rippleRound(0x1618181B, Color.TRANSPARENT, 0, 0, Ui.dpf(this, 22)));
        ImageView moreIv = new ImageView(this);
        moreIv.setImageResource(R.drawable.ic_more_vertical_black_20);
        moreIv.setColorFilter(getColor(R.color.nn_text_hint));
        menuBtn.addView(moreIv, new FrameLayout.LayoutParams(Ui.dp(this, 18), Ui.dp(this, 18), Gravity.CENTER));
        menuBtn.setOnClickListener(v -> showDeviceMenuSheet(dev));
        card.addView(menuBtn, new LinearLayout.LayoutParams(Ui.dp(this, 44), Ui.dp(this, 44)));

        // 点击与长按
        card.setOnClickListener(v -> {
            if (isActive) {
                showPage(10);
            } else {
                switchActiveDevice(dev.id, false);
            }
        });
        card.setOnLongClickListener(v -> {
            showDeviceMenuSheet(dev);
            return true;
        });

        return card;
    }

    private View buildOsBadgeView(String osType, String platformName, boolean compact) {
        String norm = NnConfig.normalizeOsType(osType, platformName);
        int bgCol;
        int fgCol;
        int iconRes;
        String label;
        switch (norm) {
            case "linux":
                bgCol = getColor(R.color.nn_os_linux_bg);
                fgCol = getColor(R.color.nn_os_linux_fg);
                iconRes = R.drawable.ic_os_linux_16;
                label = "Linux";
                break;
            case "openharmony":
                bgCol = getColor(R.color.nn_os_ohos_bg);
                fgCol = getColor(R.color.nn_os_ohos_fg);
                iconRes = R.drawable.ic_os_ohos_16;
                label = compact ? "OHOS" : "OpenHarmony";
                break;
            case "macos":
                bgCol = getColor(R.color.nn_os_macos_bg);
                fgCol = getColor(R.color.nn_os_macos_fg);
                iconRes = R.drawable.ic_os_macos_16;
                label = "macOS";
                break;
            case "windows":
                bgCol = getColor(R.color.nn_os_windows_bg);
                fgCol = getColor(R.color.nn_os_windows_fg);
                iconRes = R.drawable.ic_os_windows_16;
                label = "Windows";
                break;
            default:
                bgCol = getColor(R.color.nn_light_input);
                fgCol = getColor(R.color.nn_text_secondary);
                iconRes = R.drawable.ic_os_macos_16;
                label = TextUtils.isEmpty(platformName) ? "主机" : platformName;
                break;
        }

        LinearLayout pill = new LinearLayout(this);
        pill.setOrientation(LinearLayout.HORIZONTAL);
        pill.setGravity(Gravity.CENTER_VERTICAL);
        pill.setBackground(Ui.round(bgCol, Ui.dpf(this, 6)));
        pill.setPadding(Ui.dp(this, 5), Ui.dp(this, 2), Ui.dp(this, 6), Ui.dp(this, 2));

        ImageView iv = new ImageView(this);
        iv.setImageResource(iconRes);
        iv.setColorFilter(fgCol);
        LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(Ui.dp(this, 11), Ui.dp(this, 11));
        ilp.rightMargin = Ui.dp(this, 4);
        pill.addView(iv, ilp);

        TextView tv = Ui.bold(Ui.text(this, label, 10.5f, fgCol));
        tv.setSingleLine(true);
        pill.addView(tv);
        return pill;
    }

    private void switchActiveDevice(String deviceId, boolean openDetailAfter) {
        if (!cfg.setActiveDevice(deviceId)) return;
        cfg.save(this);
        activeRoute = null;
        latestHostInfo = null;
        currentDir = "";
        parentDir = "";
        termCwd = "";
        syncDeviceFieldsToInputs();

        DeviceRuntime rt = runtimeMap.get(deviceId);
        if (rt != null && rt.previewBmp != null && !rt.previewBmp.isRecycled()) {
            detailPreviewIv.setImageBitmap(rt.previewBmp);
        } else {
            detailPreviewIv.setImageResource(R.drawable.wallpaper_windows);
        }
        renderDeviceList();
        NnConfig.DeviceProfile cur = cfg.getActiveDevice();
        toast("已切换默认设备：" + (cur != null ? cur.displayName() : ""));
        if (openDetailAfter) showPage(10);
        runRouteProbe(false);
    }

    private void showDeviceMenuSheet(NnConfig.DeviceProfile dev) {
        if (dev == null) return;
        dismissActiveDialog();
        boolean isActive = dev.id.equals(cfg.activeDeviceId);
        String sub = dev.displayPlatform().isEmpty()
                ? (dev.lanIp.isEmpty() ? dev.relayHost : dev.lanIp)
                : (dev.displayPlatform() + (dev.lanIp.isEmpty() ? "" : " · " + dev.lanIp));

        NnSheetDialog.ActionItem firstAction = isActive
                ? new NnSheetDialog.ActionItem(R.drawable.ic_os_macos_16, "打开设备详情",
                "预览桌面、文件传输、终端与快速启动", true, false, () -> showPage(10))
                : new NnSheetDialog.ActionItem(R.drawable.ic_nn_check_16, "设为默认设备并连接",
                "立即切换连接此电脑", true, false, () -> switchActiveDevice(dev.id, false));

        activeDialog = NnSheetDialog.showActionSheet(
                this,
                false,
                dev.displayName(),
                sub,
                firstAction,
                new NnSheetDialog.ActionItem(R.drawable.ic_nn_edit_16, "重命名设备",
                        "仅修改手机端展示名称", false, false, () -> showRenameDeviceSheet(dev)),
                new NnSheetDialog.ActionItem(R.drawable.ic_nn_copy_16, "复制 nn1 配对码",
                        "包含访问令牌与中继信息，请勿外传", false, false, () -> copyDevicePairCode(dev)),
                new NnSheetDialog.ActionItem(R.drawable.ic_nn_trash_16, "删除设备",
                        "从设备簿移除此电脑配置", false, true, () -> confirmDeleteDevice(dev))
        );
    }

    private void showRenameDeviceSheet(NnConfig.DeviceProfile dev) {
        dismissActiveDialog();
        activeDialog = NnSheetDialog.showTextInput(
                this,
                false,
                "重命名设备",
                "为这台电脑设置一个便于辨识的名称",
                "例如：实验室 Linux 主机",
                dev.displayName(),
                "保存名称",
                value -> {
                    if (value.isEmpty()) return "设备名称不能为空";
                    cfg.renameDevice(dev.id, value);
                    cfg.save(this);
                    syncDeviceFieldsToInputs();
                    renderDeviceList();
                    toast("已重命名为 " + value);
                    return null;
                }
        );
    }

    private void copyDevicePairCode(NnConfig.DeviceProfile dev) {
        String code = dev.buildPairCode();
        if (code == null || code.isEmpty()) {
            toast("此设备缺少令牌，无法生成配对码");
            return;
        }
        // 先标记 lastPromptedToken，防止自己复制后触发剪贴板导入横幅
        if (!dev.token.isEmpty()) {
            cfg.lastPromptedToken = dev.token;
            NnConfig.saveLastPromptedToken(this, dev.token);
        }
        ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
        if (cm != null) {
            cm.setPrimaryClip(ClipData.newPlainText("nn1 配对码", code));
            toast("已复制 " + dev.displayName() + " 的配对码");
        }
    }

    private void confirmDeleteDevice(NnConfig.DeviceProfile dev) {
        dismissActiveDialog();
        activeDialog = NnSheetDialog.showConfirm(
                this,
                false,
                "删除设备「" + dev.displayName() + "」？",
                "仅从手机本地设备簿移除配置，不会影响电脑端服务。",
                "确认删除",
                true,
                () -> {
                    boolean wasActive = dev.id.equals(cfg.activeDeviceId);
                    cfg.removeDevice(dev.id);
                    runtimeMap.remove(dev.id);
                    cfg.save(this);
                    syncDeviceFieldsToInputs();
                    renderDeviceList();
                    toast("已删除设备");
                    if (wasActive) {
                        if (currentPage >= 10) showPage(0);
                        runRouteProbe(false);
                    }
                }
        );
    }

    private void showAddDeviceSheet() {
        dismissActiveDialog();

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);

        // 分段胶囊切换：粘贴 nn1 配对码 | 手动输入 IP
        LinearLayout segWrap = new LinearLayout(this);
        segWrap.setOrientation(LinearLayout.HORIZONTAL);
        segWrap.setBackground(Ui.round(getColor(R.color.nn_light_input), Ui.dpf(this, 10)));
        segWrap.setPadding(Ui.dp(this, 3), Ui.dp(this, 3), Ui.dp(this, 3), Ui.dp(this, 3));

        TextView tabPair = Ui.bold(Ui.text(this, "粘贴 nn1 配对码", 13, getColor(R.color.nn_text_primary)));
        tabPair.setGravity(Gravity.CENTER);
        tabPair.setMinHeight(Ui.dp(this, 44));
        tabPair.setClickable(true);
        tabPair.setFocusable(true);

        TextView tabManual = Ui.text(this, "手动输入 IP", 13, getColor(R.color.nn_text_secondary));
        tabManual.setGravity(Gravity.CENTER);
        tabManual.setMinHeight(Ui.dp(this, 44));
        tabManual.setClickable(true);
        tabManual.setFocusable(true);

        segWrap.addView(tabPair, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        segWrap.addView(tabManual, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        content.addView(segWrap);

        // ---- 面板 1：粘贴配对码 ----
        LinearLayout pairPanel = new LinearLayout(this);
        pairPanel.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams pplp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        pplp.topMargin = Ui.dp(this, 12);

        LinearLayout pasteRow = new LinearLayout(this);
        pasteRow.setOrientation(LinearLayout.HORIZONTAL);
        pasteRow.setGravity(Gravity.CENTER_VERTICAL);
        TextView hintTv = Ui.text(this, "支持电脑端 /pair 页面或桌面端生成的 nn1: 配对码",
                12, getColor(R.color.nn_text_secondary));
        pasteRow.addView(hintTv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        TextView btnPasteClip = Ui.bold(Ui.text(this, "读取剪贴板", 12, getColor(R.color.nn_brand_2)));
        btnPasteClip.setBackground(Ui.rippleRound(0x183A7BFC, getColor(R.color.nn_brand_light), 0, 0, Ui.dpf(this, 99)));
        btnPasteClip.setGravity(Gravity.CENTER);
        btnPasteClip.setMinHeight(Ui.dp(this, 44));
        btnPasteClip.setPadding(Ui.dp(this, 14), 0, Ui.dp(this, 14), 0);
        btnPasteClip.setClickable(true);
        btnPasteClip.setFocusable(true);
        Ui.applyPressScale(btnPasteClip);
        pasteRow.addView(btnPasteClip);
        pairPanel.addView(pasteRow);

        EditText etPair = NnSheetDialog.makeInput(this, false, "nn1:eyJ2IjoxLC4uLn0...", true);
        LinearLayout.LayoutParams eplp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        eplp.topMargin = Ui.dp(this, 8);
        pairPanel.addView(etPair, eplp);

        TextView tvPreview = Ui.tnum(Ui.text(this, "", 12, getColor(R.color.nn_brand_2)));
        tvPreview.setBackground(Ui.round(getColor(R.color.nn_brand_light), Ui.dpf(this, 8)));
        tvPreview.setPadding(Ui.dp(this, 10), Ui.dp(this, 7), Ui.dp(this, 10), Ui.dp(this, 7));
        tvPreview.setVisibility(View.GONE);
        LinearLayout.LayoutParams pvlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        pvlp.topMargin = Ui.dp(this, 8);
        pairPanel.addView(tvPreview, pvlp);

        // ---- 面板 2：手动 IP + 密钥 ----
        LinearLayout manualPanel = new LinearLayout(this);
        manualPanel.setOrientation(LinearLayout.VERTICAL);
        manualPanel.setVisibility(View.GONE);

        EditText etManName = NnSheetDialog.makeInput(this, false, "设备别名（选填，如 办公室 Linux）", false);
        EditText etManIp = NnSheetDialog.makeInput(this, false, "主机局域网 IP（如 192.168.1.10）", false);
        EditText etManTok = NnSheetDialog.makeInput(this, false, "访问密钥（agent_token）", false);
        Ui.mono(etManIp);
        Ui.mono(etManTok);
        LinearLayout.LayoutParams f1 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(this, 46));
        LinearLayout.LayoutParams f2 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(this, 46));
        f2.topMargin = Ui.dp(this, 8);
        LinearLayout.LayoutParams f3 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(this, 46));
        f3.topMargin = Ui.dp(this, 8);
        manualPanel.addView(etManName, f1);
        manualPanel.addView(etManIp, f2);
        manualPanel.addView(etManTok, f3);

        content.addView(pairPanel, pplp);
        content.addView(manualPanel, pplp);

        TextView tvErr = Ui.text(this, "", 12, getColor(R.color.nn_red_alert));
        tvErr.setVisibility(View.GONE);
        LinearLayout.LayoutParams errLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        errLp.topMargin = Ui.dp(this, 8);
        content.addView(tvErr, errLp);

        LinearLayout btnRow = new LinearLayout(this);
        btnRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams brlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        brlp.topMargin = Ui.dp(this, 16);
        TextView btnCancel = NnSheetDialog.makeButton(this, "取消", false, false, false);
        LinearLayout.LayoutParams lpL = new LinearLayout.LayoutParams(0, Ui.dp(this, 46), 1f);
        lpL.rightMargin = Ui.dp(this, 10);
        TextView btnConfirm = NnSheetDialog.makeButton(this, "导入并连接", false, true, false);
        btnRow.addView(btnCancel, lpL);
        btnRow.addView(btnConfirm, new LinearLayout.LayoutParams(0, Ui.dp(this, 46), 1f));
        content.addView(btnRow, brlp);

        final boolean[] manualMode = {false};
        Runnable updateTabs = () -> {
            boolean m = manualMode[0];
            tabPair.setBackground(m ? null : Ui.round(getColor(R.color.nn_light_card), Ui.dpf(this, 8)));
            tabManual.setBackground(m ? Ui.round(getColor(R.color.nn_light_card), Ui.dpf(this, 8)) : null);
            tabPair.setTextColor(getColor(m ? R.color.nn_text_secondary : R.color.nn_text_primary));
            tabManual.setTextColor(getColor(m ? R.color.nn_text_primary : R.color.nn_text_secondary));
            pairPanel.setVisibility(m ? View.GONE : View.VISIBLE);
            manualPanel.setVisibility(m ? View.VISIBLE : View.GONE);
            btnConfirm.setText(m ? "添加并连接" : "导入并连接");
            tvErr.setVisibility(View.GONE);
        };
        updateTabs.run();
        tabPair.setOnClickListener(v -> { manualMode[0] = false; updateTabs.run(); });
        tabManual.setOnClickListener(v -> { manualMode[0] = true; updateTabs.run(); });

        Runnable refreshPreview = () -> {
            String raw = etPair.getText().toString().trim();
            tvErr.setVisibility(View.GONE);
            if (!raw.startsWith("nn1:")) {
                tvPreview.setVisibility(View.GONE);
                return;
            }
            try {
                NnConfig.DeviceProfile p = NnConfig.parsePairCodePreview(raw);
                StringBuilder sb = new StringBuilder("已识别设备：").append(p.displayName());
                if (!p.lanIp.isEmpty()) sb.append(" · ").append(p.lanIp);
                if (!p.relayHost.isEmpty()) sb.append(" · 中继 ").append(p.relayHost);
                if (p.requireSecureCtrl) sb.append(" · AES-GCM");
                tvPreview.setText(sb.toString());
                tvPreview.setVisibility(View.VISIBLE);
            } catch (Exception ignored) {
                tvPreview.setVisibility(View.GONE);
            }
        };
        etPair.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) { refreshPreview.run(); }
        });

        // 若剪贴板里恰好有 nn1:，自动帮用户填好方便一键确认
        String clipNow = readClipboardTextQuiet();
        if (clipNow.startsWith("nn1:")) {
            etPair.setText(clipNow);
            etPair.setSelection(clipNow.length());
            refreshPreview.run();
        }
        btnPasteClip.setOnClickListener(v -> {
            String c = readClipboardTextQuiet();
            if (c.isEmpty()) {
                toast("系统剪贴板为空");
                return;
            }
            etPair.setText(c);
            etPair.setSelection(c.length());
            refreshPreview.run();
        });

        Dialog dlg = NnSheetDialog.showCustomSheet(
                this,
                false,
                "添加被控设备",
                "扫码或粘贴配对码导入电脑，支持管理多台 Windows / Linux / OpenHarmony 主机",
                content
        );
        activeDialog = dlg;

        btnCancel.setOnClickListener(v -> dlg.dismiss());
        btnConfirm.setOnClickListener(v -> {
            if (!manualMode[0]) {
                String code = etPair.getText().toString().trim();
                if (code.isEmpty()) {
                    tvErr.setText("请粘贴以 nn1: 开头的配对码");
                    tvErr.setVisibility(View.VISIBLE);
                    return;
                }
                try {
                    NnConfig.parsePairCodePreview(code);
                } catch (IllegalArgumentException e) {
                    tvErr.setText(e.getMessage());
                    tvErr.setVisibility(View.VISIBLE);
                    return;
                }
                dlg.dismiss();
                hideClipboardBanner();
                importPairCodeAndConnect(code);
            } else {
                String name = etManName.getText().toString().trim();
                String ip = etManIp.getText().toString().trim();
                String tok = etManTok.getText().toString().trim();
                if (ip.isEmpty()) {
                    tvErr.setText("请输入目标主机局域网 IP");
                    tvErr.setVisibility(View.VISIBLE);
                    return;
                }
                if (tok.isEmpty()) {
                    tvErr.setText("请输入目标主机的访问密钥");
                    tvErr.setVisibility(View.VISIBLE);
                    return;
                }
                dlg.dismiss();
                NnConfig.DeviceProfile d = cfg.upsertManualDevice(name, ip, tok);
                cfg.save(this);
                syncDeviceFieldsToInputs();
                renderDeviceList();
                toast("已添加设备：" + d.displayName());
                showPage(0);
                runRouteProbe(false);
            }
        });
    }

    /** 配对后把本机的 Sunshine 客户端证书交给电脑（仅 Sunshine 备用引擎需要；失败不影响原生引擎）。 */
    private void uploadClientCertToHosts() {
        final String token = cfg.agentToken;
        final int port = cfg.hostHttpPort > 0 ? cfg.hostHttpPort : 48080;
        final List<String> hosts = new ArrayList<>(cfg.lanCandidates);
        if (cfg.customHostIp != null && !cfg.customHostIp.isEmpty() && !hosts.contains(cfg.customHostIp)) {
            hosts.add(0, cfg.customHostIp);
        }
        ioExec.execute(() -> {
            try {
                JSONObject body = new JSONObject();
                body.put("name", android.os.Build.MODEL);
                body.put("uniqueid", cfg.uniqueId);
                body.put("cert", PrePairedCryptoProvider.clientCertPem(this));
                for (String h : hosts) {
                    try {
                        String base = P2PRouteManager.formatHttpBaseUrl(h, port);
                        agent.postJsonRawUrl(base + "/api/sunshine/client-cert", token, body, 2500);
                        return;
                    } catch (Exception ignored) {}
                }
            } catch (Exception ignored) {}
        });
    }

    private void showPage(int page) {
        currentPage = page;
        viewDeviceList.setVisibility(page == 0 ? View.VISIBLE : View.GONE);
        tabAssist.setVisibility(page == 1 ? View.VISIBLE : View.GONE);
        tabSettings.setVisibility(page == 2 ? View.VISIBLE : View.GONE);
        viewDeviceDetail.setVisibility(page == 10 ? View.VISIBLE : View.GONE);
        viewDetailMore.setVisibility(page == 11 ? View.VISIBLE : View.GONE);
        viewTerminal.setVisibility(page == 12 ? View.VISIBLE : View.GONE);
        viewFilesPage.setVisibility(page == 13 ? View.VISIBLE : View.GONE);

        boolean isRootTab = page == 0 || page == 1 || page == 2;
        bottomNavContainer.setVisibility(isRootTab ? View.VISIBLE : View.GONE);
        if (isRootTab) {
            navDeviceIcon.setImageResource(page == 0 ? R.drawable.ic_home_device_selected : R.drawable.ic_home_device_normal);
            navAssistIcon.setImageResource(page == 1 ? R.drawable.ic_home_assist_selected : R.drawable.ic_home_assist_normal);
            navSettingsIcon.setImageResource(page == 2 ? R.drawable.ic_home_mine_selected : R.drawable.ic_home_mine_normal);
            navDeviceText.setTextColor(getColor(page == 0 ? R.color.nn_brand_1 : R.color.nn_text_secondary));
            navAssistText.setTextColor(getColor(page == 1 ? R.color.nn_brand_1 : R.color.nn_text_secondary));
            navSettingsText.setTextColor(getColor(page == 2 ? R.color.nn_brand_1 : R.color.nn_text_secondary));
        }
    }

    @Override
    public void onBackPressed() {
        if (currentPage == 13) { showPage(filesReturnPage); return; }
        if (currentPage == 11 || currentPage == 12) { showPage(10); return; }
        if (currentPage == 10) { showPage(0); return; }
        super.onBackPressed();
    }

    private void openFilesPage(int returnTo) {
        if (!agent.isConfigured()) {
            toast("设备尚未连接");
            return;
        }
        filesReturnPage = returnTo;
        showPage(13);
        loadDirectory(currentDir);
    }

    private void launchRemoteDesktop(boolean viewOnly) {
        P2PRouteManager.RouteResult r = activeRoute;
        if (r == null || !r.reachable) {
            toast("正在连接设备，请稍候...");
            runRouteProbe(false);
            return;
        }
        boolean currentIsPortrait = getResources().getConfiguration().orientation == Configuration.ORIENTATION_PORTRAIT;
        boolean startPortrait = cfg.preferPortrait || currentIsPortrait;
        NnConfig.DeviceProfile active = cfg.getActiveDevice();

        Intent it = new Intent(this, StreamActivity.class);
        it.putExtra("sunshine_host", r.sunshineHost);
        it.putExtra("sunshine_ready", r.sunshineDirectReady);
        it.putExtra("webrtc_ready", r.webrtcReady);
        it.putExtra("agent_base_url", r.agentBaseUrl);
        it.putExtra("route_label", r.label);
        it.putExtra("start_portrait", startPortrait);
        it.putExtra("view_only", viewOnly);
        it.putExtra("host_os", active != null ? active.osType : "");
        it.putExtra("host_name", active != null ? active.displayName() : "");
        if (latestHostInfo != null) {
            JSONArray ds = latestHostInfo.optJSONArray("displays");
            if (ds != null) it.putExtra("displays_json", ds.toString());
        }
        startActivity(it);
    }

    private void triggerHostApp(String appKey, String title) {
        if (!agent.isConfigured()) {
            toast("设备未在线");
            return;
        }
        agent.launchHostApp(appKey);
        toast("已在电脑打开 " + title);
    }

    private boolean isLinuxActive() {
        NnConfig.DeviceProfile active = cfg.getActiveDevice();
        return active != null && "linux".equalsIgnoreCase(active.osType);
    }

    private void updateOsAdaptiveUi(String osType) {
        boolean isLinux = "linux".equalsIgnoreCase(osType);
        if (qaExplorerTv != null) qaExplorerTv.setText(isLinux ? "文件管理器" : "文件资源管理器");
        if (qaTaskMgrTv != null) qaTaskMgrTv.setText(isLinux ? "系统监控" : "任务管理器");
        if (qaCmdTv != null) qaCmdTv.setText(isLinux ? "终端" : "PowerShell");
        if (etTermCmd != null) etTermCmd.setHint(isLinux ? "输入 Bash 命令..." : "输入 PowerShell 命令...");
        String key = isLinux ? "linux" : "windows";
        if (!key.equals(currentTermOs)) {
            buildTerminalShortcuts(key);
        }
    }

    private void buildTerminalShortcuts(String osKey) {
        currentTermOs = osKey == null ? "" : osKey;
        if (termShortcutsRow == null) return;
        termShortcutsRow.removeAllViews();

        String[][] presets;
        if ("linux".equals(osKey)) {
            presets = new String[][]{
                    {"系统信息", "uname -a; (lsb_release -ds 2>/dev/null || grep PRETTY_NAME /etc/os-release 2>/dev/null)"},
                    {"桌面目录", "ls -lh ~/Desktop ~/桌面 2>/dev/null || ls -lh ~"},
                    {"显卡状态", "nvidia-smi --query-gpu=name,utilization.gpu,temperature.gpu,memory.used --format=csv,noheader 2>/dev/null || lspci | grep -iE 'vga|3d'"},
                    {"网络 IP", "ip -4 -brief addr show 2>/dev/null || hostname -I"},
                    {"进程 Top10", "ps aux --sort=-%cpu | head -n 11"}
            };
        } else {
            presets = new String[][]{
                    {"系统信息", "Get-ComputerInfo | Select-Object CsName,OsName,OsVersion"},
                    {"桌面目录", "Get-ChildItem $HOME\\Desktop | Select-Object Name,Length"},
                    {"显卡状态", "nvidia-smi --query-gpu=name,utilization.gpu,temperature.gpu,memory.used --format=csv,noheader"},
                    {"网络 IP", "Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '127.*'} | Select-Object InterfaceAlias,IPAddress"},
                    {"进程 Top10", "Get-Process | Sort-Object CPU -Descending | Select-Object -First 10 ProcessName,CPU,WorkingSet64"}
            };
        }

        int strokePx = Math.max(1, Ui.dp(this, 0.75f));
        for (String[] item : presets) {
            TextView b = Ui.text(this, item[0], 12.5f, getColor(R.color.nn_text_primary));
            b.setGravity(Gravity.CENTER);
            b.setClickable(true);
            b.setFocusable(true);
            b.setPadding(Ui.dp(this, 14), 0, Ui.dp(this, 14), 0);
            b.setBackground(Ui.rippleRound(0x1418181B, getColor(R.color.nn_light_card),
                    getColor(R.color.nn_light_line), strokePx, Ui.dpf(this, 99)));
            Ui.applyPressScale(b);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, Ui.dp(this, 44));
            lp.rightMargin = Ui.dp(this, 8);
            b.setLayoutParams(lp);
            b.setOnClickListener(v -> executeTermCmd(item[1]));
            termShortcutsRow.addView(b);
        }
    }

    private void executeTermCmd(String cmd) {
        if (cmd == null || cmd.trim().isEmpty()) return;
        if (!agent.isConfigured()) {
            toast("设备尚未连接");
            return;
        }
        String clean = cmd.trim();
        etTermCmd.setText("");
        String prompt = isLinuxActive() ? "$ " : "PS> ";
        appendTermText("\n" + prompt + clean + "\n");
        ioExec.execute(() -> {
            try {
                JSONObject res = agent.execTerminal(clean, termCwd);
                termCwd = res.optString("cwd", termCwd);
                String out = res.optString("output", "");
                if (out.isEmpty()) out = "(命令已执行，无输出)\n";
                String finalOut = out.endsWith("\n") ? out : (out + "\n");
                ui.post(() -> {
                    if (!isUiDead()) appendTermText(finalOut);
                });
            } catch (Exception e) {
                ui.post(() -> {
                    if (!isUiDead()) appendTermText("[错误] " + e.getMessage() + "\n");
                });
            }
        });
    }

    private void appendTermText(String s) {
        tvTermOutput.append(s);
        termOutputScroll.post(() -> termOutputScroll.fullScroll(View.FOCUS_DOWN));
    }

    private void confirmDangerousAction(String title, String okText, String action) {
        dismissActiveDialog();
        activeDialog = NnSheetDialog.showConfirm(
                this,
                false,
                title,
                "执行后远程连接将断开，请确认电脑端文档已保存。",
                okText,
                true,
                () -> {
                    agent.sendSystemAction(action);
                    toast("指令已发送");
                }
        );
    }

    private void toggleHostPrivacy() {
        if (!agent.isConfigured()) {
            toast("设备尚未连接");
            return;
        }
        ioExec.execute(() -> {
            try {
                JSONObject r = agent.setDisplayMode("privacy", 0, 0, 0, !privacyState);
                privacyState = r.optBoolean("enabled", !privacyState);
                ui.post(() -> {
                    if (!isUiDead()) toast(privacyState ? "已开启防窥黑屏" : "已关闭防窥黑屏");
                });
            } catch (Exception e) {
                ui.post(() -> {
                    if (!isUiDead()) toast("操作失败");
                });
            }
        });
    }

    private DeviceRuntime runtimeOf(String deviceId) {
        DeviceRuntime rt = runtimeMap.get(deviceId);
        if (rt == null) {
            rt = new DeviceRuntime();
            runtimeMap.put(deviceId, rt);
        }
        return rt;
    }

    private void runRouteProbe(boolean probeSecondaryDevices) {
        final long gen = probeGeneration.incrementAndGet();
        final NnConfig.DeviceProfile active = cfg.getActiveDevice();
        if (active == null) {
            activeRoute = null;
            latestHostInfo = null;
            renderDeviceList();
            tvDiagLog.setText("尚未添加设备，请点击右上角「添加设备」导入 nn1: 配对码。");
            return;
        }

        final String activeId = active.id;
        DeviceRuntime activeRt = runtimeOf(activeId);
        activeRt.state = 0;
        setDot(detailStatusDot, getColor(R.color.nn_grey_3));
        detailStatusBadge.setText("检查中");
        renderDeviceList();

        final NnConfig activeSnap = cfg.snapshotForDevice(active);

        ioExec.execute(() -> {
            P2PRouteManager.RouteResult res = P2PRouteManager.probeAndConnect(this, activeSnap);
            if (gen != probeGeneration.get() || !activeId.equals(cfg.activeDeviceId)) return;

            if (res.reachable) {
                HostAgentClient probeAgent = new HostAgentClient();
                probeAgent.configureBaseUrl(res.agentBaseUrl, activeSnap.agentToken);
                JSONObject info = null;
                byte[] preview = null;
                try {
                    info = probeAgent.getInfo();
                } catch (Exception e) {
                    try {
                        Thread.sleep(200);
                        info = probeAgent.getInfo();
                    } catch (Exception ignored) {}
                }
                if (info == null && res.cachedInfo != null) {
                    info = res.cachedInfo;
                }
                try {
                    preview = probeAgent.fetchPreview(0);
                } catch (Exception ignored) {}
                if ((preview == null || preview.length == 0) && activeSnap.relayUrl != null && !activeSnap.relayUrl.trim().isEmpty()) {
                    try {
                        String rb = activeSnap.relayUrl.trim();
                        while (rb.endsWith("/")) rb = rb.substring(0, rb.length() - 1);
                        if (!rb.equals(res.agentBaseUrl)) {
                            HostAgentClient relayFallback = new HostAgentClient();
                            relayFallback.configureBaseUrl(rb, activeSnap.agentToken);
                            if (info == null) info = relayFallback.getInfo();
                            preview = relayFallback.fetchPreview(0);
                        }
                    } catch (Exception ignored) {}
                }
                final JSONObject finalInfo = info;
                final byte[] finalPreview = preview;
                ui.post(() -> {
                    if (isUiDead() || gen != probeGeneration.get() || !activeId.equals(cfg.activeDeviceId)) return;
                    activeRoute = res;
                    latestHostInfo = finalInfo;
                    agent.configureBaseUrl(res.agentBaseUrl, cfg.agentToken);
                    applyActiveOnlineUI(activeId, res, finalInfo, finalPreview);
                });
            } else {
                ui.post(() -> {
                    if (isUiDead() || gen != probeGeneration.get() || !activeId.equals(cfg.activeDeviceId)) return;
                    activeRoute = res;
                    latestHostInfo = null;
                    DeviceRuntime rt = runtimeOf(activeId);
                    rt.state = 2;
                    rt.routeLabel = "离线";
                    rt.rttMs = -1;
                    rt.route = res;
                    NnConfig.DeviceProfile cur = cfg.getDeviceById(activeId);
                    if (cur != null) {
                        cur.lastRouteLabel = "离线";
                        cur.lastRtt = -1;
                    }
                    setDot(detailStatusDot, getColor(R.color.nn_red_alert));
                    detailStatusBadge.setText("离线");
                    if (detailHostMeta != null) {
                        detailHostMeta.setText("设备离线 · 请检查电脑端网络");
                        detailHostMeta.setVisibility(View.VISIBLE);
                    }
                    tvDiagLog.setText(res.diagSummary);
                    renderDeviceList();
                });
            }
        });

        // 并发轻量探测其余已保存设备（最多前 4 台非默认设备，防网络拥塞）
        if (probeSecondaryDevices && cfg.devices.size() > 1) {
            int dispatched = 0;
            for (NnConfig.DeviceProfile d : new ArrayList<>(cfg.devices)) {
                if (d == null || activeId.equals(d.id)) continue;
                if (dispatched >= 4) break;
                dispatched++;
                final NnConfig.DeviceProfile devCopy = d.copy();
                final String devId = d.id;
                runtimeOf(devId).state = 0;
                ioExec.execute(() -> {
                    P2PRouteManager.RouteResult lite = P2PRouteManager.probeDeviceLite(this, devCopy);
                    ui.post(() -> {
                        if (isUiDead() || gen != probeGeneration.get()) return;
                        NnConfig.DeviceProfile target = cfg.getDeviceById(devId);
                        if (target == null) return;
                        DeviceRuntime rt = runtimeOf(devId);
                        rt.route = lite;
                        if (lite.reachable) {
                            rt.state = 1;
                            rt.routeLabel = lite.label;
                            rt.rttMs = lite.rttMs;
                            rt.info = lite.cachedInfo;
                            updateProfileFromInfo(target, lite, lite.cachedInfo);
                            rt.resolution = target.lastResolution;
                        } else {
                            rt.state = 2;
                            rt.routeLabel = "离线";
                            rt.rttMs = -1;
                            target.lastRouteLabel = "离线";
                            target.lastRtt = -1;
                        }
                        cfg.save(this);
                        renderDeviceList();
                    });
                });
            }
        }
    }

    private void updateProfileFromInfo(NnConfig.DeviceProfile dev, P2PRouteManager.RouteResult res, JSONObject info) {
        if (dev == null) return;
        dev.lastRouteLabel = res.label != null ? res.label : "";
        dev.lastRtt = res.rttMs;
        dev.lastSeen = System.currentTimeMillis();
        if (info != null) {
            String host = info.optString("hostname", "").trim();
            if (dev.name.isEmpty() || "我的电脑".equals(dev.name)) {
                if (!host.isEmpty()) dev.name = host;
            }
            dev.updateOsInfo(info.optString("os", ""), info.optString("platform_name", ""));
            JSONArray disps = info.optJSONArray("displays");
            if (disps != null && disps.length() > 0) {
                JSONObject d0 = disps.optJSONObject(0);
                if (d0 != null && d0.optInt("width", 0) > 0 && d0.optInt("height", 0) > 0) {
                    dev.lastResolution = d0.optInt("width") + "×" + d0.optInt("height");
                }
            }
        } else if (!res.osType.isEmpty() || !res.platformName.isEmpty()) {
            dev.updateOsInfo(res.osType, res.platformName);
        }
    }

    private void applyActiveOnlineUI(String deviceId, P2PRouteManager.RouteResult res, JSONObject info, byte[] preview) {
        NnConfig.DeviceProfile dev = cfg.getDeviceById(deviceId);
        DeviceRuntime rt = runtimeOf(deviceId);
        rt.state = 1;
        rt.route = res;
        rt.routeLabel = res.label != null ? res.label : "";
        rt.rttMs = res.rttMs;
        rt.info = info;

        if (dev != null) {
            updateProfileFromInfo(dev, res, info);
            rt.resolution = dev.lastResolution;
            cfg.syncActiveDeviceToLegacyFields();
            cfg.save(this);
        }

        setDot(detailStatusDot, getColor(R.color.nn_green_online));
        detailStatusBadge.setText("在线");

        String title = dev != null ? dev.displayName() : (info != null ? info.optString("hostname", "我的电脑") : "我的电脑");
        detailHostTitle.setText(title);
        mineHostBadge.setText(title);

        StringBuilder meta = new StringBuilder();
        if (dev != null && !dev.displayPlatform().isEmpty()) {
            meta.append(dev.displayPlatform()).append(" · ");
        }
        if (rt.resolution != null && !rt.resolution.isEmpty()) {
            meta.append(rt.resolution).append(" · ");
        }
        if (res.label != null && !res.label.isEmpty()) {
            meta.append(res.label).append(" · ");
        }
        meta.append(res.rttMs).append("ms");
        if (detailHostMeta != null) {
            detailHostMeta.setText(meta.toString());
            detailHostMeta.setVisibility(View.VISIBLE);
        }

        if (info != null) {
            JSONObject pv = info.optJSONObject("privacy");
            if (pv != null) privacyState = pv.optBoolean("enabled", false);
        }
        if (dev != null) {
            updateOsAdaptiveUi(dev.osType);
        }

        if (preview != null && preview.length > 0) {
            Bitmap bmp = BitmapFactory.decodeByteArray(preview, 0, preview.length);
            if (bmp != null && !isMostlyBlackBitmap(bmp)) {
                rt.previewBmp = bmp;
                detailPreviewIv.setImageBitmap(bmp);
            }
        }
        tvDiagLog.setText(res.diagSummary);
        renderDeviceList();
    }

    private void loadDirectory(String path) {
        ioExec.execute(() -> {
            try {
                JSONObject data = agent.listFiles(path);
                currentDir = data.optString("path", "");
                parentDir = data.optString("parent", "");
                JSONArray shortcuts = data.optJSONArray("shortcuts");
                JSONArray entries = data.optJSONArray("entries");
                List<JSONObject> list = new ArrayList<>();
                if (entries != null) {
                    for (int i = 0; i < entries.length(); i++) list.add(entries.getJSONObject(i));
                }
                ui.post(() -> {
                    if (isUiDead()) return;
                    filePathTv.setText(currentDir.isEmpty() ? "电脑共享目录" : currentDir);
                    if (shortcuts != null) buildFileShortcuts(shortcuts);
                    fileEntries.clear();
                    fileEntries.addAll(list);
                    fileAdapter.notifyDataSetChanged();
                });
            } catch (Exception e) {
                ui.post(() -> {
                    if (!isUiDead()) toast("读取目录失败");
                });
            }
        });
    }

    private void buildFileShortcuts(JSONArray shortcuts) {
        fileShortcutsRow.removeAllViews();
        int strokePx = Math.max(1, Ui.dp(this, 0.75f));
        for (int i = 0; i < shortcuts.length(); i++) {
            JSONObject sc = shortcuts.optJSONObject(i);
            if (sc == null) continue;
            TextView b = Ui.text(this, sc.optString("name"), 12.5f, getColor(R.color.nn_text_primary));
            b.setGravity(Gravity.CENTER);
            b.setClickable(true);
            b.setFocusable(true);
            b.setPadding(Ui.dp(this, 14), 0, Ui.dp(this, 14), 0);
            b.setBackground(Ui.rippleRound(0x1418181B, getColor(R.color.nn_light_card),
                    getColor(R.color.nn_light_line), strokePx, Ui.dpf(this, 99)));
            Ui.applyPressScale(b);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT, Ui.dp(this, 44));
            lp.rightMargin = Ui.dp(this, 8);
            b.setLayoutParams(lp);
            String targetPath = sc.optString("path");
            b.setOnClickListener(v -> loadDirectory(targetPath));
            fileShortcutsRow.addView(b);
        }
    }

    private void handlePickedFile(Uri uri) {
        if (uri == null) return;
        ioExec.execute(() -> {
            try (InputStream is = getContentResolver().openInputStream(uri)) {
                if (is == null) return;
                String name = uri.getLastPathSegment();
                if (name == null) name = "upload_" + System.currentTimeMillis();
                if (name.contains("/")) name = name.substring(name.lastIndexOf('/') + 1);
                agent.uploadFileStream(name, is);
                ui.post(() -> {
                    if (isUiDead()) return;
                    toast("文件已上传到电脑");
                    loadDirectory(currentDir);
                });
            } catch (Exception e) {
                ui.post(() -> {
                    if (!isUiDead()) toast("上传失败");
                });
            }
        });
    }

    private void downloadRemoteFile(String remotePath, String name) {
        ioExec.execute(() -> {
            try {
                String saved = DownloadHelper.saveToDownloads(this, name,
                        out -> agent.downloadFileTo(remotePath, out));
                ui.post(() -> {
                    if (!isUiDead()) toast("已保存到 " + saved);
                });
            } catch (Exception e) {
                ui.post(() -> {
                    if (!isUiDead()) toast("下载失败");
                });
            }
        });
    }

    private static String formatSize(long b) {
        if (b < 1024) return b + " B";
        if (b < 1048576) return String.format(Locale.US, "%.1f KB", b / 1024.0);
        if (b < 1073741824) return String.format(Locale.US, "%.1f MB", b / 1048576.0);
        return String.format(Locale.US, "%.2f GB", b / 1073741824.0);
    }

    private static boolean isMostlyBlackBitmap(Bitmap bmp) {
        int w = bmp.getWidth(), h = bmp.getHeight();
        if (w <= 0 || h <= 0) return true;
        long sum = 0;
        int samples = 0;
        for (int gy = 1; gy <= 4; gy++) {
            int py = Math.min(h - 1, (h * gy) / 5);
            for (int gx = 1; gx <= 4; gx++) {
                int px = Math.min(w - 1, (w * gx) / 5);
                int c = bmp.getPixel(px, py);
                sum += Color.red(c) + Color.green(c) + Color.blue(c);
                samples += 3;
            }
        }
        return (sum / (double) Math.max(1, samples)) <= 4.0;
    }

    private void toast(String s) {
        if (!isUiDead()) {
            Toast.makeText(this, s, Toast.LENGTH_SHORT).show();
        }
    }

    /** 在线状态点：圆形指示灯。 */
    private static void setDot(View dot, int color) {
        if (dot == null) return;
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.OVAL);
        g.setColor(color);
        dot.setBackground(g);
    }
}
