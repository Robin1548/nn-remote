package com.yg.nnremote.core;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.util.Base64;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

public class NnConfigAndReconnectTest {

    private static String encodePair(JSONObject obj) {
        return "nn1:" + Base64.getUrlEncoder().withoutPadding()
                .encodeToString(obj.toString().getBytes(StandardCharsets.UTF_8));
    }

    @Test
    public void testPairCodeParseAndRoundTrip() throws Exception {
        JSONObject payload = new JSONObject();
        payload.put("v", 1);
        payload.put("name", "lab-ubuntu");
        payload.put("token", "nn_tok_linux_01");
        payload.put("lan", new JSONArray().put("192.168.10.22").put("10.0.0.5"));
        payload.put("port", 48080);
        payload.put("relay", "https://relay.example.com:34433/nn");
        payload.put("stun", "stun.example.com");
        payload.put("secure", 1);
        payload.put("os", "linux");
        payload.put("platform_name", "Linux");
        JSONObject et = new JSONObject();
        et.put("node", "tcp://1.2.3.4:11010");
        et.put("virtual_host", "10.126.126.1");
        payload.put("easytier", et);

        String code = encodePair(payload);
        NnConfig.DeviceProfile p = NnConfig.parsePairCodePreview(code);
        assertEquals("lab-ubuntu", p.name);
        assertEquals("nn_tok_linux_01", p.token);
        assertEquals("192.168.10.22", p.lanIp);
        assertEquals(2, p.lanCandidates.size());
        assertEquals(48080, p.httpPort);
        assertEquals("https://relay.example.com:34433/nn", p.relayUrl);
        assertEquals("relay.example.com", p.relayHost);
        assertEquals(34433, p.relayPort);
        assertEquals("stun.example.com", p.effectiveStunHost());
        assertTrue(p.requireSecureCtrl);
        assertTrue(p.hasEasyTier());
        assertEquals("linux", p.osType);
        assertEquals("Linux", p.displayPlatform());

        // Round-trip buildPairCode
        String rebuilt = p.buildPairCode();
        assertTrue(rebuilt.startsWith("nn1:"));
        NnConfig.DeviceProfile p2 = NnConfig.parsePairCodePreview(rebuilt);
        assertEquals(p.token, p2.token);
        assertEquals(p.name, p2.name);
        assertEquals(p.relayUrl, p2.relayUrl);
        assertTrue(p2.requireSecureCtrl);
    }

    @Test
    public void testInvalidPairCodesRejected() {
        String[] bads = {
                "",
                "http://example.com",
                "nn1:",
                "nn1:%%%not_base64%%%",
                encodePair(new JSONObject()) // missing token
        };
        for (String b : bads) {
            try {
                NnConfig.parsePairCodePreview(b);
                fail("Expected IllegalArgumentException for: " + b);
            } catch (IllegalArgumentException expected) {
                // expected
            }
        }
    }

    @Test
    public void testLegacySingleDeviceAutoMigration() {
        NnConfig cfg = new NnConfig();
        cfg.hostName = "OLD-WIN-PC";
        cfg.agentToken = "nn_legacy_tok_123";
        cfg.customHostIp = "192.168.1.9";
        cfg.lanCandidates.add("192.168.1.9");
        cfg.relayUrl = "https://relay.demo.org:34433/nn";
        cfg.requireSecureCtrl = true;

        boolean migrated = cfg.loadOrMigrateDevices("", "");
        assertTrue(migrated);
        assertEquals(1, cfg.devices.size());
        NnConfig.DeviceProfile active = cfg.getActiveDevice();
        assertNotNull(active);
        assertEquals("OLD-WIN-PC", active.name);
        assertEquals("nn_legacy_tok_123", active.token);
        assertEquals("192.168.1.9", active.lanIp);
        assertEquals("relay.demo.org", active.relayHost);
        assertEquals(34433, active.relayPort);
        assertTrue(active.requireSecureCtrl);

        // JSON persistence round-trip does not re-migrate
        String savedJson = cfg.serializeDevicesJson();
        String savedActive = cfg.activeDeviceId;
        NnConfig cfg2 = new NnConfig();
        boolean migrated2 = cfg2.loadOrMigrateDevices(savedJson, savedActive);
        assertFalse(migrated2);
        assertEquals(1, cfg2.devices.size());
        assertEquals("nn_legacy_tok_123", cfg2.agentToken);
        assertEquals("192.168.1.9", cfg2.customHostIp);
    }

    @Test
    public void testMultiDeviceCrudAndDeduplication() throws Exception {
        NnConfig cfg = new NnConfig();
        JSONObject j1 = new JSONObject().put("name", "WinDesk").put("token", "tok_1")
                .put("lan", new JSONArray().put("192.168.1.10"));
        JSONObject j2 = new JSONObject().put("name", "LinuxBox").put("token", "tok_2")
                .put("lan", new JSONArray().put("192.168.1.20")).put("os", "linux");

        NnConfig.DeviceProfile d1 = cfg.upsertDeviceFromPairCode(encodePair(j1));
        NnConfig.DeviceProfile d2 = cfg.upsertDeviceFromPairCode(encodePair(j2));
        assertEquals(2, cfg.devices.size());
        assertEquals(d2.id, cfg.activeDeviceId);
        assertEquals("tok_2", cfg.agentToken);
        assertTrue(cfg.hasDeviceWithToken("tok_1"));
        assertTrue(cfg.hasDeviceWithToken("tok_2"));

        // Rename d1 and upsert same token: keeps custom rename while updating LAN IP
        assertTrue(cfg.renameDevice(d1.id, "我的工作站"));
        JSONObject j1Updated = new JSONObject().put("name", "WinDesk").put("token", "tok_1")
                .put("lan", new JSONArray().put("192.168.1.99"));
        NnConfig.DeviceProfile d1Again = cfg.upsertDeviceFromPairCode(encodePair(j1Updated));
        assertEquals(2, cfg.devices.size());
        assertEquals(d1.id, d1Again.id);
        assertEquals("我的工作站", d1Again.name);
        assertEquals("192.168.1.99", cfg.customHostIp);

        // Switch active back to d2 and remove d2 -> auto falls back to d1
        assertTrue(cfg.setActiveDevice(d2.id));
        assertEquals("tok_2", cfg.agentToken);
        assertTrue(cfg.removeDevice(d2.id));
        assertEquals(1, cfg.devices.size());
        assertEquals(d1.id, cfg.activeDeviceId);
        assertEquals("tok_1", cfg.agentToken);

        // Removing last device clears legacy fields cleanly
        assertTrue(cfg.removeDevice(d1.id));
        assertTrue(cfg.devices.isEmpty());
        assertEquals("", cfg.agentToken);
        assertEquals("", cfg.customHostIp);
    }

    @Test
    public void testOsNormalization() {
        assertEquals("windows", NnConfig.normalizeOsType("win32", ""));
        assertEquals("Windows", NnConfig.formatPlatformLabel("win32", ""));
        assertEquals("linux", NnConfig.normalizeOsType("linux", "Linux"));
        assertEquals("Linux", NnConfig.formatPlatformLabel("linux", ""));
        assertEquals("openharmony", NnConfig.normalizeOsType("ohos", "OpenHarmony"));
        assertEquals("OpenHarmony", NnConfig.formatPlatformLabel("ohos", ""));
        assertEquals("macos", NnConfig.normalizeOsType("darwin", "macOS"));
        assertEquals("macOS", NnConfig.formatPlatformLabel("darwin", ""));
    }

    @Test
    public void testExponentialBackoffBounds() {
        assertEquals(1000L, NativeFrameStreamEngine.computeBackoffMs(0));
        assertEquals(1000L, NativeFrameStreamEngine.computeBackoffMs(1));
        assertEquals(2000L, NativeFrameStreamEngine.computeBackoffMs(2));
        assertEquals(4000L, NativeFrameStreamEngine.computeBackoffMs(3));
        assertEquals(8000L, NativeFrameStreamEngine.computeBackoffMs(4));
        assertEquals(15000L, NativeFrameStreamEngine.computeBackoffMs(5));
        assertEquals(15000L, NativeFrameStreamEngine.computeBackoffMs(20));
    }

    @Test
    public void testDownloadHelperSanitizeAndUrlFormatting() {
        assertEquals("download", DownloadHelper.sanitize("."));
        assertEquals("download", DownloadHelper.sanitize(".."));
        assertEquals("download", DownloadHelper.sanitize("..."));
        assertEquals("download", DownloadHelper.sanitize("   "));
        assertEquals("a_b_c.txt", DownloadHelper.sanitize("a/b\\c.txt"));

        assertEquals("http://192.168.1.5:48080", P2PRouteManager.formatHttpBaseUrl("192.168.1.5", 48080));
        assertEquals("http://[2001:db8::1]:48080", P2PRouteManager.formatHttpBaseUrl("2001:db8::1", 48080));
        assertEquals("https://relay.example.com/nn", P2PRouteManager.formatHttpBaseUrl("https://relay.example.com/nn/", 48080));
    }
}
