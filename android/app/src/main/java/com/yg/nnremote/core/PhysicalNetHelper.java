package com.yg.nnremote.core;

import android.annotation.SuppressLint;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;

import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.Inet6Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Proxy;
import java.net.Socket;
import java.net.URI;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

import javax.net.SocketFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

import okhttp3.ConnectionPool;
import okhttp3.OkHttpClient;

/**
 * 物理网卡路由辅助器：
 * - 使用 OkHttpClient + Network.getSocketFactory() + Proxy.NO_PROXY 彻底绕过手机 VPN (tun0) 与系统 HTTP 代理 (127.0.0.1:7890)
 * - 精准识别本地局域网 (Wi-Fi / Ethernet) 与可出公网的物理接口 (如 VALIDATED 蜂窝或有外网的 Wi-Fi)
 * - 按网络句柄自动缓存并在切网后重建 OkHttpClient，确保零粘滞
 */
public class PhysicalNetHelper {
    private static volatile Context appCtx;
    private static final ConnectionPool SHARED_POOL = new ConnectionPool(8, 60, TimeUnit.SECONDS);
    private static final Map<String, OkHttpClient> CLIENT_CACHE = new ConcurrentHashMap<>();
    private static final int MAX_CLIENT_CACHE = 8;
    private static final X509TrustManager TRUST_ALL_TM = createTrustAllTm();
    private static final SSLSocketFactory TRUST_ALL_SF = createTrustAllSf(TRUST_ALL_TM);
    private static volatile OkHttpClient FALLBACK_CLIENT;

    public static void init(Context ctx) {
        if (ctx != null && appCtx == null) {
            appCtx = ctx.getApplicationContext();
        }
    }

    /** 共享的兜底客户端（避免多次 new HostAgentClient 重复分配 OkHttpClient 线程池与连接池）。 */
    public static OkHttpClient getFallbackClient() {
        OkHttpClient c = FALLBACK_CLIENT;
        if (c != null) return c;
        synchronized (PhysicalNetHelper.class) {
            if (FALLBACK_CLIENT == null) {
                OkHttpClient.Builder b = new OkHttpClient.Builder()
                        .connectionPool(SHARED_POOL)
                        .proxy(Proxy.NO_PROXY)
                        .connectTimeout(4, TimeUnit.SECONDS)
                        .readTimeout(20, TimeUnit.SECONDS)
                        .writeTimeout(45, TimeUnit.SECONDS);
                if (TRUST_ALL_SF != null) {
                    b.sslSocketFactory(TRUST_ALL_SF, TRUST_ALL_TM);
                    b.hostnameVerifier((h, s) -> true);
                }
                FALLBACK_CLIENT = b.build();
            }
            return FALLBACK_CLIENT;
        }
    }

    /** 网络接口切换（Wi-Fi <-> 5G / 断开恢复）时清理已失效的网卡绑定客户端缓存并刷新连接池。 */
    public static void onNetworkChanged() {
        CLIENT_CACHE.clear();
        try {
            SHARED_POOL.evictAll();
        } catch (Exception ignored) {}
    }

    @SuppressLint("CustomX509TrustManager")
    private static X509TrustManager createTrustAllTm() {
        return new X509TrustManager() {
            @SuppressLint("TrustAllX509TrustManager")
            @Override public void checkClientTrusted(X509Certificate[] chain, String authType) {}
            @SuppressLint("TrustAllX509TrustManager")
            @Override public void checkServerTrusted(X509Certificate[] chain, String authType) {}
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        };
    }

    private static SSLSocketFactory createTrustAllSf(X509TrustManager tm) {
        try {
            SSLContext sc = SSLContext.getInstance("TLS");
            sc.init(null, new TrustManager[]{tm}, new SecureRandom());
            return sc.getSocketFactory();
        } catch (Exception e) {
            return null;
        }
    }

    public static String extractHost(String urlOrHost) {
        if (urlOrHost == null) return "";
        String s = urlOrHost.trim();
        if (s.isEmpty()) return "";
        if (s.contains("://")) {
            try {
                String h = new URI(s).getHost();
                return h == null ? "" : h;
            } catch (Exception ignored) {}
        }
        int slash = s.indexOf('/');
        if (slash >= 0) s = s.substring(0, slash);
        int colon = s.indexOf(':');
        if (colon >= 0) s = s.substring(0, colon);
        return s;
    }

    public static boolean isLoopbackHost(String host) {
        if (host == null) return false;
        return "127.0.0.1".equals(host) || "localhost".equalsIgnoreCase(host) || "::1".equals(host);
    }

    public static boolean isPrivateLanHost(String host) {
        if (host == null || host.isEmpty()) return false;
        if (host.startsWith("10.") || host.startsWith("192.168.")) return true;
        if (host.startsWith("172.")) {
            String[] p = host.split("\\.");
            if (p.length >= 2) {
                try {
                    int b = Integer.parseInt(p[1]);
                    return b >= 16 && b <= 31;
                } catch (Exception ignored) {}
            }
        }
        return false;
    }

    public static boolean isVpnActive() {
        Context ctx = appCtx;
        if (ctx == null) return false;
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return false;
            Network active = cm.getActiveNetwork();
            if (active == null) return false;
            NetworkCapabilities nc = cm.getNetworkCapabilities(active);
            return nc != null && nc.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
        } catch (Exception ignored) {
            return false;
        }
    }

    public static Network getLanNetwork() {
        Context ctx = appCtx;
        if (ctx == null) return null;
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return null;
            for (Network net : cm.getAllNetworks()) {
                NetworkCapabilities nc = cm.getNetworkCapabilities(net);
                if (nc == null) continue;
                if (!nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) continue;
                if (nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        || nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                    return net;
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    public static Network getWanNetwork() {
        Context ctx = appCtx;
        if (ctx == null) return null;
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return null;
            Network validatedCell = null;
            Network fallbackNet = null;
            for (Network net : cm.getAllNetworks()) {
                NetworkCapabilities nc = cm.getNetworkCapabilities(net);
                if (nc == null) continue;
                if (!nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) continue;
                if (!nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) continue;
                boolean validated = nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
                boolean isWifiOrEth = nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        || nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET);
                if (validated && isWifiOrEth) {
                    return net;
                }
                if (validated && validatedCell == null) {
                    validatedCell = net;
                } else if (fallbackNet == null) {
                    fallbackNet = net;
                }
            }
            return validatedCell != null ? validatedCell : fallbackNet;
        } catch (Exception ignored) {}
        return null;
    }

    public static Network getNetworkForUrl(String urlOrHost) {
        String host = extractHost(urlOrHost);
        if (host.isEmpty() || isLoopbackHost(host)) return null;
        if (isPrivateLanHost(host)) {
            Network lan = getLanNetwork();
            if (lan != null) return lan;
        }
        return getWanNetwork();
    }

    public static String routeLabelForUrl(String urlOrHost) {
        String host = extractHost(urlOrHost);
        if (isLoopbackHost(host)) return "本地P2P";
        if (isPrivateLanHost(host)) return "局域网P2P";
        return "云端中继";
    }

    public static boolean bindDatagramToWan(DatagramSocket sock) {
        if (sock == null) return false;
        Network net = getWanNetwork();
        if (net == null) return false;
        try {
            net.bindSocket(sock);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static boolean bindDatagramToLan(DatagramSocket sock) {
        if (sock == null) return false;
        Network net = getLanNetwork();
        if (net == null) return false;
        try {
            net.bindSocket(sock);
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static boolean isVirtualOrInvalidIpv4(String ip) {
        if (ip == null || ip.isEmpty()) return true;
        String[] parts = ip.split("\\.");
        if (parts.length != 4) return true;
        try {
            int b0 = Integer.parseInt(parts[0]);
            int b1 = Integer.parseInt(parts[1]);
            if (b0 == 0 || b0 == 127 || b0 >= 224) return true;
            if (b0 == 169 && b1 == 254) return true;
            if (b0 == 100 && b1 >= 64 && b1 <= 127) return true;
            if (b0 == 198 && (b1 == 18 || b1 == 19)) return true;
            return false;
        } catch (Exception e) {
            return true;
        }
    }

    public static List<String> getLocalLanIpv4s() {
        List<String> out = new ArrayList<>();
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                String name = nif.getName() == null ? "" : nif.getName().toLowerCase();
                if (name.contains("tun") || name.contains("tap") || name.contains("ppp")
                        || name.contains("dummy") || name.startsWith("rmnet") || name.startsWith("ccmni")) {
                    continue;
                }
                for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                    if (!(addr instanceof Inet4Address)) continue;
                    String ip = addr.getHostAddress();
                    if (!isVirtualOrInvalidIpv4(ip) && addr.isSiteLocalAddress() && !out.contains(ip)) {
                        out.add(ip);
                    }
                }
            }
        } catch (Exception ignored) {}
        return out;
    }

    /**
     * Enumerate global public unicast IPv6 addresses (2000::/3) on physical Wi-Fi / Cellular interfaces,
     * excluding VPN TUN (fdfe:: / fd7a:: ULA), link-local (fe80::), and loopback.
     */
    public static List<String> getLocalGlobalIpv6s() {
        List<String> out = new ArrayList<>();
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                String name = nif.getName() == null ? "" : nif.getName().toLowerCase();
                if (name.contains("tun") || name.contains("tap") || name.contains("ppp") || name.contains("dummy")) {
                    continue;
                }
                for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                    if (!(addr instanceof Inet6Address)) continue;
                    if (addr.isLoopbackAddress() || addr.isLinkLocalAddress() || addr.isSiteLocalAddress() || addr.isMulticastAddress()) {
                        continue;
                    }
                    byte[] raw = addr.getAddress();
                    if (raw == null || raw.length != 16) continue;
                    // Global Unicast 2000::/3 -> top 3 bits must be 001 (0x20..0x3F)
                    int b0 = raw[0] & 0xFF;
                    if ((b0 & 0xE0) != 0x20) continue;
                    String ip = addr.getHostAddress();
                    if (ip == null) continue;
                    int pct = ip.indexOf('%');
                    if (pct > 0) ip = ip.substring(0, pct);
                    if (!ip.isEmpty() && !out.contains(ip)) {
                        out.add(ip);
                    }
                }
            }
        } catch (Exception ignored) {}
        return out;
    }

    public static OkHttpClient getClientForUrl(String urlOrHost) {
        return getOrCreateClient(urlOrHost, false);
    }

    public static OkHttpClient getStreamClientForUrl(String urlOrHost) {
        return getOrCreateClient(urlOrHost, true);
    }

    public static OkHttpClient getProbeClientForUrl(String urlOrHost, int timeoutMs) {
        long ms = Math.max(300L, timeoutMs);
        return getOrCreateClient(urlOrHost, false).newBuilder()
                .connectTimeout(ms, TimeUnit.MILLISECONDS)
                .readTimeout(ms, TimeUnit.MILLISECONDS)
                .writeTimeout(ms, TimeUnit.MILLISECONDS)
                .build();
    }

    private static OkHttpClient getOrCreateClient(String urlOrHost, boolean streamProfile) {
        String host = extractHost(urlOrHost);
        Network net = getNetworkForUrl(urlOrHost);
        long handle = net != null ? net.getNetworkHandle() : 0L;
        String scope = isLoopbackHost(host) ? "lo" : isPrivateLanHost(host) ? "lan" : "wan";
        String key = (streamProfile ? "S:" : "N:") + scope + ":" + handle;

        OkHttpClient cached = CLIENT_CACHE.get(key);
        if (cached != null) return cached;

        OkHttpClient.Builder b = new OkHttpClient.Builder()
                .connectionPool(SHARED_POOL)
                .proxy(Proxy.NO_PROXY)
                .retryOnConnectionFailure(true);

        if (streamProfile) {
            b.connectTimeout(4, TimeUnit.SECONDS)
             .readTimeout(6, TimeUnit.SECONDS)
             .writeTimeout(10, TimeUnit.SECONDS);
        } else {
            b.connectTimeout(4, TimeUnit.SECONDS)
             .readTimeout(20, TimeUnit.SECONDS)
             .writeTimeout(45, TimeUnit.SECONDS);
        }

        if (net != null) {
            try {
                SocketFactory sf = net.getSocketFactory();
                if (sf != null) b.socketFactory(sf);
            } catch (Exception ignored) {}
        }
        if (TRUST_ALL_SF != null) {
            b.sslSocketFactory(TRUST_ALL_SF, TRUST_ALL_TM);
            b.hostnameVerifier((h, s) -> true);
        }

        OkHttpClient built = b.build();
        if (CLIENT_CACHE.size() >= MAX_CLIENT_CACHE) {
            CLIENT_CACHE.clear();
        }
        CLIENT_CACHE.put(key, built);
        return built;
    }

    public static int connectTcpDirect(String ip, int port, int timeoutMs) {
        long t0 = System.nanoTime();
        Network net = getNetworkForUrl(ip);
        try (Socket s = (net != null ? net.getSocketFactory().createSocket() : new Socket())) {
            s.setTcpNoDelay(true);
            s.connect(new InetSocketAddress(ip, port), timeoutMs);
            return (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
        } catch (Exception e) {
            return -1;
        }
    }
}
