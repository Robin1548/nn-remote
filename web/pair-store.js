(function (root, factory) {
  'use strict';
  const api = factory(root);
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.NnPair = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : this), function () {
  'use strict';

  const DEVICES_KEY = 'nn_devices_v1';
  const ACTIVE_KEY = 'nn_active_device_id';
  const LEGACY_TOKEN_KEY = 'nn_token';
  const LEGACY_LAN_KEY = 'nn_lan_host';
  const LEGACY_RELAY_KEY = 'nn_relay_url';

  function escapeHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function stripControlChars(value, maxLen = 48) {
    return String(value ?? '')
      .replace(/[\x00-\x1F\x7F]/g, '')
      .trim()
      .slice(0, maxLen);
  }

  function validPort(port) {
    return Number.isInteger(port) && port > 0 && port <= 65535;
  }

  function isIPv4(ip) {
    const parts = String(ip).split('.');
    return parts.length === 4 && parts.every((p) => /^(0|[1-9][0-9]{0,2})$/.test(p) && Number(p) <= 255);
  }

  function sanitizeHostOrIp(raw) {
    const s = String(raw ?? '').trim();
    if (!s || s.length > 255) return '';
    if (/[\s/@?#\\'"<>]/.test(s)) return '';
    if (isIPv4(s)) return s;
    if (/^\[[a-fA-F0-9:]+\]$/.test(s)) return s;
    if (/^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$/.test(s)) {
      return s;
    }
    return '';
  }

  function sanitizeEmbedApiPrefix(raw, locationLike) {
    const s = String(raw ?? '').trim();
    if (!s || /[\x00-\x1F\x7F\\\s]/.test(s)) return '';
    // 允许站内相对路径（单 / 开头且非 //、不含 ..）
    if (s.startsWith('/')) {
      if (s.startsWith('//') || s.includes('..')) return '';
      return s.replace(/\/+$/, '') || '/';
    }
    // 仅允许与当前页面严格同源的绝对 http(s) URL，严防 api_prefix 劫持 Token
    try {
      const loc = locationLike || { origin: '' };
      const parsed = new URL(s);
      if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !loc.origin) return '';
      if (parsed.origin !== loc.origin) return '';
      if (parsed.pathname.includes('..')) return '';
      return `${parsed.origin}${parsed.pathname.replace(/\/+$/, '')}`;
    } catch (e) {
      return '';
    }
  }

  function validateRelayUrl(raw) {
    const s = String(raw ?? '').trim();
    if (!s) return '';
    // 严格拒绝非 https 协议（仅本机回环允许 http）以及含凭据、查询串、任意路径的 URL；
    // 与 host/nn_config.py::relay_base_url() 及 Android 对齐，允许可选 /nn 后缀并规范化为带 /nn。
    const m = /^(https?):\/\/(\[[a-fA-F0-9:]+\]|[a-zA-Z0-9][a-zA-Z0-9.-]{0,252})(?::([0-9]{1,5}))?(?:\/nn)?\/?$/i.exec(s);
    if (!m) return '';
    const scheme = m[1].toLowerCase();
    const host = m[2];
    const portStr = m[3];
    if (portStr && !validPort(Number(portStr))) return '';
    const isLoopback = host === '127.0.0.1' || host.toLowerCase() === 'localhost' || host === '[::1]';
    if (scheme !== 'https' && !isLoopback) return '';
    return `${scheme}://${host}${portStr ? ':' + portStr : ''}/nn`;
  }

  function relayOrigin(relayUrl) {
    const valid = validateRelayUrl(relayUrl);
    return valid ? valid.replace(/\/nn$/i, '') : '';
  }

  function base64UrlToUtf8(b64url) {
    const normalized = String(b64url).replace(/-/g, '+').replace(/_/g, '/');
    const padLen = (4 - (normalized.length % 4)) % 4;
    const padded = normalized + '='.repeat(padLen);
    if (!/^[A-Za-z0-9+/]*={0,2}$/.test(padded)) {
      throw new Error('配对码包含非法 Base64URL 字符');
    }
    if (typeof Buffer === 'function' && typeof Buffer.from === 'function') {
      return Buffer.from(padded, 'base64').toString('utf8');
    }
    if (typeof atob === 'function') {
      const bin = atob(padded);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) {
        bytes[i] = bin.charCodeAt(i);
      }
      if (typeof TextDecoder === 'function') {
        return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
      }
      let out = '';
      for (let i = 0; i < bytes.length; i++) out += '%' + bytes[i].toString(16).padStart(2, '0');
      return decodeURIComponent(out);
    }
    throw new Error('当前环境不支持 Base64 解码');
  }

  function utf8ToBase64Url(text) {
    if (typeof Buffer === 'function' && typeof Buffer.from === 'function') {
      return Buffer.from(String(text), 'utf8')
        .toString('base64')
        .replace(/\+/g, '-')
        .replace(/\//g, '_')
        .replace(/=+$/, '');
    }
    const bytes = new TextEncoder().encode(String(text));
    let bin = '';
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }

  function decodePairCode(rawInput) {
    const trimmed = String(rawInput ?? '').trim().replace(/\s+/g, '');
    if (!trimmed) {
      throw new Error('请输入 nn1: 配对码');
    }
    if (!/^nn1:/i.test(trimmed)) {
      throw new Error('配对码必须以 nn1: 开头');
    }
    const body = trimmed.slice(4);
    if (!body || body.length > 8192) {
      throw new Error('配对码长度无效');
    }

    let payload;
    try {
      const jsonStr = base64UrlToUtf8(body);
      payload = JSON.parse(jsonStr);
    } catch (e) {
      throw new Error('配对码解码失败，请确认粘贴完整');
    }

    if (!payload || typeof payload !== 'object') {
      throw new Error('配对码内容无效');
    }
    if (payload.v !== undefined && payload.v !== 1) {
      throw new Error(`不支持的配对码版本: ${payload.v}`);
    }
    const token = typeof payload.token === 'string' ? payload.token.trim() : '';
    if (!token || !/^[\x21-\x7E]{1,256}$/.test(token)) {
      throw new Error('配对码缺少有效的连接令牌');
    }

    const rawLanList = [];
    if (typeof payload.host === 'string' && payload.host.trim()) {
      rawLanList.push(payload.host.trim());
    }
    if (Array.isArray(payload.lan)) {
      for (const item of payload.lan) rawLanList.push(item);
    } else if (typeof payload.lan === 'string' && payload.lan.trim()) {
      rawLanList.push(payload.lan.trim());
    }

    const lan = [];
    const seen = new Set();
    for (const entry of rawLanList) {
      const clean = sanitizeHostOrIp(entry);
      if (clean && !seen.has(clean)) {
        seen.add(clean);
        lan.push(clean);
        if (lan.length >= 8) break;
      }
    }

    const rawRelay = typeof payload.relay === 'string' ? payload.relay.trim() : '';
    let relay = '';
    if (rawRelay) {
      relay = validateRelayUrl(rawRelay);
      if (!relay) {
        throw new Error('配对码中的中继地址不安全或格式无效');
      }
    }

    const port = validPort(Number(payload.port)) ? Number(payload.port) : 48080;
    const httpsPort = validPort(Number(payload.https_port)) ? Number(payload.https_port) : 48443;
    const name = stripControlChars(payload.name || payload.hostname || '', 48);

    return {
      v: 1,
      name,
      token,
      lan,
      host: lan[0] || '',
      port,
      httpsPort,
      relay,
      secure: payload.secure ? 1 : 0,
      easytier: payload.easytier && typeof payload.easytier === 'object' ? payload.easytier : null,
      raw: `nn1:${body}`,
    };
  }

  function encodePairCode(device) {
    if (!device || !device.token) return '';
    const payload = {
      v: 1,
      name: stripControlChars(device.alias || device.hostname || '', 48),
      token: String(device.token).trim(),
      lan: Array.isArray(device.lanHosts)
        ? device.lanHosts.map(sanitizeHostOrIp).filter(Boolean).slice(0, 8)
        : (device.lanHost ? [sanitizeHostOrIp(device.lanHost)].filter(Boolean) : []),
      port: validPort(Number(device.port)) ? Number(device.port) : 48080,
      relay: validateRelayUrl(device.relay || ''),
      secure: 1,
    };
    if (validPort(Number(device.httpsPort)) && Number(device.httpsPort) !== 48443) {
      payload.https_port = Number(device.httpsPort);
    }
    return `nn1:${utf8ToBase64Url(JSON.stringify(payload))}`;
  }

  function parseUrlAuthParams(locationLike) {
    const pathname = (locationLike && locationLike.pathname) || '/nn/';
    const searchStr = (locationLike && locationLike.search) || '';
    const hashStr = (locationLike && locationLike.hash) || '';

    const searchParams = new URLSearchParams(searchStr.startsWith('?') ? searchStr.slice(1) : searchStr);
    const rawHash = hashStr.startsWith('#') ? hashStr.slice(1) : hashStr;

    let hashPair = '';
    let hashToken = '';
    let hashAutostream = false;
    let hashHadSensitive = false;

    if (rawHash) {
      if (/^nn1:/i.test(rawHash.trim())) {
        hashPair = rawHash.trim();
        hashHadSensitive = true;
      } else {
        const hashParams = new URLSearchParams(rawHash);
        if (hashParams.has('pair')) {
          hashPair = (hashParams.get('pair') || '').trim();
          hashHadSensitive = true;
        }
        if (hashParams.has('token')) {
          hashToken = (hashParams.get('token') || '').trim();
          hashHadSensitive = true;
        }
        if (hashParams.get('autostream') === '1') {
          hashAutostream = true;
        }
      }
    }

    const searchPair = (searchParams.get('pair') || '').trim();
    const searchToken = (searchParams.get('token') || '').trim();
    const searchAutostream = searchParams.get('autostream') === '1';

    let searchHadSensitive = false;
    if (searchParams.has('pair')) {
      searchParams.delete('pair');
      searchHadSensitive = true;
    }
    if (searchParams.has('token')) {
      searchParams.delete('token');
      searchHadSensitive = true;
    }

    const cleanQuery = searchParams.toString();
    const cleanUrl = pathname + (cleanQuery ? `?${cleanQuery}` : '');

    return {
      pairRaw: hashPair || searchPair,
      token: hashToken || searchToken,
      autostream: hashAutostream || searchAutostream,
      hasSensitive: hashHadSensitive || searchHadSensitive,
      cleanUrl,
    };
  }

  function scrubLocationUrl(win) {
    if (!win || !win.location) {
      return { pairRaw: '', token: '', autostream: false, hasSensitive: false, cleanUrl: '' };
    }
    const parsed = parseUrlAuthParams(win.location);
    if ((parsed.hasSensitive || win.location.hash) && win.history && typeof win.history.replaceState === 'function') {
      try {
        win.history.replaceState({}, '', parsed.cleanUrl);
      } catch (e) {}
    }
    return parsed;
  }

  function detectHostPlatform(info) {
    const rawPlat = String((info && info.platform_name) || '').trim();
    const rawOs = String((info && info.os) || '').trim();
    const combined = `${rawPlat} ${rawOs}`.toLowerCase();
    const version = stripControlChars((info && info.version) || '', 24);

    if (/ohos|openharmony|harmony|kaihong/.test(combined)) {
      return { key: 'ohos', label: 'OpenHarmony', shortLabel: 'OHOS', modMetaLabel: 'Meta', version };
    }
    if (/linux|ubuntu|debian|arch|fedora|manjaro|nixos|alpine/.test(combined)) {
      return { key: 'linux', label: 'Linux', shortLabel: 'Linux', modMetaLabel: 'Super', version };
    }
    if (/darwin|macos|mac os|osx/.test(combined)) {
      return { key: 'macos', label: 'macOS', shortLabel: 'macOS', modMetaLabel: 'Cmd', version };
    }
    if (/win32|windows|cygwin|msys/.test(combined)) {
      return { key: 'windows', label: 'Windows', shortLabel: 'Windows', modMetaLabel: 'Win', version };
    }
    const gpu = String((info && info.gpu) || '').toLowerCase();
    if (gpu.includes('windows')) {
      return { key: 'windows', label: 'Windows', shortLabel: 'Windows', modMetaLabel: 'Win', version };
    }
    return { key: 'unknown', label: rawPlat || '桌面主机', shortLabel: 'Host', modMetaLabel: 'Super', version };
  }

  function buildProbeCandidates(device, locationLike) {
    const loc = locationLike || { protocol: 'https:', hostname: '127.0.0.1', port: '', pathname: '/nn/' };
    const isPageHttps = loc.protocol === 'https:';
    const isPageFile = loc.protocol === 'file:';
    const candidates = [];
    const seen = new Set();

    const pushCand = (cand) => {
      if (!cand.prefix || seen.has(cand.prefix)) return;
      seen.add(cand.prefix);
      candidates.push(cand);
    };

    const lanHosts = Array.isArray(device && device.lanHosts)
      ? device.lanHosts
      : (device && device.lanHost ? [device.lanHost] : []);
    const httpPort = validPort(Number(device && device.port)) ? Number(device.port) : 48080;
    const httpsPort = validPort(Number(device && device.httpsPort)) ? Number(device.httpsPort) : 48443;

    for (const rawIp of lanHosts) {
      const ip = sanitizeHostOrIp(rawIp);
      if (!ip) continue;
      if (isPageHttps) {
        pushCand({
          kind: 'lan',
          priority: 1,
          label: `局域网 (${ip})`,
          prefix: `https://${ip}:${httpsPort}/api`,
        });
      } else {
        pushCand({
          kind: 'lan',
          priority: 1,
          label: `局域网 (${ip})`,
          prefix: `http://${ip}:${httpPort}/api`,
        });
        pushCand({
          kind: 'lan',
          priority: 2,
          label: `局域网 TLS (${ip})`,
          prefix: `https://${ip}:${httpsPort}/api`,
        });
      }
    }

    if (!isPageFile) {
      const pathname = String(loc.pathname || '/');
      const localPrefix = pathname.startsWith('/nn') ? '/nn/api' : '/api';
      const hostname = String(loc.hostname || '');
      const isLocal = ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(hostname);
      const isRelayOrigin = String(loc.port || '') === '34433' || (pathname.startsWith('/nn') && !isLocal);
      pushCand({
        kind: isLocal ? 'local' : (isRelayOrigin ? 'relay' : 'direct'),
        priority: isLocal ? 0 : (isRelayOrigin ? 4 : 2),
        label: isLocal ? '本机直连' : (isRelayOrigin ? '中继通道' : `直连 (${hostname})`),
        prefix: localPrefix,
      });
    }

    const relayUrl = validateRelayUrl(device && device.relay);
    if (relayUrl) {
      const currentOrigin = !isPageFile && loc.origin ? loc.origin.replace(/\/$/, '').toLowerCase() : '';
      const targetOrigin = relayOrigin(relayUrl).toLowerCase();
      if (!currentOrigin || targetOrigin !== currentOrigin) {
        pushCand({
          kind: 'relay',
          priority: 5,
          label: '中继通道',
          prefix: `${relayUrl}/api`,
        });
      }
    }

    return candidates;
  }

  function resolveWsUrls(baseApiUrl, locationLike, params) {
    const loc = locationLike || { protocol: 'https:', host: '127.0.0.1:48443', pathname: '/nn/' };
    const apiUrl = String(baseApiUrl || '');
    let wsBase = '';
    let isRelayPath = false;

    if (/^https?:\/\//i.test(apiUrl)) {
      const u = new URL(apiUrl);
      const sch = u.protocol === 'https:' ? 'wss:' : 'ws:';
      wsBase = `${sch}//${u.host}`;
      isRelayPath = u.pathname.startsWith('/nn');
    } else {
      const sch = loc.protocol === 'https:' ? 'wss:' : 'ws:';
      wsBase = `${sch}//${loc.host}`;
      isRelayPath = apiUrl ? apiUrl.startsWith('/nn') : String(loc.pathname || '').startsWith('/nn');
    }

    const token = encodeURIComponent(String((params && params.token) || ''));
    if (params && params.kind === 'control') {
      const q = `?token=${token}`;
      return isRelayPath ? `${wsBase}/nn/ws-control${q}` : `${wsBase}/ws/control${q}`;
    }
    const disp = Number((params && params.displayIndex) || 0);
    const maxW = Number((params && params.maxWidth) || 1600);
    const qual = Number((params && params.quality) || 70);
    const fps = Number((params && params.fps) || 60);
    const q = `?token=${token}&display_index=${disp}&max_width=${maxW}&quality=${qual}&fps=${fps}`;
    return isRelayPath ? `${wsBase}/nn/ws-stream${q}` : `${wsBase}/ws/stream${q}`;
  }

  function computeBackoffDelay(attempt, baseMs = 900, maxMs = 12000) {
    const n = Math.max(1, Number(attempt) || 1);
    const raw = Math.round(baseMs * Math.pow(1.8, n - 1));
    return Math.min(maxMs, Math.max(baseMs, raw));
  }

  function generateId() {
    return 'dev_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
  }

  class DeviceStore {
    constructor(storage) {
      this.storage = storage || null;
      this.devices = [];
      this.activeId = '';
      this._load();
    }

    _getItem(key) {
      try {
        return this.storage ? this.storage.getItem(key) : null;
      } catch (e) {
        return null;
      }
    }

    _setItem(key, val) {
      try {
        if (!this.storage) return;
        if (val === null || val === undefined) {
          if (typeof this.storage.removeItem === 'function') this.storage.removeItem(key);
          else this.storage.setItem(key, '');
        } else {
          this.storage.setItem(key, String(val));
        }
      } catch (e) {}
    }

    _normalizeDevice(d) {
      const lanHosts = [];
      const seen = new Set();
      const rawLans = Array.isArray(d.lanHosts) ? d.lanHosts : (d.lanHost ? [d.lanHost] : []);
      for (const ip of rawLans) {
        const clean = sanitizeHostOrIp(ip);
        if (clean && !seen.has(clean)) {
          seen.add(clean);
          lanHosts.push(clean);
        }
      }
      return {
        id: String(d.id || generateId()),
        alias: stripControlChars(d.alias || '', 40),
        hostname: stripControlChars(d.hostname || '', 48),
        token: String(d.token || '').trim(),
        lanHosts,
        port: validPort(Number(d.port)) ? Number(d.port) : 48080,
        httpsPort: validPort(Number(d.httpsPort)) ? Number(d.httpsPort) : 48443,
        relay: validateRelayUrl(d.relay || ''),
        pairCode: typeof d.pairCode === 'string' ? d.pairCode : '',
        os: stripControlChars(d.os || '', 32),
        platformName: stripControlChars(d.platformName || '', 32),
        version: stripControlChars(d.version || '', 24),
        lastRtt: typeof d.lastRtt === 'number' ? d.lastRtt : null,
        lastRoute: stripControlChars(d.lastRoute || '', 48),
        updatedAt: Number(d.updatedAt) || Date.now(),
      };
    }

    _load() {
      let parsed = [];
      try {
        const raw = this._getItem(DEVICES_KEY);
        if (raw) {
          const arr = JSON.parse(raw);
          if (Array.isArray(arr)) {
            parsed = arr.filter((x) => x && typeof x === 'object' && x.token).map((x) => this._normalizeDevice(x));
          }
        }
      } catch (e) {}

      this.devices = parsed;
      this.activeId = this._getItem(ACTIVE_KEY) || '';

      // 向下兼容：若多设备列表为空，自动迁移旧版单设备 nn_token / nn_lan_host
      const legacyToken = (this._getItem(LEGACY_TOKEN_KEY) || '').trim();
      const legacyLan = sanitizeHostOrIp(this._getItem(LEGACY_LAN_KEY) || '');
      const legacyRelay = validateRelayUrl(this._getItem(LEGACY_RELAY_KEY) || '');
      if (this.devices.length === 0 && legacyToken) {
        const migrated = this._normalizeDevice({
          id: generateId(),
          alias: '默认主机',
          hostname: '',
          token: legacyToken,
          lanHosts: legacyLan ? [legacyLan] : [],
          relay: legacyRelay,
          updatedAt: Date.now(),
        });
        this.devices.push(migrated);
        this.activeId = migrated.id;
        this._persist();
      } else if (this.devices.length > 0 && !this.devices.some((d) => d.id === this.activeId)) {
        this.activeId = this.devices[0].id;
        this._persist();
      }
    }

    _persist() {
      this._setItem(DEVICES_KEY, JSON.stringify(this.devices));
      this._setItem(ACTIVE_KEY, this.activeId);
      const active = this.getActive();
      if (active) {
        this._setItem(LEGACY_TOKEN_KEY, active.token);
        this._setItem(LEGACY_LAN_KEY, active.lanHosts[0] || '');
        this._setItem(LEGACY_RELAY_KEY, active.relay || '');
      } else {
        this._setItem(LEGACY_TOKEN_KEY, '');
        this._setItem(LEGACY_LAN_KEY, '');
        this._setItem(LEGACY_RELAY_KEY, '');
      }
    }

    list() {
      return this.devices.map((d) => ({ ...d, lanHosts: [...d.lanHosts] }));
    }

    getActive() {
      if (!this.devices.length) return null;
      const found = this.devices.find((d) => d.id === this.activeId) || this.devices[0];
      return { ...found, lanHosts: [...found.lanHosts] };
    }

    setActive(id) {
      const found = this.devices.find((d) => d.id === id);
      if (!found) return null;
      this.activeId = found.id;
      this._persist();
      return this.getActive();
    }

    upsertFromPair(pairObj, aliasOverride) {
      const pair = typeof pairObj === 'string' ? decodePairCode(pairObj) : pairObj;
      if (!pair || !pair.token) throw new Error('无效的配对数据');
      const existing = this.devices.find((d) => d.token === pair.token);
      const cleanAlias = aliasOverride !== undefined ? stripControlChars(aliasOverride, 40) : undefined;

      if (existing) {
        if (cleanAlias !== undefined && cleanAlias !== '') existing.alias = cleanAlias;
        if (pair.name) existing.hostname = pair.name;
        if (pair.lan && pair.lan.length) existing.lanHosts = [...pair.lan];
        if (validPort(pair.port)) existing.port = pair.port;
        if (validPort(pair.httpsPort)) existing.httpsPort = pair.httpsPort;
        if (pair.relay !== undefined) existing.relay = validateRelayUrl(pair.relay);
        existing.pairCode = pair.raw || encodePairCode(existing);
        existing.updatedAt = Date.now();
        this.activeId = existing.id;
        this._persist();
        return this.getActive();
      }

      const created = this._normalizeDevice({
        id: generateId(),
        alias: cleanAlias || pair.name || '新远程主机',
        hostname: pair.name || '',
        token: pair.token,
        lanHosts: pair.lan || [],
        port: pair.port,
        httpsPort: pair.httpsPort,
        relay: pair.relay || '',
        pairCode: pair.raw || '',
        updatedAt: Date.now(),
      });
      this.devices.unshift(created);
      this.activeId = created.id;
      this._persist();
      return this.getActive();
    }

    upsertManual({ token, lanHost, relay, alias }) {
      const cleanToken = String(token || '').trim();
      const cleanLan = sanitizeHostOrIp(lanHost || '');
      const cleanRelay = validateRelayUrl(relay || '');
      const cleanAlias = alias !== undefined ? stripControlChars(alias, 40) : undefined;

      if (!cleanToken) {
        // 允许仅更新空状态
        this._setItem(LEGACY_TOKEN_KEY, '');
        this._setItem(LEGACY_LAN_KEY, cleanLan);
        return null;
      }

      const current = this.devices.find((d) => d.id === this.activeId) || this.devices.find((d) => d.token === cleanToken);
      if (current) {
        current.token = cleanToken;
        if (cleanLan) {
          current.lanHosts = [cleanLan, ...current.lanHosts.filter((x) => x !== cleanLan)].slice(0, 8);
        } else if (lanHost === '') {
          current.lanHosts = [];
        }
        if (relay !== undefined) current.relay = cleanRelay;
        if (cleanAlias !== undefined) current.alias = cleanAlias;
        current.pairCode = encodePairCode(current);
        current.updatedAt = Date.now();
        this.activeId = current.id;
        this._persist();
        return this.getActive();
      }

      const created = this._normalizeDevice({
        id: generateId(),
        alias: cleanAlias || '我的电脑',
        hostname: '',
        token: cleanToken,
        lanHosts: cleanLan ? [cleanLan] : [],
        relay: cleanRelay,
        updatedAt: Date.now(),
      });
      created.pairCode = encodePairCode(created);
      this.devices.unshift(created);
      this.activeId = created.id;
      this._persist();
      return this.getActive();
    }

    rename(id, alias) {
      const found = this.devices.find((d) => d.id === id);
      if (!found) return null;
      found.alias = stripControlChars(alias, 40);
      found.updatedAt = Date.now();
      this._persist();
      return { ...found, lanHosts: [...found.lanHosts] };
    }

    updateRuntimeInfo(id, info, rtt, routeLabel) {
      const targetId = id || this.activeId;
      const found = this.devices.find((d) => d.id === targetId);
      if (!found || !info) return null;
      const plat = detectHostPlatform(info);
      if (info.hostname) found.hostname = stripControlChars(info.hostname, 48);
      if (!found.alias && found.hostname) found.alias = found.hostname;
      found.os = info.os ? stripControlChars(info.os, 32) : found.os;
      found.platformName = plat.label;
      if (plat.version) found.version = plat.version;
      if (typeof rtt === 'number') found.lastRtt = rtt;
      if (routeLabel) found.lastRoute = stripControlChars(routeLabel, 48);
      if (Array.isArray(info.ips) && found.lanHosts.length === 0) {
        found.lanHosts = info.ips.map(sanitizeHostOrIp).filter(Boolean).slice(0, 8);
      }
      found.updatedAt = Date.now();
      this._persist();
      return { ...found, lanHosts: [...found.lanHosts] };
    }

    remove(id) {
      const idx = this.devices.findIndex((d) => d.id === id);
      if (idx < 0) return false;
      this.devices.splice(idx, 1);
      if (this.activeId === id) {
        this.activeId = this.devices[0] ? this.devices[0].id : '';
      }
      this._persist();
      return true;
    }
  }

  return {
    DEVICES_KEY,
    ACTIVE_KEY,
    LEGACY_TOKEN_KEY,
    LEGACY_LAN_KEY,
    escapeHtml,
    stripControlChars,
    sanitizeHostOrIp,
    sanitizeEmbedApiPrefix,
    validateRelayUrl,
    relayOrigin,
    decodePairCode,
    encodePairCode,
    parseUrlAuthParams,
    scrubLocationUrl,
    detectHostPlatform,
    buildProbeCandidates,
    resolveWsUrls,
    computeBackoffDelay,
    DeviceStore,
  };
});
