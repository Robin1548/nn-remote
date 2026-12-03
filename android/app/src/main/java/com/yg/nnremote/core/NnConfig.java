package com.yg.nnremote.core;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

public class NnConfig {
    private static final String PREF = "nn_remote_prefs";
    private static final String KEY_DEVICES_JSON = "devices_json";
    private static final String KEY_ACTIVE_DEVICE_ID = "active_device_id";
    private static final String KEY_LAST_PROMPTED_TOKEN = "last_prompted_token";

    /** 单台被控主机档案（多设备簿核心模型）。 */
    public static class DeviceProfile {
        public String id = "";
        public String name = "";
        public String pairCode = "";
        public String token = "";
        public String lanIp = "";
        public List<String> lanCandidates = new ArrayList<>();
        public int httpPort = 48080;
        public String relayUrl = "";
        public String relayHost = "";
        public int relayPort = 0;
        public String stunHost = "";
        public boolean requireSecureCtrl = false;
        public String easytierNode = "";
        public String easytierUdpNode = "";
        public String easytierVirtualHost = "";
        public String easytierNetName = "";
        public String easytierNetSecret = "";
        /** 规范化系统标识：windows | linux | openharmony | macos | "" */
        public String osType = "";
        /** 展示用平台名：Windows | Linux | OpenHarmony | macOS | "" */
        public String platformName = "";
        /** 最近探测到的选路标签：局域网直连 | 局域网P2P | P2P直连 | 云端中继 | 离线 */
        public String lastRouteLabel = "";
        public int lastRtt = -1;
        public long lastSeen = 0L;
        public String lastResolution = "";

        public DeviceProfile() {
            this.id = generateDeviceId();
        }

        public static String generateDeviceId() {
            return "dev_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12);
        }

        public String displayName() {
            if (name != null && !name.trim().isEmpty()) return name.trim();
            if (lanIp != null && !lanIp.trim().isEmpty()) return lanIp.trim();
            if (!lanCandidates.isEmpty()) return lanCandidates.get(0);
            if (relayHost != null && !relayHost.trim().isEmpty()) return relayHost.trim();
            return "我的电脑";
        }

        public String displayPlatform() {
            return formatPlatformLabel(osType, platformName);
        }

        public boolean hasEasyTier() {
            return easytierNode != null && !easytierNode.trim().isEmpty()
                    && easytierVirtualHost != null && !easytierVirtualHost.trim().isEmpty();
        }

        public String effectiveRelayUrl() {
            String u = nz(relayUrl);
            if (!u.isEmpty()) return stripTrailingSlash(u);
            String h = nz(relayHost);
            if (!h.isEmpty()) {
                int p = relayPort > 0 ? relayPort : 34433;
                return "https://" + h + ":" + p + "/nn";
            }
            return "";
        }

        public void syncRelayFields() {
            String u = nz(relayUrl);
            if (!u.isEmpty()) {
                relayUrl = stripTrailingSlash(u);
                try {
                    URI uri = new URI(relayUrl);
                    String h = uri.getHost();
                    if (h != null && !h.isEmpty()) {
                        relayHost = h;
                    }
                    int p = uri.getPort();
                    if (p > 0) {
                        relayPort = p;
                    } else if (relayPort <= 0) {
                        relayPort = relayUrl.startsWith("https://") ? 443 : 80;
                    }
                } catch (Exception ignored) {}
            } else if (!nz(relayHost).isEmpty()) {
                int p = relayPort > 0 ? relayPort : 34433;
                relayPort = p;
                relayUrl = "https://" + nz(relayHost) + ":" + p + "/nn";
            } else {
                relayHost = "";
                relayPort = 0;
            }
        }

        public String effectiveStunHost() {
            if (stunHost != null && !stunHost.trim().isEmpty()) return stunHost.trim();
            if (relayHost != null && !relayHost.trim().isEmpty()) return relayHost.trim();
            String u = effectiveRelayUrl();
            if (!u.isEmpty()) {
                try {
                    String h = new URI(u).getHost();
                    return h == null ? "" : h;
                } catch (Exception ignored) {}
            }
            return "";
        }

        public void updateOsInfo(String rawOs, String rawPlatformName) {
            String norm = normalizeOsType(rawOs, rawPlatformName);
            if (!norm.isEmpty()) {
                this.osType = norm;
            }
            String lbl = formatPlatformLabel(this.osType, rawPlatformName);
            if (!lbl.isEmpty()) {
                this.platformName = lbl;
            }
        }

        /** 生成可分享/复制的 nn1: 配对码（包含最新名称与连接信息）。 */
        public String buildPairCode() {
            String tk = nz(token);
            if (tk.isEmpty()) {
                return nz(pairCode);
            }
            try {
                syncRelayFields();
                JSONObject o = new JSONObject();
                o.put("v", 1);
                o.put("name", displayName());
                o.put("token", tk);
                JSONArray lanArr = new JSONArray();
                List<String> merged = new ArrayList<>();
                if (!nz(lanIp).isEmpty()) merged.add(nz(lanIp));
                for (String c : lanCandidates) {
                    String tc = nz(c);
                    if (!tc.isEmpty() && !merged.contains(tc)) merged.add(tc);
                }
                for (String ip : merged) lanArr.put(ip);
                o.put("lan", lanArr);
                o.put("port", httpPort > 0 ? httpPort : 48080);
                o.put("relay", effectiveRelayUrl());
                if (!nz(stunHost).isEmpty()) o.put("stun", nz(stunHost));
                if (hasEasyTier()) {
                    JSONObject et = new JSONObject();
                    et.put("node", nz(easytierNode));
                    et.put("udp_node", nz(easytierUdpNode));
                    et.put("virtual_host", nz(easytierVirtualHost));
                    et.put("net_name", nz(easytierNetName));
                    et.put("net_secret", nz(easytierNetSecret));
                    o.put("easytier", et);
                }
                if (requireSecureCtrl) o.put("secure", 1);
                if (!nz(osType).isEmpty()) o.put("os", nz(osType));
                if (!nz(platformName).isEmpty()) o.put("platform_name", nz(platformName));
                byte[] raw = o.toString().getBytes(StandardCharsets.UTF_8);
                return "nn1:" + Base64.getUrlEncoder().withoutPadding().encodeToString(raw);
            } catch (Exception e) {
                return nz(pairCode);
            }
        }

        public JSONObject toJson() {
            syncRelayFields();
            JSONObject o = new JSONObject();
            try {
                o.put("id", nz(id).isEmpty() ? generateDeviceId() : nz(id));
                o.put("name", nz(name));
                o.put("pair_code", nz(pairCode));
                o.put("token", nz(token));
                o.put("lan_ip", nz(lanIp));
                JSONArray lans = new JSONArray();
                for (String ip : lanCandidates) {
                    String t = nz(ip);
                    if (!t.isEmpty()) lans.put(t);
                }
                o.put("lan_candidates", lans);
                o.put("http_port", httpPort > 0 ? httpPort : 48080);
                o.put("relay_url", nz(relayUrl));
                o.put("relay_host", nz(relayHost));
                o.put("relay_port", Math.max(0, relayPort));
                o.put("stun_host", nz(stunHost));
                o.put("require_secure_ctrl", requireSecureCtrl);
                o.put("et_node", nz(easytierNode));
                o.put("et_udp_node", nz(easytierUdpNode));
                o.put("et_virtual_host", nz(easytierVirtualHost));
                o.put("et_net_name", nz(easytierNetName));
                o.put("et_net_secret", nz(easytierNetSecret));
                o.put("os_type", nz(osType));
                o.put("platform_name", nz(platformName));
                o.put("last_route_label", nz(lastRouteLabel));
                o.put("last_rtt", lastRtt);
                o.put("last_seen", lastSeen);
                o.put("last_resolution", nz(lastResolution));
            } catch (Exception ignored) {}
            return o;
        }

        public static DeviceProfile fromJson(JSONObject o) {
            if (o == null) return null;
            DeviceProfile d = new DeviceProfile();
            String id = nz(o.optString("id", ""));
            d.id = id.isEmpty() ? generateDeviceId() : id;
            d.name = nz(o.optString("name", ""));
            d.pairCode = nz(o.optString("pair_code", ""));
            d.token = nz(o.optString("token", ""));
            d.lanIp = nz(o.optString("lan_ip", ""));
            d.lanCandidates = new ArrayList<>();
            JSONArray lans = o.optJSONArray("lan_candidates");
            if (lans != null) {
                for (int i = 0; i < lans.length(); i++) {
                    String ip = nz(lans.optString(i, ""));
                    if (!ip.isEmpty() && !d.lanCandidates.contains(ip)) {
                        d.lanCandidates.add(ip);
                    }
                }
            }
            d.httpPort = o.optInt("http_port", 48080);
            if (d.httpPort <= 0 || d.httpPort > 65535) d.httpPort = 48080;
            d.relayUrl = nz(o.optString("relay_url", ""));
            d.relayHost = nz(o.optString("relay_host", ""));
            d.relayPort = o.optInt("relay_port", 0);
            d.syncRelayFields();
            d.stunHost = nz(o.optString("stun_host", ""));
            d.requireSecureCtrl = o.optBoolean("require_secure_ctrl", false);
            d.easytierNode = nz(o.optString("et_node", ""));
            d.easytierUdpNode = nz(o.optString("et_udp_node", ""));
            d.easytierVirtualHost = nz(o.optString("et_virtual_host", ""));
            d.easytierNetName = nz(o.optString("et_net_name", ""));
            d.easytierNetSecret = nz(o.optString("et_net_secret", ""));
            d.osType = normalizeOsType(o.optString("os_type", ""), o.optString("platform_name", ""));
            d.platformName = formatPlatformLabel(d.osType, o.optString("platform_name", ""));
            d.lastRouteLabel = nz(o.optString("last_route_label", ""));
            d.lastRtt = o.optInt("last_rtt", -1);
            d.lastSeen = o.optLong("last_seen", 0L);
            d.lastResolution = nz(o.optString("last_resolution", ""));
            return d;
        }

        public static DeviceProfile fromPairCode(String code) {
            String c = code == null ? "" : code.trim();
            if (!c.startsWith("nn1:")) {
                throw new IllegalArgumentException("不是有效的配对码（应以 nn1: 开头）");
            }
            try {
                String body = c.substring(4).replaceAll("\\s+", "");
                if (body.isEmpty()) {
                    throw new IllegalArgumentException("配对码内容为空");
                }
                // 兼容不带或带 '=' 的 base64url
                byte[] raw = Base64.getUrlDecoder().decode(body);
                JSONObject o = new JSONObject(new String(raw, StandardCharsets.UTF_8));
                String tk = nz(o.optString("token", ""));
                if (tk.isEmpty()) {
                    throw new IllegalArgumentException("配对码缺少访问令牌");
                }
                DeviceProfile d = new DeviceProfile();
                d.pairCode = "nn1:" + body;
                d.token = tk;
                d.name = nz(o.optString("name", ""));
                d.relayUrl = nz(o.optString("relay", ""));
                d.relayHost = nz(o.optString("relay_host", ""));
                d.relayPort = o.optInt("relay_port", 0);
                d.syncRelayFields();
                int p = o.optInt("port", 48080);
                d.httpPort = (p > 0 && p <= 65535) ? p : 48080;
                d.requireSecureCtrl = (o.optInt("secure", 0) != 0) || o.optBoolean("secure", false);
                d.stunHost = nz(o.optString("stun", ""));
                d.lanCandidates = new ArrayList<>();
                JSONArray lan = o.optJSONArray("lan");
                if (lan != null) {
                    for (int i = 0; i < lan.length(); i++) {
                        String ip = nz(lan.optString(i, ""));
                        if (!ip.isEmpty() && !d.lanCandidates.contains(ip)) {
                            d.lanCandidates.add(ip);
                        }
                    }
                }
                d.lanIp = d.lanCandidates.isEmpty() ? "" : d.lanCandidates.get(0);
                JSONObject et = o.optJSONObject("easytier");
                if (et != null) {
                    d.easytierNode = nz(et.optString("node", ""));
                    d.easytierUdpNode = nz(et.optString("udp_node", ""));
                    d.easytierVirtualHost = nz(et.optString("virtual_host", ""));
                    d.easytierNetName = nz(et.optString("net_name", ""));
                    d.easytierNetSecret = nz(et.optString("net_secret", ""));
                }
                d.updateOsInfo(o.optString("os", ""), o.optString("platform_name", ""));
                return d;
            } catch (IllegalArgumentException e) {
                throw e;
            } catch (Exception e) {
                throw new IllegalArgumentException("配对码解析失败：" + e.getMessage());
            }
        }

        public DeviceProfile copy() {
            return fromJson(toJson());
        }
    }

    public String uniqueId = "";
    public String clientName = "nn远程";

    // ---- 多设备簿 ----
    public List<DeviceProfile> devices = new ArrayList<>();
    public String activeDeviceId = "";
    public String lastPromptedToken = "";

    // ---- 向下兼容的当前设备扁平字段（始终与 activeDevice 保持同步） ----
    public String agentToken = "";
    /** 配对码 secure=1：NNP2 控制通道使用 AES-GCM。 */
    public boolean requireSecureCtrl = false;
    /** 自建中继地址，如 https://relay.example.com:34433/nn；空 = 只走局域网直连 */
    public String relayUrl = "";
    /** P2P 打洞用的 STUN 主机（空则用中继主机；都空则不打洞） */
    public String stunHost = "";
    public String easytierNode = "";
    public String easytierUdpNode = "";
    public String easytierVirtualHost = "";
    public String easytierNetName = "";
    public String easytierNetSecret = "";
    public List<String> lanCandidates = new ArrayList<>();
    public String hostName = "";
    public String hostOsType = "";
    public int hostHttpPort = 48080;

    public String customHostIp = "";
    public String preferredEngine = "auto"; // auto | sunshine | webrtc
    public String defaultControlMode = "pointer_mode"; // pointer_mode | touch_mode | mode_vk
    public float pointerSensitivity = 1.45f;
    public int streamWidth = 1600;
    public int streamHeight = 900;
    public int streamFps = 60;
    public int streamBitrateKbps = 20000;

    public boolean autoAdaptPhone;
    public boolean showHud = true;
    public boolean showCornerButtons = true;
    public boolean showThumbMouse = true;
    public boolean pinchToZoom = true;
    public boolean scrollFollowFinger = true;
    public boolean clickVibrate = true;
    public int autoHideToolbarMode = 1; // 0=never, 1=hide_with_vk, 2=auto_hide
    public boolean autoLockOnExit;
    public boolean preferPortrait;
    public boolean autoPopupIme = true;

    public boolean rightCtrlToWin = true;
    public boolean rightAltToEsc;
    public boolean capsToTab = true;
    public int vkOpacityPct = 65; // 20..100
    public String qualityPreset = "auto"; // auto | hd | uhd | origin | custom

    public static NnConfig load(Context ctx) {
        NnConfig cfg = new NnConfig();
        SharedPreferences sp = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE);
        cfg.uniqueId = sp.getString("unique_id", "");
        if (cfg.uniqueId.isEmpty()) {
            byte[] b = new byte[8];
            new SecureRandom().nextBytes(b);
            StringBuilder hex = new StringBuilder();
            for (byte x : b) hex.append(String.format("%02X", x));
            cfg.uniqueId = hex.toString();
            sp.edit().putString("unique_id", cfg.uniqueId).apply();
        }
        cfg.hostName = sp.getString("host_name", "");
        cfg.relayUrl = sp.getString("relay_url", "");
        cfg.stunHost = sp.getString("stun_host", "");
        cfg.easytierNode = sp.getString("et_node", "");
        cfg.easytierUdpNode = sp.getString("et_udp_node", "");
        cfg.easytierVirtualHost = sp.getString("et_virtual_host", "");
        cfg.easytierNetName = sp.getString("et_net_name", "");
        cfg.easytierNetSecret = sp.getString("et_net_secret", "");
        String lans = sp.getString("lan_candidates", "");
        for (String ip : lans.split(",")) {
            if (!ip.trim().isEmpty()) cfg.lanCandidates.add(ip.trim());
        }
        cfg.customHostIp = sp.getString("custom_host_ip", "");
        cfg.preferredEngine = sp.getString("preferred_engine", "auto");
        cfg.defaultControlMode = sp.getString("default_mode", "pointer_mode");
        cfg.pointerSensitivity = sp.getFloat("pointer_sens", 1.45f);
        cfg.streamWidth = sp.getInt("stream_w", 1600);
        cfg.streamHeight = sp.getInt("stream_h", 900);
        cfg.streamFps = sp.getInt("stream_fps", 60);
        cfg.streamBitrateKbps = sp.getInt("stream_bitrate", 20000);
        cfg.autoAdaptPhone = sp.getBoolean("auto_adapt_phone", false);
        cfg.showHud = sp.getBoolean("show_hud", true);
        cfg.showCornerButtons = sp.getBoolean("show_corner_btns", false);
        cfg.showThumbMouse = sp.getBoolean("show_thumb_mouse", false);
        cfg.pinchToZoom = sp.getBoolean("pinch_to_zoom", true);
        cfg.scrollFollowFinger = sp.getBoolean("scroll_follow_finger", false);
        cfg.clickVibrate = sp.getBoolean("click_vibrate", true);
        cfg.autoHideToolbarMode = sp.getInt("auto_hide_toolbar_mode", 0);
        cfg.autoLockOnExit = sp.getBoolean("auto_lock_on_exit", false);
        cfg.preferPortrait = sp.getBoolean("prefer_portrait", false);
        cfg.autoPopupIme = sp.getBoolean("auto_popup_ime", true);
        cfg.rightCtrlToWin = sp.getBoolean("right_ctrl_to_win", true);
        cfg.rightAltToEsc = sp.getBoolean("right_alt_to_esc", false);
        cfg.capsToTab = sp.getBoolean("caps_to_tab", true);
        cfg.vkOpacityPct = sp.getInt("vk_opacity_pct", 65);
        String savedToken = sp.getString("agent_token", "");
        if (!savedToken.isEmpty()) cfg.agentToken = savedToken;
        cfg.requireSecureCtrl = sp.getBoolean("require_secure_ctrl", false);
        if (sp.getInt("pref_ui_ver", 0) < 280) {
            cfg.defaultControlMode = "pointer_mode";
            cfg.pointerSensitivity = 1.45f;
            cfg.showCornerButtons = false;
            cfg.showThumbMouse = false;
            cfg.autoHideToolbarMode = 0;
            cfg.preferPortrait = false;
            cfg.autoPopupIme = true;
            sp.edit()
                    .putString("default_mode", "pointer_mode")
                    .putFloat("pointer_sens", 1.45f)
                    .putBoolean("show_corner_btns", false)
                    .putBoolean("show_thumb_mouse", false)
                    .putInt("auto_hide_toolbar_mode", 0)
                    .putBoolean("prefer_portrait", false)
                    .putBoolean("auto_popup_ime", true)
                    .putInt("pref_ui_ver", 280)
                    .apply();
        }
        cfg.qualityPreset = sp.getString("quality_preset", "auto");
        if (sp.getInt("pref_ui_ver", 0) < 300) {
            // v3.0 默认值：显示鼠标按键/虚拟鼠标默认开，自动隐藏=按键映射启用时隐藏
            cfg.showCornerButtons = true;
            cfg.showThumbMouse = true;
            cfg.autoHideToolbarMode = 1;
            cfg.scrollFollowFinger = true;
            sp.edit()
                    .putBoolean("show_corner_btns", true)
                    .putBoolean("show_thumb_mouse", true)
                    .putInt("auto_hide_toolbar_mode", 1)
                    .putBoolean("scroll_follow_finger", true)
                    .putInt("pref_ui_ver", 300)
                    .apply();
        }

        cfg.lastPromptedToken = sp.getString(KEY_LAST_PROMPTED_TOKEN, "");
        String devicesJson = sp.getString(KEY_DEVICES_JSON, "");
        String savedActiveId = sp.getString(KEY_ACTIVE_DEVICE_ID, "");
        boolean migrated = cfg.loadOrMigrateDevices(devicesJson, savedActiveId);
        if (migrated) {
            sp.edit()
                    .putString(KEY_DEVICES_JSON, cfg.serializeDevicesJson())
                    .putString(KEY_ACTIVE_DEVICE_ID, nz(cfg.activeDeviceId))
                    .apply();
        }

        UdpP2PClient.setStunHost(cfg.effectiveStunHost());
        return cfg;
    }

    /**
     * 解析已保存的多设备 JSON；若尚无多设备数据但存在旧版单设备配置，自动无损迁移为首台设备。
     * @return 是否发生了旧数据迁移（需要写回持久化）
     */
    public boolean loadOrMigrateDevices(String devicesJson, String savedActiveId) {
        devices.clear();
        activeDeviceId = nz(savedActiveId);

        if (devicesJson != null && !devicesJson.trim().isEmpty()) {
            try {
                JSONArray arr = new JSONArray(devicesJson);
                for (int i = 0; i < arr.length(); i++) {
                    DeviceProfile d = DeviceProfile.fromJson(arr.optJSONObject(i));
                    if (d != null) devices.add(d);
                }
            } catch (Exception ignored) {}
        }

        boolean migrated = false;
        if (devices.isEmpty() && hasLegacyDeviceConfig()) {
            DeviceProfile legacy = new DeviceProfile();
            legacy.name = nz(hostName).isEmpty() ? "我的电脑" : nz(hostName);
            legacy.token = nz(agentToken);
            legacy.lanIp = nz(customHostIp);
            legacy.lanCandidates = new ArrayList<>();
            for (String ip : lanCandidates) {
                String t = nz(ip);
                if (!t.isEmpty() && !legacy.lanCandidates.contains(t)) legacy.lanCandidates.add(t);
            }
            if (!legacy.lanIp.isEmpty() && !legacy.lanCandidates.contains(legacy.lanIp)) {
                legacy.lanCandidates.add(0, legacy.lanIp);
            }
            legacy.relayUrl = nz(relayUrl);
            legacy.syncRelayFields();
            legacy.stunHost = nz(stunHost);
            legacy.requireSecureCtrl = requireSecureCtrl;
            legacy.easytierNode = nz(easytierNode);
            legacy.easytierUdpNode = nz(easytierUdpNode);
            legacy.easytierVirtualHost = nz(easytierVirtualHost);
            legacy.easytierNetName = nz(easytierNetName);
            legacy.easytierNetSecret = nz(easytierNetSecret);
            legacy.pairCode = legacy.buildPairCode();
            devices.add(legacy);
            activeDeviceId = legacy.id;
            migrated = true;
        }

        if (!devices.isEmpty()) {
            if (getDeviceById(activeDeviceId) == null) {
                activeDeviceId = devices.get(0).id;
            }
            syncActiveDeviceToLegacyFields();
        }
        return migrated;
    }

    private boolean hasLegacyDeviceConfig() {
        return !nz(agentToken).isEmpty()
                || !nz(customHostIp).isEmpty()
                || !nz(relayUrl).isEmpty()
                || !lanCandidates.isEmpty()
                || !nz(hostName).isEmpty();
    }

    public String serializeDevicesJson() {
        JSONArray arr = new JSONArray();
        for (DeviceProfile d : devices) {
            if (d != null) arr.put(d.toJson());
        }
        return arr.toString();
    }

    public DeviceProfile getActiveDevice() {
        if (devices.isEmpty()) return null;
        DeviceProfile found = getDeviceById(activeDeviceId);
        if (found != null) return found;
        activeDeviceId = devices.get(0).id;
        return devices.get(0);
    }

    public DeviceProfile getDeviceById(String id) {
        String tid = nz(id);
        if (tid.isEmpty()) return null;
        for (DeviceProfile d : devices) {
            if (d != null && tid.equals(d.id)) return d;
        }
        return null;
    }

    public DeviceProfile findDeviceByToken(String token) {
        String tk = nz(token);
        if (tk.isEmpty()) return null;
        for (DeviceProfile d : devices) {
            if (d != null && tk.equals(nz(d.token))) return d;
        }
        return null;
    }

    public boolean hasDeviceWithToken(String token) {
        return findDeviceByToken(token) != null;
    }

    public boolean setActiveDevice(String id) {
        DeviceProfile target = getDeviceById(id);
        if (target == null) return false;
        activeDeviceId = target.id;
        syncActiveDeviceToLegacyFields();
        UdpP2PClient.setStunHost(effectiveStunHost());
        return true;
    }

    /** 将当前选中设备同步到扁平兼容字段，保证旧 API 读取到的永远是当前默认设备。 */
    public void syncActiveDeviceToLegacyFields() {
        DeviceProfile d = getActiveDevice();
        if (d == null) {
            agentToken = "";
            hostName = "";
            hostOsType = "";
            hostHttpPort = 48080;
            customHostIp = "";
            relayUrl = "";
            stunHost = "";
            requireSecureCtrl = false;
            easytierNode = "";
            easytierUdpNode = "";
            easytierVirtualHost = "";
            easytierNetName = "";
            easytierNetSecret = "";
            lanCandidates.clear();
            return;
        }
        d.syncRelayFields();
        agentToken = nz(d.token);
        hostName = nz(d.name);
        hostOsType = nz(d.osType);
        hostHttpPort = d.httpPort > 0 ? d.httpPort : 48080;
        customHostIp = nz(d.lanIp);
        relayUrl = d.effectiveRelayUrl();
        stunHost = nz(d.stunHost);
        requireSecureCtrl = d.requireSecureCtrl;
        easytierNode = nz(d.easytierNode);
        easytierUdpNode = nz(d.easytierUdpNode);
        easytierVirtualHost = nz(d.easytierVirtualHost);
        easytierNetName = nz(d.easytierNetName);
        easytierNetSecret = nz(d.easytierNetSecret);
        lanCandidates.clear();
        for (String ip : d.lanCandidates) {
            String t = nz(ip);
            if (!t.isEmpty() && !lanCandidates.contains(t)) lanCandidates.add(t);
        }
        if (customHostIp.isEmpty() && !lanCandidates.isEmpty()) {
            customHostIp = lanCandidates.get(0);
        }
    }

    /** 将外部直接修改的扁平字段回写到当前活跃设备，保持双向兼容。 */
    public void syncLegacyFieldsToActiveDevice() {
        DeviceProfile d = getActiveDevice();
        if (d == null) {
            if (!hasLegacyDeviceConfig()) return;
            d = new DeviceProfile();
            d.name = nz(hostName).isEmpty() ? "我的电脑" : nz(hostName);
            devices.add(d);
            activeDeviceId = d.id;
        }
        if (!nz(hostName).isEmpty()) d.name = nz(hostName);
        d.token = nz(agentToken);
        d.lanIp = nz(customHostIp);
        d.lanCandidates = new ArrayList<>();
        for (String ip : lanCandidates) {
            String t = nz(ip);
            if (!t.isEmpty() && !d.lanCandidates.contains(t)) d.lanCandidates.add(t);
        }
        if (!d.lanIp.isEmpty() && !d.lanCandidates.contains(d.lanIp)) {
            d.lanCandidates.add(0, d.lanIp);
        }
        d.httpPort = hostHttpPort > 0 ? hostHttpPort : 48080;
        d.relayUrl = nz(relayUrl);
        d.syncRelayFields();
        d.stunHost = nz(stunHost);
        d.requireSecureCtrl = requireSecureCtrl;
        d.easytierNode = nz(easytierNode);
        d.easytierUdpNode = nz(easytierUdpNode);
        d.easytierVirtualHost = nz(easytierVirtualHost);
        d.easytierNetName = nz(easytierNetName);
        d.easytierNetSecret = nz(easytierNetSecret);
        if (!nz(hostOsType).isEmpty() && nz(d.osType).isEmpty()) {
            d.osType = normalizeOsType(hostOsType, "");
        }
    }

    /** 仅解析配对码用于预览确认，不修改当前配置。 */
    public static DeviceProfile parsePairCodePreview(String code) {
        return DeviceProfile.fromPairCode(code);
    }

    /**
     * 解析并导入/更新一台设备，且自动切换为默认设备。
     * 若已有相同 token 的设备，则就地更新其网络配置并保留用户原有自定义名称（除非原名为空）。
     */
    public DeviceProfile upsertDeviceFromPairCode(String code) {
        DeviceProfile parsed = DeviceProfile.fromPairCode(code);
        DeviceProfile existing = findDeviceByToken(parsed.token);
        if (existing != null) {
            if (nz(existing.name).isEmpty() && !nz(parsed.name).isEmpty()) {
                existing.name = parsed.name;
            }
            existing.pairCode = parsed.pairCode;
            existing.lanCandidates = new ArrayList<>(parsed.lanCandidates);
            if (!parsed.lanIp.isEmpty()) {
                existing.lanIp = parsed.lanIp;
            } else if (!existing.lanCandidates.isEmpty()) {
                existing.lanIp = existing.lanCandidates.get(0);
            }
            existing.httpPort = parsed.httpPort;
            existing.relayUrl = parsed.relayUrl;
            existing.relayHost = parsed.relayHost;
            existing.relayPort = parsed.relayPort;
            existing.syncRelayFields();
            existing.stunHost = parsed.stunHost;
            existing.requireSecureCtrl = parsed.requireSecureCtrl;
            existing.easytierNode = parsed.easytierNode;
            existing.easytierUdpNode = parsed.easytierUdpNode;
            existing.easytierVirtualHost = parsed.easytierVirtualHost;
            existing.easytierNetName = parsed.easytierNetName;
            existing.easytierNetSecret = parsed.easytierNetSecret;
            if (!nz(parsed.osType).isEmpty()) {
                existing.updateOsInfo(parsed.osType, parsed.platformName);
            }
            activeDeviceId = existing.id;
            syncActiveDeviceToLegacyFields();
            UdpP2PClient.setStunHost(effectiveStunHost());
            return existing;
        }
        devices.add(0, parsed);
        activeDeviceId = parsed.id;
        syncActiveDeviceToLegacyFields();
        UdpP2PClient.setStunHost(effectiveStunHost());
        return parsed;
    }

    /** 手动通过 IP + 密钥新增或更新设备，并切换为默认设备。 */
    public DeviceProfile upsertManualDevice(String name, String ip, String token) {
        String cleanIp = nz(ip);
        String cleanTok = nz(token);
        String cleanName = nz(name);
        DeviceProfile existing = !cleanTok.isEmpty() ? findDeviceByToken(cleanTok) : null;
        if (existing != null) {
            if (!cleanName.isEmpty()) existing.name = cleanName;
            if (!cleanIp.isEmpty()) {
                existing.lanIp = cleanIp;
                if (!existing.lanCandidates.contains(cleanIp)) existing.lanCandidates.add(0, cleanIp);
            }
            activeDeviceId = existing.id;
            syncActiveDeviceToLegacyFields();
            return existing;
        }
        DeviceProfile d = new DeviceProfile();
        d.name = !cleanName.isEmpty() ? cleanName : (!cleanIp.isEmpty() ? cleanIp : "我的电脑");
        d.lanIp = cleanIp;
        if (!cleanIp.isEmpty()) d.lanCandidates.add(cleanIp);
        d.token = cleanTok;
        devices.add(0, d);
        activeDeviceId = d.id;
        syncActiveDeviceToLegacyFields();
        return d;
    }

    public boolean renameDevice(String id, String newName) {
        DeviceProfile d = getDeviceById(id);
        String clean = nz(newName);
        if (d == null || clean.isEmpty()) return false;
        d.name = clean;
        if (d.id.equals(activeDeviceId)) {
            hostName = clean;
        }
        return true;
    }

    public boolean removeDevice(String id) {
        String tid = nz(id);
        int idx = -1;
        for (int i = 0; i < devices.size(); i++) {
            if (devices.get(i) != null && tid.equals(devices.get(i).id)) {
                idx = i;
                break;
            }
        }
        if (idx < 0) return false;
        devices.remove(idx);
        if (tid.equals(activeDeviceId)) {
            activeDeviceId = devices.isEmpty() ? "" : devices.get(0).id;
        }
        syncActiveDeviceToLegacyFields();
        UdpP2PClient.setStunHost(effectiveStunHost());
        return true;
    }

    /** 构建面向某台设备的独立配置快照（供后台并行探测，避免串台）。 */
    public NnConfig snapshotForDevice(DeviceProfile d) {
        NnConfig snap = new NnConfig();
        snap.uniqueId = this.uniqueId;
        snap.clientName = this.clientName;
        snap.preferredEngine = this.preferredEngine;
        if (d != null) {
            DeviceProfile cp = d.copy();
            snap.devices.add(cp);
            snap.activeDeviceId = cp.id;
            snap.syncActiveDeviceToLegacyFields();
        }
        return snap;
    }

    public void save(Context ctx) {
        syncLegacyFieldsToActiveDevice();
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
                .putString(KEY_DEVICES_JSON, serializeDevicesJson())
                .putString(KEY_ACTIVE_DEVICE_ID, nz(activeDeviceId))
                .putString(KEY_LAST_PROMPTED_TOKEN, nz(lastPromptedToken))
                .putString("custom_host_ip", nz(customHostIp))
                .putString("preferred_engine", preferredEngine == null ? "auto" : preferredEngine)
                .putString("default_mode", defaultControlMode)
                .putFloat("pointer_sens", pointerSensitivity)
                .putInt("stream_w", streamWidth)
                .putInt("stream_h", streamHeight)
                .putInt("stream_fps", streamFps)
                .putInt("stream_bitrate", streamBitrateKbps)
                .putBoolean("auto_adapt_phone", autoAdaptPhone)
                .putBoolean("show_hud", showHud)
                .putBoolean("show_corner_btns", showCornerButtons)
                .putBoolean("show_thumb_mouse", showThumbMouse)
                .putBoolean("pinch_to_zoom", pinchToZoom)
                .putBoolean("scroll_follow_finger", scrollFollowFinger)
                .putBoolean("click_vibrate", clickVibrate)
                .putInt("auto_hide_toolbar_mode", autoHideToolbarMode)
                .putBoolean("auto_lock_on_exit", autoLockOnExit)
                .putBoolean("prefer_portrait", preferPortrait)
                .putBoolean("auto_popup_ime", autoPopupIme)
                .putBoolean("right_ctrl_to_win", rightCtrlToWin)
                .putBoolean("right_alt_to_esc", rightAltToEsc)
                .putBoolean("caps_to_tab", capsToTab)
                .putInt("vk_opacity_pct", vkOpacityPct)
                .putString("quality_preset", qualityPreset == null ? "auto" : qualityPreset)
                .putString("agent_token", nz(agentToken))
                .putBoolean("require_secure_ctrl", requireSecureCtrl)
                .putString("host_name", nz(hostName))
                .putString("relay_url", nz(relayUrl))
                .putString("stun_host", nz(stunHost))
                .putString("et_node", nz(easytierNode))
                .putString("et_udp_node", nz(easytierUdpNode))
                .putString("et_virtual_host", nz(easytierVirtualHost))
                .putString("et_net_name", nz(easytierNetName))
                .putString("et_net_secret", nz(easytierNetSecret))
                .putString("lan_candidates", String.join(",", lanCandidates))
                .apply();
        UdpP2PClient.setStunHost(effectiveStunHost());
    }

    public static void saveLastPromptedToken(Context ctx, String token) {
        if (ctx == null) return;
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
                .putString(KEY_LAST_PROMPTED_TOKEN, nz(token))
                .apply();
    }

    public static String normalizeOsType(String rawOs, String rawPlatformName) {
        String s = (nz(rawOs) + " " + nz(rawPlatformName)).toLowerCase(Locale.ROOT).trim();
        if (s.isEmpty()) return "";
        if (s.contains("openharmony") || s.contains("ohos") || s.contains("harmony") || s.contains("kaihong")) {
            return "openharmony";
        }
        if (s.contains("win32") || s.contains("win64") || s.contains("windows") || s.equals("win")) {
            return "windows";
        }
        if (s.contains("linux") || s.contains("ubuntu") || s.contains("debian")
                || s.contains("arch") || s.contains("fedora") || s.contains("centos")) {
            return "linux";
        }
        if (s.contains("darwin") || s.contains("macos") || s.contains("mac os") || s.contains("osx")) {
            return "macos";
        }
        return nz(rawOs).toLowerCase(Locale.ROOT);
    }

    public static String formatPlatformLabel(String osType, String rawPlatformName) {
        String norm = normalizeOsType(osType, rawPlatformName);
        switch (norm) {
            case "windows": return "Windows";
            case "linux": return "Linux";
            case "openharmony": return "OpenHarmony";
            case "macos": return "macOS";
            default:
                String p = nz(rawPlatformName);
                return p.isEmpty() ? "" : p;
        }
    }

    private static String nz(String s) { return s == null ? "" : s.trim(); }

    private static String stripTrailingSlash(String u) {
        String s = nz(u);
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    public boolean hasEasyTier() {
        return easytierNode != null && !easytierNode.isEmpty()
                && easytierVirtualHost != null && !easytierVirtualHost.isEmpty();
    }

    /** STUN 主机：显式配置优先，否则取中继 URL 的主机名。 */
    public String effectiveStunHost() {
        if (stunHost != null && !stunHost.isEmpty()) return stunHost;
        try {
            if (relayUrl != null && !relayUrl.isEmpty()) {
                String h = new URI(relayUrl).getHost();
                return h == null ? "" : h;
            }
        } catch (Exception ignored) {}
        return "";
    }

    /**
     * 解析电脑端显示的配对码（nn1: + base64url(JSON)），写入多设备簿并同步当前活跃设备字段。
     * @return 成功返回电脑名，失败抛 IllegalArgumentException
     */
    public String applyPairCode(String code) {
        DeviceProfile profile = upsertDeviceFromPairCode(code);
        return profile.name == null ? "" : profile.name;
    }
}
