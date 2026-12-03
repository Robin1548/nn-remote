package com.yg.nnremote.core;

import android.content.Context;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;

/**
 * 智能连接路由（物理网卡直连优先 + 自动绕过手机 VPN/代理）：
 * 1) 始终通过 PhysicalNetHelper 绑定物理 Wi-Fi / 蜂窝网卡直连访问中继或局域网
 * 2) 并发端到端探测局域网候选（线程池上限封顶防 OOM），命中即直连 + Sunshine 硬件低延迟串流
 * 3) 仅在无 VPN 且 EasyTier 实测比物理直连云通道更快时才选 127.0.0.1:48080，否则秒进物理直连云通道
 */
public class P2PRouteManager {
    public static class RouteResult {
        public final boolean reachable;
        public final boolean sunshineDirectReady;
        public final boolean webrtcReady;
        public final boolean usingBuiltInEasyTier;
        public final String sunshineHost;
        public final String agentBaseUrl;
        public final String label;
        public final int rttMs;
        public final String diagSummary;
        public final JSONObject cachedInfo;
        public final String osType;
        public final String platformName;

        public RouteResult(boolean reachable, boolean sunshineDirectReady, boolean webrtcReady,
                           boolean usingBuiltInEasyTier, String sunshineHost, String agentBaseUrl,
                           String label, int rttMs, String diagSummary, JSONObject cachedInfo) {
            this(reachable, sunshineDirectReady, webrtcReady, usingBuiltInEasyTier,
                    sunshineHost, agentBaseUrl, label, rttMs, diagSummary, cachedInfo,
                    extractOsType(cachedInfo), extractPlatformName(cachedInfo));
        }

        public RouteResult(boolean reachable, boolean sunshineDirectReady, boolean webrtcReady,
                           boolean usingBuiltInEasyTier, String sunshineHost, String agentBaseUrl,
                           String label, int rttMs, String diagSummary, JSONObject cachedInfo,
                           String osType, String platformName) {
            this.reachable = reachable;
            this.sunshineDirectReady = sunshineDirectReady;
            this.webrtcReady = webrtcReady;
            this.usingBuiltInEasyTier = usingBuiltInEasyTier;
            this.sunshineHost = sunshineHost;
            this.agentBaseUrl = agentBaseUrl;
            this.label = label;
            this.rttMs = rttMs;
            this.diagSummary = diagSummary;
            this.cachedInfo = cachedInfo;
            this.osType = osType == null ? "" : osType;
            this.platformName = platformName == null ? "" : platformName;
        }

        private static String extractOsType(JSONObject info) {
            if (info == null) return "";
            return NnConfig.normalizeOsType(info.optString("os", ""), info.optString("platform_name", ""));
        }

        private static String extractPlatformName(JSONObject info) {
            if (info == null) return "";
            String norm = extractOsType(info);
            return NnConfig.formatPlatformLabel(norm, info.optString("platform_name", ""));
        }
    }

    private static volatile Process easytierProc;
    private static final StringBuilder easyTierLog = new StringBuilder();
    private static final int[] FORWARD_TCP_PORTS = {47984, 47989, 48010, 48080};
    private static final int[] FORWARD_UDP_PORTS = {47998, 47999, 48000, 48010};
    private static final int MAX_PROBE_THREADS = 8;
    private static final int MAX_LAN_CANDIDATES = 16;

    public static synchronized void stopBuiltInEasyTier() {
        Process p = easytierProc;
        easytierProc = null;
        if (p != null) {
            try { p.destroyForcibly(); } catch (Exception ignored) {}
        }
    }

    public static String getBuiltInLogs() {
        synchronized (easyTierLog) {
            return easyTierLog.toString();
        }
    }

    public static int tcpPing(String ip, int port, int timeoutMs) {
        return PhysicalNetHelper.connectTcpDirect(ip, port, timeoutMs);
    }

    public static String formatHttpBaseUrl(String host, int port) {
        String h = host == null ? "" : host.trim();
        int p = (port > 0 && port <= 65535) ? port : 48080;
        if (h.startsWith("http://") || h.startsWith("https://")) {
            return h.endsWith("/") ? h.substring(0, h.length() - 1) : h;
        }
        if (h.contains(":") && !h.startsWith("[")) {
            return "http://[" + h + "]:" + p;
        }
        return "http://" + h + ":" + p;
    }

    /**
     * End-to-end HTTP /api/health probe over physical network (Proxy.NO_PROXY).
     */
    public static int httpHealthPing(String baseUrl, int timeoutMs) {
        long t0 = System.nanoTime();
        try {
            OkHttpClient cli = PhysicalNetHelper.getProbeClientForUrl(baseUrl, timeoutMs);
            Request req = new Request.Builder()
                    .url(baseUrl + "/api/health")
                    .header("Connection", "close")
                    .get()
                    .build();
            try (Response resp = cli.newCall(req).execute()) {
                if (!resp.isSuccessful() || resp.body() == null) return -1;
                String body = resp.body().string();
                if (!body.contains("nn-host-agent")) return -1;
            }
            return (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
        } catch (Exception e) {
            return -1;
        }
    }

    /**
     * 轻量探测指定设备在线状态、系统类型、最优选路与 RTT（供多设备簿后台并行刷新，不启动 EasyTier）。
     */
    public static RouteResult probeDeviceLite(Context ctx, NnConfig.DeviceProfile dev) {
        if (dev == null) {
            return new RouteResult(false, false, false, false, "", "", "离线", -1, "", null);
        }
        PhysicalNetHelper.init(ctx);
        int port = dev.httpPort > 0 ? dev.httpPort : 48080;
        Set<String> lanSet = new LinkedHashSet<>();
        if (dev.lanIp != null && !dev.lanIp.trim().isEmpty()) lanSet.add(dev.lanIp.trim());
        for (String ip : dev.lanCandidates) {
            if (ip != null && !ip.trim().isEmpty() && lanSet.size() < 6) lanSet.add(ip.trim());
        }

        HostAgentClient probeHttp = new HostAgentClient();
        for (String ip : lanSet) {
            String base = formatHttpBaseUrl(ip, port);
            int rtt = httpHealthPing(base, 650);
            if (rtt >= 0) {
                JSONObject info = null;
                try {
                    info = probeHttp.getJsonRawUrl(base + "/api/info", dev.token);
                } catch (Exception ignored) {}
                String tag = "10.0.2.2".equals(ip) ? "本机直连" : "局域网直连";
                return new RouteResult(true, false, true, false, "", base, tag, rtt, "", info);
            }
        }

        String relayBase = dev.effectiveRelayUrl();
        if (!relayBase.isEmpty()) {
            long t0 = System.nanoTime();
            try {
                JSONObject info = probeHttp.getJsonRawUrl(relayBase + "/api/info", dev.token);
                int rtt = (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
                int warmRtt = httpHealthPing(relayBase, 1000);
                if (warmRtt > 0) rtt = warmRtt;
                boolean ok = info.optBoolean("ok", true);
                if (ok) {
                    return new RouteResult(true, false, true, false, "", relayBase, "云端中继", rtt, "", info);
                }
            } catch (Exception ignored) {}
        }
        return new RouteResult(false, false, false, false, "", "", "离线", -1, "", null);
    }

    public static RouteResult probeAndConnect(Context ctx, NnConfig cfg) {
        return probeAndConnect(ctx, cfg, true);
    }

    public static RouteResult probeAndConnect(Context ctx, NnConfig cfg, boolean allowEasyTier) {
        PhysicalNetHelper.init(ctx);
        StringBuilder diag = new StringBuilder();
        Set<String> candidates = new LinkedHashSet<>();
        int httpPort = (cfg.hostHttpPort > 0 && cfg.hostHttpPort <= 65535) ? cfg.hostHttpPort : 48080;

        if (cfg.customHostIp != null && !cfg.customHostIp.isEmpty()) {
            candidates.add(cfg.customHostIp.trim());
        }
        if (Build.FINGERPRINT.contains("generic") || Build.MODEL.contains("Emulator") || Build.MODEL.contains("sdk_gphone")) {
            candidates.add("10.0.2.2");
        }

        boolean onlineTmp = false;
        int relayRtt = -1;
        JSONObject cachedInfoTmp = null;
        String rawRelay = cfg.relayUrl == null ? "" : cfg.relayUrl.trim();
        final String relayBase = rawRelay.endsWith("/") ? rawRelay.substring(0, rawRelay.length() - 1) : rawRelay;

        HostAgentClient probeHttp = new HostAgentClient();
        if (!relayBase.isEmpty()) {
            long t0 = System.nanoTime();
            try {
                JSONObject info = probeHttp.getJsonRawUrl(relayBase + "/api/info", cfg.agentToken);
                relayRtt = (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
                int warmRtt = httpHealthPing(relayBase, 1200);
                if (warmRtt > 0) {
                    relayRtt = warmRtt;
                }
                onlineTmp = info.optBoolean("ok", true);
                cachedInfoTmp = info;
                JSONArray ips = info.optJSONArray("ips");
                if (ips != null) {
                    for (int i = 0; i < ips.length() && candidates.size() < MAX_LAN_CANDIDATES; i++) {
                        String ip = ips.optString(i, "").trim();
                        if (!ip.isEmpty() && !ip.startsWith("100.") && !ip.startsWith("198.18.")) {
                            candidates.add(ip);
                        }
                    }
                }
                diag.append("云端信令通道: 在线 (").append(relayRtt).append(" ms)\n");
            } catch (Exception e) {
                diag.append("云端中继状态: 暂不可达 (").append(e.getMessage()).append(")\n");
            }
        }
        final boolean relayHostOnline = onlineTmp;
        final JSONObject finalCachedInfo = cachedInfoTmp;

        for (String lan : cfg.lanCandidates) {
            if (lan != null && !lan.trim().isEmpty() && candidates.size() < MAX_LAN_CANDIDATES) {
                candidates.add(lan.trim());
            }
        }
        if (cfg.hasEasyTier() && candidates.size() < MAX_LAN_CANDIDATES) {
            candidates.add(cfg.easytierVirtualHost.trim());
        }

        // Concurrent HTTP health probe across physical LAN & direct candidates (bounded thread pool)
        if (!candidates.isEmpty()) {
            int poolSize = Math.max(2, Math.min(MAX_PROBE_THREADS, candidates.size()));
            ExecutorService pool = Executors.newFixedThreadPool(poolSize);
            List<Callable<RouteResult>> tasks = new ArrayList<>();
            for (String ip : candidates) {
                tasks.add(() -> {
                    String candidateUrl = formatHttpBaseUrl(ip, httpPort);
                    int rttAgent = httpHealthPing(candidateUrl, 800);
                    if (rttAgent >= 0) {
                        int rttSun = tcpPing(ip, 47989, 650);
                        boolean directSun = rttSun >= 0 && !"127.0.0.1".equals(ip);
                        String tag = "10.0.2.2".equals(ip) ? "本机直连" : "局域网直连";
                        return new RouteResult(true, directSun, true,
                                false, directSun ? ip : "", candidateUrl, tag, rttAgent, "", finalCachedInfo);
                    }
                    return null;
                });
            }

            try {
                List<Future<RouteResult>> futures = pool.invokeAll(tasks, 2200L, TimeUnit.MILLISECONDS);
                RouteResult best = null;
                for (Future<RouteResult> f : futures) {
                    if (f.isCancelled()) continue;
                    try {
                        RouteResult r = f.get();
                        if (r != null && (best == null || r.rttMs < best.rttMs)) {
                            best = r;
                        }
                    } catch (Exception ignored) {}
                }
                if (best != null) {
                    diag.append("直连探测: ").append(best.label).append(" (").append(best.rttMs).append(" ms)");
                    return new RouteResult(true, best.sunshineDirectReady, best.webrtcReady,
                            false, best.sunshineHost, best.agentBaseUrl, best.label, best.rttMs,
                            diag.toString(), finalCachedInfo);
                }
            } catch (Exception ignored) {
            } finally {
                pool.shutdownNow();
            }
        }
        diag.append("局域网探测: 未命中同网段主机\n");

        // Native in-process UDP hole punching over physical WAN/LAN interfaces (bypasses phone VPN/FlClash)
        if (relayHostOnline && !"webrtc".equals(cfg.preferredEngine)) {
            UdpP2PClient.ProbeResult p2pProbe = UdpP2PClient.quickProbe(ctx, relayBase, cfg.agentToken, 750);
            if (p2pProbe != null && p2pProbe.connected) {
                String p2pLbl = p2pProbe.isLan ? "局域网P2P" : "P2P直连";
                diag.append("P2P直连打洞: 成功 (")
                        .append(p2pProbe.peerEndpoint)
                        .append(" · ")
                        .append(p2pProbe.rttMs)
                        .append(" ms)");
                return new RouteResult(true, false, true, false,
                        "", relayBase, p2pLbl, p2pProbe.rttMs, diag.toString(), finalCachedInfo);
            }
            diag.append("P2P直连打洞: 未穿透（进入串流后将继续后台打洞，当前由云端中继兜底）\n");
        }

        boolean vpnActive = PhysicalNetHelper.isVpnActive();
        // Built-in EasyTier P2P fallback only when allowed and VPN is off
        if (allowEasyTier && !"webrtc".equals(cfg.preferredEngine) && !vpnActive && cfg.hasEasyTier()) {
            boolean launched = startBuiltInEasyTier(ctx, cfg);
            diag.append("直连加速服务: ").append(launched ? "启动中..." : "系统环境限制未启用").append("\n");
            if (launched) {
                for (int i = 0; i < 6; i++) {
                    Process curProc = easytierProc;
                    if (curProc == null || !curProc.isAlive()) {
                        appendLog("[P2P] exited early, using physical relay channel");
                        break;
                    }
                    int rttAgent = httpHealthPing("http://127.0.0.1:48080", 650);
                    if (rttAgent >= 0) {
                        if (!relayHostOnline || relayRtt < 0 || rttAgent < relayRtt - 15) {
                            diag.append("高速直连隧道: 端到端校验通过 (").append(rttAgent).append(" ms)");
                            return new RouteResult(true, false, true, true,
                                    "", "http://127.0.0.1:48080",
                                    "P2P直连", rttAgent, diag.toString(), finalCachedInfo);
                        } else {
                            diag.append("物理云端通道更快 (").append(relayRtt).append(" ms < ").append(rttAgent).append(" ms)");
                            break;
                        }
                    }
                    try { Thread.sleep(300); } catch (InterruptedException ignored) { break; }
                }
            }
        }

        if (relayHostOnline) {
            diag.append("云端中继: 已就绪 (").append(relayRtt).append(" ms)");
            return new RouteResult(true, false, true, false,
                    "", relayBase, "云端中继", Math.max(1, relayRtt), diag.toString(), finalCachedInfo);
        }

        return new RouteResult(false, false, false, false,
                "", "", "离线", -1, diag.toString(), null);
    }

    private static void appendLog(String line) {
        synchronized (easyTierLog) {
            if (easyTierLog.length() > 8000) easyTierLog.delete(0, 4000);
            easyTierLog.append(line).append('\n');
        }
    }

    private static synchronized boolean startBuiltInEasyTier(Context ctx, NnConfig cfg) {
        if (easytierProc != null && easytierProc.isAlive()) return true;
        File bin = new File(ctx.getApplicationInfo().nativeLibraryDir, "libeasytier_node.so");
        if (!bin.exists()) {
            appendLog("[P2P] binary missing: " + bin.getAbsolutePath());
            return false;
        }
        if (!bin.canExecute()) {
            //noinspection ResultOfMethodCallIgnored
            bin.setExecutable(true);
        }

        List<String> cmd = new ArrayList<>();
        cmd.add(bin.getAbsolutePath());
        cmd.add("--no-listener");
        cmd.add("-d");
        cmd.add("--no-tun");
        cmd.add("--use-smoltcp");
        cmd.add("-r");
        cmd.add("0");
        cmd.add("--bind-device");
        cmd.add("false");
        cmd.add("--disable-upnp");
        cmd.add("true");
        cmd.add("--disable-ipv6");
        cmd.add("true");
        cmd.add("--latency-first");
        cmd.add("--network-name");
        cmd.add(cfg.easytierNetName);
        cmd.add("--network-secret");
        cmd.add(cfg.easytierNetSecret);
        cmd.add("-p");
        cmd.add(cfg.easytierNode);
        cmd.add("-p");
        cmd.add(cfg.easytierUdpNode);
        String stun = cfg.effectiveStunHost();
        if (!stun.isEmpty()) {
            cmd.add("--stun-servers");
            cmd.add(stun + ":3478");
        }
        cmd.add("--hostname");
        cmd.add("android-" + Build.MODEL.replaceAll("\\s+", "_"));

        String target = cfg.easytierVirtualHost;
        for (int p : FORWARD_TCP_PORTS) {
            cmd.add("--port-forward");
            cmd.add("tcp://127.0.0.1:" + p + "/" + target + ":" + p);
        }
        for (int p : FORWARD_UDP_PORTS) {
            cmd.add("--port-forward");
            cmd.add("udp://127.0.0.1:" + p + "/" + target + ":" + p);
        }

        try {
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.redirectErrorStream(true);
            pb.directory(ctx.getFilesDir());
            final Process proc = pb.start();
            easytierProc = proc;
            appendLog("[P2P] started");
            new Thread(() -> {
                try (BufferedReader br = new BufferedReader(new InputStreamReader(proc.getInputStream()))) {
                    String line;
                    while ((line = br.readLine()) != null) appendLog(line);
                } catch (Exception ignored) {}
            }, "P2P-Logger").start();
            return true;
        } catch (Throwable t) {
            appendLog("[P2P] start failed: " + t.getMessage());
            return false;
        }
    }
}
