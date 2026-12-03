package com.yg.nnremote.core;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.os.Handler;
import android.os.Looper;
import android.view.Surface;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.InputStream;
import java.net.URLEncoder;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

import okhttp3.Call;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;

/**
 * 原生高速二进制流 (NNF2 增量脏矩形 / NNF3 H.264 硬件流) + 物理网卡直连 + 持久控制 WebSocket 引擎：
 * - 彻底绕过 VPN (tun0) 与系统代理，走物理 Wi-Fi / 蜂窝网卡直连；
 * - 支持网络瞬断 / Wi-Fi↔5G 切换时的指数退避自动重连、自动重新探测选路，通道恢复后自动发送 PLI 请求关键帧；
 * - sessionGen 代次隔离 + OkHttp Call 取消 + 三缓冲 Bitmap 回收，杜绝重启/退出泄漏。
 */
public class NativeFrameStreamEngine {

    public enum ConnState {
        CONNECTING,
        CONNECTED,
        RECONNECTING
    }

    public interface Listener {
        void onFrame(Bitmap bmp, int srcW, int srcH, int seq, String cursorShape);
        void onCursor(String cursorShape);
        void onStats(int fps, int rttMs, int srcW, int srcH, String routeHint);
        void onRouteFallback(String newBaseUrl);
        default void onImeEvent(boolean open, float ny, float nh, int seq, String reason) {}
        default void onHardwareVideoActive(boolean active, int srcW, int srcH) {}
        default void onConnectionStateChanged(ConnState state, int attempt, long nextRetryMs, String reason) {}
        default void onNeedRouteReprobe(int attempt) {}
    }

    private static final class RawNnf2Job {
        final byte[] data;
        final int offset;
        final int length;
        final boolean isKeyframe;

        RawNnf2Job(byte[] data, int offset, int length, boolean isKeyframe) {
            this.data = data;
            this.offset = offset;
            this.length = length;
            this.isKeyframe = isKeyframe;
        }
    }

    private static final int FLAG_UNCHANGED = 0x01;
    private static final int FLAG_KEYFRAME = 0x02;
    private static final int FLAG_DELTA = 0x04;
    private static final MediaType JSON_MT = MediaType.parse("application/json; charset=utf-8");

    private static final long HEARTBEAT_STALL_MS = 4800L;
    private static final long CLOUD_COOLDOWN_AFTER_DROP_MS = 15_000L;
    private static final long P2P_REPROMOTE_STABLE_MS = 2_500L;
    private static final int P2P_REPROMOTE_MIN_PONGS = 4;

    private static final String[] CURSOR_NAMES = {
            "arrow", "ibeam", "wait", "cross", "up_arrow",
            "size_nwse", "size_nesw", "size_we", "size_ns", "size_all",
            "no", "hand", "app_starting", "help"
    };

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final AtomicBoolean running = new AtomicBoolean(false);
    private final AtomicInteger sessionGen = new AtomicInteger(0);
    private final AtomicBoolean paused = new AtomicBoolean(false);
    private final AtomicBoolean reconnectRequested = new AtomicBoolean(false);
    private final AtomicInteger consecutiveStreamErr = new AtomicInteger(0);
    private final AtomicInteger reconnectAttempt = new AtomicInteger(0);
    private final AtomicInteger decodedFramesInWindow = new AtomicInteger(0);
    private final AtomicInteger unchangedInWindow = new AtomicInteger(0);
    private final byte[] decodeTempBuf = new byte[64 * 1024];

    private volatile String activeBaseUrl = "";
    private volatile String primaryBaseUrl = "";
    private volatile String fallbackRelayUrl = "";
    private volatile String token = "";
    private volatile Listener listener;

    private volatile int displayIndex = 0;
    private volatile int maxWidth = 1280;
    private volatile int quality = 66;
    private volatile int targetFps = 60;
    private volatile int bitrateKbps = 0;
    private volatile int lastEncH = 0;
    private volatile int lastSrcW = 2560;
    private volatile int lastSrcH = 1440;
    private volatile int lastRttMs = 30;
    private volatile String lastCursorShape = "arrow";

    // Connection & backoff state
    private volatile ConnState connState = ConnState.CONNECTING;
    private volatile boolean everConnected = false;
    private volatile long lastDataActivityMs = 0L;
    private volatile long lastReprobeDispatchMs = 0L;
    private volatile long nextWsRetryMs = 0L;
    private final AtomicInteger wsRetryCount = new AtomicInteger(0);

    // Triple-buffer composite state
    private final Bitmap[] ringBufs = new Bitmap[3];
    private int ringHead = 0;
    private int compW = 0, compH = 0;
    private Bitmap frontBmp = null;

    // Input & Control WebSocket
    private final Object moveLock = new Object();
    private volatile boolean hasPendingMove = false;
    private volatile float pendingNx = 0.5f;
    private volatile float pendingNy = 0.5f;
    private final BlockingQueue<JSONObject> controlQueue = new LinkedBlockingQueue<>();

    private final Object wsLock = new Object();
    private volatile WebSocket activeWs = null;
    private volatile boolean wsReady = false;
    private volatile String wsTargetBase = "";
    private volatile Call activeStreamCall = null;
    private volatile Response activeStreamResp = null;

    private final UdpP2PClient udpP2P = new UdpP2PClient();
    private final H264HardwareDecoder h264Decoder = new H264HardwareDecoder();
    private final Object compositeLock = new Object();
    private volatile long lastUdpFrameMs = 0L;
    private volatile boolean p2pLockedRoute = false;
    private volatile long cloudCooldownUntilMs = 0L;
    private volatile boolean hardwareVideoShown = false;
    private final BlockingQueue<RawNnf2Job> udpDecodeQueue = new LinkedBlockingQueue<>();
    private final AtomicInteger lastImeSeq = new AtomicInteger(-1);

    private Thread udpDecodeThread;
    private Thread streamThread;
    private Thread controlThread;
    private Thread moveThread;
    private Thread statsThread;

    /** 指数退避计算（纯函数，支持单元测试）：1s -> 2s -> 4s -> 8s -> 15s 上限。 */
    public static long computeBackoffMs(int attempt) {
        if (attempt <= 1) return 1000L;
        int shift = Math.min(4, attempt - 1);
        long delay = 1000L << shift;
        return Math.min(15_000L, delay);
    }

    public int getEncodedHeight() { return lastEncH; }
    public int getLastSrcWidth() { return lastSrcW; }
    public int getLastSrcHeight() { return lastSrcH; }
    public float getDecodeMs() { return h264Decoder.getLastDecodeMs(); }
    public int getFecCount() { return udpP2P.getFecRecoveredCount(); }
    public int getNackCount() { return udpP2P.getNackSentCount(); }
    public ConnState getConnState() { return connState; }

    /** HUD 传输方式标签：UDP-P2P(LAN) / UDP-P2P / HTTP/WS(LAN) / Relay/WS。 */
    public String getTransportSummary() {
        if (p2pLockedRoute && udpP2P.isConnected()) {
            return udpP2P.isActiveLan() ? "UDP-P2P(LAN)" : "UDP-P2P";
        }
        String host = PhysicalNetHelper.extractHost(activeBaseUrl);
        if (PhysicalNetHelper.isPrivateLanHost(host) || PhysicalNetHelper.isLoopbackHost(host)) {
            return wsReady ? "LAN/WS" : "LAN/HTTP";
        }
        return wsReady ? "Relay/WS" : "Relay/HTTP";
    }

    /** HUD 加密状态标签：AES-GCM / TLS / 明文。 */
    public String getEncryptionSummary() {
        if (p2pLockedRoute && udpP2P.isConnected()) {
            return udpP2P.isSecureControlActive() ? "AES-GCM" : "明文UDP";
        }
        if (activeBaseUrl != null && activeBaseUrl.startsWith("https://")) {
            return "TLS";
        }
        return udpP2P.isSecureControlActive() ? "AES-GCM" : "局域网明文";
    }

    public void setTargetBitrateKbps(int kbps) {
        this.bitrateKbps = Math.max(0, kbps);
    }

    public void setSecureControl(boolean enabled) {
        udpP2P.setSecureControl(enabled);
    }

    public void attachH264Surface(Surface surface) {
        h264Decoder.attachSurface(surface);
        udpP2P.setPreferH264(surface != null && surface.isValid());
        if (surface != null && surface.isValid() && udpP2P.isConnected()) {
            udpP2P.requestKeyframe();
        }
    }

    public void detachH264Surface() {
        h264Decoder.detachSurface();
        hardwareVideoShown = false;
    }

    /** 切后台非 PiP 时暂停拉流，切回前台时立即恢复并发送 PLI 请求关键帧。 */
    public void setPaused(boolean isPaused) {
        boolean prev = paused.getAndSet(isPaused);
        if (prev == isPaused || !running.get()) return;
        if (isPaused) {
            udpP2P.setStreamWanted(false);
            closeStreamRespQuiet();
        } else {
            lastDataActivityMs = System.currentTimeMillis();
            if (udpP2P.isConnected()) {
                udpP2P.setStreamWanted(true);
                udpP2P.requestKeyframe();
            } else {
                reconnectRequested.set(true);
                closeStreamRespQuiet();
            }
        }
    }

    /** 外部检测到网络切换（Wi-Fi↔5G）或用户点击重试时，立即重置退避并重新探测选路。 */
    public void triggerImmediateReconnect(String reason) {
        if (!running.get()) return;
        PhysicalNetHelper.onNetworkChanged();
        reconnectAttempt.set(0);
        wsRetryCount.set(0);
        nextWsRetryMs = 0L;
        lastReprobeDispatchMs = 0L;
        p2pLockedRoute = false;
        cloudCooldownUntilMs = 0L;
        reconnectRequested.set(true);
        closeStreamRespQuiet();
        closeWsQuiet();
        udpP2P.notifyNetworkChanged();
        enterReconnecting(reason == null ? "网络切换" : reason, true);
    }

    /** 重探选路成功后热更新主备地址，切回通道后自动发送 PLI 恢复画面。 */
    public void updateEndpoints(String newPrimaryUrl, String newRelayUrl) {
        if (!running.get()) return;
        String np = normalize(newPrimaryUrl);
        String nr = normalize(newRelayUrl);
        if (!np.isEmpty()) this.primaryBaseUrl = np;
        if (!nr.isEmpty()) this.fallbackRelayUrl = nr;
        String target = !this.primaryBaseUrl.isEmpty() ? this.primaryBaseUrl : this.fallbackRelayUrl;
        if (target.isEmpty()) return;

        boolean changed = !target.equals(this.activeBaseUrl);
        this.activeBaseUrl = target;
        String sig = !this.fallbackRelayUrl.isEmpty() ? this.fallbackRelayUrl : this.activeBaseUrl;
        udpP2P.updateSignalBaseUrl(sig);
        if (changed) {
            consecutiveStreamErr.set(0);
            wsRetryCount.set(0);
            nextWsRetryMs = 0L;
            closeWsQuiet();
            reconnectRequested.set(true);
            closeStreamRespQuiet();
            udpP2P.notifyNetworkChanged();
        } else if (udpP2P.isConnected()) {
            udpP2P.requestKeyframe();
        }
    }

    public void requestKeyframe() {
        if (!running.get()) return;
        if (udpP2P.isConnected()) {
            udpP2P.requestKeyframe();
        }
        sendStreamConfigInternal();
    }

    public synchronized void start(String primaryUrl, String relayUrl, String authToken,
                                   int initDisplayIdx, int initMaxWidth, int initQuality, int initFps, Listener cb) {
        stop();
        this.primaryBaseUrl = normalize(primaryUrl);
        this.fallbackRelayUrl = normalize(relayUrl);
        this.activeBaseUrl = !this.primaryBaseUrl.isEmpty() ? this.primaryBaseUrl : this.fallbackRelayUrl;
        this.token = authToken == null ? "" : authToken;
        this.displayIndex = Math.max(0, initDisplayIdx);
        this.maxWidth = Math.max(480, Math.min(2560, initMaxWidth)) & ~1;
        this.quality = Math.max(30, Math.min(95, initQuality));
        this.targetFps = Math.max(10, Math.min(144, initFps));
        this.listener = cb;

        consecutiveStreamErr.set(0);
        reconnectAttempt.set(0);
        wsRetryCount.set(0);
        nextWsRetryMs = 0L;
        decodedFramesInWindow.set(0);
        unchangedInWindow.set(0);
        reconnectRequested.set(false);
        paused.set(false);
        controlQueue.clear();
        udpDecodeQueue.clear();
        lastImeSeq.set(-1);
        hasPendingMove = false;
        lastUdpFrameMs = 0L;
        p2pLockedRoute = false;
        cloudCooldownUntilMs = 0L;
        hardwareVideoShown = false;
        everConnected = false;
        connState = ConnState.CONNECTING;
        lastDataActivityMs = System.currentTimeMillis();
        lastReprobeDispatchMs = 0L;

        final int gen = sessionGen.incrementAndGet();
        running.set(true);

        h264Decoder.start(new H264HardwareDecoder.Callback() {
            @Override
            public void onFrameRendered(int srcW, int srcH, int frameW, int frameH, String cursorShape) {
                if (!isSessionAlive(gen)) return;
                lastSrcW = srcW;
                lastSrcH = srcH;
                lastEncH = frameH;
                decodedFramesInWindow.incrementAndGet();
                markChannelHealthy();
                boolean newlyActive = !hardwareVideoShown;
                hardwareVideoShown = true;
                boolean curChanged = cursorShape != null && !cursorShape.equals(lastCursorShape);
                if (curChanged) lastCursorShape = cursorShape;
                Listener lcb = listener;
                if (lcb != null && (newlyActive || curChanged)) {
                    final String fcur = lastCursorShape;
                    final int fw = srcW, fh = srcH;
                    ui.post(() -> {
                        if (!isSessionAlive(gen)) return;
                        if (newlyActive) lcb.onHardwareVideoActive(true, fw, fh);
                        if (curChanged) lcb.onCursor(fcur);
                    });
                }
            }

            @Override
            public void onNeedKeyframe() {
                if (isSessionAlive(gen) && udpP2P.isConnected()) {
                    udpP2P.requestKeyframe();
                }
            }
        });

        String signalUrl = !this.fallbackRelayUrl.isEmpty() ? this.fallbackRelayUrl : this.activeBaseUrl;
        udpP2P.setPreferH264(h264Decoder.hasValidSurface());
        udpP2P.setEventHandler(this::handleServerEvent);
        udpP2P.start(signalUrl, this.token, offerMsg -> {
            WebSocket ws = activeWs;
            return wsReady && ws != null && ws.send(offerMsg.toString());
        }, this::enqueueUdpNnf2Packet);

        udpDecodeThread = new Thread(() -> udpDecodeLoop(gen), "NN-FrameDecoder-" + gen);
        streamThread = new Thread(() -> streamWorkerLoop(gen), "NN-BinStream-" + gen);
        controlThread = new Thread(() -> controlSenderLoop(gen), "NN-CtrlSender-" + gen);
        moveThread = new Thread(() -> moveSenderLoop(gen), "NN-MoveSender-" + gen);
        statsThread = new Thread(() -> wsKeepAliveAndStatsLoop(gen), "NN-CtrlStats-" + gen);

        udpDecodeThread.start();
        streamThread.start();
        controlThread.start();
        moveThread.start();
        statsThread.start();
    }

    public synchronized void stop() {
        sessionGen.incrementAndGet();
        running.set(false);
        paused.set(false);
        p2pLockedRoute = false;
        hardwareVideoShown = false;
        listener = null;
        ui.removeCallbacksAndMessages(null);

        h264Decoder.stop();
        udpP2P.stop();
        controlQueue.clear();
        udpDecodeQueue.clear();
        closeStreamRespQuiet();
        closeWsQuiet();

        interruptQuiet(udpDecodeThread);
        interruptQuiet(streamThread);
        interruptQuiet(controlThread);
        interruptQuiet(moveThread);
        interruptQuiet(statsThread);
        udpDecodeThread = null;
        streamThread = null;
        controlThread = null;
        moveThread = null;
        statsThread = null;

        synchronized (compositeLock) {
            frontBmp = null;
            compW = 0;
            compH = 0;
            for (int i = 0; i < ringBufs.length; i++) {
                Bitmap b = ringBufs[i];
                ringBufs[i] = null;
                if (b != null && !b.isRecycled()) {
                    try { b.recycle(); } catch (Exception ignored) {}
                }
            }
        }
    }

    private static void interruptQuiet(Thread t) {
        if (t != null) {
            try { t.interrupt(); } catch (Exception ignored) {}
        }
    }

    private boolean isSessionAlive(int gen) {
        return running.get() && sessionGen.get() == gen;
    }

    private void markChannelHealthy() {
        lastDataActivityMs = System.currentTimeMillis();
        everConnected = true;
        boolean wasReconnecting = (connState != ConnState.CONNECTED);
        if (wasReconnecting) {
            connState = ConnState.CONNECTED;
            reconnectAttempt.set(0);
            wsRetryCount.set(0);
            nextWsRetryMs = 0L;
            if (udpP2P.isConnected()) {
                udpP2P.requestKeyframe();
            }
            notifyConnState(ConnState.CONNECTED, 0, 0L, "已恢复");
        }
    }

    private void enterReconnecting(String reason, boolean immediateReprobe) {
        if (!running.get() || paused.get()) return;
        int attempt = reconnectAttempt.incrementAndGet();
        long backoff = computeBackoffMs(attempt);
        connState = ConnState.RECONNECTING;
        notifyConnState(ConnState.RECONNECTING, attempt, backoff, reason);

        long now = System.currentTimeMillis();
        if (immediateReprobe || (now - lastReprobeDispatchMs) >= Math.max(2500L, backoff)) {
            lastReprobeDispatchMs = now;
            final Listener cb = listener;
            final int gen = sessionGen.get();
            if (cb != null) {
                ui.post(() -> {
                    if (isSessionAlive(gen)) cb.onNeedRouteReprobe(attempt);
                });
            }
        }
    }

    private void notifyConnState(ConnState st, int attempt, long nextRetryMs, String reason) {
        final Listener cb = listener;
        final int gen = sessionGen.get();
        if (cb != null) {
            ui.post(() -> {
                if (isSessionAlive(gen)) {
                    cb.onConnectionStateChanged(st, attempt, nextRetryMs, reason);
                }
            });
        }
    }

    public void updateStreamConfig(int dispIdx, int mw, int q, int fps) {
        this.displayIndex = Math.max(0, dispIdx);
        this.maxWidth = Math.max(480, Math.min(2560, mw)) & ~1;
        this.quality = Math.max(30, Math.min(95, q));
        this.targetFps = Math.max(10, Math.min(144, fps));
        if (!sendStreamConfigInternal()) {
            reconnectRequested.set(true);
            closeStreamRespQuiet();
        }
    }

    private boolean sendStreamConfigInternal() {
        try {
            JSONObject cfgMsg = new JSONObject();
            cfgMsg.put("t", "stream_cfg");
            cfgMsg.put("display_index", this.displayIndex);
            cfgMsg.put("max_width", this.maxWidth);
            cfgMsg.put("quality", this.quality);
            cfgMsg.put("fps", this.targetFps);
            if (this.bitrateKbps > 0) cfgMsg.put("bitrate_kbps", this.bitrateKbps);
            if (udpP2P.isConnected()) {
                controlQueue.offer(cfgMsg);
                udpP2P.requestKeyframe();
                return true;
            }
            if (wsReady && activeWs != null) {
                controlQueue.offer(cfgMsg);
                return true;
            }
        } catch (Exception ignored) {}
        return false;
    }

    public String getActiveBaseUrl() { return activeBaseUrl; }
    public boolean isControlWsReady() { return wsReady; }
    public boolean isControlReady() { return running.get() && (wsReady || udpP2P.isConnected()); }

    public void sendMouseAbs(float nx, float ny) {
        synchronized (moveLock) {
            pendingNx = nx;
            pendingNy = ny;
            hasPendingMove = true;
        }
    }

    public void sendMouseActionAbs(String ev, float nx, float ny, String btn, int dispIdx) {
        synchronized (moveLock) {
            hasPendingMove = false;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "mouse_abs");
            obj.put("ev", ev);
            obj.put("nx", nx);
            obj.put("ny", ny);
            obj.put("btn", btn == null ? "left" : btn);
            obj.put("display_index", dispIdx);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseRel(float dx, float dy) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "mouse_rel");
            obj.put("dx", dx);
            obj.put("dy", dy);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseBtn(String btn, boolean down) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "mouse_btn");
            obj.put("ev", down ? "down" : "up");
            obj.put("btn", btn == null ? "left" : btn);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendWheel(int dy) { sendWheel(0, dy); }

    public void sendWheel(int dx, int dy) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "wheel");
            obj.put("dy", dy);
            if (dx != 0) obj.put("dx", dx);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendKey(Object key, String action, String[] modifiers) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "key");
            obj.put("k", key);
            obj.put("ev", action);
            if (modifiers != null && modifiers.length > 0) {
                JSONArray arr = new JSONArray();
                for (String m : modifiers) arr.put(m);
                obj.put("mods", arr);
            }
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendUnicodeText(String text) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "text");
            obj.put("s", text == null ? "" : text);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    public void sendSystemAction(String action) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("t", "shortcut");
            obj.put("a", action);
            controlQueue.offer(obj);
        } catch (Exception ignored) {}
    }

    private void streamWorkerLoop(int gen) {
        int streamFailStreak = 0;
        while (isSessionAlive(gen)) {
            if (paused.get() || isUdpStreamHealthy()) {
                streamFailStreak = 0;
                sleepQuiet(150);
                continue;
            }
            String base = activeBaseUrl;
            if (base.isEmpty()) {
                sleepQuiet(250);
                continue;
            }
            reconnectRequested.set(false);
            String url = base + "/api/stream.bin?display_index=" + displayIndex
                    + "&max_width=" + maxWidth
                    + "&quality=" + quality
                    + "&fps=" + targetFps;
            try {
                OkHttpClient cli = PhysicalNetHelper.getStreamClientForUrl(base);
                Request req = new Request.Builder()
                        .url(url)
                        .header("X-NN-Token", token)
                        .header("Cache-Control", "no-store")
                        .get()
                        .build();

                Call call = cli.newCall(req);
                activeStreamCall = call;
                try (Response resp = call.execute()) {
                    activeStreamResp = resp;
                    int code = resp.code();
                    if (code == 404) {
                        pullLegacyPreviewLoop(base, gen);
                        continue;
                    }
                    ResponseBody body = resp.body();
                    if (code != 200 || body == null) {
                        streamFailStreak++;
                        recordFailureAndMaybeFallback(base);
                        if (streamFailStreak >= 2) {
                            enterReconnecting("流通道响应 " + code, false);
                        }
                        sleepQuiet(computeBackoffMs(streamFailStreak));
                        continue;
                    }
                    streamFailStreak = 0;
                    consecutiveStreamErr.set(0);
                    markChannelHealthy();
                    InputStream rawIs = body.byteStream();
                    DataInputStream dis = new DataInputStream(new BufferedInputStream(rawIs, 65536));
                    byte[] magic = new byte[4];
                    while (isSessionAlive(gen) && !paused.get() && !reconnectRequested.get() && !isUdpStreamHealthy()) {
                        dis.readFully(magic);
                        if (magic[0] != 'N' || magic[1] != 'N' || magic[2] != 'F' || magic[3] != '2') {
                            break;
                        }
                        int seq = dis.readInt();
                        int origW = dis.readUnsignedShort();
                        int origH = dis.readUnsignedShort();
                        int frameW = dis.readUnsignedShort();
                        int frameH = dis.readUnsignedShort();
                        int patchX = dis.readUnsignedShort();
                        int patchY = dis.readUnsignedShort();
                        int cursorId = dis.readUnsignedByte();
                        int flags = dis.readUnsignedByte();
                        int payloadLen = dis.readInt();

                        if (payloadLen < 0 || payloadLen > 16 * 1024 * 1024) {
                            break;
                        }
                        byte[] payload = payloadLen > 0 ? new byte[payloadLen] : null;
                        if (payloadLen > 0) {
                            dis.readFully(payload);
                        }
                        processNnf2Fields(gen, seq, origW, origH, frameW, frameH, patchX, patchY,
                                cursorId, flags, payload, 0, payloadLen);
                    }
                } finally {
                    activeStreamResp = null;
                    activeStreamCall = null;
                }
            } catch (Exception e) {
                if (isSessionAlive(gen) && !paused.get() && !reconnectRequested.get() && !isUdpStreamHealthy()) {
                    streamFailStreak++;
                    recordFailureAndMaybeFallback(base);
                    if (streamFailStreak >= 2 || everConnected) {
                        enterReconnecting("网络波动", false);
                    }
                    sleepQuiet(computeBackoffMs(streamFailStreak));
                }
            }
        }
    }

    private void evaluateTransportRoute() {
        long now = System.currentTimeMillis();
        boolean udpConn = udpP2P.isConnected();
        if (p2pLockedRoute) {
            if (!udpConn) {
                p2pLockedRoute = false;
                cloudCooldownUntilMs = now + CLOUD_COOLDOWN_AFTER_DROP_MS;
                udpP2P.setStreamWanted(false);
                if (hardwareVideoShown) {
                    hardwareVideoShown = false;
                    Listener cb = listener;
                    final int gen = sessionGen.get();
                    if (cb != null) {
                        ui.post(() -> {
                            if (isSessionAlive(gen)) cb.onHardwareVideoActive(false, lastSrcW, lastSrcH);
                        });
                    }
                }
                // UDP 突然断流时提示重连/平滑切回备用流
                if (everConnected && !paused.get()) {
                    enterReconnecting("P2P 通道中断，正在重连", false);
                }
            }
        } else {
            if (udpConn && !paused.get()) {
                boolean initialConnect = (cloudCooldownUntilMs == 0L);
                boolean cooldownPassed = (now >= cloudCooldownUntilMs);
                long connAge = udpP2P.getConnectedSinceMs() > 0L ? (now - udpP2P.getConnectedSinceMs()) : 0L;
                boolean stableEnough = initialConnect
                        || (cooldownPassed && connAge >= P2P_REPROMOTE_STABLE_MS
                        && udpP2P.getHealthyPongCount() >= P2P_REPROMOTE_MIN_PONGS);
                if (stableEnough) {
                    p2pLockedRoute = true;
                    udpP2P.setStreamWanted(true);
                    udpP2P.requestKeyframe();
                    markChannelHealthy();
                    if (activeStreamResp != null || activeStreamCall != null) {
                        closeStreamRespQuiet();
                    }
                }
            }
        }
    }

    private boolean isUdpStreamHealthy() {
        evaluateTransportRoute();
        return p2pLockedRoute;
    }

    private void enqueueUdpNnf2Packet(byte[] pkt, int off, int len) {
        if (!running.get() || paused.get() || pkt == null || len < 26 || off < 0 || off + len > pkt.length) return;
        boolean isNnf3 = (pkt[off] == 'N' && pkt[off + 1] == 'N' && pkt[off + 2] == 'F' && pkt[off + 3] == '3');
        boolean isNnf2 = (!isNnf3 && pkt[off] == 'N' && pkt[off + 1] == 'N' && pkt[off + 2] == 'F' && pkt[off + 3] == '2');
        if (!isNnf3 && !isNnf2) return;

        lastUdpFrameMs = System.currentTimeMillis();
        evaluateTransportRoute();
        if (!p2pLockedRoute) return;
        if (activeStreamResp != null || activeStreamCall != null) {
            closeStreamRespQuiet();
        }
        markChannelHealthy();

        if (isNnf3) {
            ByteBuffer bb = ByteBuffer.wrap(pkt, off, len).order(ByteOrder.BIG_ENDIAN);
            int origW = bb.getShort(off + 8) & 0xFFFF;
            int origH = bb.getShort(off + 10) & 0xFFFF;
            int frameW = bb.getShort(off + 12) & 0xFFFF;
            int frameH = bb.getShort(off + 14) & 0xFFFF;
            int cursorId = pkt[off + 20] & 0xFF;
            int flags = pkt[off + 21] & 0xFF;
            int payloadLen = bb.getInt(off + 22);
            if (payloadLen < 0 || 26 + payloadLen > len) return;

            lastSrcW = origW;
            lastSrcH = origH;
            String cursorShape = (cursorId >= 0 && cursorId < CURSOR_NAMES.length)
                    ? CURSOR_NAMES[cursorId] : "arrow";
            if (flags == FLAG_UNCHANGED || payloadLen == 0) {
                unchangedInWindow.incrementAndGet();
                if (!cursorShape.equals(lastCursorShape)) {
                    lastCursorShape = cursorShape;
                    Listener cb = listener;
                    final int gen = sessionGen.get();
                    if (cb != null) {
                        ui.post(() -> {
                            if (isSessionAlive(gen)) cb.onCursor(cursorShape);
                        });
                    }
                }
                return;
            }
            if (!h264Decoder.hasValidSurface()) {
                udpP2P.setPreferH264(false);
                return;
            }
            byte[] ownedPayload = new byte[payloadLen];
            System.arraycopy(pkt, off + 26, ownedPayload, 0, payloadLen);
            h264Decoder.submitFrame(
                    ownedPayload, 0, payloadLen,
                    origW, origH, frameW, frameH,
                    flags == FLAG_KEYFRAME, cursorShape
            );
            return;
        }

        int flags = pkt[off + 21] & 0xFF;
        byte[] owned;
        int ownedOff;
        if (off == 0 && len == pkt.length) {
            owned = pkt;
            ownedOff = 0;
        } else {
            owned = new byte[len];
            System.arraycopy(pkt, off, owned, 0, len);
            ownedOff = 0;
        }
        if (flags == FLAG_KEYFRAME) {
            udpDecodeQueue.clear();
        } else if (udpDecodeQueue.size() >= 6) {
            udpDecodeQueue.clear();
            udpP2P.requestKeyframe();
            return;
        }
        udpDecodeQueue.offer(new RawNnf2Job(owned, ownedOff, len, flags == FLAG_KEYFRAME));
    }

    private void udpDecodeLoop(int gen) {
        while (isSessionAlive(gen)) {
            try {
                RawNnf2Job job = udpDecodeQueue.poll(150, TimeUnit.MILLISECONDS);
                if (job == null || !isSessionAlive(gen)) continue;
                handleUdpNnf2Packet(gen, job.data, job.offset, job.length);
            } catch (InterruptedException ignored) {
                if (!isSessionAlive(gen)) break;
            } catch (Exception ignored) {}
        }
    }

    private void handleServerEvent(JSONObject ev) {
        if (ev == null || !running.get()) return;
        String t = ev.optString("t");
        if ("ime".equals(t)) {
            dispatchImeObject(ev);
        }
    }

    private void dispatchImeObject(JSONObject ime) {
        if (ime == null || !running.get()) return;
        int seq = ime.optInt("seq", 0);
        if (seq <= 0) return;
        int prev = lastImeSeq.get();
        if (seq == prev) return;
        if (seq < prev && (prev - seq) < 1000) return;
        if (!lastImeSeq.compareAndSet(prev, seq)) return;
        boolean open = ime.optBoolean("open", false);
        float ny = (float) ime.optDouble("ny", 0.5);
        float nh = (float) ime.optDouble("nh", 0.06);
        String reason = ime.optString("reason", "");
        Listener cb = listener;
        final int gen = sessionGen.get();
        if (cb != null) {
            ui.post(() -> {
                if (isSessionAlive(gen)) cb.onImeEvent(open, ny, nh, seq, reason);
            });
        }
    }

    private void handleUdpNnf2Packet(int gen, byte[] pkt, int off, int len) {
        if (!isSessionAlive(gen) || pkt == null || len < 26 || off < 0 || off + len > pkt.length) return;
        if (pkt[off] != 'N' || pkt[off + 1] != 'N' || pkt[off + 2] != 'F' || pkt[off + 3] != '2') return;
        ByteBuffer bb = ByteBuffer.wrap(pkt, off, len).order(ByteOrder.BIG_ENDIAN);
        int seq = bb.getInt(off + 4);
        int origW = bb.getShort(off + 8) & 0xFFFF;
        int origH = bb.getShort(off + 10) & 0xFFFF;
        int frameW = bb.getShort(off + 12) & 0xFFFF;
        int frameH = bb.getShort(off + 14) & 0xFFFF;
        int patchX = bb.getShort(off + 16) & 0xFFFF;
        int patchY = bb.getShort(off + 18) & 0xFFFF;
        int cursorId = pkt[off + 20] & 0xFF;
        int flags = pkt[off + 21] & 0xFF;
        int payloadLen = bb.getInt(off + 22);
        if (payloadLen < 0 || 26 + payloadLen > len) return;

        lastUdpFrameMs = System.currentTimeMillis();
        if (activeStreamResp != null || activeStreamCall != null) {
            closeStreamRespQuiet();
        }
        processNnf2Fields(gen, seq, origW, origH, frameW, frameH, patchX, patchY,
                cursorId, flags, pkt, off + 26, payloadLen);
    }

    private void processNnf2Fields(int gen, int seq, int origW, int origH, int frameW, int frameH,
                                   int patchX, int patchY, int cursorId, int flags,
                                   byte[] payload, int payloadOff, int payloadLen) {
        if (!isSessionAlive(gen)) return;
        lastSrcW = origW;
        lastSrcH = origH;
        if (frameH > 0) lastEncH = frameH;
        markChannelHealthy();

        String cursorShape = (cursorId >= 0 && cursorId < CURSOR_NAMES.length)
                ? CURSOR_NAMES[cursorId] : "arrow";

        if (flags == FLAG_UNCHANGED || payloadLen == 0 || payload == null) {
            unchangedInWindow.incrementAndGet();
            if (!cursorShape.equals(lastCursorShape)) {
                lastCursorShape = cursorShape;
                Listener cb = listener;
                if (cb != null) {
                    ui.post(() -> {
                        if (isSessionAlive(gen)) cb.onCursor(cursorShape);
                    });
                }
            }
            return;
        }

        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inPreferredConfig = Bitmap.Config.RGB_565;
        opts.inTempStorage = decodeTempBuf;
        Bitmap decoded = BitmapFactory.decodeByteArray(payload, payloadOff, payloadLen, opts);
        if (decoded == null) return;

        Bitmap ready;
        synchronized (compositeLock) {
            if (!isSessionAlive(gen)) {
                decoded.recycle();
                return;
            }
            ready = compositeFrame(decoded, frameW, frameH, patchX, patchY, flags == FLAG_KEYFRAME);
        }
        decoded.recycle();
        if (ready != null) {
            decodedFramesInWindow.incrementAndGet();
            lastCursorShape = cursorShape;
            boolean needHideHw = hardwareVideoShown;
            hardwareVideoShown = false;
            Listener cb = listener;
            final int fw = origW, fh = origH, fseq = seq;
            final String fcur = cursorShape;
            if (cb != null) {
                ui.post(() -> {
                    if (!isSessionAlive(gen) || ready.isRecycled()) return;
                    if (needHideHw) cb.onHardwareVideoActive(false, fw, fh);
                    cb.onFrame(ready, fw, fh, fseq, fcur);
                });
            }
        }
    }

    private Bitmap compositeFrame(Bitmap decoded, int frameW, int frameH, int patchX, int patchY, boolean isKeyFrame) {
        if (frameW <= 0 || frameH <= 0) return null;
        if (frameW != compW || frameH != compH || ringBufs[0] == null || ringBufs[0].isRecycled()) {
            for (int i = 0; i < 3; i++) {
                if (ringBufs[i] != null && !ringBufs[i].isRecycled()) {
                    try { ringBufs[i].recycle(); } catch (Exception ignored) {}
                }
                ringBufs[i] = Bitmap.createBitmap(frameW, frameH, Bitmap.Config.RGB_565);
            }
            compW = frameW;
            compH = frameH;
            frontBmp = null;
            ringHead = 0;
        }
        ringHead = (ringHead + 1) % 3;
        Bitmap back = ringBufs[ringHead];
        Canvas c = new Canvas(back);
        if (!isKeyFrame && frontBmp != null && !frontBmp.isRecycled()) {
            c.drawBitmap(frontBmp, 0f, 0f, null);
        }
        c.drawBitmap(decoded, patchX, patchY, null);
        frontBmp = back;
        return back;
    }

    private void pullLegacyPreviewLoop(String base, int gen) {
        int seq = 0;
        while (isSessionAlive(gen) && !paused.get() && !reconnectRequested.get() && base.equals(activeBaseUrl)) {
            long t0 = System.nanoTime();
            try {
                OkHttpClient cli = PhysicalNetHelper.getStreamClientForUrl(base);
                Request req = new Request.Builder()
                        .url(base + "/api/preview.jpg?fast=1&display_index=" + displayIndex
                                + "&max_width=" + maxWidth + "&quality=" + quality + "&wait_seq=" + seq)
                        .header("X-NN-Token", token)
                        .get()
                        .build();
                Call call = cli.newCall(req);
                activeStreamCall = call;
                try (Response r = call.execute()) {
                    if (!r.isSuccessful() || r.body() == null) {
                        sleepQuiet(200);
                        continue;
                    }
                    lastRttMs = (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
                    markChannelHealthy();
                    byte[] bytes = r.body().bytes();
                    String sHdr = r.header("X-NN-Seq");
                    if (sHdr != null) seq = Integer.parseInt(sHdr.trim());
                    String wHdr = r.header("X-NN-Width");
                    String hHdr = r.header("X-NN-Height");
                    int ow = wHdr != null ? Integer.parseInt(wHdr.trim()) : lastSrcW;
                    int oh = hHdr != null ? Integer.parseInt(hHdr.trim()) : lastSrcH;
                    String cur = r.header("X-NN-Cursor");
                    if (cur == null || cur.isEmpty()) cur = "arrow";
                    BitmapFactory.Options opts = new BitmapFactory.Options();
                    opts.inPreferredConfig = Bitmap.Config.RGB_565;
                    Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length, opts);
                    if (bmp != null) {
                        decodedFramesInWindow.incrementAndGet();
                        Listener cb = listener;
                        final int fseq = seq;
                        final String fcur = cur;
                        if (cb != null) {
                            ui.post(() -> {
                                if (isSessionAlive(gen)) cb.onFrame(bmp, ow, oh, fseq, fcur);
                            });
                        }
                    }
                } finally {
                    activeStreamCall = null;
                }
            } catch (Exception e) {
                sleepQuiet(250);
            }
        }
    }

    private void ensureControlWs(int gen) {
        if (!isSessionAlive(gen)) return;
        String base = activeBaseUrl;
        if (base.isEmpty()) return;
        long now = System.currentTimeMillis();
        if (now < nextWsRetryMs) return;

        synchronized (wsLock) {
            if (!isSessionAlive(gen)) return;
            if (activeWs != null && base.equals(wsTargetBase)) return;
            closeWsQuiet();
            wsTargetBase = base;
            try {
                String wsUrl;
                String qTok = URLEncoder.encode(token, StandardCharsets.UTF_8.name());
                if (base.contains("/nn")) {
                    wsUrl = toWsScheme(base) + "/ws-control?token=" + qTok;
                } else {
                    wsUrl = toWsScheme(base) + "/ws/control?token=" + qTok;
                }
                OkHttpClient cli = PhysicalNetHelper.getStreamClientForUrl(base);
                Request req = new Request.Builder().url(wsUrl).build();
                activeWs = cli.newWebSocket(req, new WebSocketListener() {
                    @Override public void onOpen(WebSocket webSocket, Response response) {
                        if (!isSessionAlive(gen)) {
                            try { webSocket.close(1000, "stale"); } catch (Exception ignored) {}
                            return;
                        }
                        wsReady = true;
                        wsRetryCount.set(0);
                        nextWsRetryMs = 0L;
                        markChannelHealthy();
                        try {
                            JSONObject cfgMsg = new JSONObject();
                            cfgMsg.put("t", "stream_cfg");
                            cfgMsg.put("display_index", displayIndex);
                            cfgMsg.put("max_width", maxWidth);
                            cfgMsg.put("quality", quality);
                            cfgMsg.put("fps", targetFps);
                            if (bitrateKbps > 0) cfgMsg.put("bitrate_kbps", bitrateKbps);
                            webSocket.send(cfgMsg.toString());
                        } catch (Exception ignored) {}
                    }

                    @Override public void onMessage(WebSocket webSocket, String text) {
                        if (!isSessionAlive(gen)) return;
                        try {
                            JSONObject resp = new JSONObject(text);
                            String rt = resp.optString("t");
                            if ("pong".equals(rt)) {
                                long sentNs = resp.optLong("ts", 0L);
                                if (sentNs > 0L) {
                                    long rtt = Math.max(1L, (System.nanoTime() - sentNs) / 1_000_000L);
                                    lastRttMs = (int) Math.min(999L, rtt);
                                }
                                markChannelHealthy();
                                JSONObject imeObj = resp.optJSONObject("ime");
                                if (imeObj != null) dispatchImeObject(imeObj);
                            } else if ("p2p_answer".equals(rt)) {
                                udpP2P.onSignalingAnswer(resp);
                            } else if ("ime".equals(rt)) {
                                dispatchImeObject(resp);
                            }
                        } catch (Exception ignored) {}
                    }

                    @Override public void onFailure(WebSocket webSocket, Throwable t, Response response) {
                        synchronized (wsLock) {
                            if (activeWs == webSocket) {
                                wsReady = false;
                                activeWs = null;
                                int retries = wsRetryCount.incrementAndGet();
                                nextWsRetryMs = System.currentTimeMillis() + computeBackoffMs(retries);
                            }
                        }
                    }

                    @Override public void onClosed(WebSocket webSocket, int code, String reason) {
                        synchronized (wsLock) {
                            if (activeWs == webSocket) {
                                wsReady = false;
                                activeWs = null;
                            }
                        }
                    }
                });
            } catch (Exception ignored) {
                wsReady = false;
                int retries = wsRetryCount.incrementAndGet();
                nextWsRetryMs = System.currentTimeMillis() + computeBackoffMs(retries);
            }
        }
    }

    private void controlSenderLoop(int gen) {
        boolean p2pSyncedCfg = false;
        int consecutiveUdpCtrlFails = 0;
        while (isSessionAlive(gen)) {
            try {
                if (!wsReady && !activeBaseUrl.isEmpty()) {
                    ensureControlWs(gen);
                }

                boolean p2pConn = udpP2P.isConnected();
                if (p2pConn && !p2pSyncedCfg) {
                    JSONObject initCfg = new JSONObject();
                    initCfg.put("t", "stream_cfg");
                    initCfg.put("display_index", this.displayIndex);
                    initCfg.put("max_width", this.maxWidth);
                    initCfg.put("quality", this.quality);
                    initCfg.put("fps", this.targetFps);
                    if (this.bitrateKbps > 0) initCfg.put("bitrate_kbps", this.bitrateKbps);
                    if (udpP2P.sendControlReliable(initCfg, 80)) {
                        p2pSyncedCfg = true;
                        consecutiveUdpCtrlFails = 0;
                        udpP2P.requestKeyframe();
                    }
                } else if (!p2pConn) {
                    p2pSyncedCfg = false;
                    consecutiveUdpCtrlFails = 0;
                }

                JSONObject urgent = controlQueue.poll(15, TimeUnit.MILLISECONDS);
                if (urgent != null && isSessionAlive(gen)) {
                    if ("text".equals(urgent.optString("t"))) {
                        StringBuilder merged = new StringBuilder(urgent.optString("s", ""));
                        while (merged.length() < 128) {
                            JSONObject next = controlQueue.peek();
                            if (next == null || !"text".equals(next.optString("t"))) break;
                            controlQueue.poll();
                            merged.append(next.optString("s", ""));
                        }
                        urgent.put("s", merged.toString());
                    }
                    if (p2pConn) {
                        if (udpP2P.sendControlReliable(urgent, 240)) {
                            consecutiveUdpCtrlFails = 0;
                            continue;
                        }
                        consecutiveUdpCtrlFails++;
                        // 仅第 1 次单包抖动防重复下发；连续 >=2 次失败说明弱网黑洞，立即降级经 WS/HTTP 补发！
                        String t = urgent.optString("t");
                        if (consecutiveUdpCtrlFails < 2 && udpP2P.isConnected() && !"stream_cfg".equals(t)) {
                            continue;
                        }
                    }
                    dispatchControlPacket(urgent);
                }
            } catch (InterruptedException ignored) {
                if (!isSessionAlive(gen)) break;
            } catch (Exception ignored) {}
        }
    }

    private void moveSenderLoop(int gen) {
        long lastMoveSentMs = 0L;
        while (isSessionAlive(gen)) {
            try {
                boolean p2pConn = udpP2P.isConnected();
                long now = System.currentTimeMillis();
                long minMoveInterval = p2pConn ? 4L : 8L;
                float nx = 0f, ny = 0f;
                boolean sendMove = false;
                if (hasPendingMove && (now - lastMoveSentMs) >= minMoveInterval) {
                    synchronized (moveLock) {
                        if (hasPendingMove) {
                            nx = pendingNx;
                            ny = pendingNy;
                            hasPendingMove = false;
                            sendMove = true;
                        }
                    }
                }
                if (sendMove) {
                    lastMoveSentMs = now;
                    JSONObject mv = new JSONObject();
                    mv.put("t", "mouse_abs");
                    mv.put("ev", "move_abs");
                    mv.put("nx", nx);
                    mv.put("ny", ny);
                    mv.put("display_index", displayIndex);
                    if (p2pConn && udpP2P.sendControlFast(mv)) {
                        continue;
                    }
                    dispatchControlPacket(mv);
                } else {
                    sleepQuiet(p2pConn ? 2 : 4);
                }
            } catch (Exception ignored) {}
        }
    }

    private void dispatchControlPacket(JSONObject msg) {
        WebSocket ws = activeWs;
        if (wsReady && ws != null) {
            if (ws.send(msg.toString())) return;
        }
        String base = activeBaseUrl;
        if (base.isEmpty()) return;
        String t = msg.optString("t");
        try {
            if ("stream_cfg".equals(t)) {
                reconnectRequested.set(true);
                closeStreamRespQuiet();
                return;
            }
            String path = null;
            JSONObject body = new JSONObject();
            if ("mouse_abs".equals(t)) {
                path = "/api/input/mouse";
                body.put("event", msg.optString("ev", "move_abs"));
                body.put("nx", msg.optDouble("nx"));
                body.put("ny", msg.optDouble("ny"));
                body.put("button", msg.optString("btn", "left"));
                body.put("display_index", msg.optInt("display_index", displayIndex));
            } else if ("mouse_rel".equals(t)) {
                path = "/api/input/mouse";
                body.put("event", "move_rel");
                body.put("dx", msg.optDouble("dx"));
                body.put("dy", msg.optDouble("dy"));
            } else if ("mouse_btn".equals(t)) {
                path = "/api/input/mouse";
                body.put("event", msg.optString("ev", "click"));
                body.put("button", msg.optString("btn", "left"));
            } else if ("wheel".equals(t)) {
                path = "/api/input/mouse";
                body.put("event", "wheel");
                body.put("wheel", msg.optInt("dy", 0));
                if (msg.has("dx")) body.put("hwheel", msg.optInt("dx", 0));
            } else if ("key".equals(t)) {
                path = "/api/input/key";
                body.put("key", msg.opt("k"));
                body.put("action", msg.optString("ev", "tap"));
                if (msg.has("mods")) body.put("modifiers", msg.optJSONArray("mods"));
            } else if ("text".equals(t)) {
                path = "/api/input/text";
                body.put("text", msg.optString("s", ""));
            } else if ("shortcut".equals(t)) {
                path = "/api/system/action";
                body.put("action", msg.optString("a", ""));
            }
            if (path == null) return;
            OkHttpClient cli = PhysicalNetHelper.getClientForUrl(base);
            Request req = new Request.Builder()
                    .url(base + path)
                    .header("X-NN-Token", token)
                    .post(RequestBody.create(body.toString(), JSON_MT))
                    .build();
            try (Response r = cli.newCall(req).execute()) {
                if (r.code() >= 500) recordFailureAndMaybeFallback(base);
            }
        } catch (Exception e) {
            recordFailureAndMaybeFallback(base);
        }
    }

    private void wsKeepAliveAndStatsLoop(int gen) {
        long lastPingMs = 0L;
        long lastStatsElapsed = android.os.SystemClock.elapsedRealtime();
        int emaFps = 0;
        while (isSessionAlive(gen)) {
            sleepQuiet(250);
            if (!isSessionAlive(gen)) break;
            long now = System.currentTimeMillis();
            long nowElapsed = android.os.SystemClock.elapsedRealtime();
            evaluateTransportRoute();

            if (!paused.get()) {
                if (now - lastPingMs >= 1500L) {
                    lastPingMs = now;
                    ensureControlWs(gen);
                    WebSocket ws = activeWs;
                    if (wsReady && ws != null) {
                        try {
                            JSONObject p = new JSONObject();
                            p.put("t", "ping");
                            p.put("ts", System.nanoTime());
                            ws.send(p.toString());
                        } catch (Exception ignored) {}
                    }
                }

                // 心跳与收流超时监测：若长时间既无 UDP 保活也无 HTTP/WS 响应，触发带指数退避的自愈重连
                long silentMs = now - lastDataActivityMs;
                boolean udpAlive = udpP2P.isConnected() && udpP2P.getLastRecvAgeMs() < HEARTBEAT_STALL_MS;
                if (!udpAlive && silentMs >= HEARTBEAT_STALL_MS) {
                    long backoff = computeBackoffMs(Math.max(1, reconnectAttempt.get()));
                    if (connState != ConnState.RECONNECTING || (now - lastReprobeDispatchMs) >= Math.max(2500L, backoff)) {
                        enterReconnecting("心跳超时", false);
                        closeStreamRespQuiet();
                    }
                }
            }

            long winElapsedMs = nowElapsed - lastStatsElapsed;
            if (winElapsedMs >= 1000L) {
                lastStatsElapsed = nowElapsed;
                int decoded = decodedFramesInWindow.getAndSet(0);
                int unchanged = unchangedInWindow.getAndSet(0);
                double sec = Math.max(0.25, winElapsedMs / 1000.0);
                final int reportFps;
                if (decoded > 0) {
                    int raw = Math.max(1, (int) Math.round(decoded / sec));
                    emaFps = (emaFps <= 0) ? raw : Math.round(emaFps * 0.45f + raw * 0.55f);
                    reportFps = emaFps;
                } else {
                    if (unchanged > 0) emaFps = 0;
                    reportFps = 0;
                }
                final Listener cb = listener;
                if (cb != null) {
                    boolean p2pLive = p2pLockedRoute;
                    String hint = p2pLive ? udpP2P.getRouteLabel() : PhysicalNetHelper.routeLabelForUrl(activeBaseUrl);
                    final int fw = lastSrcW, fh = lastSrcH;
                    final int rtt = p2pLive ? udpP2P.getRttMs() : lastRttMs;
                    final float decMs = h264Decoder.getLastDecodeMs();
                    android.util.Log.i("NN-Perf", "route=" + hint + " hw=" + hardwareVideoShown
                            + " fps=" + reportFps + " decoded=" + decoded + " idle=" + unchanged
                            + " rtt=" + rtt + "ms decMs=" + String.format(java.util.Locale.US, "%.2f", decMs)
                            + " fec=" + udpP2P.getFecRecoveredCount()
                            + " nack=" + udpP2P.getNackSentCount()
                            + " rtx=" + udpP2P.getRtxRecvCount()
                            + " pli=" + udpP2P.getPliSentCount()
                            + " src=" + fw + "x" + fh);
                    ui.post(() -> {
                        if (isSessionAlive(gen)) cb.onStats(reportFps, rtt, fw, fh, hint);
                    });
                }
            }
        }
    }

    private void recordFailureAndMaybeFallback(String failedBase) {
        if (failedBase.equals(activeBaseUrl)
                && !fallbackRelayUrl.isEmpty()
                && !failedBase.equals(fallbackRelayUrl)) {
            if (consecutiveStreamErr.incrementAndGet() >= 2) {
                activeBaseUrl = fallbackRelayUrl;
                closeWsQuiet();
                final Listener cb = listener;
                final int gen = sessionGen.get();
                if (cb != null) {
                    ui.post(() -> {
                        if (isSessionAlive(gen)) cb.onRouteFallback(fallbackRelayUrl);
                    });
                }
            }
        }
    }

    private void closeStreamRespQuiet() {
        Call c = activeStreamCall;
        activeStreamCall = null;
        if (c != null) {
            try { c.cancel(); } catch (Exception ignored) {}
        }
        Response r = activeStreamResp;
        activeStreamResp = null;
        if (r != null) {
            try { r.close(); } catch (Exception ignored) {}
        }
    }

    private void closeWsQuiet() {
        wsReady = false;
        WebSocket w = activeWs;
        activeWs = null;
        if (w != null) {
            try { w.close(1000, "stop"); } catch (Exception ignored) {}
        }
    }

    private static String toWsScheme(String httpUrl) {
        if (httpUrl.startsWith("https://")) return "wss://" + httpUrl.substring(8);
        if (httpUrl.startsWith("http://")) return "ws://" + httpUrl.substring(7);
        return httpUrl;
    }

    private static String normalize(String u) {
        if (u == null) return "";
        String t = u.trim();
        while (t.endsWith("/")) t = t.substring(0, t.length() - 1);
        return t;
    }

    private static void sleepQuiet(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException ignored) {}
    }
}
