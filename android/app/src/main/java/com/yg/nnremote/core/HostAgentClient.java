package com.yg.nnremote.core;

import android.annotation.SuppressLint;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Proxy;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;
import java.util.concurrent.TimeUnit;

import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

import okhttp3.MediaType;
import okhttp3.MultipartBody;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;

public class HostAgentClient {
    private static final MediaType JSON_MT = MediaType.parse("application/json; charset=utf-8");

    private final OkHttpClient fallbackClient;
    private volatile String baseUrl = "";
    private volatile String token = "";

    public HostAgentClient() {
        this.fallbackClient = buildTrustAllClient();
    }

    private OkHttpClient clientFor(String url) {
        try {
            OkHttpClient phys = PhysicalNetHelper.getClientForUrl(url);
            if (phys != null) return phys;
        } catch (Exception ignored) {}
        return fallbackClient;
    }

    @SuppressLint("CustomX509TrustManager")
    private static OkHttpClient buildTrustAllClient() {
        try {
            X509TrustManager tm = new X509TrustManager() {
                @SuppressLint("TrustAllX509TrustManager")
                @Override public void checkClientTrusted(X509Certificate[] chain, String authType) {}
                @SuppressLint("TrustAllX509TrustManager")
                @Override public void checkServerTrusted(X509Certificate[] chain, String authType) {}
                @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            };
            SSLContext sc = SSLContext.getInstance("TLS");
            sc.init(null, new TrustManager[]{tm}, new SecureRandom());
            SSLSocketFactory sf = sc.getSocketFactory();
            return new OkHttpClient.Builder()
                    .proxy(Proxy.NO_PROXY)
                    .connectTimeout(4, TimeUnit.SECONDS)
                    .readTimeout(20, TimeUnit.SECONDS)
                    .writeTimeout(45, TimeUnit.SECONDS)
                    .sslSocketFactory(sf, tm)
                    .hostnameVerifier((h, s) -> true)
                    .build();
        } catch (Exception e) {
            return new OkHttpClient.Builder()
                    .proxy(Proxy.NO_PROXY)
                    .connectTimeout(4, TimeUnit.SECONDS)
                    .readTimeout(20, TimeUnit.SECONDS)
                    .build();
        }
    }

    public void configure(String host, int port, String token) {
        if (host != null && (host.startsWith("http://") || host.startsWith("https://"))) {
            this.baseUrl = host.endsWith("/") ? host.substring(0, host.length() - 1) : host;
        } else {
            this.baseUrl = "http://" + host + ":" + port;
        }
        this.token = token == null ? "" : token;
    }

    public void configureBaseUrl(String fullBaseUrl, String token) {
        if (fullBaseUrl == null) {
            this.baseUrl = "";
        } else {
            this.baseUrl = fullBaseUrl.endsWith("/") ? fullBaseUrl.substring(0, fullBaseUrl.length() - 1) : fullBaseUrl;
        }
        this.token = token == null ? "" : token;
    }

    public boolean isConfigured() {
        return baseUrl != null && !baseUrl.isEmpty();
    }

    public String getBaseUrl() {
        return baseUrl;
    }

    private Request.Builder reqBuilder(String path) {
        return new Request.Builder()
                .url(baseUrl + path)
                .header("X-NN-Token", token);
    }

    public JSONObject getJsonRawUrl(String url, String tokenHdr) throws Exception {
        Request.Builder b = new Request.Builder().url(url).get();
        if (tokenHdr != null && !tokenHdr.isEmpty()) b.header("X-NN-Token", tokenHdr);
        try (Response r = clientFor(url).newCall(b.build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    public JSONObject postJsonRawUrl(String url, String tokenHdr, JSONObject body, int timeoutMs) throws Exception {
        Request.Builder b = new Request.Builder().url(url)
                .post(RequestBody.create(body != null ? body.toString() : "{}", JSON_MT));
        if (tokenHdr != null && !tokenHdr.isEmpty()) b.header("X-NN-Token", tokenHdr);
        OkHttpClient cli = PhysicalNetHelper.getProbeClientForUrl(url, Math.max(500, timeoutMs));
        try (Response r = cli.newCall(b.build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    public JSONObject getInfo() throws Exception {
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/info").get().build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    public int pingMs() {
        if (!isConfigured()) return -1;
        long t0 = System.nanoTime();
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/health").get().build()).execute()) {
            if (!r.isSuccessful()) return -1;
            return (int) Math.max(1, (System.nanoTime() - t0) / 1_000_000L);
        } catch (Exception e) {
            return -1;
        }
    }

    public byte[] fetchPreview(int displayIdx) throws Exception {
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/preview.jpg?display_index=" + displayIdx + "&max_width=640").get().build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return r.body().bytes();
        }
    }

    public void sendUnicodeText(String text) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("text", text);
            postJsonAsync("/api/input/text", obj);
        } catch (Exception ignored) {}
    }

    public void sendKey(Object key, String action, String[] modifiers) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("key", key);
            obj.put("action", action);
            if (modifiers != null && modifiers.length > 0) {
                JSONArray arr = new JSONArray();
                for (String m : modifiers) arr.put(m);
                obj.put("modifiers", arr);
            }
            postJsonAsync("/api/input/key", obj);
        } catch (Exception ignored) {}
    }

    public void sendSystemAction(String action) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("action", action);
            postJsonAsync("/api/system/action", obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseAbs(String ev, double nx, double ny, String btn, int displayIndex) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("event", ev);
            obj.put("nx", nx);
            obj.put("ny", ny);
            obj.put("button", btn);
            obj.put("display_index", displayIndex);
            postJsonAsync("/api/input/mouse", obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseRel(double dx, double dy) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("event", "move_rel");
            obj.put("dx", dx);
            obj.put("dy", dy);
            postJsonAsync("/api/input/mouse", obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseBtn(String ev, String btn) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("event", ev);
            obj.put("button", btn);
            postJsonAsync("/api/input/mouse", obj);
        } catch (Exception ignored) {}
    }

    public void sendMouseWheel(int wheel) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("event", "wheel");
            obj.put("wheel", wheel);
            postJsonAsync("/api/input/mouse", obj);
        } catch (Exception ignored) {}
    }

    public String getClipboard() throws Exception {
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/clipboard").get().build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) return "";
            return new JSONObject(r.body().string()).optString("text", "");
        }
    }

    public void setClipboard(String text) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("text", text == null ? "" : text);
            postJsonAsync("/api/clipboard", obj);
        } catch (Exception ignored) {}
    }

    public JSONObject setDisplayMode(String action, int w, int h, int fps, boolean enabled) throws Exception {
        JSONObject obj = new JSONObject();
        obj.put("action", action);
        if (w > 0) obj.put("width", w);
        if (h > 0) obj.put("height", h);
        if (fps > 0) obj.put("fps", fps);
        obj.put("enabled", enabled);
        return postJsonSync("/api/displays/mode", obj);
    }

    public JSONObject listFiles(String path) throws Exception {
        String q = path == null || path.isEmpty() ? "" : ("?path=" + URLEncoder.encode(path, StandardCharsets.UTF_8.name()));
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/files/list" + q).get().build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    /** 流式上传：不把整个文件读进内存，避免大文件 OOM。 */
    public JSONObject uploadFileStream(String fileName, InputStream in) throws Exception {
        RequestBody fileBody = new RequestBody() {
            @Override public MediaType contentType() {
                return MediaType.parse("application/octet-stream");
            }

            // 输入流只能读一次：告诉 OkHttp 不要在连接失败后自动重发，
            // 否则第二次 writeTo 读到的是空流，电脑端会收到被截断的文件。
            @Override public boolean isOneShot() {
                return true;
            }

            @Override public void writeTo(okio.BufferedSink sink) throws IOException {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    sink.write(buf, 0, n);
                }
            }
        };
        RequestBody body = new MultipartBody.Builder()
                .setType(MultipartBody.FORM)
                .addFormDataPart("file", fileName, fileBody)
                .build();
        try (Response r = clientFor(baseUrl).newCall(reqBuilder("/api/files/upload").post(body).build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    /** 流式下载到任意 OutputStream（MediaStore 或应用私有目录）。 */
    public void downloadFileTo(String remotePath, OutputStream out) throws Exception {
        String url = "/api/files/download?path=" + URLEncoder.encode(remotePath, StandardCharsets.UTF_8.name());
        try (Response r = clientFor(baseUrl).newCall(reqBuilder(url).get().build()).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            try (InputStream is = r.body().byteStream()) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = is.read(buf)) > 0) out.write(buf, 0, n);
            }
        }
    }

    public JSONObject execTerminal(String cmd, String cwd) throws Exception {
        JSONObject obj = new JSONObject();
        obj.put("cmd", cmd);
        if (cwd != null && !cwd.isEmpty()) obj.put("cwd", cwd);
        return postJsonSync("/api/terminal/exec", obj);
    }

    public void launchHostApp(String appKey) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("app", appKey);
            postJsonAsync("/api/apps/launch", obj);
        } catch (Exception ignored) {}
    }

    private JSONObject postJsonSync(String path, JSONObject body) throws Exception {
        Request req = reqBuilder(path).post(RequestBody.create(body.toString(), JSON_MT)).build();
        try (Response r = clientFor(baseUrl).newCall(req).execute()) {
            if (!r.isSuccessful() || r.body() == null) throw new RuntimeException("HTTP " + r.code());
            return new JSONObject(r.body().string());
        }
    }

    private void postJsonAsync(String path, JSONObject body) {
        if (!isConfigured()) return;
        Request req = reqBuilder(path).post(RequestBody.create(body.toString(), JSON_MT)).build();
        clientFor(baseUrl).newCall(req).enqueue(new okhttp3.Callback() {
            @Override public void onFailure(okhttp3.Call call, java.io.IOException e) {}
            @Override public void onResponse(okhttp3.Call call, Response response) { response.close(); }
        });
    }
}
