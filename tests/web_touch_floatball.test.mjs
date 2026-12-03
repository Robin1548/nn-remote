import test from 'node:test';
import assert from 'node:assert/strict';
import touchEngine from '../web/touch-engine.js';
import pairStore from '../web/pair-store.js';

const { FloatingBallController, StreamTouchEngine, findTouchById } = touchEngine;
const {
  escapeHtml,
  decodePairCode,
  encodePairCode,
  parseUrlAuthParams,
  scrubLocationUrl,
  sanitizeEmbedApiPrefix,
  detectHostPlatform,
  buildProbeCandidates,
  resolveWsUrls,
  computeBackoffDelay,
  DeviceStore,
} = pairStore;

function createMockHarness(opts = {}) {
  const elListeners = new Map();
  const winListeners = new Map();
  const add = (bag, type, fn) => {
    if (!bag.has(type)) bag.set(type, []);
    bag.get(type).push(fn);
  };
  const remove = (bag, type, fn) => {
    const arr = bag.get(type);
    if (!arr) return;
    const idx = arr.indexOf(fn);
    if (idx >= 0) arr.splice(idx, 1);
  };
  const emit = (bag, type, ev) => {
    for (const fn of [...(bag.get(type) || [])]) {
      fn(ev);
    }
  };

  const classes = new Set();
  const el = {
    style: { left: '', top: '' },
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      contains: (name) => classes.has(name),
    },
    addEventListener: (type, fn) => add(elListeners, type, fn),
    removeEventListener: (type, fn) => remove(elListeners, type, fn),
  };

  const win = {
    innerWidth: opts.width ?? 390,
    innerHeight: opts.height ?? 844,
    addEventListener: (type, fn) => add(winListeners, type, fn),
    removeEventListener: (type, fn) => remove(winListeners, type, fn),
  };

  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
  };

  let now = 1000;
  let nextTimerId = 1;
  const timers = new Map();
  const fakeSetTimeout = (fn, delay) => {
    const id = nextTimerId++;
    timers.set(id, { fn, runAt: now + (delay || 0) });
    return id;
  };
  const fakeClearTimeout = (id) => {
    timers.delete(id);
  };
  const flushTimers = (ms) => {
    now += ms;
    for (const [id, t] of [...timers.entries()]) {
      if (t.runAt <= now) {
        timers.delete(id);
        t.fn();
      }
    }
  };

  let tapCount = 0;
  const ctrl = new FloatingBallController(el, () => {
    tapCount += 1;
  }, {
    win,
    storage,
    now: () => now,
    setTimeout: fakeSetTimeout,
    clearTimeout: fakeClearTimeout,
    getSafeInsets: () => opts.insets || { top: 0, bottom: 0, left: 0, right: 0 },
  });

  const makeTouchEvent = (touches, changedTouches = touches) => {
    let prevented = false;
    let stopped = false;
    return {
      touches,
      changedTouches,
      targetTouches: touches,
      preventDefault() { prevented = true; },
      stopPropagation() { stopped = true; },
      get defaultPrevented() { return prevented; },
      get propagationStopped() { return stopped; },
    };
  };

  return {
    ctrl,
    el,
    win,
    storage,
    get tapCount() { return tapCount; },
    advance(ms) { now += ms; },
    flushTimers,
    makeTouchEvent,
    emitEl: (type, ev) => emit(elListeners, type, ev),
    emitWin: (type, ev) => emit(winListeners, type, ev),
  };
}

test('findTouchById locates matching touch identifier across array-like lists', () => {
  const t1 = { identifier: 0, clientX: 10, clientY: 20 };
  const t2 = { identifier: 7, clientX: 30, clientY: 40 };
  assert.equal(findTouchById([t1, t2], 0), t1);
  assert.equal(findTouchById([t1, t2], 7), t2);
  assert.equal(findTouchById([t1, t2], 99), null);
  assert.equal(findTouchById([t1, t2], null), null);
});

test('① 按住悬浮球时第二指先抬起不触发点击，也不丢失第一指拖动/点击状态', () => {
  const h = createMockHarness();
  try {
    const f1 = { identifier: 10, clientX: 350, clientY: 300 };
    const f2Start = { identifier: 20, clientX: 80, clientY: 500 };
    const f2Move = { identifier: 20, clientX: 160, clientY: 520 };

    // 第一指按下悬浮球
    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    assert.equal(h.ctrl.activeTouchId, 10);
    assert.ok(h.ctrl.downTime > 0);

    // 第二指按下后移动并率先抬起
    h.advance(40);
    h.emitWin('touchmove', h.makeTouchEvent([f1, f2Move], [f2Move]));
    assert.equal(h.ctrl.dragging, false, '第二指移动不应让悬浮球进入拖动');

    h.advance(30);
    const secondEndEv = h.makeTouchEvent([f1], [f2Start]);
    h.emitWin('touchend', secondEndEv);
    assert.equal(h.tapCount, 0, '第二指先抬起绝不能触发点击打开工具栏');
    assert.equal(secondEndEv.defaultPrevented, false, '忽略非活跃触点时不应吞掉页面 touchend');
    assert.equal(h.ctrl.activeTouchId, 10, '第一指仍应保持活跃追踪');
    assert.ok(h.ctrl.downTime > 0, '第一指按下状态不应被提前清除');

    // 随后第一指正常抬起，才触发单击
    h.advance(50);
    h.emitWin('touchend', h.makeTouchEvent([], [f1]));
    assert.equal(h.tapCount, 1, '第一指正常抬起后应触发一次单击');
    assert.equal(h.ctrl.activeTouchId, null);
    assert.equal(h.ctrl.downTime, 0);
  } finally {
    h.ctrl.destroy();
  }
});

test('①b 拖动悬浮球期间第二指移动或抬起不会中断或误触', () => {
  const h = createMockHarness();
  try {
    const f1 = { identifier: 1, clientX: 344, clientY: 300 };
    const f1Mid = { identifier: 1, clientX: 200, clientY: 320 };
    const f2 = { identifier: 2, clientX: 50, clientY: 600 };

    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    h.advance(30);
    h.emitWin('touchmove', h.makeTouchEvent([f1Mid, f2], [f1Mid]));
    assert.equal(h.ctrl.dragging, true);
    const leftAfterF1 = h.el.style.left;

    // 第二指单独移动并抬起
    h.advance(20);
    h.emitWin('touchmove', h.makeTouchEvent([f1Mid, { identifier: 2, clientX: 120, clientY: 600 }], [{ identifier: 2, clientX: 120, clientY: 600 }]));
    assert.equal(h.el.style.left, leftAfterF1, '第二指移动不能拉偏悬浮球位置');

    h.emitWin('touchend', h.makeTouchEvent([f1Mid], [f2]));
    assert.equal(h.ctrl.dragging, true, '第二指抬起不应提前结束第一指拖动');
    assert.equal(h.ctrl.activeTouchId, 1);
    assert.equal(h.tapCount, 0);

    // 第一指最终抬起后吸边且不打开工具栏
    h.emitWin('touchend', h.makeTouchEvent([], [f1Mid]));
    assert.equal(h.ctrl.dragging, false);
    assert.equal(h.ctrl.activeTouchId, null);
    assert.equal(h.ctrl.state, 3);
    assert.equal(h.tapCount, 0);
  } finally {
    h.ctrl.destroy();
  }
});

test('② touchcancel 取消单击不打开工具栏，且不残留按下状态', () => {
  const h = createMockHarness();
  try {
    const f1 = { identifier: 3, clientX: 344, clientY: 300 };
    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    assert.equal(h.ctrl.activeTouchId, 3);
    assert.ok(h.ctrl.downTime > 0);

    h.advance(80);
    h.emitWin('touchcancel', h.makeTouchEvent([], [f1]));

    assert.equal(h.tapCount, 0, 'touchcancel 取消单击绝不能打开工具栏');
    assert.equal(h.ctrl.activeTouchId, null);
    assert.equal(h.ctrl.downTime, 0);
    assert.equal(h.ctrl.dragging, false);

    // 后续即便出现残留 touchend，也绝不会误触发点击
    h.advance(40);
    h.emitWin('touchend', h.makeTouchEvent([], [f1]));
    assert.equal(h.tapCount, 0);

    // 吸边动画和 idle 计时结束后回归 IDLE_DIM (0)
    h.flushTimers(500);
    h.flushTimers(2100);
    assert.equal(h.ctrl.state, 0);
    assert.equal(h.el.classList.contains('idle'), true);
  } finally {
    h.ctrl.destroy();
  }
});

test('③ touchcancel 取消拖动后正确清除拖动态并吸回屏幕边缘', () => {
  const h = createMockHarness({ width: 390, height: 844 });
  try {
    const startLeft = parseFloat(h.el.style.left);
    assert.equal(startLeft, 344, '初始位置应在右边缘 390-46=344');

    const f1 = { identifier: 5, clientX: 344, clientY: 300 };
    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    h.advance(30);

    // 拖到偏左区域 (origLeft=344, dx=-260 -> left=84，离左边缘 6 最近)
    const f1Drag = { identifier: 5, clientX: 84, clientY: 300 };
    h.emitWin('touchmove', h.makeTouchEvent([f1Drag], [f1Drag]));
    assert.equal(h.ctrl.dragging, true);
    assert.equal(h.ctrl.state, 2);
    assert.equal(parseFloat(h.el.style.left), 84);

    // 系统突发 touchcancel
    h.advance(40);
    h.emitWin('touchcancel', h.makeTouchEvent([], [f1Drag]));

    assert.equal(h.tapCount, 0, 'touchcancel 取消拖动绝不能打开工具栏');
    assert.equal(h.ctrl.dragging, false, '必须退出拖动态');
    assert.equal(h.ctrl.activeTouchId, null, '必须清除 activeTouchId');
    assert.equal(h.ctrl.downTime, 0, '必须清除 downTime');
    assert.equal(h.ctrl.state, 3, '应进入 SNAPPING 状态');
    assert.equal(h.el.classList.contains('snapping'), true);
    assert.equal(parseFloat(h.el.style.left), 6, '应吸回最近的左边缘 minX=6');
  } finally {
    h.ctrl.destroy();
  }
});

test('③b 另一根无关手指被 touchcancel 时不影响悬浮球当前活跃触点', () => {
  const h = createMockHarness();
  try {
    const f1 = { identifier: 11, clientX: 344, clientY: 300 };
    const f2 = { identifier: 22, clientX: 100, clientY: 500 };

    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    h.advance(40);
    // f2 被取消，但 f1 仍在 touches 中
    h.emitWin('touchcancel', h.makeTouchEvent([f1], [f2]));
    assert.equal(h.ctrl.activeTouchId, 11);
    assert.ok(h.ctrl.downTime > 0);

    h.advance(40);
    h.emitWin('touchend', h.makeTouchEvent([], [f1]));
    assert.equal(h.tapCount, 1);
  } finally {
    h.ctrl.destroy();
  }
});

test('④ 单指正常单击打开工具栏（含 identifier === 0 边界）', () => {
  const h = createMockHarness();
  try {
    const f0 = { identifier: 0, clientX: 344, clientY: 300 };
    h.emitEl('touchstart', h.makeTouchEvent([f0], [f0]));
    assert.equal(h.ctrl.activeTouchId, 0, 'identifier 为 0 时必须正常追踪（不能被 falsy 过滤）');

    h.advance(120);
    // 轻微抖动 5px 不超过 14px 拖动阈值
    const f0Jitter = { identifier: 0, clientX: 347, clientY: 304 };
    h.emitWin('touchmove', h.makeTouchEvent([f0Jitter], [f0Jitter]));
    assert.equal(h.ctrl.dragging, false);

    h.advance(60);
    h.emitWin('touchend', h.makeTouchEvent([], [f0Jitter]));
    assert.equal(h.tapCount, 1, '正常单击应打开工具栏');
    assert.equal(h.ctrl.activeTouchId, null);
    assert.equal(h.ctrl.downTime, 0);
  } finally {
    h.ctrl.destroy();
  }
});

test('⑤ 单指拖动后吸边并遵循安全区域 safe-area-inset 边界', () => {
  const h = createMockHarness({
    width: 390,
    height: 844,
    insets: { top: 47, bottom: 34, left: 0, right: 0 },
  });
  try {
    const f1 = { identifier: 8, clientX: 344, clientY: 300 };
    h.emitEl('touchstart', h.makeTouchEvent([f1], [f1]));
    h.advance(30);

    // 拖向顶部刘海区域，应被 clamp 到 minY = 14 + 47 = 61
    const f1Top = { identifier: 8, clientX: 200, clientY: 10 };
    h.emitWin('touchmove', h.makeTouchEvent([f1Top], [f1Top]));
    assert.equal(h.ctrl.dragging, true);
    assert.equal(parseFloat(h.el.style.top), 61, '拖动不得进入顶部刘海安全区');

    h.advance(60);
    h.emitWin('touchend', h.makeTouchEvent([], [f1Top]));
    assert.equal(h.tapCount, 0, '拖动后松手不应打开工具栏');
    assert.equal(h.ctrl.dragging, false);
    assert.equal(h.ctrl.state, 3);
    assert.equal(parseFloat(h.el.style.top), 61, '应吸附在顶部安全边界 minY=61');
  } finally {
    h.ctrl.destroy();
  }
});

test('nn1: 配对码纯 JS Base64URL 编解码（含 UTF-8 中文主机名、官方 /nn 中继路径与安全校验）', () => {
  const payload = {
    v: 1,
    name: '实验室-Linux主力机',
    token: 'tok_abcDEF123456',
    host: '192.168.50.8',
    lan: ['192.168.50.8', '10.0.0.12', 'bad/ip'],
    port: 48080,
    relay: 'https://relay.example.com:34433/nn',
    secure: 1,
  };
  const b64 = Buffer.from(JSON.stringify(payload), 'utf8')
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
  const decoded = decodePairCode(`nn1:${b64}`);
  assert.equal(decoded.name, '实验室-Linux主力机');
  assert.equal(decoded.token, 'tok_abcDEF123456');
  assert.deepEqual(decoded.lan, ['192.168.50.8', '10.0.0.12']);
  assert.equal(decoded.relay, 'https://relay.example.com:34433/nn');
  assert.equal(decoded.port, 48080);

  // 兼容不带 /nn 或带 /nn/ 尾斜杠的中继地址，均规范化为标准 /nn 后缀
  const noSuffixCode = 'nn1:' + Buffer.from(JSON.stringify({
    v: 1,
    token: 'tok_compat',
    lan: [],
    relay: 'https://relay.example.com:34433/',
  }), 'utf8').toString('base64url');
  assert.equal(decodePairCode(noSuffixCode).relay, 'https://relay.example.com:34433/nn');

  const trailingSlashCode = 'nn1:' + Buffer.from(JSON.stringify({
    v: 1,
    token: 'tok_compat2',
    lan: [],
    relay: 'https://relay.example.com:34433/nn/',
  }), 'utf8').toString('base64url');
  assert.equal(decodePairCode(trailingSlashCode).relay, 'https://relay.example.com:34433/nn');

  // 逆向编码保持官方 /nn 后缀与 Android/Host 完全互操作
  const reEncoded = encodePairCode({
    alias: decoded.name,
    token: decoded.token,
    lanHosts: decoded.lan,
    port: decoded.port,
    relay: 'https://relay.example.com:34433',
  });
  assert.ok(reEncoded.startsWith('nn1:'));
  const reDecoded = decodePairCode(reEncoded);
  assert.equal(reDecoded.token, decoded.token);
  assert.equal(reDecoded.relay, 'https://relay.example.com:34433/nn');

  // 拒绝危险 relay 协议、非 /nn 路径与凭据注入
  for (const badRelay of [
    'javascript:alert(1)',
    'http://evil.com:34433/nn',
    'https://user:pass@relay.example.com/nn',
    'https://relay.example.com/evil/path',
    'https://relay.example.com/nn/extra',
    'https://relay.example.com/nn?x=1',
  ]) {
    const badCode = 'nn1:' + Buffer.from(JSON.stringify({
      v: 1,
      token: 'tok_123',
      lan: ['192.168.1.2'],
      relay: badRelay,
    }), 'utf8').toString('base64url');
    assert.throws(() => decodePairCode(badCode), /中继地址不安全/);
  }
});

test('URL Hash/Query 一次性认证参数解析后立即通过 replaceState 清除防泄露', () => {
  const pairCode = encodePairCode({
    alias: 'MyHost',
    token: 'secret_tok_999',
    lanHosts: ['192.168.1.20'],
    relay: 'https://relay.test:34433',
  });
  let replacedUrl = null;
  const fakeWin = {
    location: {
      pathname: '/nn/',
      search: '?foo=1&token=legacy_leak',
      hash: `#pair=${encodeURIComponent(pairCode)}&autostream=1`,
    },
    history: {
      replaceState(_st, _t, nextUrl) {
        replacedUrl = nextUrl;
      },
    },
  };
  const parsed = scrubLocationUrl(fakeWin);
  assert.equal(parsed.pairRaw, pairCode);
  assert.equal(parsed.autostream, true);
  assert.equal(parsed.hasSensitive, true);
  assert.equal(replacedUrl, '/nn/?foo=1', '必须保留无关参数并彻底抹掉 hash 与敏感 token/pair');

  const hashOnly = parseUrlAuthParams({ pathname: '/nn/', search: '', hash: '#token=abc123' });
  assert.equal(hashOnly.token, 'abc123');
  assert.equal(hashOnly.cleanUrl, '/nn/');
});

test('IS_EMBED api_prefix 校验阻止跨源 Token Hijacking', () => {
  const loc = { origin: 'https://relay.example.com:34433' };
  assert.equal(sanitizeEmbedApiPrefix('/nn/api', loc), '/nn/api');
  assert.equal(sanitizeEmbedApiPrefix('/api/', loc), '/api');
  assert.equal(sanitizeEmbedApiPrefix('https://relay.example.com:34433/nn/api', loc), 'https://relay.example.com:34433/nn/api');
  assert.equal(sanitizeEmbedApiPrefix('https://evil.example.com/api', loc), '');
  assert.equal(sanitizeEmbedApiPrefix('//evil.example.com/api', loc), '');
  assert.equal(sanitizeEmbedApiPrefix('/nn/../pair', loc), '');
  assert.equal(sanitizeEmbedApiPrefix('javascript:alert(1)', loc), '');
});

test('DeviceStore 向下兼容旧单设备迁移，支持多设备保存、重命名、切换与删除', () => {
  const map = new Map([
    ['nn_token', 'old_single_token'],
    ['nn_lan_host', '192.168.3.9'],
  ]);
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };

  const store = new DeviceStore(storage);
  assert.equal(store.list().length, 1, '应自动迁移旧版单设备');
  assert.equal(store.getActive().token, 'old_single_token');
  assert.deepEqual(store.getActive().lanHosts, ['192.168.3.9']);

  const added = store.upsertFromPair({
    v: 1,
    name: 'ubuntu-workstation',
    token: 'linux_tok_2',
    lan: ['192.168.3.50', '10.10.0.5'],
    port: 48080,
    httpsPort: 48443,
    relay: 'https://relay.test:34433',
  }, 'Linux 开发机');
  assert.equal(store.list().length, 2);
  assert.equal(store.getActive().id, added.id);
  assert.equal(map.get('nn_token'), 'linux_tok_2', '切换活跃设备时应同步旧键保持兼容');
  assert.equal(map.get('nn_lan_host'), '192.168.3.50');

  store.rename(added.id, '书房 Ubuntu');
  assert.equal(store.getActive().alias, '书房 Ubuntu');

  const firstId = store.list()[1].id;
  store.setActive(firstId);
  assert.equal(store.getActive().token, 'old_single_token');

  store.remove(firstId);
  assert.equal(store.list().length, 1);
  assert.equal(store.getActive().id, added.id, '删除当前设备后自动切换到剩余设备');
});

test('OS 平台识别、多候选选路、WS 路径区分、XSS 转义与指数退避', () => {
  assert.equal(detectHostPlatform({ os: 'win32', platform_name: 'Windows', version: '1.1.0' }).key, 'windows');
  assert.equal(detectHostPlatform({ os: 'linux', platform_name: 'Linux', version: '1.1.0' }).modMetaLabel, 'Super');
  assert.equal(detectHostPlatform({ os: 'ohos', platform_name: 'OpenHarmony' }).key, 'ohos');

  const cands = buildProbeCandidates(
    { lanHosts: ['192.168.1.10', '10.0.0.8'], port: 48080, httpsPort: 48443, relay: 'https://relay.test:34433/nn' },
    { protocol: 'https:', hostname: 'relay.test', port: '34433', pathname: '/nn/', origin: 'https://relay.test:34433' }
  );
  assert.ok(cands.some((c) => c.prefix === 'https://192.168.1.10:48443/api'));
  assert.ok(cands.some((c) => c.prefix === 'https://10.0.0.8:48443/api'));
  assert.ok(cands.some((c) => c.prefix === '/nn/api'));
  assert.equal(cands.some((c) => c.prefix.includes('/nn/nn/')), false, '绝不能拼出 /nn/nn/api');
  assert.equal(cands.some((c) => c.prefix === 'https://relay.test:34433/nn/api'), false, '与当前页面同源时不应重复添加中继候选');

  const crossOriginCands = buildProbeCandidates(
    { lanHosts: ['192.168.1.10'], port: 48080, httpsPort: 48443, relay: 'https://relay.remote:34433/nn' },
    { protocol: 'https:', hostname: '127.0.0.1', port: '48443', pathname: '/nn/', origin: 'https://127.0.0.1:48443' }
  );
  assert.ok(crossOriginCands.some((c) => c.prefix === 'https://relay.remote:34433/nn/api'), '跨源中继应精准拼为 /nn/api');
  assert.equal(crossOriginCands.some((c) => c.prefix.includes('/nn/nn/')), false);

  assert.equal(
    resolveWsUrls('https://192.168.1.10:48443/api', { protocol: 'https:', host: 'relay.test:34433', pathname: '/nn/' }, { kind: 'control', token: 't1' }),
    'wss://192.168.1.10:48443/ws/control?token=t1',
    '直连 LAN IP 时 WS 路径必须是 /ws/control 而非 /nn/ws-control'
  );
  assert.equal(
    resolveWsUrls('https://relay.test:34433/nn/api', { protocol: 'https:', host: '127.0.0.1', pathname: '/' }, { kind: 'control', token: 't1' }),
    'wss://relay.test:34433/nn/ws-control?token=t1'
  );

  assert.equal(escapeHtml('<img src=x onerror="alert(1)">'), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
  assert.ok(computeBackoffDelay(1) < computeBackoffDelay(2));
  assert.ok(computeBackoffDelay(2) < computeBackoffDelay(3));
  assert.equal(computeBackoffDelay(20, 900, 10000), 10000);
});

test('StreamTouchEngine touchcancel 不会误发左键点击，并能释放已按下的拖拽', () => {
  const stageListeners = new Map();
  const addStage = (t, fn) => {
    if (!stageListeners.has(t)) stageListeners.set(t, []);
    stageListeners.get(t).push(fn);
  };
  const emitStage = (t, ev) => {
    for (const fn of (stageListeners.get(t) || [])) fn(ev);
  };

  const prevWindow = globalThis.window;
  const prevDoc = globalThis.document;
  const prevPerf = globalThis.performance;
  let now = 5000;
  globalThis.window = { innerWidth: 390, innerHeight: 844 };
  globalThis.document = {
    getElementById: () => null,
    createElement: () => ({ className: '', style: {}, remove() {} }),
  };
  globalThis.performance = { now: () => now };

  try {
    const sent = [];
    const stage = {
      addEventListener: addStage,
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 390, height: 844 }),
    };
    const mkEl = () => ({
      style: {},
      width: 0,
      videoWidth: 0,
      classList: { contains: () => true, toggle: () => {} },
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 390, height: 844 }),
      appendChild: () => {},
    });

    const engine = new StreamTouchEngine({
      stage,
      transformEl: mkEl(),
      canvasEl: mkEl(),
      videoEl: mkEl(),
      cursorEl: mkEl(),
      rippleLayer: mkEl(),
      send: (msg) => sent.push(msg),
    });

    // PENDING 态遇到 touchcancel：绝不能发 click_abs
    const t1 = { identifier: 1, clientX: 180, clientY: 400 };
    emitStage('touchstart', { touches: [t1], changedTouches: [t1], preventDefault() {} });
    now += 40;
    emitStage('touchcancel', { touches: [], changedTouches: [t1], preventDefault() {} });
    assert.equal(sent.length, 0, 'touchcancel 取消 PENDING 绝不能触发点击');
    assert.equal(engine.gesture, 'IDLE');

    // DRAG 态遇到 touchcancel：必须发 up_abs 释放鼠标防卡键
    engine.dragActive = true;
    engine.gesture = 'DRAG';
    engine.touches.set(2, { x: 180, y: 400 });
    emitStage('touchcancel', { touches: [], changedTouches: [{ identifier: 2, clientX: 180, clientY: 400 }], preventDefault() {} });
    assert.equal(engine.dragActive, false);
    assert.equal(engine.gesture, 'IDLE');
    assert.equal(sent.length, 1);
    assert.equal(sent[0].ev, 'up_abs');
  } finally {
    globalThis.window = prevWindow;
    globalThis.document = prevDoc;
    globalThis.performance = prevPerf;
  }
});
