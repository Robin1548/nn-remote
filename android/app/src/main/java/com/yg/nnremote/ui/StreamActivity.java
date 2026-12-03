package com.yg.nnremote.ui;

import android.animation.ObjectAnimator;
import android.animation.ValueAnimator;
import android.app.Dialog;
import android.app.PictureInPictureParams;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;
import android.graphics.SurfaceTexture;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.util.Rational;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;
import android.view.WindowManager;
import android.view.animation.DecelerateInterpolator;
import android.view.animation.LinearInterpolator;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.OverScroller;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import com.limelight.binding.audio.AndroidAudioRenderer;
import com.limelight.binding.video.MediaCodecDecoderRenderer;
import com.limelight.binding.video.MediaCodecHelper;
import com.limelight.nvstream.NvConnection;
import com.limelight.nvstream.NvConnectionListener;
import com.limelight.nvstream.StreamConfiguration;
import com.limelight.nvstream.http.ComputerDetails;
import com.limelight.nvstream.http.NvApp;
import com.limelight.nvstream.http.NvHTTP;
import com.limelight.nvstream.input.MouseButtonPacket;
import com.limelight.nvstream.jni.MoonBridge;
import com.limelight.preferences.PreferenceConfiguration;
import com.yg.nnremote.R;
import com.yg.nnremote.core.DownloadHelper;
import com.yg.nnremote.core.HostAgentClient;
import com.yg.nnremote.core.NativeFrameStreamEngine;
import com.yg.nnremote.core.NnConfig;
import com.yg.nnremote.core.P2PRouteManager;
import com.yg.nnremote.core.PhysicalNetHelper;
import com.yg.nnremote.core.PrePairedCryptoProvider;
import com.yg.nnremote.ui.kit.NnControlCenterView;
import com.yg.nnremote.ui.kit.NnFloatBallView;
import com.yg.nnremote.ui.kit.NnRollerView;
import com.yg.nnremote.ui.kit.NnSheetDialog;
import com.yg.nnremote.ui.kit.NnThumbMouseView;
import com.yg.nnremote.ui.kit.NnToolbarView;
import com.yg.nnremote.ui.kit.Ui;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;

/**
 * nn远程 串流页。
 * 贴边 4 槽工具栏 + 悬浮球 + 控制中心 + 手势状态机 + 指针三键层 / 触控拇指鼠标。
 */
public class StreamActivity extends AppCompatActivity implements SurfaceHolder.Callback, NvConnectionListener {
    private static final String PREF = "nn_remote_prefs";
    private static final float MIN_SCALE = 0.8f, MAX_SCALE = 6.0f;
    private static final long TOOLBAR_AUTO_HIDE_MS = 5000L;
    private static final long FLING_MAX_MS = 250L;

    private NnConfig cfg;
    private final HostAgentClient agent = new HostAgentClient();
    private final NativeFrameStreamEngine frameEngine = new NativeFrameStreamEngine();
    private final ExecutorService bgExec = Executors.newCachedThreadPool();
    private final Handler ui = new Handler(Looper.getMainLooper());

    private String sunshineHost = "";
    private boolean sunshineReady = false;
    private boolean sunshineCallbackRegistered = false;
    private String agentBaseUrl = "";
    private String hostOsType = "";
    private volatile String activeEngine = "native"; // native | sunshine

    private final JSONArray displaysList = new JSONArray();
    private volatile int activeDisplayIndex = 0;
    private volatile int hostDispW = 2560, hostDispH = 1440;

    // ---- XML 视图 ----
    private FrameLayout streamRoot, streamViewportArea, videoStageContainer, gestureLayer, mouseCornerLayer;
    private View statusBarSpacer;
    private LinearLayout annotationBar, reconnectBanner;
    private ImageView reconnectIconIv;
    private TextView reconnectBannerTv, btnReconnectNow;
    private ObjectAnimator reconnectSpinAnim;
    private SurfaceView streamSurface;
    private TextureView h264TextureView;
    private Surface h264Surface;
    private InvisibleImeEditText globalImeBridge;
    private ImageView nativeFrameIv, pointerCursorIv;
    private TouchRippleOverlayView touchRippleLayer;
    private VirtualKeyOverlayView vkOverlayLayer;
    private NnKeyboardView keyboardDock;
    private ImageView btnCornerLeft, btnCornerRight, btnCornerMid;
    private NnRollerView rollerBarView;
    private TextView statsHudTv;

    // ---- 网络切换自愈与 HUD 状态 ----
    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;
    private volatile long lastNetHandle = -1L;
    private final AtomicBoolean reprobing = new AtomicBoolean(false);
    private boolean pausedInBackground = false;
    private boolean hudDetailed = false;
    private int lastHudFps = 0, lastHudRtt = 0, lastHudW = 0, lastHudH = 0;
    private String lastHudRouteHint = "";
    private boolean reconnectBannerShowing = false;
    private Dialog activeDialog;
    private View.OnLayoutChangeListener viewportLayoutListener, rootLayoutListener;
    private final Runnable hideRecoveredBannerTask = this::hideReconnectBanner;
    private final Runnable networkChangeDebounceTask = () -> {
        if (isFinishing() || isDestroyed()) return;
        if ("native".equals(activeEngine)) {
            frameEngine.triggerImmediateReconnect("网络切换");
            triggerRouteReprobe(1);
        }
    };

    // ---- 代码挂载的串流组件 ----
    private NnToolbarView toolbar;
    private NnControlCenterView cc;
    private NnFloatBallView ball;
    private NnThumbMouseView thumbMouse;
    private NnGestureEngine gesture;

    private NvConnection nvConn;
    private MediaCodecDecoderRenderer videoRenderer;
    private AndroidAudioRenderer audioRenderer;
    private volatile boolean sunshineConnected = false;

    // ---- 模式与状态 ----
    private String controlMode = "pointer_mode"; // pointer_mode | touch_mode | mode_vk | view_only
    private String lastInteractiveMode = "pointer_mode";
    private boolean audioEnabled = true;
    private boolean privacyOn = false;
    private boolean fullscreenWindow = false;
    private boolean inPip = false;
    private boolean isPortrait = true;
    private int screenW = 1080, screenH = 1920;
    private float dpiScale = 1f;
    private String lastStatsText = "连接中...";
    private long lastBackPressMs = 0L;
    private Runnable pendingUploadDone;

    // ---- 工具栏 / 悬浮球 ----
    private boolean toolbarShown = true;
    private boolean ballPlaced = false;
    private boolean thumbPlaced = false;
    private final Runnable autoHideTask = () -> {
        if (cc != null && cc.isShowing()) return; // 面板打开时不隐藏
        if (shouldHideToolbar()) setToolbarShown(false);
    };

    // ---- 画面与光标 ----
    private boolean cursorCentered = false;
    private float cursorX, cursorY;
    private float viewScale = 1.0f, preQuickZoomScale = 1.0f;
    private float panX = 0f, panY = 0f;
    private ValueAnimator zoomBounceAnim;
    private String currentCursorShape = "arrow";
    private final Map<String, Bitmap> cursorCache = new HashMap<>();
    private OverScroller cursorScroller;
    private boolean cursorFlinging = false;
    private long flingStartMs = 0L;
    private float lastFlingX = 0f, lastFlingY = 0f;
    private final Runnable cursorFlingRunner = new Runnable() {
        @Override
        public void run() {
            if (!cursorFlinging || cursorScroller == null) return;
            if (SystemClock.uptimeMillis() - flingStartMs > FLING_MAX_MS) {
                stopCursorFling();
                return;
            }
            if (cursorScroller.computeScrollOffset()) {
                float cx = cursorScroller.getCurrX();
                float cy = cursorScroller.getCurrY();
                float dx = cx - lastFlingX;
                float dy = cy - lastFlingY;
                lastFlingX = cx;
                lastFlingY = cy;
                if (dx != 0f || dy != 0f) moveCursorByDelta(dx, dy);
                if (gestureLayer != null) gestureLayer.postOnAnimation(this);
            } else {
                cursorFlinging = false;
            }
        }
    };

    // ---- 输入法与防遮挡 ----
    private int lastImeHeightPx = 0;
    private int lastNavBarHeightPx = 0;
    private boolean systemImeVisible = false;
    private float keyboardShiftY = 0f;
    private ValueAnimator kbShiftAnim;
    private float imeFocusNy = 0.5f;
    private float imeFocusNh = 0.06f;
    private float lastTapNormY = 0.5f;
    private long lastImeAutoOpenMs = 0L;
    private long lastImeUserTapMs = 0L;
    private long lastPcClickMs = 0L;
    private ViewTreeObserver.OnGlobalLayoutListener imeGlobalLayoutListener;

    private final ActivityResultLauncher<String[]> ccFilePicker =
            registerForActivityResult(new ActivityResultContracts.OpenDocument(), this::handleStreamFilePicked);

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        PhysicalNetHelper.init(this);

        cfg = NnConfig.load(this);
        sunshineHost = strExtra("sunshine_host", "");
        sunshineReady = getIntent().getBooleanExtra("sunshine_ready", false);
        agentBaseUrl = strExtra("agent_base_url", cfg.relayUrl);
        hostOsType = strExtra("host_os", cfg.hostOsType);
        isPortrait = getIntent().getBooleanExtra("start_portrait", true);
        boolean startViewOnly = getIntent().getBooleanExtra("view_only", false);

        setRequestedOrientation(isPortrait
                ? ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
                : ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);

        setContentView(R.layout.activity_stream);
        applySystemUiForOrientation();

        agent.configureBaseUrl(agentBaseUrl, cfg.agentToken);

        String dJson = getIntent().getStringExtra("displays_json");
        if (dJson != null && !dJson.isEmpty()) {
            try {
                JSONArray arr = new JSONArray(dJson);
                for (int i = 0; i < arr.length(); i++) displaysList.put(arr.get(i));
                updateActiveHostDimens();
            } catch (Exception ignored) {}
        }

        DisplayMetrics dm = getResources().getDisplayMetrics();
        screenW = dm.widthPixels;
        screenH = dm.heightPixels;
        dpiScale = dm.density;

        String defMode = cfg.defaultControlMode != null ? cfg.defaultControlMode : "pointer_mode";
        if (!"touch_mode".equals(defMode) && !"pointer_mode".equals(defMode)) defMode = "pointer_mode";
        lastInteractiveMode = defMode;
        controlMode = startViewOnly ? "view_only" : defMode;

        bindViews();
        cursorScroller = new OverScroller(this);
        buildUuChrome();
        setupImeInsetsAndAvoidance();
        viewportLayoutListener = (v, l, t, r, b, ol, ot, or, ob) -> {
            int nw = r - l, nh = b - t;
            if (nw <= 0 || nh <= 0) return;
            boolean changed = nw != screenW || nh != screenH;
            screenW = nw;
            screenH = nh;
            if (!cursorCentered || cursorX <= 0 || cursorY <= 0 || cursorX > nw || cursorY > nh) {
                cursorCentered = true;
                cursorX = nw / 2f;
                cursorY = nh / 2f;
            }
            if (thumbMouse != null) {
                if (!thumbPlaced || changed) {
                    thumbPlaced = true;
                    thumbMouse.placeDefault(nw, nh, isPortrait);
                } else {
                    thumbMouse.setBounds(nw, nh);
                }
            }
            layoutH264TextureView();
            applySurfaceTransform(0f, 0f);
            clampCursor();
        };
        streamViewportArea.addOnLayoutChangeListener(viewportLayoutListener);
        rootLayoutListener = (v, l, t, r, b, ol, ot, or, ob) -> {
            if ((r - l) != (or - ol) || (b - t) != (ob - ot) || !ballPlaced) {
                v.post(this::placeBall);
            }
        };
        streamRoot.addOnLayoutChangeListener(rootLayoutListener);

        loadCursorShape("arrow");
        setupCornerMouseAndRoller();
        setupKeyboardDock();
        setupVirtualKeyLayer();
        setupGestureEngine();
        applyOrientationUI();
        applyControlMode(controlMode);

        getOnBackPressedDispatcher().addCallback(this, new androidx.activity.OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (cc != null && cc.onBack()) return;
                if (keyboardDock != null && keyboardDock.getVisibility() == View.VISIBLE) {
                    keyboardDock.hide();
                    return;
                }
                if (touchRippleLayer != null && touchRippleLayer.isAnnotationMode()) {
                    setAnnotationEnabled(false);
                    return;
                }
                if (vkOverlayLayer != null && vkOverlayLayer.isEditMode()) {
                    vkOverlayLayer.setEditMode(false);
                    return;
                }
                long now = SystemClock.uptimeMillis();
                if (now - lastBackPressMs < 2000L) {
                    finishGracefully(false);
                } else {
                    lastBackPressMs = now;
                    toast("再按一次退出远控");
                }
            }
        });

        // 先起零黑屏原生流并注册网络切网自愈监听
        activeEngine = "native";
        registerNetworkWatch();
        startNativeFrameEngine();

        boolean canTrySunshine = !"webrtc".equals(cfg.preferredEngine)
                && sunshineReady
                && sunshineHost != null && !sunshineHost.isEmpty()
                && !"127.0.0.1".equals(sunshineHost);
        if (canTrySunshine) {
            streamSurface.getHolder().addCallback(this);
            sunshineCallbackRegistered = true;
        }

        if (cfg.autoAdaptPhone) adaptPhoneScreen(false);
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (pausedInBackground) {
            pausedInBackground = false;
            frameEngine.setPaused(false);
            if ("native".equals(activeEngine)) {
                frameEngine.requestKeyframe();
            }
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!inPip && !isChangingConfigurations()) {
            stopCursorFling();
            ui.removeCallbacks(autoHideTask);
            if (gesture != null) gesture.cancelAll();
            if (keyboardDock != null) keyboardDock.releaseForLifecycle();
            pausedInBackground = true;
            frameEngine.setPaused(true);
        }
    }

    @Override
    public void onConfigurationChanged(@NonNull Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        isPortrait = newConfig.orientation == Configuration.ORIENTATION_PORTRAIT;
        thumbPlaced = false;
        applySystemUiForOrientation();
        applyOrientationUI();
        applyControlMode(controlMode);
    }

    private String strExtra(String key, String def) {
        String s = getIntent().getStringExtra(key);
        return s == null ? def : s;
    }

    private void updateActiveHostDimens() {
        JSONObject d = displaysList.optJSONObject(activeDisplayIndex);
        if (d != null) {
            hostDispW = Math.max(640, d.optInt("width", 2560));
            hostDispH = Math.max(480, d.optInt("height", 1440));
        }
    }

    private void applySystemUiForOrientation() {
        View decor = getWindow().getDecorView();
        if (isPortrait && !fullscreenWindow) {
            decor.setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        } else {
            decor.setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
    }

    private int getStatusBarHeightPx() {
        int resId = getResources().getIdentifier("status_bar_height", "dimen", "android");
        if (resId > 0) return getResources().getDimensionPixelSize(resId);
        return Math.round(28 * dpiScale);
    }

    private int dp(float v) {
        return Math.round(v * dpiScale);
    }

    private void bindViews() {
        streamRoot = findViewById(R.id.streamRoot);
        globalImeBridge = findViewById(R.id.globalImeBridge);
        statusBarSpacer = findViewById(R.id.statusBarSpacer);
        streamViewportArea = findViewById(R.id.streamViewportArea);
        videoStageContainer = findViewById(R.id.videoStageContainer);
        streamSurface = findViewById(R.id.streamSurface);
        h264TextureView = findViewById(R.id.h264TextureView);
        nativeFrameIv = findViewById(R.id.nativeFrameIv);

        if (h264TextureView != null) {
            h264TextureView.setOpaque(true);
            h264TextureView.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
                @Override
                public void onSurfaceTextureAvailable(@NonNull SurfaceTexture st, int width, int height) {
                    if (h264Surface != null) {
                        try { h264Surface.release(); } catch (Exception ignored) {}
                    }
                    h264Surface = new Surface(st);
                    frameEngine.attachH264Surface(h264Surface);
                    layoutH264TextureView();
                }

                @Override
                public void onSurfaceTextureSizeChanged(@NonNull SurfaceTexture st, int width, int height) {
                    layoutH264TextureView();
                }

                @Override
                public boolean onSurfaceTextureDestroyed(@NonNull SurfaceTexture st) {
                    frameEngine.detachH264Surface();
                    if (h264Surface != null) {
                        try { h264Surface.release(); } catch (Exception ignored) {}
                        h264Surface = null;
                    }
                    return true;
                }

                @Override
                public void onSurfaceTextureUpdated(@NonNull SurfaceTexture st) {}
            });
            if (h264TextureView.isAvailable() && h264TextureView.getSurfaceTexture() != null) {
                h264Surface = new Surface(h264TextureView.getSurfaceTexture());
                frameEngine.attachH264Surface(h264Surface);
            }
        }
        touchRippleLayer = findViewById(R.id.touchRippleLayer);
        gestureLayer = findViewById(R.id.gestureLayer);
        pointerCursorIv = findViewById(R.id.pointerCursorIv);
        reconnectBanner = findViewById(R.id.reconnectBanner);
        reconnectIconIv = findViewById(R.id.reconnectIconIv);
        reconnectBannerTv = findViewById(R.id.reconnectBannerTv);
        btnReconnectNow = findViewById(R.id.btnReconnectNow);
        if (btnReconnectNow != null) {
            btnReconnectNow.setOnClickListener(v -> {
                frameEngine.triggerImmediateReconnect("手动重试");
                triggerRouteReprobe(1);
            });
        }
        statsHudTv = findViewById(R.id.statsHudTv);
        statsHudTv.setFontFeatureSettings("tnum"); // 等宽数字：FPS/ms 跳动时文字不抖
        statsHudTv.setOnClickListener(v -> {
            hudDetailed = !hudDetailed;
            renderNativeHud();
            haptic(v);
        });
        mouseCornerLayer = findViewById(R.id.mouseCornerLayer);
        btnCornerLeft = findViewById(R.id.btnCornerLeft);
        btnCornerRight = findViewById(R.id.btnCornerRight);
        btnCornerMid = findViewById(R.id.btnCornerMid);
        rollerBarView = findViewById(R.id.rollerBarView);
        vkOverlayLayer = findViewById(R.id.vkOverlayLayer);
        annotationBar = findViewById(R.id.annotationBar);
        keyboardDock = findViewById(R.id.keyboardDock);

        statsHudTv.setVisibility(cfg.showHud ? View.VISIBLE : View.GONE);
        findViewById(R.id.btnAnnClear).setOnClickListener(v -> touchRippleLayer.clearAnnotations());
        findViewById(R.id.btnAnnExit).setOnClickListener(v -> setAnnotationEnabled(false));
    }

    // ====== 1. 外壳：贴边工具栏 / 控制中心 / 悬浮球 / 拇指鼠标 ======
    private void buildUuChrome() {
        // 拇指鼠标挂在画面区（坐标系与光标一致）
        thumbMouse = new NnThumbMouseView(this);
        thumbMouse.setVisibility(View.GONE);
        streamViewportArea.addView(thumbMouse, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        thumbMouse.setHost(new NnThumbMouseView.Host() {
            @Override public void moveCursorTo(float x, float y) {
                cursorX = x;
                cursorY = y;
                clampCursor();
                syncCursorToHost();
            }
            @Override public void button(String btn, boolean down, float x, float y) {
                cursorX = x;
                cursorY = y;
                clampCursor();
                float[] n = screenToNormalized(cursorX, cursorY);
                lastTapNormY = n[1];
                sendAtomicMouse(down ? "down_abs" : "up_abs", n[0], n[1], btn, packetOf(btn));
                if (down) haptic(thumbMouse);
            }
            @Override public void wheel(int dx, int dy) { sendWheel(dx, dy); }
            @Override public void panBy(float dx, float dy) { applySurfaceTransform(dx, dy); }
            @Override public float[] contentRect() { return getVideoScreenRect(); }
            @Override public void onExpandedChanged(boolean expanded) { updateCursorVisibility(); }
        });

        // 控制中心（全屏透明点击层，点外部关闭）
        cc = new NnControlCenterView(this);
        cc.setVisibility(View.GONE);
        streamRoot.addView(cc, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        cc.setHost(new CcHost());

        // 贴边工具栏（在控制中心之上，"操作"可再次点击收起面板）
        toolbar = new NnToolbarView(this);
        streamRoot.addView(toolbar);
        toolbar.applyOrientation(isPortrait);
        toolbar.setListener(this::onToolbarItem);

        // 悬浮球
        ball = new NnFloatBallView(this);
        ball.setVisibility(View.INVISIBLE);
        streamRoot.addView(ball);
        SharedPreferences sp = getSharedPreferences(PREF, MODE_PRIVATE);
        int edge = sp.getInt("ball_edge", 0);
        if (edge != 0) ball.setSavedPosition(sp.getFloat("ball_rx", 1f), sp.getFloat("ball_ry", 0.3f), edge);
        ball.setListener(new NnFloatBallView.Listener() {
            @Override public void onBallClick() {
                setToolbarShown(true);
                cc.show();
            }
            @Override public void onBallMoved(float rx, float ry, int e) {
                getSharedPreferences(PREF, MODE_PRIVATE).edit()
                        .putFloat("ball_rx", rx).putFloat("ball_ry", ry).putInt("ball_edge", e).apply();
            }
        });
    }

    private void onToolbarItem(String key) {
        bumpAutoHide();
        switch (key) {
            case NnToolbarView.CONTROL:
                cc.toggle();
                break;
            case NnToolbarView.KEYBOARD:
                cc.hideImmediately();
                toolbar.setItemSelected(NnToolbarView.CONTROL, false);
                lastImeUserTapMs = System.currentTimeMillis();
                imeFocusNy = lastTapNormY;
                keyboardDock.toggle();
                break;
            case NnToolbarView.DESKTOP:
                cc.hide();
                sendSystemShortcutUnified("win_d");
                break;
            case NnToolbarView.WINDOWS:
                cc.hide();
                sendSystemShortcutUnified("show_windows");
                break;
            case NnToolbarView.ANNOTATION:
                cc.hide();
                setAnnotationEnabled(!touchRippleLayer.isAnnotationMode());
                break;
            case NnToolbarView.AUDIO:
                toggleAudioState();
                break;
            default:
                break;
        }
    }

    /** "自动隐藏工具栏"：1 按键映射启用时隐藏 / 2 全局隐藏 / 0 不隐藏。 */
    private boolean shouldHideToolbar() {
        int o = cfg.autoHideToolbarMode;
        return o == 2 || (o == 1 && "mode_vk".equals(controlMode));
    }

    private boolean isKeyboardDockOpen() {
        return keyboardDock != null && keyboardDock.getVisibility() == View.VISIBLE;
    }

    private void setToolbarShown(boolean show) {
        if (toolbar == null || ball == null) return;
        toolbarShown = show;
        if (inPip) {
            toolbar.setVisibility(View.INVISIBLE);
            ball.setVisibility(View.INVISIBLE);
            return;
        }
        toolbar.setVisibility(show ? View.VISIBLE : View.INVISIBLE);
        ball.setVisibility(show ? View.INVISIBLE : View.VISIBLE);
        if (!show) ball.wake();
        ui.removeCallbacks(autoHideTask);
        if (show && shouldHideToolbar()) ui.postDelayed(autoHideTask, TOOLBAR_AUTO_HIDE_MS);
    }

    private void bumpAutoHide() {
        ui.removeCallbacks(autoHideTask);
        if (toolbarShown && shouldHideToolbar()) ui.postDelayed(autoHideTask, TOOLBAR_AUTO_HIDE_MS);
    }

    private void updateToolbarPolicy() {
        if (toolbar == null) return;
        if (isKeyboardDockOpen()) {
            // 键盘面板占据底部（自带关闭按钮）：工具栏与悬浮球都让位，避免被面板盖住或误触
            ui.removeCallbacks(autoHideTask);
            toolbarShown = false;
            toolbar.setVisibility(View.INVISIBLE);
            ball.setVisibility(View.INVISIBLE);
            return;
        }
        if (cc != null && cc.isShowing()) {
            setToolbarShown(true);
            return;
        }
        setToolbarShown(!shouldHideToolbar());
    }

    private void placeBall() {
        if (ball == null || toolbar == null || streamRoot.getWidth() <= 0) return;
        ballPlaced = true;
        float defX, defY;
        if (NnToolbarView.isTablet(this)) {
            defX = streamRoot.getWidth() - dp(40) - dp(6);
            defY = dp(6);
        } else {
            float[] p = toolbar.firstItemIconPos(streamRoot);
            defX = p[0] - dp(8);
            defY = p[1] - dp(8);
        }
        ball.restorePosition(defX, defY);
    }

    private void applyOrientationUI() {
        if (statusBarSpacer != null) {
            LinearLayout.LayoutParams slp = (LinearLayout.LayoutParams) statusBarSpacer.getLayoutParams();
            slp.height = (isPortrait && !fullscreenWindow) ? getStatusBarHeightPx() : 0;
            statusBarSpacer.setLayoutParams(slp);
        }
        // 底栏在手势导航下贴屏幕底（压在手势条上）；只有三键导航栏(>30dp)才让出高度
        int nav = (isPortrait && lastNavBarHeightPx > dp(30)) ? lastNavBarHeightPx : 0;
        layoutCornerLayer();
        if (toolbar != null) {
            toolbar.setNavInset(nav);
            toolbar.applyOrientation(isPortrait);
        }
        if (cc != null && toolbar != null) {
            cc.applyLayout(isPortrait,
                    isPortrait ? toolbar.barHeightPx() + nav : 0,
                    isPortrait ? 0 : toolbar.barWidthPx());
        }
        if (mouseCornerLayer != null && toolbar != null) {
            // 三键层避开贴边工具栏：竖屏让出导航栏，横屏让出右侧工具栏
            mouseCornerLayer.setPadding(0, 0, isPortrait ? 0 : toolbar.barWidthPx(), nav);
        }
        if (statsHudTv != null && toolbar != null) {
            // HUD 右上角：横屏时避开右侧贴边工具栏
            FrameLayout.LayoutParams hlp = (FrameLayout.LayoutParams) statsHudTv.getLayoutParams();
            hlp.setMarginEnd(dp(12) + (isPortrait ? 0 : toolbar.barWidthPx()));
            statsHudTv.setLayoutParams(hlp);
        }
        updateReconnectBannerMargin();
        if (keyboardDock != null) {
            FrameLayout.LayoutParams klp = (FrameLayout.LayoutParams) keyboardDock.getLayoutParams();
            int target = systemImeVisible ? lastImeHeightPx : (isPortrait ? lastNavBarHeightPx : 0);
            if (klp.bottomMargin != target) {
                klp.bottomMargin = target;
                keyboardDock.setLayoutParams(klp);
            }
        }
        ballPlaced = false;
        if (streamRoot != null) streamRoot.post(this::placeBall);
        updateToolbarPolicy();
    }

    // ====== 0. 软键盘高度监测与防遮挡画面上移 ======
    private void setupImeInsetsAndAvoidance() {
        if (streamRoot == null) return;
        ViewCompat.setOnApplyWindowInsetsListener(streamRoot, (v, insets) -> {
            Insets ime = insets.getInsets(WindowInsetsCompat.Type.ime());
            Insets nav = insets.getInsets(WindowInsetsCompat.Type.navigationBars());
            if (nav.bottom != lastNavBarHeightPx) {
                lastNavBarHeightPx = Math.max(0, nav.bottom);
                applyOrientationUI();
            }
            boolean imeVis = insets.isVisible(WindowInsetsCompat.Type.ime()) && ime.bottom > nav.bottom;
            handleImeInsetsUpdated(imeVis ? ime.bottom : 0, imeVis);
            return WindowInsetsCompat.CONSUMED;
        });
        ViewCompat.requestApplyInsets(streamRoot);

        // 兜底：部分 ROM 全屏模式下不回调 ime insets
        View decor = getWindow().getDecorView();
        imeGlobalLayoutListener = () -> {
            if (streamRoot == null) return;
            Rect r = new Rect();
            decor.getWindowVisibleDisplayFrame(r);
            int decorH = decor.getHeight();
            if (decorH <= 0) return;
            int diff = decorH - r.bottom;
            int thresh = Math.round(140 * dpiScale);
            if (diff > thresh && !systemImeVisible) {
                handleImeInsetsUpdated(diff, true);
            } else if (diff <= Math.max(lastNavBarHeightPx + Math.round(48 * dpiScale), Math.round(100 * dpiScale))
                    && systemImeVisible && lastImeHeightPx > 0) {
                WindowInsetsCompat rootInsets = ViewCompat.getRootWindowInsets(streamRoot);
                boolean insetsStillVis = rootInsets != null && rootInsets.isVisible(WindowInsetsCompat.Type.ime());
                if (!insetsStillVis) handleImeInsetsUpdated(0, false);
            }
        };
        decor.getViewTreeObserver().addOnGlobalLayoutListener(imeGlobalLayoutListener);
    }

    private void handleImeInsetsUpdated(int imeHeightPx, boolean visible) {
        boolean wasVisible = systemImeVisible;
        systemImeVisible = visible;
        lastImeHeightPx = visible ? Math.max(0, imeHeightPx) : 0;

        if (keyboardDock != null) {
            FrameLayout.LayoutParams klp = (FrameLayout.LayoutParams) keyboardDock.getLayoutParams();
            int targetBottom = visible ? lastImeHeightPx : (isPortrait ? lastNavBarHeightPx : 0);
            if (klp.bottomMargin != targetBottom) {
                klp.bottomMargin = targetBottom;
                keyboardDock.setLayoutParams(klp);
            }
        }

        if (!visible && wasVisible) {
            // 只有"真正弹出过、并且离上次自动/手动弹出已超过宽限期"才视为用户主动收起
            long now = System.currentTimeMillis();
            if (keyboardDock != null && keyboardDock.isImeTabActive()
                    && (now - lastImeAutoOpenMs) > 1500L && (now - lastImeUserTapMs) > 1500L) {
                keyboardDock.onSystemImeHiddenByUser();
            }
        }
        updateKeyboardViewportShift(true);
    }

    private void updateKeyboardViewportShift(boolean animate) {
        boolean kbVisible = isKeyboardDockOpen();
        if (!kbVisible && !systemImeVisible) {
            animateKeyboardShiftTo(0f, animate);
            return;
        }
        int dockH = 0;
        if (kbVisible) {
            dockH = keyboardDock.getHeight();
            if (dockH <= 0) {
                dockH = keyboardDock.isImeTabActive() ? Math.round(86 * dpiScale) : Math.round(230 * dpiScale);
            }
        }
        int bottomOccupied = (systemImeVisible ? lastImeHeightPx : (isPortrait ? lastNavBarHeightPx : 0)) + dockH;
        int stageH = (streamViewportArea != null && streamViewportArea.getHeight() > 0)
                ? streamViewportArea.getHeight() : screenH;
        if (stageH <= 0) return;

        float safeBottom = stageH - bottomOccupied - 14f * dpiScale;
        float[] rawRect = getVideoScreenRectRaw();
        float rawTop = rawRect[1];
        float rawBottom = rawRect[3];
        float rawH = Math.max(1f, rawBottom - rawTop);
        float focusNy = clamp(imeFocusNy, 0.02f, 0.98f);
        float focusBottomY = rawTop + (focusNy + Math.max(0.03f, imeFocusNh * 0.6f)) * rawH;

        float targetShift = 0f;
        if (isPortrait && viewScale <= 1.05f) {
            float liftWhole = safeBottom - rawBottom;
            if (liftWhole < 0f) {
                float keepTopLimit = 8f * dpiScale - rawTop;
                float liftFocus = safeBottom - focusBottomY - 18f * dpiScale;
                if (liftWhole >= keepTopLimit) {
                    targetShift = liftWhole;
                } else {
                    targetShift = Math.min(keepTopLimit, Math.min(0f, liftFocus));
                }
            }
        } else {
            if (focusBottomY > safeBottom - 16f * dpiScale) {
                targetShift = (safeBottom - 16f * dpiScale) - focusBottomY;
                float maxUp = -(stageH * 0.78f);
                if (targetShift < maxUp) targetShift = maxUp;
            }
        }
        if (targetShift > 0f) targetShift = 0f;
        animateKeyboardShiftTo(targetShift, animate);
    }

    private void animateKeyboardShiftTo(float targetShift, boolean animate) {
        if (Math.abs(targetShift - keyboardShiftY) < 1f) {
            keyboardShiftY = targetShift;
            applySurfaceTransform(0f, 0f);
            clampCursor();
            return;
        }
        if (kbShiftAnim != null) {
            kbShiftAnim.cancel();
            kbShiftAnim = null;
        }
        if (!animate) {
            keyboardShiftY = targetShift;
            applySurfaceTransform(0f, 0f);
            clampCursor();
            return;
        }
        final float start = keyboardShiftY;
        kbShiftAnim = ValueAnimator.ofFloat(start, targetShift);
        kbShiftAnim.setDuration(190L);
        kbShiftAnim.setInterpolator(new DecelerateInterpolator());
        kbShiftAnim.addUpdateListener(a -> {
            keyboardShiftY = (float) a.getAnimatedValue();
            applySurfaceTransform(0f, 0f);
            clampCursor();
        });
        kbShiftAnim.start();
    }

    /** 键盘（系统输入法 / 键盘面板）顶边在画面区坐标系中的 y；没有键盘时返回 -1。 */
    private float keyboardTopInViewport() {
        if (streamViewportArea == null) return -1f;
        int[] vp = new int[2];
        streamViewportArea.getLocationInWindow(vp);
        if (isKeyboardDockOpen() && keyboardDock.getHeight() > 0) {
            int[] k = new int[2];
            keyboardDock.getLocationInWindow(k);
            return k[1] - vp[1];
        }
        if (systemImeVisible && streamRoot.getHeight() > 0) {
            return streamRoot.getHeight() - lastImeHeightPx - vp[1];
        }
        return -1f;
    }

    private boolean isAnyKeyboardOpen() {
        return systemImeVisible || isKeyboardDockOpen();
    }

    private void stopCursorFling() {
        cursorFlinging = false;
        if (gestureLayer != null) gestureLayer.removeCallbacks(cursorFlingRunner);
        if (cursorScroller != null && !cursorScroller.isFinished()) {
            cursorScroller.forceFinished(true);
        }
    }

    /** 抬手惯性最长 250ms、增益 1.0，边界由逐帧移动自己夹取。 */
    private void startCursorFling(float vx, float vy) {
        if (cursorScroller == null || gestureLayer == null) return;
        stopCursorFling();
        lastFlingX = 0f;
        lastFlingY = 0f;
        cursorScroller.fling(0, 0, Math.round(vx), Math.round(vy),
                Integer.MIN_VALUE / 2, Integer.MAX_VALUE / 2, Integer.MIN_VALUE / 2, Integer.MAX_VALUE / 2);
        if (!cursorScroller.isFinished()) {
            cursorFlinging = true;
            flingStartMs = SystemClock.uptimeMillis();
            gestureLayer.postOnAnimation(cursorFlingRunner);
        }
    }

    private void setAnnotationEnabled(boolean enabled) {
        touchRippleLayer.setAnnotationMode(enabled);
        annotationBar.setVisibility(enabled ? View.VISIBLE : View.GONE);
        if (toolbar != null) toolbar.setItemSelected(NnToolbarView.ANNOTATION, enabled);
        if (enabled) toast("画笔批注已开启");
    }

    private void loadCursorShape(String shape) {
        if (shape == null || shape.isEmpty()) shape = "arrow";
        if (shape.equals(currentCursorShape) && cursorCache.containsKey(shape)) return;
        currentCursorShape = shape;
        Bitmap cached = cursorCache.get(shape);
        if (cached == null) {
            try (InputStream is = getAssets().open("cursors/ic_cursor_" + shape + ".webp")) {
                cached = BitmapFactory.decodeStream(is);
            } catch (Exception ignored) {}
            if (cached == null && !"arrow".equals(shape)) {
                try (InputStream is = getAssets().open("cursors/ic_cursor_arrow.webp")) {
                    cached = BitmapFactory.decodeStream(is);
                } catch (Exception ignored) {}
            }
            if (cached != null) cursorCache.put(shape, cached);
        }
        if (cached != null) pointerCursorIv.setImageBitmap(cached);
    }

    private void toggleAudioState() {
        audioEnabled = !audioEnabled;
        if (audioRenderer != null) audioRenderer.setMuted(!audioEnabled);
        toast(audioEnabled ? "声音已开启" : "已静音");
    }

    // ====== 2. 指针模式三键层（布局 dk）：左/右/中键 + 滚轮条 ======
    private void setupCornerMouseAndRoller() {
        bindCornerButton(btnCornerLeft, "left");
        bindCornerButton(btnCornerRight, "right");
        bindCornerButton(btnCornerMid, "middle");
        rollerBarView.setListener(delta -> sendWheel(0, delta));
        bindRollerDrag(rollerBarView);
    }

    /**
     * 按下即发鼠标键按下；按住超过长按时长(≈400ms)后控件进入 selected，
     * 此后手指移动超过 touchSlop 就“捕获”该控件拖动换位（同时先抬起鼠标键）；
     * 拖动范围限制在三键层内。未进入 selected 时移动手指不会拖动，保持按住（可配合指针拖拽选择）。
     */
    private void bindCornerButton(ImageView iv, String btn) {
        final int slop = android.view.ViewConfiguration.get(this).getScaledTouchSlop();
        final long lp = android.view.ViewConfiguration.getLongPressTimeout();
        final float[] st = new float[4]; // downRawX, downRawY, startTx, startTy
        final boolean[] state = new boolean[2]; // [0]=dragging, [1]=buttonDown
        final Runnable select = () -> { if (iv.isPressed()) { iv.setSelected(true); haptic(iv); } };
        iv.setOnTouchListener((v, ev) -> {
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN: {
                    st[0] = ev.getRawX(); st[1] = ev.getRawY();
                    st[2] = v.getTranslationX(); st[3] = v.getTranslationY();
                    state[0] = false; state[1] = true;
                    float[] n = screenToNormalized(cursorX, cursorY);
                    lastTapNormY = n[1];
                    sendAtomicMouse("down_abs", n[0], n[1], btn, packetOf(btn));
                    v.setPressed(true);
                    haptic(v);
                    v.removeCallbacks(select);
                    v.postDelayed(select, lp);
                    return true;
                }
                case MotionEvent.ACTION_MOVE: {
                    float dx = ev.getRawX() - st[0], dy = ev.getRawY() - st[1];
                    if (!state[0] && v.isSelected() && Math.hypot(dx, dy) > slop) {
                        state[0] = true;
                        if (state[1]) {
                            state[1] = false;
                            float[] n = screenToNormalized(cursorX, cursorY);
                            sendAtomicMouse("up_abs", n[0], n[1], btn, packetOf(btn));
                        }
                        v.setPressed(false);
                    }
                    if (state[0]) dragWithinLayer(v, st[2] + dx, st[3] + dy);
                    return true;
                }
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL: {
                    v.removeCallbacks(select);
                    if (state[1]) {
                        state[1] = false;
                        float[] n = screenToNormalized(cursorX, cursorY);
                        sendAtomicMouse("up_abs", n[0], n[1], btn, packetOf(btn));
                    }
                    state[0] = false;
                    v.setPressed(false);
                    v.setSelected(false);
                    return true;
                }
                default:
                    return true;
            }
        });
    }

    /** 滚轮条：静止按住超过长按时长后进入 selected，可拖动换位；否则交给 NnRollerView 自身滚动。 */
    private void bindRollerDrag(NnRollerView rv) {
        final int slop = android.view.ViewConfiguration.get(this).getScaledTouchSlop();
        final long lp = android.view.ViewConfiguration.getLongPressTimeout();
        final float[] st = new float[4];
        final boolean[] dragging = new boolean[1];
        final Runnable select = () -> { rv.setSelected(true); haptic(rv); };
        rv.setOnTouchListener((v, ev) -> {
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    st[0] = ev.getRawX(); st[1] = ev.getRawY();
                    st[2] = v.getTranslationX(); st[3] = v.getTranslationY();
                    dragging[0] = false;
                    v.removeCallbacks(select);
                    v.postDelayed(select, lp);
                    return false; // 交给 onTouchEvent 处理滚动
                case MotionEvent.ACTION_MOVE: {
                    float dx = ev.getRawX() - st[0], dy = ev.getRawY() - st[1];
                    if (dragging[0]) { dragWithinLayer(v, st[2] + dx, st[3] + dy); return true; }
                    if (v.isSelected() && Math.hypot(dx, dy) > slop) {
                        dragging[0] = true;
                        MotionEvent c = MotionEvent.obtain(ev);
                        c.setAction(MotionEvent.ACTION_CANCEL);
                        rv.onTouchEvent(c); // 滑块回中、停止滚动
                        c.recycle();
                        dragWithinLayer(v, st[2] + dx, st[3] + dy);
                        return true;
                    }
                    if (!v.isSelected() && Math.hypot(dx, dy) > slop) v.removeCallbacks(select); // 已在滚动，不再进入拖动
                    return false;
                }
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    v.removeCallbacks(select);
                    v.setSelected(false);
                    if (dragging[0]) { dragging[0] = false; return true; }
                    return false;
                default:
                    return dragging[0];
            }
        });
    }

    /** 拖动换位：按 translation 移动并夹在三键层内（0..宽/高 - 控件尺寸）。 */
    private void dragWithinLayer(View v, float tx, float ty) {
        float ddx = clampTranslate(v, tx, ty);
        float ddy = lastClampDy;
        // 中键约束在滚轮左侧：拖滚轮时中键按同样位移跟随（同样夹在层内）
        if (v == rollerBarView && btnCornerMid != null && (ddx != 0f || ddy != 0f)) {
            clampTranslate(btnCornerMid, btnCornerMid.getTranslationX() + ddx, btnCornerMid.getTranslationY() + ddy);
        }
    }

    private float lastClampDy;

    /** 设置夹紧后的 translation，返回实际 X 位移（Y 位移存 lastClampDy）。 */
    private float clampTranslate(View v, float tx, float ty) {
        View layer = mouseCornerLayer;
        float minTx = -v.getLeft(), maxTx = layer.getWidth() - v.getWidth() - v.getLeft();
        float minTy = -v.getTop(), maxTy = layer.getHeight() - v.getHeight() - v.getTop();
        float nx = Math.max(minTx, Math.min(maxTx, tx));
        float ny = Math.max(minTy, Math.min(maxTy, ty));
        float dx = nx - v.getTranslationX(), dy = ny - v.getTranslationY();
        v.setTranslationX(nx);
        v.setTranslationY(ny);
        lastClampDy = dy;
        return dx;
    }

    /** 三键层横竖屏布局：横屏时滚轮条垂直居中，左右键仍距底 80dp。 */
    private void layoutCornerLayer() {
        if (rollerBarView == null || btnCornerMid == null) return;
        FrameLayout.LayoutParams r = (FrameLayout.LayoutParams) rollerBarView.getLayoutParams();
        FrameLayout.LayoutParams m = (FrameLayout.LayoutParams) btnCornerMid.getLayoutParams();
        if (isPortrait) {
            r.gravity = android.view.Gravity.BOTTOM | android.view.Gravity.END;
            r.bottomMargin = dp(200);
            m.gravity = android.view.Gravity.BOTTOM | android.view.Gravity.END;
            m.bottomMargin = dp(228);
        } else {
            r.gravity = android.view.Gravity.CENTER_VERTICAL | android.view.Gravity.END;
            r.bottomMargin = 0;
            m.gravity = android.view.Gravity.CENTER_VERTICAL | android.view.Gravity.END;
            m.bottomMargin = 0;
        }
        rollerBarView.setLayoutParams(r);
        btnCornerMid.setLayoutParams(m);
        // 仅在横竖屏真正切换时复位拖动位移（旧位移在新方向下可能越界）
        if (cornerLayoutPortrait != null && cornerLayoutPortrait != isPortrait) {
            for (View v : new View[]{btnCornerLeft, btnCornerRight, rollerBarView, btnCornerMid}) {
                if (v != null) { v.setTranslationX(0f); v.setTranslationY(0f); }
            }
        }
        cornerLayoutPortrait = isPortrait;
    }

    private Boolean cornerLayoutPortrait;

    private static byte packetOf(String btn) {
        if ("right".equals(btn)) return MouseButtonPacket.BUTTON_RIGHT;
        if ("middle".equals(btn)) return MouseButtonPacket.BUTTON_MIDDLE;
        return MouseButtonPacket.BUTTON_LEFT;
    }

    private void updateCursorVisibility() {
        if (pointerCursorIv == null) return;
        // 触控模式不显示本地指针（虚拟鼠标面板上的箭头即指针）
        boolean show = !inPip && ("pointer_mode".equals(controlMode)
                || "mode_vk".equals(controlMode));
        boolean wasHidden = pointerCursorIv.getVisibility() != View.VISIBLE;
        pointerCursorIv.setVisibility(show ? View.VISIBLE : View.GONE);
        if (show && wasHidden) clampCursor();
    }

    // ====== 3. 手势状态机（NnGestureEngine） ======
    private void setupGestureEngine() {
        gesture = new NnGestureEngine(this, new NnGestureEngine.Host() {
            @Override public String controlMode() { return controlMode; }
            @Override public boolean isKeyboardOpen() { return isAnyKeyboardOpen(); }
            @Override public float viewScale() { return viewScale; }
            @Override public boolean pinchEnabled() { return cfg.pinchToZoom; }
            @Override public boolean isPointInVideo(float x, float y) {
                float[] vr = getVideoScreenRect();
                return x >= vr[0] && x <= vr[2] && y >= vr[1] && y <= vr[3];
            }
            @Override public boolean isCursorInVideo() { return isPointInVideo(cursorX, cursorY); }
            @Override public void stopFling() { stopCursorFling(); }

            @Override public void pointerMove(float dx, float dy) { moveCursorByDelta(dx, dy); }
            @Override public void pointerFling(float vx, float vy) { startCursorFling(vx, vy); }
            @Override public void pointerButton(String btn, boolean down) {
                float[] n = screenToNormalized(cursorX, cursorY);
                lastTapNormY = n[1];
                sendAtomicMouse(down ? "down_abs" : "up_abs", n[0], n[1], btn, packetOf(btn));
                if (down) haptic(gestureLayer);
            }
            @Override public void pointerClick(String btn) {
                float[] n = screenToNormalized(cursorX, cursorY);
                lastTapNormY = n[1];
                sendAtomicMouse("right".equals(btn) ? "rightclick_abs" : "click_abs", n[0], n[1], btn, packetOf(btn));
            }

            @Override public void touchButton(float x, float y, String btn, boolean down) {
                setCursorFromTouch(x, y);
                float[] n = screenToNormalized(x, y);
                lastTapNormY = n[1];
                sendAtomicMouse(down ? "down_abs" : "up_abs", n[0], n[1], btn, packetOf(btn));
                if (down) haptic(gestureLayer);
            }
            @Override public void touchMoveTo(float x, float y) {
                setCursorFromTouch(x, y);
                moveHostNormalized(x, y);
            }
            @Override public void touchClick(float x, float y, String btn) {
                setCursorFromTouch(x, y);
                float[] n = screenToNormalized(x, y);
                lastTapNormY = n[1];
                sendAtomicMouse("right".equals(btn) ? "rightclick_abs" : "click_abs", n[0], n[1], btn, packetOf(btn));
            }

            @Override public void wheel(int dx, int dy) { sendWheel(dx, dy); }
            @Override public void scaleBy(float factor, float fx, float fy) { zoomAt(factor, fx, fy); }
            @Override public void panBy(float dx, float dy) {
                applySurfaceTransform(dx, dy);
                clampCursor();
            }
            @Override public void gestureEnd() { bounceZoomIfNeeded(); }
        });

        gestureLayer.setOnTouchListener((v, ev) -> {
            if (touchRippleLayer.isAnnotationMode()) return false; // 批注层在下方，放行
            if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) {
                v.requestUnbufferedDispatch(ev);
                if (cc.isShowing()) cc.hide();
            }
            return gesture.onTouchEvent(ev);
        });
    }

    private void setCursorFromTouch(float x, float y) {
        float[] vr = getVideoScreenRect();
        cursorX = clamp(x, vr[0], vr[2]);
        cursorY = clamp(y, vr[1], vr[3]);
        if (pointerCursorIv.getVisibility() == View.VISIBLE) positionCursorView();
    }

    /** 以手指焦点为锚缩放（0.8x ~ 6.0x）。 */
    private void zoomAt(float factor, float fx, float fy) {
        if (zoomBounceAnim != null) zoomBounceAnim.cancel();
        float newScale = clamp(viewScale * factor, MIN_SCALE, MAX_SCALE);
        if (Math.abs(newScale - viewScale) < 1e-5f) return;
        float k = newScale / viewScale;
        float cx = videoStageContainer.getWidth() / 2f;
        float cy = videoStageContainer.getHeight() / 2f;
        float fyStage = fy - keyboardShiftY;
        panX = (fx - cx) - (fx - cx - panX) * k;
        panY = (fyStage - cy) - (fyStage - cy - panY) * k;
        viewScale = newScale;
        applySurfaceTransform(0f, 0f);
        clampCursor();
    }

    /** 抬手：小于 1x 时回弹到 1x 并清空平移。 */
    private void bounceZoomIfNeeded() {
        if (viewScale >= 1f) return;
        if (zoomBounceAnim != null) zoomBounceAnim.cancel();
        final float s0 = viewScale, px0 = panX, py0 = panY;
        zoomBounceAnim = ValueAnimator.ofFloat(0f, 1f);
        zoomBounceAnim.setDuration(200L);
        zoomBounceAnim.setInterpolator(new DecelerateInterpolator());
        zoomBounceAnim.addUpdateListener(a -> {
            float t = (float) a.getAnimatedValue();
            viewScale = s0 + (1f - s0) * t;
            panX = px0 * (1f - t);
            panY = py0 * (1f - t);
            applySurfaceTransform(0f, 0f);
            clampCursor();
        });
        zoomBounceAnim.start();
    }

    private void resetZoom() {
        if (zoomBounceAnim != null) zoomBounceAnim.cancel();
        viewScale = 1.0f;
        panX = 0f;
        panY = 0f;
        applySurfaceTransform(0f, 0f);
        clampCursor();
    }

    private void layoutH264TextureView() {
        if (h264TextureView == null || videoStageContainer == null) return;
        int cw = videoStageContainer.getWidth();
        int ch = videoStageContainer.getHeight();
        if (cw <= 0 || ch <= 0) return;
        float videoRatio = hostDispW / Math.max(1f, (float) hostDispH);
        float containerRatio = cw / (float) ch;
        int fitW, fitH;
        if (containerRatio > videoRatio) {
            fitH = ch;
            fitW = Math.max(2, Math.round(ch * videoRatio));
        } else {
            fitW = cw;
            fitH = Math.max(2, Math.round(cw / videoRatio));
        }
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) h264TextureView.getLayoutParams();
        if (lp.width != fitW || lp.height != fitH || lp.gravity != Gravity.CENTER) {
            lp.width = fitW;
            lp.height = fitH;
            lp.gravity = Gravity.CENTER;
            h264TextureView.setLayoutParams(lp);
        }
    }

    /** {容器宽, 容器高, 画面适配宽, 画面适配高}（未缩放）。 */
    private float[] fitSize() {
        float cw = Math.max(1f, (videoStageContainer != null && videoStageContainer.getWidth() > 0)
                ? videoStageContainer.getWidth() : screenW);
        float ch = Math.max(1f, (videoStageContainer != null && videoStageContainer.getHeight() > 0)
                ? videoStageContainer.getHeight() : screenH);
        float videoRatio = hostDispW / Math.max(1f, (float) hostDispH);
        float fitW, fitH;
        if (cw / ch > videoRatio) {
            fitH = ch;
            fitW = ch * videoRatio;
        } else {
            fitW = cw;
            fitH = cw / videoRatio;
        }
        return new float[]{cw, ch, fitW, fitH};
    }

    private float[] getVideoScreenRect() {
        return getVideoScreenRectInternal(keyboardShiftY);
    }

    private float[] getVideoScreenRectRaw() {
        return getVideoScreenRectInternal(0f);
    }

    private float[] getVideoScreenRectInternal(float extraShiftY) {
        float[] f = fitSize();
        float cw = f[0], ch = f[1], fitW = f[2], fitH = f[3];
        float offX = (cw - fitW) / 2f;
        float offY = (ch - fitH) / 2f;
        float effPanY = panY + extraShiftY;
        float visL = (offX - cw / 2f) * viewScale + cw / 2f + panX;
        float visR = (offX + fitW - cw / 2f) * viewScale + cw / 2f + panX;
        float visT = (offY - ch / 2f) * viewScale + ch / 2f + effPanY;
        float visB = (offY + fitH - ch / 2f) * viewScale + ch / 2f + effPanY;
        return new float[]{visL, visT, visR, visB};
    }

    /** 光标可活动范围 {minX, minY, maxX, maxY}：画面 ∩ 画面区；画面超出画面区时内缩 8dp；键盘打开时以键盘顶为下界。 */
    private float[] cursorBounds(float[] vr) {
        float inset = 8f * dpiScale;
        boolean exX = (vr[2] - vr[0]) > screenW + 0.5f;
        boolean exY = (vr[3] - vr[1]) > screenH + 0.5f;
        float minX = Math.max(vr[0], exX ? inset : 0f);
        float maxX = Math.min(vr[2], exX ? screenW - inset : screenW);
        float minY = Math.max(vr[1], exY ? inset : 0f);
        float maxY = Math.min(vr[3], exY ? screenH - inset : screenH);
        if (isAnyKeyboardOpen()) {
            float top = keyboardTopInViewport();
            if (top > 0f) maxY = Math.min(maxY, top);
        }
        if (maxX < minX) maxX = minX;
        if (maxY < minY) maxY = minY;
        return new float[]{minX, minY, maxX, maxY};
    }

    /** 1:1 指针移动；到达边界时把隐藏的画面推进来（键盘打开时不推）。 */
    private void moveCursorByDelta(float dx, float dy) {
        float nx = cursorX + dx, ny = cursorY + dy;
        if (!isAnyKeyboardOpen() && viewScale > 1.0001f) {
            float[] vr = getVideoScreenRect();
            float[] b = cursorBounds(vr);
            float px = 0f, py = 0f;
            if (nx < b[0] && vr[0] < 0f) px = Math.min(-vr[0], b[0] - nx);
            else if (nx > b[2] && vr[2] > screenW) px = -Math.min(vr[2] - screenW, nx - b[2]);
            if (ny < b[1] && vr[1] < 0f) py = Math.min(-vr[1], b[1] - ny);
            else if (ny > b[3] && vr[3] > screenH) py = -Math.min(vr[3] - screenH, ny - b[3]);
            if (px != 0f || py != 0f) applySurfaceTransform(px, py);
        }
        cursorX = nx;
        cursorY = ny;
        clampCursor();
        syncCursorToHost();
    }

    private void clampCursor() {
        float[] b = cursorBounds(getVideoScreenRect());
        cursorX = clamp(cursorX, b[0], b[2]);
        cursorY = clamp(cursorY, b[1], b[3]);
        positionCursorView();
    }

    private void positionCursorView() {
        // 光标素材 60×60，热点位于图片正中
        float halfW = pointerCursorIv.getWidth() > 0 ? pointerCursorIv.getWidth() / 2f : 10f * dpiScale;
        float halfH = pointerCursorIv.getHeight() > 0 ? pointerCursorIv.getHeight() / 2f : 10f * dpiScale;
        pointerCursorIv.setX(cursorX - halfW);
        pointerCursorIv.setY(cursorY - halfH);
    }

    /** 平移只允许在画面超出画面区的方向上进行（不留黑边）。 */
    private void applySurfaceTransform(float addPanX, float addPanY) {
        float[] f = fitSize();
        float maxPanX = Math.max(0f, (f[2] * viewScale - f[0]) / 2f);
        float maxPanY = Math.max(0f, (f[3] * viewScale - f[1]) / 2f);
        panX = clamp(panX + addPanX, -maxPanX, maxPanX);
        panY = clamp(panY + addPanY, -maxPanY, maxPanY);
        videoStageContainer.setScaleX(viewScale);
        videoStageContainer.setScaleY(viewScale);
        videoStageContainer.setTranslationX(panX);
        videoStageContainer.setTranslationY(panY + keyboardShiftY);
    }

    private float[] screenToNormalized(float sx, float sy) {
        float[] f = fitSize();
        float cw = f[0], ch = f[1], fitW = f[2], fitH = f[3];
        float stageX = (sx - cw / 2f - panX) / viewScale + cw / 2f;
        float stageY = (sy - ch / 2f - (panY + keyboardShiftY)) / viewScale + ch / 2f;
        float offX = (cw - fitW) / 2f;
        float offY = (ch - fitH) / 2f;
        float nx = clamp((stageX - offX) / Math.max(1f, fitW), 0f, 1f);
        float ny = clamp((stageY - offY) / Math.max(1f, fitH), 0f, 1f);
        return new float[]{nx, ny};
    }

    private void syncCursorToHost() {
        float[] n = screenToNormalized(cursorX, cursorY);
        sendNormalizedMouseMove(n[0], n[1]);
    }

    private void moveHostNormalized(float sx, float sy) {
        float[] n = screenToNormalized(sx, sy);
        sendNormalizedMouseMove(n[0], n[1]);
    }

    private void sendAtomicMouse(String ev, float nx, float ny, String btn, byte packetBtn) {
        if ("left".equals(btn) && !"down_abs".equals(ev)) lastPcClickMs = System.currentTimeMillis();
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            short rw = (short) Math.max(640, cfg.streamWidth);
            short rh = (short) Math.max(480, cfg.streamHeight);
            nvConn.sendMousePosition((short) Math.round(nx * rw), (short) Math.round(ny * rh), rw, rh);
            if ("down_abs".equals(ev)) {
                nvConn.sendMouseButtonDown(packetBtn);
            } else if ("up_abs".equals(ev)) {
                nvConn.sendMouseButtonUp(packetBtn);
            } else if ("click_abs".equals(ev) || "rightclick_abs".equals(ev)) {
                nvConn.sendMouseButtonDown(packetBtn);
                ui.postDelayed(() -> { if (nvConn != null) nvConn.sendMouseButtonUp(packetBtn); }, 20L);
            }
        } else {
            frameEngine.sendMouseActionAbs(ev, nx, ny, btn, activeDisplayIndex);
        }
    }

    private void sendNormalizedMouseMove(float nx, float ny) {
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            short rw = (short) Math.max(640, cfg.streamWidth);
            short rh = (short) Math.max(480, cfg.streamHeight);
            nvConn.sendMousePosition((short) Math.round(nx * rw), (short) Math.round(ny * rh), rw, rh);
        } else {
            frameEngine.sendMouseAbs(nx, ny);
        }
    }

    private void sendMouseBtn(String name, byte packetBtn, boolean down) {
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            if (down) nvConn.sendMouseButtonDown(packetBtn);
            else nvConn.sendMouseButtonUp(packetBtn);
        } else {
            frameEngine.sendMouseBtn(name, down);
        }
    }

    /** 滚轮：dy 正 = 向上，dx 正 = 向右（WHEEL_DELTA 单位）。 */
    private void sendWheel(int dx, int dy) {
        if (dx == 0 && dy == 0) return;
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            if (dy != 0) nvConn.sendMouseHighResScroll((short) dy);
            if (dx != 0) nvConn.sendMouseHighResHScroll((short) dx);
        } else {
            frameEngine.sendWheel(dx, dy);
        }
    }

    private void sendRelativeMouseDrag(float dx, float dy) {
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            nvConn.sendMouseMove((short) Math.round(dx), (short) Math.round(dy));
        } else {
            frameEngine.sendMouseRel(dx, dy);
        }
    }

    private void sendSystemShortcutUnified(String action) {
        if ("native".equals(activeEngine) && frameEngine.isControlReady()) {
            frameEngine.sendSystemAction(action);
        } else {
            agent.sendSystemAction(action);
        }
    }

    // ====== 4. 键盘与虚拟按键对接 ======
    private void setupKeyboardDock() {
        keyboardDock.bindExternalImeBridge(globalImeBridge, getWindow());
        keyboardDock.setHostOs(hostOsType);
        keyboardDock.init(cfg, new NnKeyboardView.Callback() {
            @Override public void onSendUnicodeText(String text) {
                if ("native".equals(activeEngine) && frameEngine.isControlReady()) {
                    frameEngine.sendUnicodeText(text);
                } else {
                    agent.sendUnicodeText(text);
                }
            }
            @Override public void onSendKey(int androidKeyCode, String fallbackName, boolean down, Set<String> modifiers) {
                if ("sunshine".equals(activeEngine) && nvConn != null && androidKeyCode > 0) {
                    NnKeyboardView.dispatchKeyToNvConnection(nvConn, androidKeyCode, down, modifiers);
                } else {
                    String[] mods = modifiers == null ? new String[0] : modifiers.toArray(new String[0]);
                    Object keyArg = androidKeyCode > 0 ? androidKeyCode : fallbackName;
                    if ("native".equals(activeEngine) && frameEngine.isControlReady()) {
                        frameEngine.sendKey(keyArg, down ? "down" : "up", mods);
                    } else {
                        agent.sendKey(keyArg, down ? "down" : "up", mods);
                    }
                }
            }
            @Override public void onSendSystemShortcut(String action) {
                sendSystemShortcutUnified(action);
            }
            @Override public void onVisibilityChanged(boolean visible) {
                if (toolbar != null) toolbar.setItemSelected(NnToolbarView.KEYBOARD, visible);
                updateToolbarPolicy();
                updateKeyboardViewportShift(true);
                ui.postDelayed(() -> {
                    updateKeyboardViewportShift(true);
                    clampCursor();
                }, 140);
            }
        });
    }

    private void setupVirtualKeyLayer() {
        vkOverlayLayer.init(cfg, new VirtualKeyOverlayView.Listener() {
            @Override public void onVkKeyEvent(String label, boolean down) {
                if ("native".equals(activeEngine) && frameEngine.isControlReady()) {
                    frameEngine.sendKey(label, down ? "down" : "up", new String[0]);
                } else {
                    agent.sendKey(label, down ? "down" : "up", null);
                }
            }
            @Override public void onVkMouseButton(String which, boolean down) {
                sendMouseBtn(which, packetOf(which), down);
            }
            @Override public void onVkCameraDrag(float dx, float dy) {
                sendRelativeMouseDrag(dx, dy);
            }
            @Override public void onVkScroll(int wheelDelta) {
                sendWheel(0, wheelDelta);
            }
            @Override public void onVkQuickZoom(boolean active) {
                if (active) {
                    preQuickZoomScale = viewScale;
                    viewScale = Math.max(2.0f, viewScale);
                } else {
                    viewScale = preQuickZoomScale;
                    panX = 0f;
                    panY = 0f;
                }
                applySurfaceTransform(0f, 0f);
            }
        });
    }

    // ====== 5. 控制中心宿主 ======
    private final class CcHost implements NnControlCenterView.Host {
        @Override public void quit() { finishGracefully(false); }
        @Override public void rotate() { toggleScreenOrientation(); }
        @Override public boolean isAudioOn() { return audioEnabled; }
        @Override public void toggleAudio() { toggleAudioState(); }
        @Override public void microphone() { toast("当前被控端暂不支持麦克风"); }
        @Override public boolean isViewOnly() { return "view_only".equals(controlMode); }
        @Override public void toggleViewOnly() {
            applyControlMode("view_only".equals(controlMode) ? lastInteractiveMode : "view_only");
        }
        @Override public void floatWindow() { tryEnterPip(); }
        @Override public boolean isFullscreen() { return fullscreenWindow || !isPortrait; }
        @Override public void toggleFullscreen() {
            if (!isPortrait) {
                toast("横屏已是全屏显示");
                return;
            }
            fullscreenWindow = !fullscreenWindow;
            applySystemUiForOrientation();
            applyOrientationUI();
        }

        @Override public String controlMode() {
            return "mode_vk".equals(controlMode) || "view_only".equals(controlMode) ? lastInteractiveMode : controlMode;
        }
        @Override public void setControlMode(String mode) {
            lastInteractiveMode = mode;
            cfg.defaultControlMode = mode;
            cfg.save(StreamActivity.this);
            applyControlMode(mode);
        }
        @Override public boolean isVkOn() { return "mode_vk".equals(controlMode); }
        @Override public void setVk(boolean on) {
            if (on) applyControlMode("mode_vk");
            else if ("mode_vk".equals(controlMode)) applyControlMode(lastInteractiveMode);
        }
        @Override public boolean isThumbMouseOn() { return cfg.showThumbMouse; }
        @Override public void setThumbMouse(boolean on) {
            cfg.showThumbMouse = on;
            cfg.save(StreamActivity.this);
            applyControlMode(controlMode);
        }
        @Override public boolean isMouseButtonsOn() { return cfg.showCornerButtons; }
        @Override public void setMouseButtons(boolean on) {
            cfg.showCornerButtons = on;
            cfg.save(StreamActivity.this);
            applyControlMode(controlMode);
        }

        @Override public int fps() { return cfg.streamFps; }
        @Override public void setFps(int fps) {
            cfg.streamFps = fps;
            cfg.save(StreamActivity.this);
            applyStreamQualityAndFps(true);
        }
        @Override public int bitrateMbps() { return Math.max(1, cfg.streamBitrateKbps / 1000); }
        @Override public String qualityPreset() { return cfg.qualityPreset == null ? "auto" : cfg.qualityPreset; }
        @Override public void setQualityPreset(String preset) {
            cfg.qualityPreset = preset;
            cfg.streamBitrateKbps = presetMbps(preset) * 1000;
            cfg.save(StreamActivity.this);
            applyStreamQualityAndFps(true);
        }
        @Override public void setCustomBitrate(int mbps) {
            cfg.qualityPreset = "custom";
            cfg.streamBitrateKbps = Math.max(1, mbps) * 1000;
            cfg.save(StreamActivity.this);
            applyStreamQualityAndFps(true);
        }
        @Override public JSONArray displays() { return displaysList; }
        @Override public int activeDisplay() { return activeDisplayIndex; }
        @Override public void switchDisplay(int index) { switchRemoteDisplay(index); }
        @Override public void adaptPhoneScreen() { StreamActivity.this.adaptPhoneScreen(true); }
        @Override public void restoreResolution() {
            bgExec.execute(() -> {
                try {
                    agent.setDisplayMode("restore", 0, 0, 0, false);
                    ui.post(() -> toast("已恢复电脑分辨率"));
                } catch (Exception e) {
                    ui.post(() -> toast("恢复失败"));
                }
            });
        }
        @Override public void resetZoom() {
            StreamActivity.this.resetZoom();
            toast("已重置画面缩放");
        }

        @Override public boolean autoLockOnExit() { return cfg.autoLockOnExit; }
        @Override public void setAutoLockOnExit(boolean on) {
            cfg.autoLockOnExit = on;
            cfg.save(StreamActivity.this);
        }
        @Override public boolean privacyOn() { return privacyOn; }
        @Override public void setPrivacy(boolean on) {
            privacyOn = on;
            bgExec.execute(() -> {
                try {
                    agent.setDisplayMode("privacy", 0, 0, 0, on);
                    ui.post(() -> toast(on ? "已开启防窥模式" : "已关闭防窥模式"));
                } catch (Exception e) {
                    ui.post(() -> toast("设置失败"));
                }
            });
        }
        @Override public void pullClipboard() {
            bgExec.execute(() -> {
                try {
                    String txt = agent.getClipboard();
                    ui.post(() -> {
                        if (txt == null || txt.isEmpty()) {
                            toast("电脑剪贴板为空");
                        } else {
                            ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                            if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("PC Clipboard", txt));
                            toast("已复制到手机剪贴板");
                        }
                    });
                } catch (Exception e) {
                    ui.post(() -> toast("读取电脑剪贴板失败"));
                }
            });
        }
        @Override public void pushClipboard() {
            ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            CharSequence txt = (cm != null && cm.getPrimaryClip() != null && cm.getPrimaryClip().getItemCount() > 0)
                    ? cm.getPrimaryClip().getItemAt(0).coerceToText(StreamActivity.this) : "";
            if (txt == null || txt.length() == 0) {
                toast("手机剪贴板为空");
                return;
            }
            agent.setClipboard(txt.toString());
            toast("已发送到电脑剪贴板");
        }

        @Override public void listFiles(String path, Consumer<JSONObject> cb) {
            bgExec.execute(() -> {
                JSONObject data;
                try {
                    data = agent.listFiles(path == null ? "" : path);
                } catch (Exception e) {
                    data = new JSONObject();
                    try { data.put("error", "读取失败"); } catch (Exception ignored) {}
                }
                final JSONObject out = data;
                ui.post(() -> cb.accept(out));
            });
        }
        @Override public void downloadFile(String remotePath, String name) {
            toast("开始下载 " + name);
            bgExec.execute(() -> {
                try {
                    String saved = DownloadHelper.saveToDownloads(StreamActivity.this, name,
                            out -> agent.downloadFileTo(remotePath, out));
                    ui.post(() -> toast("已保存到 " + saved));
                } catch (Exception e) {
                    ui.post(() -> toast("下载失败"));
                }
            });
        }
        @Override public void pickUpload(Runnable onDone) {
            pendingUploadDone = onDone;
            ccFilePicker.launch(new String[]{"*/*"});
        }

        @Override public boolean hudOn() { return cfg.showHud; }
        @Override public void setHud(boolean on) {
            cfg.showHud = on;
            cfg.save(StreamActivity.this);
            statsHudTv.setVisibility(on && !inPip ? View.VISIBLE : View.GONE);
            updateReconnectBannerMargin();
        }
        @Override public String statsText() { return lastStatsText; }
        @Override public int autoHideOption() { return cfg.autoHideToolbarMode; }
        @Override public void setAutoHideOption(int option) {
            cfg.autoHideToolbarMode = option;
            cfg.save(StreamActivity.this);
            updateToolbarPolicy();
        }
        @Override public void annotation() {
            cc.hideImmediately();
            onControlCenterVisibilityChanged(false);
            setAnnotationEnabled(!touchRippleLayer.isAnnotationMode());
        }
        @Override public void gestureGuide() { showGestureGuideDialog(); }
        @Override public boolean autoIme() { return cfg.autoPopupIme; }
        @Override public void setAutoIme(boolean on) {
            cfg.autoPopupIme = on;
            cfg.save(StreamActivity.this);
        }
        @Override public void vkEditLayout() {
            if (!"mode_vk".equals(controlMode)) applyControlMode("mode_vk");
            vkOverlayLayer.post(() -> vkOverlayLayer.setEditMode(true));
            cc.hide();
            toast("拖动按键调整位置，按返回键完成");
        }
        @Override public void vkResetLayout() {
            vkOverlayLayer.resetCustomPositions();
            toast("已恢复默认按键布局");
        }
        @Override public int vkOpacity() { return cfg.vkOpacityPct; }
        @Override public void setVkOpacity(int pct, boolean commit) {
            cfg.vkOpacityPct = Math.max(20, Math.min(100, pct));
            vkOverlayLayer.applyOpacity();
            if (commit) cfg.save(StreamActivity.this);
        }
        @Override public String engineName() {
            return "sunshine".equals(activeEngine) ? "局域网硬件直连" : "nn 原生串流";
        }
        @Override public void switchEngine() {
            if ("sunshine".equals(activeEngine)) {
                switchToNativeEngine();
                toast("已切换至 nn 原生串流");
            } else if (sunshineReady && sunshineHost != null && !sunshineHost.isEmpty() && !"127.0.0.1".equals(sunshineHost)) {
                streamSurface.setVisibility(View.VISIBLE);
                if (!sunshineCallbackRegistered) {
                    streamSurface.getHolder().addCallback(StreamActivity.this);
                    sunshineCallbackRegistered = true;
                }
                toast("正在启用局域网硬件直连...");
            } else {
                toast("当前网络下仅支持 nn 原生串流");
            }
        }

        @Override public void lockDesktop() {
            agent.sendSystemAction("lock_screen");
            toast("已锁定桌面");
        }
        @Override public void reboot() { confirmPcPower("确定要重启电脑吗？", "确定重启", "reboot"); }
        @Override public void shutdown() { confirmPcPower("确定要关机吗？", "确定关机", "shutdown"); }
        @Override public void sendShortcut(String action) { sendSystemShortcutUnified(action); }

        @Override public void onControlCenterVisibilityChanged(boolean visible) {
            toolbar.setItemSelected(NnToolbarView.CONTROL, visible);
            if (visible) {
                ui.removeCallbacks(autoHideTask);
                if (!toolbarShown) setToolbarShown(true);
            } else {
                bumpAutoHide();
            }
        }
    }

    /** 预设画质对应码率（Mbps）。 */
    private static int presetMbps(String preset) {
        if ("hd".equals(preset)) return 15;
        if ("uhd".equals(preset)) return 80;
        if ("origin".equals(preset)) return 220;
        return 30; // auto
    }

    private void adaptPhoneScreen(boolean showToast) {
        bgExec.execute(() -> {
            try {
                int reqW = isPortrait ? Math.min(screenW, screenH) : Math.max(screenW, screenH);
                int reqH = isPortrait ? Math.max(screenW, screenH) : Math.min(screenW, screenH);
                JSONObject r = agent.setDisplayMode("adapt", reqW, reqH, cfg.streamFps, true);
                if (r.optBoolean("ok")) {
                    hostDispW = r.optInt("width", hostDispW);
                    hostDispH = r.optInt("height", hostDispH);
                    ui.post(() -> {
                        layoutH264TextureView();
                        resetZoom();
                        if (showToast) toast("已适配手机屏幕比例：" + hostDispW + "×" + hostDispH);
                    });
                } else if (showToast) {
                    ui.post(() -> toast("适配失败"));
                }
            } catch (Exception e) {
                if (showToast) ui.post(() -> toast("适配失败"));
            }
        });
    }

    private void switchRemoteDisplay(int idx) {
        activeDisplayIndex = idx;
        updateActiveHostDimens();
        layoutH264TextureView();
        applyStreamQualityAndFps(false);
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            agent.sendKey("RIGHT", "tap", new String[]{"CTRL", "ALT"});
        }
        toast("已切换至屏幕 " + (idx + 1));
    }

    private void handleStreamFilePicked(Uri uri) {
        final Runnable done = pendingUploadDone;
        pendingUploadDone = null;
        if (uri == null) return;
        toast("正在上传...");
        bgExec.execute(() -> {
            try (InputStream is = getContentResolver().openInputStream(uri)) {
                if (is == null) return;
                String name = queryDisplayName(uri);
                agent.uploadFileStream(name, is);
                ui.post(() -> {
                    toast("文件已发送至电脑");
                    if (done != null) done.run();
                });
            } catch (Exception e) {
                ui.post(() -> toast("上传失败"));
            }
        });
    }

    private String queryDisplayName(Uri uri) {
        String name = null;
        try (android.database.Cursor c = getContentResolver().query(uri,
                new String[]{android.provider.OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) name = c.getString(0);
        } catch (Exception ignored) {}
        if (name == null || name.isEmpty()) name = uri.getLastPathSegment();
        if (name == null || name.isEmpty()) name = "upload_" + System.currentTimeMillis();
        if (name.contains("/")) name = name.substring(name.lastIndexOf('/') + 1);
        return name;
    }

    private void toggleScreenOrientation() {
        isPortrait = !isPortrait;
        cfg.preferPortrait = isPortrait;
        cfg.save(this);
        cursorCentered = false;
        thumbPlaced = false;
        setRequestedOrientation(isPortrait
                ? ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
                : ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        applySystemUiForOrientation();
        applyOrientationUI();
        applyControlMode(controlMode);
    }

    private void tryEnterPip() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            cc.hideImmediately();
            try {
                enterPictureInPictureMode(new PictureInPictureParams.Builder()
                        .setAspectRatio(new Rational(16, 9))
                        .build());
            } catch (Exception e) {
                toast("当前系统不支持小窗模式");
            }
        } else {
            toast("当前系统不支持小窗模式");
        }
    }

    @Override
    public void onPictureInPictureModeChanged(boolean isInPictureInPictureMode, @NonNull Configuration newConfig) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig);
        inPip = isInPictureInPictureMode;
        if (inPip) {
            cc.hideImmediately();
            keyboardDock.setVisibility(View.GONE);
            toolbar.setVisibility(View.INVISIBLE);
            ball.setVisibility(View.INVISIBLE);
            thumbMouse.setVisibility(View.GONE);
            mouseCornerLayer.setVisibility(View.GONE);
            statsHudTv.setVisibility(View.GONE);
            if (reconnectBanner != null) reconnectBanner.setVisibility(View.GONE);
            resetZoom();
        } else {
            if (cfg.showHud) statsHudTv.setVisibility(View.VISIBLE);
            if (reconnectBanner != null && reconnectBannerShowing) reconnectBanner.setVisibility(View.VISIBLE);
            applyOrientationUI();
            applyControlMode(controlMode);
        }
        updateCursorVisibility();
    }

    private void dismissActiveDialog() {
        Dialog d = activeDialog;
        activeDialog = null;
        if (d != null && d.isShowing()) {
            try { d.dismiss(); } catch (Exception ignored) {}
        }
    }

    private void confirmPcPower(String title, String okText, String action) {
        dismissActiveDialog();
        activeDialog = NnSheetDialog.showConfirm(
                this,
                true,
                title,
                "执行后当前远程连接将会断开，请确认电脑端未保存内容已处理。",
                okText,
                true,
                () -> {
                    agent.sendSystemAction(action);
                    toast("指令已发送");
                }
        );
    }

    private void showGestureGuideDialog() {
        dismissActiveDialog();
        activeDialog = NnSheetDialog.showInfo(
                this,
                true,
                "操控指南",
                "• 鼠标指针：单指滑动移动光标；轻点为左键单击；按住不动约 0.3 秒后拖动为按住左键拖拽；移动或拖拽时另一指轻点为右键。\n\n"
                        + "• 屏幕触控：点哪点哪；单指滑动即按住左键拖拽；双指同时轻点为右键；画面放大后单指滑动平移画面。\n\n"
                        + "• 双指手势：上下 / 左右滑动为滚轮，捏合缩放画面（0.8x ~ 6x，缩小松手自动回弹）。\n\n"
                        + "• 虚拟鼠标（屏幕触控下）：轻点小球展开，拖动鼠标移动光标，左右键可按住拖拽，滚轮键上下拖动滚屏。\n\n"
                        + "• 智能输入：点击电脑输入框自动弹出手机键盘；点击右上角性能 HUD 可切换精简 / 详细遥测视图。",
                "知道了"
        );
    }

    private void finishGracefully(boolean forceLock) {
        if (forceLock || cfg.autoLockOnExit) {
            agent.sendSystemAction("lock_screen");
        }
        finish();
    }

    private void applyControlMode(String mode) {
        controlMode = mode;
        if ("pointer_mode".equals(mode) || "touch_mode".equals(mode)) lastInteractiveMode = mode;
        stopCursorFling();
        if (gesture != null) gesture.cancelAll();

        boolean ptr = "pointer_mode".equals(mode);
        boolean touch = "touch_mode".equals(mode);
        boolean vk = "mode_vk".equals(mode);
        boolean view = "view_only".equals(mode);

        mouseCornerLayer.setVisibility(!inPip && ptr && cfg.showCornerButtons ? View.VISIBLE : View.GONE);
        if (thumbMouse != null) {
            boolean showThumb = !inPip && touch && cfg.showThumbMouse;
            if (!showThumb && thumbMouse.isExpanded()) thumbMouse.setExpanded(false);
            thumbMouse.setVisibility(showThumb ? View.VISIBLE : View.GONE);
        }
        vkOverlayLayer.setVisibility(vk ? View.VISIBLE : View.GONE);
        if (vk) vkOverlayLayer.post(() -> vkOverlayLayer.ensureBuilt());
        else if (vkOverlayLayer.isEditMode()) vkOverlayLayer.setEditMode(false);

        if (toolbar != null) {
            toolbar.setMode(view ? NnToolbarView.Mode.VIEW_ONLY : vk ? NnToolbarView.Mode.GAME : NnToolbarView.Mode.NORMAL);
            toolbar.setItemSelected(NnToolbarView.ANNOTATION, touchRippleLayer.isAnnotationMode());
        }
        if (view && isKeyboardDockOpen()) keyboardDock.hide();
        updateCursorVisibility();
        updateToolbarPolicy();
    }

    private static int mapMbpsToMaxWidth(int mbps) {
        if (mbps <= 4) return 960;
        if (mbps <= 15) return 1280;
        return 2560;
    }

    private static int mapMbpsToQuality(int mbps) {
        if (mbps <= 4) return 50;
        if (mbps <= 15) return 65;
        if (mbps <= 50) return 76;
        if (mbps <= 160) return 85;
        return 92;
    }

    private void applyStreamQualityAndFps(boolean showToast) {
        int mbps = Math.max(1, cfg.streamBitrateKbps / 1000);
        int maxW = mapMbpsToMaxWidth(mbps);
        int qual = mapMbpsToQuality(mbps);
        int fps = Math.max(10, Math.min(144, cfg.streamFps));
        frameEngine.setTargetBitrateKbps(cfg.streamBitrateKbps);
        frameEngine.updateStreamConfig(activeDisplayIndex, maxW, qual, fps);
        if ("sunshine".equals(activeEngine) && nvConn != null) {
            if (showToast) toast("已保存，硬件直连重连后生效");
        } else if (showToast) {
            toast("已生效：" + maxW + "P · " + fps + " FPS · " + mbps + " Mbps");
        }
    }

    // ====== 6. 零黑屏原生二进制增量流 & 局域网硬件流 ======
    private void startNativeFrameEngine() {
        nativeFrameIv.setVisibility(View.VISIBLE);
        streamSurface.setVisibility(View.GONE);
        String relayBase = cfg.relayUrl == null ? "" : cfg.relayUrl.trim();
        int mbps = Math.max(1, cfg.streamBitrateKbps / 1000);
        int initMaxW = mapMbpsToMaxWidth(mbps);
        int initQual = mapMbpsToQuality(mbps);
        int initFps = Math.max(10, Math.min(144, cfg.streamFps));

        frameEngine.setTargetBitrateKbps(cfg.streamBitrateKbps);
        frameEngine.setSecureControl(cfg.requireSecureCtrl);
        frameEngine.start(agentBaseUrl, relayBase, cfg.agentToken, activeDisplayIndex, initMaxW, initQual, initFps,
                new NativeFrameStreamEngine.Listener() {
                    @Override public void onFrame(Bitmap bmp, int srcW, int srcH, int seq, String cursorShape) {
                        if ("native".equals(activeEngine)) {
                            boolean dimsChanged = (hostDispW != Math.max(640, srcW) || hostDispH != Math.max(480, srcH));
                            hostDispW = Math.max(640, srcW);
                            hostDispH = Math.max(480, srcH);
                            if (nativeFrameIv.getVisibility() != View.VISIBLE) {
                                nativeFrameIv.setVisibility(View.VISIBLE);
                            }
                            nativeFrameIv.setImageBitmap(bmp);
                            if (dimsChanged) layoutH264TextureView();
                            loadCursorShape(cursorShape);
                        }
                    }

                    @Override public void onHardwareVideoActive(boolean active, int srcW, int srcH) {
                        if (!"native".equals(activeEngine)) return;
                        hostDispW = Math.max(640, srcW);
                        hostDispH = Math.max(480, srcH);
                        layoutH264TextureView();
                        if (active && h264TextureView != null) {
                            h264TextureView.setVisibility(View.VISIBLE);
                            nativeFrameIv.setVisibility(View.GONE);
                        } else {
                            // Keep h264TextureView VISIBLE underneath so SurfaceTexture stays alive for instant resume
                            nativeFrameIv.setVisibility(View.VISIBLE);
                        }
                    }

                    @Override public void onCursor(String cursorShape) {
                        if ("native".equals(activeEngine)) {
                            loadCursorShape(cursorShape);
                        }
                    }

                    @Override public void onStats(int fps, int rttMs, int srcW, int srcH, String routeHint) {
                        if ("native".equals(activeEngine)) {
                            lastHudFps = fps;
                            lastHudRtt = rttMs;
                            lastHudW = srcW;
                            lastHudH = srcH;
                            lastHudRouteHint = routeHint == null ? "" : routeHint;
                            renderNativeHud();
                        }
                    }

                    @Override public void onConnectionStateChanged(NativeFrameStreamEngine.ConnState state,
                                                                   int attempt, long nextRetryMs, String reason) {
                        if (isFinishing() || isDestroyed() || !"native".equals(activeEngine)) return;
                        if (state == NativeFrameStreamEngine.ConnState.RECONNECTING) {
                            showReconnectingBanner(attempt);
                        } else if (state == NativeFrameStreamEngine.ConnState.CONNECTED) {
                            if (reconnectBannerShowing) {
                                showRecoveredBanner();
                            }
                        }
                    }

                    @Override public void onNeedRouteReprobe(int attempt) {
                        if (isFinishing() || isDestroyed() || !"native".equals(activeEngine)) return;
                        triggerRouteReprobe(attempt);
                    }

                    @Override public void onRouteFallback(String newBaseUrl) {
                        agentBaseUrl = newBaseUrl;
                        agent.configureBaseUrl(newBaseUrl, cfg.agentToken);
                    }

                    @Override public void onImeEvent(boolean open, float ny, float nh, int seq, String reason) {
                        if (!cfg.autoPopupIme || "view_only".equals(controlMode)) return;
                        imeFocusNy = clamp(ny, 0.02f, 0.98f);
                        imeFocusNh = clamp(nh, 0.02f, 0.35f);
                        if (open) {
                            // 只响应"刚点过电脑画面"引起的焦点进入；主机轮询到的焦点抖动 / 用户手动收起后
                            // 的重复上报都不再自动弹键盘
                            if (System.currentTimeMillis() - lastPcClickMs > 2500L) return;
                            lastImeAutoOpenMs = System.currentTimeMillis();
                            if (cc != null) cc.hideImmediately();
                            keyboardDock.showImeAuto();
                            updateKeyboardViewportShift(true);
                            // HyperOS / Android 15 safety retry if IME didn't open within 110ms
                            ui.postDelayed(() -> {
                                if (!isFinishing() && !systemImeVisible && keyboardDock != null && keyboardDock.isImeTabActive()) {
                                    keyboardDock.ensureSystemImeVisible();
                                }
                            }, 110L);
                        } else if ((System.currentTimeMillis() - lastImeAutoOpenMs) > 450L) {
                            keyboardDock.hideImeAuto();
                        }
                    }
                });
    }

    private synchronized void switchToNativeEngine() {
        if ("native".equals(activeEngine)) return;
        activeEngine = "native";
        if (nvConn != null) {
            try { nvConn.stop(); } catch (Exception ignored) {}
            nvConn = null;
        }
        streamSurface.setVisibility(View.GONE);
        nativeFrameIv.setVisibility(View.VISIBLE);
        if (h264TextureView != null) h264TextureView.setVisibility(View.VISIBLE);
        startNativeFrameEngine();
    }

    @Override
    public void surfaceCreated(@NonNull SurfaceHolder holder) {
        if (sunshineReady && sunshineHost != null && !sunshineHost.isEmpty()
                && !"127.0.0.1".equals(sunshineHost) && nvConn == null) {
            startMoonlightStream(holder);
        }
    }

    @Override public void surfaceChanged(@NonNull SurfaceHolder holder, int format, int width, int height) {}
    @Override public void surfaceDestroyed(@NonNull SurfaceHolder holder) {}

    private void startMoonlightStream(SurfaceHolder holder) {
        sunshineConnected = false;
        bgExec.execute(() -> {
            try {
                PrePairedCryptoProvider crypto = new PrePairedCryptoProvider(this);
                NvHTTP http = new NvHTTP(
                        new ComputerDetails.AddressTuple(sunshineHost, 47989),
                        47984, cfg.uniqueId, null, crypto);
                NvApp desktopApp = new NvApp("Desktop", 0, false);
                try {
                    for (NvApp app : http.getAppList()) {
                        if ("Desktop".equalsIgnoreCase(app.getAppName())) {
                            desktopApp = app;
                            break;
                        }
                    }
                    if (desktopApp.getAppId() == 0 && !http.getAppList().isEmpty()) {
                        desktopApp = http.getAppList().get(0);
                    }
                } catch (Exception ignored) {}

                PreferenceConfiguration prefs = PreferenceConfiguration.readPreferences(this);
                prefs.width = cfg.streamWidth;
                prefs.height = cfg.streamHeight;
                prefs.fps = cfg.streamFps;
                prefs.bitrate = cfg.streamBitrateKbps;
                prefs.videoFormat = PreferenceConfiguration.FormatOption.AUTO;
                prefs.enablePerfOverlay = cfg.showHud;

                MediaCodecHelper.initialize(this, "");
                videoRenderer = new MediaCodecDecoderRenderer(
                        this, prefs,
                        e -> ui.post(this::switchToNativeEngine),
                        0, false, false, "",
                        perfStr -> ui.post(() -> {
                            if ("sunshine".equals(activeEngine)) {
                                lastStatsText = perfStr;
                                statsHudTv.setText(perfStr);
                            }
                        })
                );
                videoRenderer.setRenderTarget(holder);
                audioRenderer = new AndroidAudioRenderer(this, false);
                audioRenderer.setMuted(!audioEnabled);

                StreamConfiguration sc = new StreamConfiguration.Builder()
                        .setApp(desktopApp)
                        .setResolution(cfg.streamWidth, cfg.streamHeight)
                        .setRefreshRate(cfg.streamFps)
                        .setLaunchRefreshRate(cfg.streamFps)
                        .setBitrate(cfg.streamBitrateKbps)
                        .setSupportedVideoFormats(MoonBridge.VIDEO_FORMAT_H264 | MoonBridge.VIDEO_FORMAT_H265)
                        .setAudioConfiguration(MoonBridge.AUDIO_CONFIGURATION_STEREO)
                        .setRemoteConfiguration(StreamConfiguration.STREAM_CFG_AUTO)
                        .setMaxPacketSize(1392)
                        .build();

                nvConn = new NvConnection(this, new ComputerDetails.AddressTuple(sunshineHost, 47989),
                        47984, cfg.uniqueId, sc, crypto, null);
                nvConn.start(audioRenderer, videoRenderer, this);
            } catch (Exception ignored) {
                ui.post(this::switchToNativeEngine);
            }
        });
    }

    @Override public void stageStarting(String stage) {}
    @Override public void stageComplete(String stage) {}
    @Override public void stageFailed(String stage, int portFlags, int errorCode) {
        ui.post(this::switchToNativeEngine);
    }
    @Override public void connectionStarted() {
        sunshineConnected = true;
        activeEngine = "sunshine";
        // 不停原生引擎：它的控制通道还负责"电脑输入框获得焦点 → 自动弹输入法"事件。
        // 降到 480P / 10 FPS 的最低档，只保活控制与 IME 通道。
        frameEngine.setTargetBitrateKbps(800);
        frameEngine.updateStreamConfig(activeDisplayIndex, 480, 30, 10);
        ui.post(() -> {
            nativeFrameIv.setVisibility(View.GONE);
            if (h264TextureView != null) h264TextureView.setVisibility(View.INVISIBLE);
            streamSurface.setVisibility(View.VISIBLE);
        });
    }
    @Override public void connectionTerminated(int errorCode) {
        ui.post(this::switchToNativeEngine);
    }
    @Override public void connectionStatusUpdate(int connectionStatus) {}
    @Override public void displayMessage(String message) {}
    @Override public void displayTransientMessage(String message) {}
    @Override public void rumble(short c, short l, short h) {}
    @Override public void rumbleTriggers(short c, short l, short r) {}
    @Override public void setHdrMode(boolean e, byte[] m) {}
    @Override public void setMotionEventState(short c, byte m, short r) {}
    @Override public void setControllerLED(short c, byte r, byte g, byte b) {}

    private void haptic(View v) {
        if (v != null && (cfg == null || cfg.clickVibrate)) {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
        }
    }

    private static float clamp(float v, float lo, float hi) {
        return Math.max(lo, Math.min(hi, v));
    }

    private void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_SHORT).show();
    }

    // ====== 6.5 增强性能 HUD、网络切换监听与断线重连横幅 ======

    private void renderNativeHud() {
        if (statsHudTv == null || !"native".equals(activeEngine)) return;
        int w = lastHudW > 0 ? lastHudW : hostDispW;
        int h = lastHudH > 0 ? lastHudH : hostDispH;
        String resStr = w + "×" + h;
        String fpsStr = lastHudFps > 0 ? (lastHudFps + " FPS") : ("待机 " + cfg.streamFps + "Hz");
        String transport = frameEngine.getTransportSummary();
        String enc = frameEngine.getEncryptionSummary();

        String line1 = String.format(Locale.US, "%s · %s · %d ms", resStr, fpsStr, Math.max(1, lastHudRtt));
        String line2 = transport + " · " + enc;
        if (hudDetailed) {
            float decMs = frameEngine.getDecodeMs();
            String decPart = decMs > 0f ? String.format(Locale.US, " · 解码 %.1fms", decMs) : "";
            int fec = frameEngine.getFecCount();
            int nack = frameEngine.getNackCount();
            String qosPart = (fec > 0 || nack > 0) ? String.format(Locale.US, " · FEC %d/NACK %d", fec, nack) : "";
            statsHudTv.setText(line1 + "\n" + line2 + decPart + qosPart);
        } else {
            statsHudTv.setText(line1 + "\n" + line2);
        }
        lastStatsText = "分辨率：" + resStr
                + "\n帧率：" + fpsStr
                + "\n延迟：" + Math.max(1, lastHudRtt) + " ms"
                + "\n传输：" + transport + (lastHudRouteHint.isEmpty() ? "" : " (" + lastHudRouteHint + ")")
                + "\n加密：" + enc;
    }

    private void registerNetworkWatch() {
        try {
            connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (connectivityManager == null) return;
            Network active = connectivityManager.getActiveNetwork();
            lastNetHandle = active != null ? active.getNetworkHandle() : -1L;
            networkCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(@NonNull Network network) {
                    long h = network.getNetworkHandle();
                    if (lastNetHandle != -1L && h != lastNetHandle) {
                        lastNetHandle = h;
                        scheduleNetworkChangeReconnect();
                    } else if (lastNetHandle == -1L) {
                        lastNetHandle = h;
                    }
                }

                @Override
                public void onLost(@NonNull Network network) {
                    if (network.getNetworkHandle() == lastNetHandle) {
                        lastNetHandle = -1L;
                        scheduleNetworkChangeReconnect();
                    }
                }
            };
            connectivityManager.registerDefaultNetworkCallback(networkCallback);
        } catch (Throwable ignored) {
            networkCallback = null;
        }
    }

    private void unregisterNetworkWatch() {
        ConnectivityManager cm = connectivityManager;
        ConnectivityManager.NetworkCallback cb = networkCallback;
        networkCallback = null;
        if (cm != null && cb != null) {
            try { cm.unregisterNetworkCallback(cb); } catch (Throwable ignored) {}
        }
    }

    private void scheduleNetworkChangeReconnect() {
        ui.removeCallbacks(networkChangeDebounceTask);
        ui.postDelayed(networkChangeDebounceTask, 350L);
    }

    private void triggerRouteReprobe(int attempt) {
        if (!reprobing.compareAndSet(false, true)) return;
        bgExec.execute(() -> {
            try {
                PhysicalNetHelper.onNetworkChanged();
                P2PRouteManager.RouteResult res = P2PRouteManager.probeAndConnect(StreamActivity.this, cfg, false);
                if (res != null && res.reachable && !isFinishing() && !isDestroyed()) {
                    ui.post(() -> {
                        if (isFinishing() || isDestroyed()) return;
                        agentBaseUrl = res.agentBaseUrl;
                        agent.configureBaseUrl(res.agentBaseUrl, cfg.agentToken);
                        frameEngine.updateEndpoints(res.agentBaseUrl, cfg.relayUrl);
                        frameEngine.requestKeyframe();
                    });
                }
            } catch (Throwable ignored) {
            } finally {
                reprobing.set(false);
            }
        });
    }

    private void updateReconnectBannerMargin() {
        if (reconnectBanner == null) return;
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) reconnectBanner.getLayoutParams();
        int targetTop = (isPortrait && cfg != null && cfg.showHud) ? dp(56) : dp(12);
        if (lp.topMargin != targetTop) {
            lp.topMargin = targetTop;
            reconnectBanner.setLayoutParams(lp);
        }
    }

    private void showReconnectingBanner(int attempt) {
        if (reconnectBanner == null) return;
        ui.removeCallbacks(hideRecoveredBannerTask);
        reconnectBannerShowing = true;
        String txt = attempt > 1
                ? String.format(Locale.US, "网络波动，正在重新连接... (第%d次)", attempt)
                : "网络波动，正在重新连接...";
        reconnectBannerTv.setText(txt);
        if (reconnectIconIv != null) {
            reconnectIconIv.setImageResource(R.drawable.ic_nn_reconnect_16);
            reconnectIconIv.setColorFilter(getColor(R.color.nn_amber_warn_dark));
            if (reconnectSpinAnim == null) {
                reconnectSpinAnim = ObjectAnimator.ofFloat(reconnectIconIv, View.ROTATION, 0f, 360f);
                reconnectSpinAnim.setDuration(1100L);
                reconnectSpinAnim.setRepeatCount(ValueAnimator.INFINITE);
                reconnectSpinAnim.setInterpolator(new LinearInterpolator());
            }
            if (!reconnectSpinAnim.isRunning()) reconnectSpinAnim.start();
        }
        if (btnReconnectNow != null) btnReconnectNow.setVisibility(View.VISIBLE);
        if (inPip) return;
        if (reconnectBanner.getVisibility() != View.VISIBLE) {
            reconnectBanner.animate().cancel();
            reconnectBanner.setVisibility(View.VISIBLE);
            reconnectBanner.setAlpha(0f);
            reconnectBanner.setTranslationY(-dp(20));
            reconnectBanner.animate()
                    .alpha(1f)
                    .translationY(0f)
                    .setDuration(260L)
                    .setInterpolator(Ui.spring(this))
                    .start();
        }
    }

    private void showRecoveredBanner() {
        if (reconnectBanner == null) return;
        ui.removeCallbacks(hideRecoveredBannerTask);
        if (reconnectSpinAnim != null) {
            reconnectSpinAnim.cancel();
            if (reconnectIconIv != null) reconnectIconIv.setRotation(0f);
        }
        if (reconnectIconIv != null) {
            reconnectIconIv.setImageResource(R.drawable.ic_nn_check_16);
            reconnectIconIv.setColorFilter(getColor(R.color.nn_green_online));
        }
        if (btnReconnectNow != null) btnReconnectNow.setVisibility(View.GONE);
        reconnectBannerTv.setText("连接已恢复，正在同步画面");
        ui.postDelayed(hideRecoveredBannerTask, 1500L);
    }

    private void hideReconnectBanner() {
        reconnectBannerShowing = false;
        if (reconnectSpinAnim != null) {
            reconnectSpinAnim.cancel();
            if (reconnectIconIv != null) reconnectIconIv.setRotation(0f);
        }
        if (reconnectBanner == null || reconnectBanner.getVisibility() != View.VISIBLE) return;
        reconnectBanner.animate().cancel();
        reconnectBanner.animate()
                .alpha(0f)
                .translationY(-dp(16))
                .setDuration(200L)
                .setInterpolator(Ui.ease(this))
                .withEndAction(() -> {
                    if (!isFinishing() && !isDestroyed()) {
                        reconnectBanner.setVisibility(View.GONE);
                    }
                })
                .start();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        dismissActiveDialog();
        unregisterNetworkWatch();
        stopCursorFling();
        if (kbShiftAnim != null) {
            kbShiftAnim.cancel();
            kbShiftAnim = null;
        }
        if (zoomBounceAnim != null) {
            zoomBounceAnim.cancel();
            zoomBounceAnim = null;
        }
        if (reconnectSpinAnim != null) {
            reconnectSpinAnim.cancel();
            reconnectSpinAnim = null;
        }
        if (reconnectBanner != null) {
            reconnectBanner.animate().cancel();
        }
        if (imeGlobalLayoutListener != null && getWindow() != null && getWindow().getDecorView() != null) {
            getWindow().getDecorView().getViewTreeObserver().removeOnGlobalLayoutListener(imeGlobalLayoutListener);
            imeGlobalLayoutListener = null;
        }
        if (streamRoot != null) {
            ViewCompat.setOnApplyWindowInsetsListener(streamRoot, null);
            if (rootLayoutListener != null) {
                streamRoot.removeOnLayoutChangeListener(rootLayoutListener);
                rootLayoutListener = null;
            }
        }
        if (streamViewportArea != null && viewportLayoutListener != null) {
            streamViewportArea.removeOnLayoutChangeListener(viewportLayoutListener);
            viewportLayoutListener = null;
        }
        if (streamSurface != null && sunshineCallbackRegistered) {
            streamSurface.getHolder().removeCallback(this);
            sunshineCallbackRegistered = false;
        }
        if (h264TextureView != null) {
            h264TextureView.setSurfaceTextureListener(null);
        }
        if (keyboardDock != null) {
            keyboardDock.releaseForLifecycle();
            keyboardDock.detachImeBridge();
        }
        ui.removeCallbacksAndMessages(null);
        if (gesture != null) gesture.cancelAll();

        // 先清 ImageView 引用再回收 Bitmap 与停止引擎，避免绘制已 recycle 的 Bitmap
        if (nativeFrameIv != null) nativeFrameIv.setImageDrawable(null);
        if (pointerCursorIv != null) pointerCursorIv.setImageDrawable(null);
        for (Bitmap b : cursorCache.values()) {
            if (b != null && !b.isRecycled()) {
                try { b.recycle(); } catch (Exception ignored) {}
            }
        }
        cursorCache.clear();

        frameEngine.detachH264Surface();
        frameEngine.stop();
        if (h264Surface != null) {
            try { h264Surface.release(); } catch (Exception ignored) {}
            h264Surface = null;
        }
        if (nvConn != null) {
            try { nvConn.stop(); } catch (Exception ignored) {}
            nvConn = null;
        }
        videoRenderer = null;
        audioRenderer = null;
        bgExec.shutdownNow();
    }
}
