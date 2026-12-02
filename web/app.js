(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);

  const urlParams = new URLSearchParams(window.location.search);
  const IS_EMBED = urlParams.get('embed') === '1';
  if (urlParams.get('token')) {
    localStorage.setItem('nn_token', urlParams.get('token').trim());
    urlParams.delete('token');
    const cleanUrl = window.location.pathname + (urlParams.toString() ? '?' + urlParams.toString() : '');
    window.history.replaceState({}, '', cleanUrl);
  }

  // Migrate to v2.7 defaults: pointer_mode 0-lag cursor + auto IME popup + clean stage
  if (localStorage.getItem('nn_ui_ver') !== '270') {
    localStorage.setItem('nn_default_mode', 'pointer_mode');
    localStorage.setItem('nn_sensitivity', '1.45');
    localStorage.setItem('nn_thumb_mouse', '0');
    localStorage.setItem('nn_corner_btns', '0');
    localStorage.setItem('nn_show_hud', '1');
    localStorage.setItem('nn_ui_ver', '270');
  }

  const state = {
    token: localStorage.getItem('nn_token') || '',
    lanHost: localStorage.getItem('nn_lan_host') || '',
    baseApiUrl: '',
    routeLabel: '探测中...',
    hostInfo: null,
    engine: 'nnf2', // nnf2 | webrtc
    pc: null,
    dc: null,
    ctrlWs: null,
    streamWs: null,
    ctrlReconnectTimer: null,
    sessionId: null,
    pingTimer: null,
    previewTimer: null,
    currentDir: '',
    parentDir: '',
    displayIndex: 0,
    fps: 60,
    maxWidth: 1600,
    quality: 70,
    origW: 2560,
    origH: 1440,
    audioMuted: true,
    showCornerBtns: localStorage.getItem('nn_corner_btns') === '1',
    showThumbMouse: localStorage.getItem('nn_thumb_mouse') !== '0',
    vmExpanded: false,
    showHud: localStorage.getItem('nn_show_hud') !== '0',
    autoAdapt: localStorage.getItem('nn_auto_adapt') === '1',
    viewOnly: false,
    privacyEnabled: false,
    rotationDeg: 0,
    mods: { CTRL: 0, ALT: 0, SHIFT: 0, WIN: 0 },
    touchEngine: null,
    floatBall: null,
    vkLoaded: false,
    kbLoaded: false,
    // NNF2 decode + stable stats state
    decodingBusy: false,
    pendingKeyframe: null,
    pendingDeltas: [],
    decodedFramesWin: 0,
    unchangedWin: 0,
    statsWinTs: performance.now(),
    smoothFps: 0,
    rttMs: 0,
    cursorShape: 'arrow',
    lastImeSeq: -1,
    kbOpenedByAuto: false,
    imeFocusNy: 0.5,
  };

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/nn/sw.js').catch(() => {});
  }

  function showToast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add('hidden'), 2000);
  }

  function apiPrefix() {
    if (state.baseApiUrl) return state.baseApiUrl;
    return window.location.pathname.startsWith('/nn') ? '/nn/api' : '/api';
  }

  function wsBasePrefix() {
    if (state.baseApiUrl && /^https?:\/\//i.test(state.baseApiUrl)) {
      const u = new URL(state.baseApiUrl);
      const sch = u.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${sch}//${u.host}`;
    }
    const sch = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${sch}//${window.location.host}`;
  }

  function buildWsUrls(kind) {
    const base = wsBasePrefix();
    const isUuPath = window.location.pathname.startsWith('/nn');
    if (kind === 'control') {
      const q = `?token=${encodeURIComponent(state.token)}`;
      return isUuPath ? `${base}/nn/ws-control${q}` : `${base}/ws/control${q}`;
    }
    const q = `?token=${encodeURIComponent(state.token)}&display_index=${state.displayIndex}&max_width=${state.maxWidth}&quality=${state.quality}&fps=${state.fps}`;
    return isUuPath ? `${base}/nn/ws-stream${q}` : `${base}/ws/stream${q}`;
  }

  async function apiFetch(path, opts = {}) {
    const headers = Object.assign({ 'X-NN-Token': state.token }, opts.headers || {});
    const res = await fetch(`${apiPrefix()}${path}`, Object.assign({}, opts, { headers }));
    if (!res.ok) {
      const txt = await res.text().catch(() => '');
      throw new Error(`HTTP ${res.status}: ${txt.slice(0, 120)}`);
    }
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
  }

  async function probeBestRoute() {
    $('route-text').textContent = '探测中...';
    const candidates = [];
    if (state.lanHost) {
      candidates.push({ label: `局域网 (${state.lanHost})`, prefix: `https://${state.lanHost}:48443/api` });
    }
    const localPrefix = window.location.pathname.startsWith('/nn') ? '/nn/api' : '/api';
    const isLocal = ['127.0.0.1', 'localhost', '::1'].includes(window.location.hostname);
    candidates.push({
      label: isLocal ? '本机直连' : window.location.port === '34433' ? '中继通道' : `直连 (${window.location.hostname})`,
      prefix: localPrefix,
    });

    for (const cand of candidates) {
      try {
        const t0 = performance.now();
        const ctrl = new AbortController();
        const tid = setTimeout(() => ctrl.abort(), 3200);
        const r = await fetch(`${cand.prefix}/info`, { headers: { 'X-NN-Token': state.token }, signal: ctrl.signal });
        clearTimeout(tid);
        if (r.ok) {
          const info = await r.json();
          const rtt = Math.round(performance.now() - t0);
          state.baseApiUrl = cand.prefix;
          state.routeLabel = cand.label;
          state.hostInfo = info;
          renderHostCard(info, rtt);
          return true;
        }
      } catch (e) {}
    }

    $('route-dot').className = 'dot offline';
    $('host-dot').className = 'dot offline';
    $('route-text').textContent = state.token ? '主机离线或密钥错误' : '请先填写 Token';
    $('host-status-label').textContent = '离线';
    return false;
  }

  function renderHostCard(info, rtt) {
    $('route-dot').className = 'dot online';
    $('host-dot').className = 'dot online';
    $('route-text').textContent = state.routeLabel;
    $('host-status-label').textContent = '在线';
    $('net-type-chip').textContent = state.routeLabel;
    $('host-name').textContent = `我的电脑（${info.hostname || 'win-main'}）`;
    const primary = (info.displays || []).find((d) => d.primary) || (info.displays || [])[0];
    const dispText = primary ? `${primary.width}×${primary.height} · ${primary.fps}Hz` : '';
    $('host-specs').textContent = `${info.gpu || 'Windows Desktop'} · ${dispText}`;
    $('host-rtt').textContent = `${rtt} ms`;
    refreshPreview();
    renderDisplayList(info.displays || []);
    if (info.privacy) {
      state.privacyEnabled = !!info.privacy.enabled;
      setSwitchState($('sw-privacy-screen'), state.privacyEnabled);
    }
  }

  async function refreshPreview() {
    if (!state.token || $('home-shell').classList.contains('hidden')) return;
    try {
      const res = await fetch(`${apiPrefix()}/preview.jpg?display_index=${state.displayIndex}&max_width=640&_=${Date.now()}`, {
        headers: { 'X-NN-Token': state.token },
      });
      if (res.ok) {
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const img = $('host-preview');
        if (img._prevUrl) URL.revokeObjectURL(img._prevUrl);
        img._prevUrl = url;
        img.src = url;
      }
    } catch (e) {}
  }

  function setSwitchState(btn, on) {
    if (!btn) return;
    btn.classList.toggle('on', !!on);
    btn.setAttribute('aria-checked', on ? 'true' : 'false');
  }

  // ====== Control Transport (Control WebSocket / DataChannel primary, HTTP fallback) ======
  function sendControl(msg) {
    if (msg && msg.t === 'mouse_abs' && msg.display_index === undefined) {
      msg = { ...msg, display_index: state.displayIndex };
    }
    if (msg.t === 'stream_cfg' && state.streamWs && state.streamWs.readyState === WebSocket.OPEN) {
      try { state.streamWs.send(JSON.stringify(msg)); } catch (e) {}
    }
    if (state.ctrlWs && state.ctrlWs.readyState === WebSocket.OPEN) {
      try {
        state.ctrlWs.send(JSON.stringify(msg));
        return;
      } catch (e) {}
    }
    if (state.dc && state.dc.readyState === 'open') {
      try {
        state.dc.send(JSON.stringify(msg));
        return;
      } catch (e) {}
    }
    const t = msg.t;
    if (t === 'text') {
      apiFetch('/input/text', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: msg.s }) }).catch(() => {});
    } else if (t === 'key') {
      apiFetch('/input/key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: msg.k, action: msg.ev || 'tap', modifiers: msg.mods || [] }) }).catch(() => {});
    } else if (t === 'shortcut') {
      apiFetch('/system/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: msg.a }) }).catch(() => {});
    } else if (t === 'mouse_abs' || t === 'mouse_btn' || t === 'mouse_rel' || t === 'wheel') {
      const evType = msg.ev || (t === 'wheel' ? 'wheel' : t === 'mouse_rel' ? 'move_rel' : 'click');
      if (evType === 'move_abs' || evType === 'move_rel') {
        const now = performance.now();
        if (now - (state._lastHttpMoveTs || 0) < 35) return;
        state._lastHttpMoveTs = now;
      }
      apiFetch('/input/mouse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          event: evType,
          dx: msg.dx || 0,
          dy: t === 'wheel' ? 0 : (msg.dy || 0),
          nx: msg.nx,
          ny: msg.ny,
          button: msg.btn || 'left',
          wheel: t === 'wheel' ? (msg.dy || 0) : 0,
          display_index: state.displayIndex,
        }),
      }).catch(() => {});
    }
  }

  function updateCursorAsset(shape) {
    if (!shape) shape = 'arrow';
    state.cursorShape = shape;
    const img = $('cursor-img');
    if (!img) return;
    const target = `/nn/assets/cursors/ic_cursor_${shape}.webp`;
    if (!img.dataset.shape || img.dataset.shape !== shape) {
      img.dataset.shape = shape;
      img.src = target;
    }
  }

  function updateHudStatsDisplay() {
    $('hud-route').textContent = state.routeLabel || '直连';
    $('hud-rtt').textContent = `${state.rttMs || 1} ms`;
    if (state.smoothFps > 0) {
      $('hud-fps').textContent = `${state.smoothFps} FPS`;
    } else {
      $('hud-fps').textContent = `待机 · ${state.fps}Hz`;
    }
  }

  function connectControlWs() {
    closeControlWs();
    if (!state.token) return;
    const ws = new WebSocket(buildWsUrls('control'));
    state.ctrlWs = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({
        t: 'stream_cfg',
        display_index: state.displayIndex,
        max_width: state.maxWidth,
        quality: state.quality,
        fps: state.fps,
      }));
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.t === 'pong') {
          if (msg.ts) {
            state.rttMs = Math.max(1, Math.round(performance.now() - msg.ts));
          }
          if (msg.cursor) updateCursorAsset(msg.cursor);
          if (msg.ime) handleRemoteImeEvent(msg.ime);
          updateHudStatsDisplay();
        } else if (msg.t === 'ime') {
          handleRemoteImeEvent(msg);
        } else if (msg.t === 'clip') {
          showToast(`电脑剪贴板: ${(msg.s || '').slice(0, 30)}`);
          if (navigator.clipboard && msg.s) navigator.clipboard.writeText(msg.s).catch(() => {});
        }
      } catch (e) {}
    };
    ws.onclose = () => {
      if (state.ctrlWs === ws) state.ctrlWs = null;
      if (!$('stream-shell').classList.contains('hidden')) {
        clearTimeout(state.ctrlReconnectTimer);
        state.ctrlReconnectTimer = setTimeout(connectControlWs, 1200);
      }
    };
  }

  function closeControlWs() {
    clearTimeout(state.ctrlReconnectTimer);
    if (state.ctrlWs) {
      try { state.ctrlWs.close(); } catch (e) {}
      state.ctrlWs = null;
    }
  }

  // ====== High-Speed Native NNF2 Binary Stream Engine ======
  const CURSOR_NAMES = [
    'arrow', 'ibeam', 'wait', 'cross', 'up_arrow',
    'size_nwse', 'size_nesw', 'size_we', 'size_ns', 'size_all',
    'no', 'hand', 'app_starting', 'help',
  ];

  function startNnf2Stream() {
    closeNnf2Stream();
    closeWebRTC();
    state.engine = 'nnf2';
    const canvas = $('nnf2-canvas');
    const video = $('remote-video');
    canvas.classList.remove('hidden');
    video.classList.add('hidden');
    stopHttpFrameFallback();

    state.decodedFramesWin = 0;
    state.unchangedWin = 0;
    state.statsWinTs = performance.now();
    state.smoothFps = 0;

    const ws = new WebSocket(buildWsUrls('stream'));
    ws.binaryType = 'arraybuffer';
    state.streamWs = ws;

    ws.onmessage = (ev) => {
      if (!(ev.data instanceof ArrayBuffer)) return;
      const buf = ev.data;
      if (buf.byteLength < 26) return;
      const dv = new DataView(buf);
      if (dv.getUint8(0) !== 0x4E || dv.getUint8(1) !== 0x4E || dv.getUint8(2) !== 0x46 || dv.getUint8(3) !== 0x32) {
        return;
      }
      const origW = dv.getUint16(8, false);
      const origH = dv.getUint16(10, false);
      const frameW = dv.getUint16(12, false);
      const frameH = dv.getUint16(14, false);
      const patchX = dv.getUint16(16, false);
      const patchY = dv.getUint16(18, false);
      const cursorId = dv.getUint8(20);
      const flags = dv.getUint8(21);
      const payloadLen = dv.getUint32(22, false);
      if (26 + payloadLen > buf.byteLength) return;

      if (origW > 0 && origH > 0) {
        state.origW = origW;
        state.origH = origH;
        if (state.touchEngine) state.touchEngine.setRemoteDimensions(origW, origH);
      }
      const shape = CURSOR_NAMES[cursorId] || 'arrow';
      updateCursorAsset(shape);

      if (flags === 1 || payloadLen === 0) {
        state.unchangedWin++;
        return;
      }

      const slice = buf.slice(26, 26 + payloadLen);
      const job = { slice, frameW, frameH, patchX, patchY, flags };
      if (flags === 2) {
        state.pendingKeyframe = job;
        state.pendingDeltas.length = 0;
      } else {
        if (state.pendingDeltas.length >= 8) {
          // 解码跟不上时不要静默丢脏矩形，否则画面会残留到下一个关键帧。
          state.pendingDeltas.length = 0;
          requestNnf2Keyframe();
          return;
        }
        state.pendingDeltas.push(job);
      }
      drainDecodeQueue();
    };

    ws.onclose = () => {
      if (state.streamWs === ws && !$('stream-shell').classList.contains('hidden') && state.engine === 'nnf2') {
        setTimeout(() => {
          if (!$('stream-shell').classList.contains('hidden') && state.engine === 'nnf2') {
            startNnf2Stream();
          }
        }, 800);
      }
    };

    clearInterval(state.pingTimer);
    state.pingTimer = setInterval(() => {
      if (state.ctrlWs && state.ctrlWs.readyState === WebSocket.OPEN) {
        state.ctrlWs.send(JSON.stringify({ t: 'ping', ts: performance.now() }));
      }
      const now = performance.now();
      const dtSec = Math.max(0.2, (now - state.statsWinTs) / 1000);
      const frames = state.decodedFramesWin;
      const unch = state.unchangedWin;
      state.decodedFramesWin = 0;
      state.unchangedWin = 0;
      state.statsWinTs = now;
      if (frames > 0) {
        const raw = Math.round(frames / dtSec);
        state.smoothFps = state.smoothFps === 0 ? raw : Math.round(state.smoothFps * 0.35 + raw * 0.65);
      } else if (unch > 0) {
        state.smoothFps = 0;
      }
      updateHudStatsDisplay();
    }, 1000);
  }

  async function drainDecodeQueue() {
    if (state.decodingBusy) return;
    state.decodingBusy = true;
    try {
      while (state.pendingKeyframe || state.pendingDeltas.length > 0) {
        const job = state.pendingKeyframe || state.pendingDeltas.shift();
        if (state.pendingKeyframe) state.pendingKeyframe = null;

        const blob = new Blob([job.slice], { type: 'image/jpeg' });
        const bmp = await createImageBitmap(blob);
        try {
          const canvas = $('nnf2-canvas');
          if (job.frameW > 0 && job.frameH > 0 && (canvas.width !== job.frameW || canvas.height !== job.frameH)) {
            canvas.width = job.frameW;
            canvas.height = job.frameH;
          }
          const ctx = canvas.getContext('2d');
          ctx.drawImage(bmp, job.patchX, job.patchY);
          state.decodedFramesWin++;
        } finally {
          bmp.close();
        }
      }
    } catch (e) {
    } finally {
      state.decodingBusy = false;
    }
  }

  function closeNnf2Stream() {
    if (state.streamWs) {
      try { state.streamWs.close(); } catch (e) {}
      state.streamWs = null;
    }
    state.pendingKeyframe = null;
    state.pendingDeltas.length = 0;
  }

  function requestNnf2Keyframe() {
    const ws = state.streamWs;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try { ws.send(JSON.stringify({ t: 'keyframe' })); } catch (e) {}
    }
  }

  // ====== Enter / Exit Desktop ======
  async function enterDesktop() {
    if (!state.token) {
      showToast('请先在「我的」填写连接密钥');
      switchTab('tab-profile');
      return;
    }
    $('home-shell').classList.add('hidden');
    $('stream-shell').classList.remove('hidden');

    if (state.autoAdapt) {
      adaptPhoneResolution().catch(() => {});
    }

    initStreamUI();
    connectControlWs();
    if (state.engine === 'webrtc') {
      await startWebRTC();
    } else {
      startNnf2Stream();
    }
  }

  async function startWebRTC() {
    closeWebRTC();
    closeNnf2Stream();
    state.engine = 'webrtc';
    $('nnf2-canvas').classList.add('hidden');
    $('remote-video').classList.remove('hidden');

    // ICE 服务器由主机 config.json 下发（stun / turn），未配置时只用主机候选（局域网）
    let iceServers = [];
    try {
      const ice = await apiFetch('/ice');
      iceServers = (ice && ice.ice_servers) || [];
    } catch (_) {}
    const pc = new RTCPeerConnection({ iceServers });
    state.pc = pc;

    const dc = pc.createDataChannel('control', { ordered: true });
    state.dc = dc;
    dc.onopen = () => {
      sendControl({ t: 'stream_cfg', display_index: state.displayIndex, fps: state.fps, max_width: state.maxWidth });
    };
    dc.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.t === 'pong') {
          state.rttMs = Math.max(1, Math.round(performance.now() - msg.ts));
          state.smoothFps = Math.round(msg.fps || state.fps);
          if (msg.cursor) updateCursorAsset(msg.cursor);
          updateHudStatsDisplay();
        }
      } catch (e) {}
    };

    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.ontrack = (ev) => {
      const video = $('remote-video');
      video.srcObject = (ev.streams && ev.streams[0]) ? ev.streams[0] : new MediaStream([ev.track]);
      video.onplaying = () => stopHttpFrameFallback();
      video.play().catch(() => {});
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await new Promise((resolve) => {
      if (pc.iceGatheringState === 'complete') return resolve();
      const timer = setTimeout(resolve, 1200);
      pc.onicegatheringstatechange = () => {
        if (pc.iceGatheringState === 'complete') {
          clearTimeout(timer);
          resolve();
        }
      };
    });

    try {
      const ans = await apiFetch('/webrtc/offer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sdp: pc.localDescription.sdp,
          type: pc.localDescription.type,
          display_index: state.displayIndex,
          fps: state.fps,
          max_width: state.maxWidth,
        }),
      });
      state.sessionId = ans.session_id;
      await pc.setRemoteDescription(new RTCSessionDescription({ sdp: ans.sdp, type: ans.type }));
    } catch (e) {
      showToast(`WebRTC 连接失败，切回高速增量流`);
      startNnf2Stream();
      return;
    }

    clearInterval(state.pingTimer);
    state.pingTimer = setInterval(() => {
      if (state.dc && state.dc.readyState === 'open') {
        state.dc.send(JSON.stringify({ t: 'ping', ts: performance.now() }));
      }
    }, 1000);
  }

  function stopHttpFrameFallback() {
    clearTimeout(state.fallbackWatchdog);
    state.fallbackActive = false;
    const img = $('fallback-stream-img');
    if (img) {
      img.style.display = 'none';
      if (img._prevBlobUrl) {
        URL.revokeObjectURL(img._prevBlobUrl);
        img._prevBlobUrl = null;
      }
    }
  }

  function closeWebRTC() {
    stopHttpFrameFallback();
    clearInterval(state.pingTimer);
    if (state.sessionId) {
      apiFetch(`/webrtc/close?session_id=${encodeURIComponent(state.sessionId)}`, { method: 'POST' }).catch(() => {});
      state.sessionId = null;
    }
    if (state.dc) {
      try { state.dc.close(); } catch (e) {}
      state.dc = null;
    }
    if (state.pc) {
      try { state.pc.close(); } catch (e) {}
      state.pc = null;
    }
  }

  function quitDesktop() {
    clearInterval(state.pingTimer);
    closeNnf2Stream();
    closeWebRTC();
    closeControlWs();
    $('stream-shell').classList.add('hidden');
    $('control-center-backdrop').classList.add('hidden');
    $('home-shell').classList.remove('hidden');
    refreshPreview();
  }

  // ====== Streamlined Virtual Mouse Controller ======
  function setupVirtualMouse() {
    const ball = $('vm-ball');
    const panel = $('vm-panel');
    const grip = $('vm-grip');
    const closeBtn = $('vm-close');
    const pad = $('vm-pad');
    const leftBtn = $('vm-btn-left');
    const rightBtn = $('vm-btn-right');
    const wheel = $('vm-wheel');

    const loadPos = () => {
      try {
        const raw = localStorage.getItem('nn_vm_pos');
        if (raw) return JSON.parse(raw);
      } catch (e) {}
      return { left: Math.max(12, window.innerWidth - 90), top: Math.max(80, window.innerHeight - 130) };
    };

    const placeVm = (x, y) => {
      const ballLeft = Math.max(6, Math.min(window.innerWidth - 38, x + 20));
      const ballTop = Math.max(10, Math.min(window.innerHeight - 42, y + 32));
      ball.style.left = `${ballLeft}px`;
      ball.style.top = `${ballTop}px`;
      const pLeft = Math.max(6, Math.min(window.innerWidth - 78, x));
      const pTop = Math.max(10, Math.min(window.innerHeight - 102, y));
      panel.style.left = `${pLeft}px`;
      panel.style.top = `${pTop}px`;
      try { localStorage.setItem('nn_vm_pos', JSON.stringify({ left: pLeft, top: pTop })); } catch (e) {}
    };

    const initPos = loadPos();
    placeVm(initPos.left, initPos.top);

    const setExpanded = (exp) => {
      state.vmExpanded = !!exp;
      refreshVirtualMouseVisibility();
    };

    // Collapsed 32px ball: drag to move or tap to expand (prevent synthesized mouse double-firing)
    let lastVmTouchTs = 0;
    let bDown = null, bDrag = false;
    const onBallStart = (cx, cy, ev) => {
      ev.stopPropagation();
      bDown = { cx, cy, x: parseFloat(ball.style.left) || 0, y: parseFloat(ball.style.top) || 0 };
      bDrag = false;
    };
    const onBallMove = (cx, cy, ev) => {
      if (!bDown) return;
      const dx = cx - bDown.cx, dy = cy - bDown.cy;
      if (!bDrag && Math.hypot(dx, dy) > 8) bDrag = true;
      if (bDrag) {
        ev.preventDefault();
        placeVm(bDown.x + dx - 20, bDown.y + dy - 32);
      }
    };
    const onBallEnd = () => {
      if (!bDown) return;
      bDown = null;
      if (!bDrag) setExpanded(true);
    };
    ball.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onBallStart(e.touches[0].clientX, e.touches[0].clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (bDown) {
        lastVmTouchTs = performance.now();
        onBallMove(e.touches[0].clientX, e.touches[0].clientY, e);
      }
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (bDown) {
        lastVmTouchTs = performance.now();
        e.preventDefault();
        onBallEnd();
      }
    }, { passive: false });
    ball.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onBallStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      if (bDown) onBallMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onBallEnd();
    });

    closeBtn.onclick = (e) => {
      e.stopPropagation();
      setExpanded(false);
    };

    // Grip handle: reposition panel cleanly without moving cursor
    let gDown = null;
    const onGripStart = (cx, cy, ev) => {
      ev.stopPropagation();
      gDown = { cx, cy, x: parseFloat(panel.style.left) || 0, y: parseFloat(panel.style.top) || 0 };
    };
    const onGripMove = (cx, cy, ev) => {
      if (!gDown) return;
      ev.preventDefault();
      placeVm(gDown.x + (cx - gDown.cx), gDown.y + (cy - gDown.cy));
    };
    const onGripEnd = () => { gDown = null; };
    grip.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onGripStart(e.touches[0].clientX, e.touches[0].clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (gDown) {
        lastVmTouchTs = performance.now();
        onGripMove(e.touches[0].clientX, e.touches[0].clientY, e);
      }
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (gDown) {
        lastVmTouchTs = performance.now();
        e.preventDefault();
        onGripEnd();
      }
    }, { passive: false });
    grip.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onGripStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      if (gDown) onGripMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onGripEnd();
    });

    // Lower pad: smooth relative cursor movement + single/double click
    let pDown = null, pMoved = false, pLastTap = 0;
    const onPadStart = (cx, cy, ev) => {
      ev.stopPropagation();
      pDown = { startX: cx, startY: cy, lastX: cx, lastY: cy };
      pMoved = false;
    };
    const onPadMove = (cx, cy, ev) => {
      if (!pDown) return;
      ev.preventDefault();
      const dx = cx - pDown.lastX;
      const dy = cy - pDown.lastY;
      pDown.lastX = cx;
      pDown.lastY = cy;
      if (!pMoved && Math.hypot(cx - pDown.startX, cy - pDown.startY) > 2) pMoved = true;
      if (pMoved && state.touchEngine) {
        state.touchEngine.moveCursorByDelta(dx, dy);
      }
    };
    const onPadEnd = () => {
      if (!pDown) return;
      pDown = null;
      if (!pMoved && state.touchEngine) {
        const now = performance.now();
        if (now - pLastTap < 300) {
          pLastTap = 0;
          state.touchEngine.clickAtCursor('dblclick_abs', 'left');
        } else {
          pLastTap = now;
          state.touchEngine.clickAtCursor('click_abs', 'left');
        }
      }
    };
    pad.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onPadStart(e.touches[0].clientX, e.touches[0].clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (pDown) {
        lastVmTouchTs = performance.now();
        onPadMove(e.touches[0].clientX, e.touches[0].clientY, e);
      }
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (pDown) {
        lastVmTouchTs = performance.now();
        e.preventDefault();
        onPadEnd();
      }
    }, { passive: false });
    pad.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onPadStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      if (pDown) onPadMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onPadEnd();
    });

    // Left / Right keys (support press-hold + drag)
    const bindVmKey = (el, btnName) => {
      let kDown = null;
      const start = (cx, cy, ev) => {
        ev.stopPropagation();
        ev.preventDefault();
        kDown = { lastX: cx, lastY: cy };
        el.classList.add('pressed');
        state.touchEngine && state.touchEngine.clickAtCursor('down_abs', btnName);
      };
      const move = (cx, cy) => {
        if (!kDown) return;
        const dx = cx - kDown.lastX;
        const dy = cy - kDown.lastY;
        kDown.lastX = cx;
        kDown.lastY = cy;
        if (Math.hypot(dx, dy) > 0 && state.touchEngine) {
          state.touchEngine.moveCursorByDelta(dx, dy);
        }
      };
      const end = () => {
        if (!kDown) return;
        kDown = null;
        el.classList.remove('pressed');
        state.touchEngine && state.touchEngine.clickAtCursor('up_abs', btnName);
      };
      el.addEventListener('touchstart', (e) => {
        lastVmTouchTs = performance.now();
        start(e.touches[0].clientX, e.touches[0].clientY, e);
      }, { passive: false });
      window.addEventListener('touchmove', (e) => {
        if (kDown) {
          lastVmTouchTs = performance.now();
          move(e.touches[0].clientX, e.touches[0].clientY);
        }
      }, { passive: false });
      window.addEventListener('touchend', (e) => {
        if (kDown) {
          lastVmTouchTs = performance.now();
          e.preventDefault();
          end();
        }
      }, { passive: false });
      el.addEventListener('mousedown', (e) => {
        if (performance.now() - lastVmTouchTs < 650) return;
        start(e.clientX, e.clientY, e);
      });
      window.addEventListener('mousemove', (e) => {
        if (performance.now() - lastVmTouchTs < 650) return;
        if (kDown) move(e.clientX, e.clientY);
      });
      window.addEventListener('mouseup', () => {
        if (performance.now() - lastVmTouchTs < 650) return;
        end();
      });
    };
    bindVmKey(leftBtn, 'left');
    bindVmKey(rightBtn, 'right');

    // Middle wheel: scroll or tap for middle click
    let wDown = null, wMoved = false;
    const onWStart = (cy, ev) => {
      ev.stopPropagation();
      ev.preventDefault();
      wDown = { startY: cy, lastY: cy };
      wMoved = false;
    };
    const onWMove = (cy) => {
      if (!wDown) return;
      const dy = cy - wDown.lastY;
      wDown.lastY = cy;
      if (Math.abs(cy - wDown.startY) > 4) wMoved = true;
      if (wMoved) sendControl({ t: 'wheel', dy: Math.round(-dy * 4.5) });
    };
    const onWEnd = () => {
      if (!wDown) return;
      wDown = null;
      if (!wMoved && state.touchEngine) {
        state.touchEngine.clickAtCursor('click_abs', 'middle');
      }
    };
    wheel.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      onWStart(e.touches[0].clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (wDown) {
        lastVmTouchTs = performance.now();
        onWMove(e.touches[0].clientY);
      }
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (wDown) {
        lastVmTouchTs = performance.now();
        e.preventDefault();
        onWEnd();
      }
    }, { passive: false });
    wheel.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onWStart(e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650) return;
      if (wDown) onWMove(e.clientY);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650) return;
      onWEnd();
    });

    window.addEventListener('resize', () => {
      placeVm(parseFloat(panel.style.left) || (window.innerWidth - 90), parseFloat(panel.style.top) || (window.innerHeight - 130));
    });

    state._setVmExpanded = setExpanded;
  }

  function refreshVirtualMouseVisibility() {
    const allow = state.showThumbMouse && !state.viewOnly;
    $('vm-ball').classList.toggle('hidden', !allow || state.vmExpanded);
    $('vm-panel').classList.toggle('hidden', !allow || !state.vmExpanded);
    if (state.touchEngine) {
      state.touchEngine.setVirtualMouseExpanded(allow && state.vmExpanded);
    }
  }

  // ====== Stream UI & Interactions ======
  let streamUIInitialized = false;
  function initStreamUI() {
    const defaultMode = localStorage.getItem('nn_default_mode') || 'touch_mode';
    const sens = parseFloat(localStorage.getItem('nn_sensitivity') || '1.35');

    if (!streamUIInitialized) {
      streamUIInitialized = true;
      state.touchEngine = new window.NnTouch.StreamTouchEngine({
        stage: $('video-stage'),
        transformEl: $('video-transform'),
        canvasEl: $('nnf2-canvas'),
        videoEl: $('remote-video'),
        cursorEl: $('virtual-cursor'),
        rippleLayer: $('ripple-layer'),
        send: sendControl,
        onZoomChange: (z) => { $('zoom-val-label').textContent = `${z.toFixed(2)}x`; },
        onThreeFingerSwipe: () => toggleKeyboardDock(),
      });

      state.floatBall = new window.NnTouch.FloatingBallController($('float-ball'), () => {
        $('compact-toolbar').classList.toggle('hidden');
      });

      setupVirtualMouse();

      $('tb-mode').onclick = () => {
        const next = state.touchEngine.mode === 'touch_mode' ? 'pointer_mode' : 'touch_mode';
        setControlMode(next);
        $('compact-toolbar').classList.add('hidden');
      };
      $('tb-vmouse').onclick = () => {
        if (!state.showThumbMouse) {
          state.showThumbMouse = true;
          localStorage.setItem('nn_thumb_mouse', '1');
          setSwitchState($('sw-thumb-mouse'), true);
        }
        state.vmExpanded = !state.vmExpanded;
        refreshVirtualMouseVisibility();
        $('compact-toolbar').classList.add('hidden');
      };
      $('tb-keyboard').onclick = () => {
        toggleKeyboardDock();
        $('compact-toolbar').classList.add('hidden');
      };
      $('tb-audio').onclick = () => {
        toggleAudio();
        $('compact-toolbar').classList.add('hidden');
      };
      $('tb-center').onclick = () => {
        $('compact-toolbar').classList.add('hidden');
        $('control-center-backdrop').classList.remove('hidden');
      };

      const bindCornerBtn = (el, btnName) => {
        el.addEventListener('touchstart', (e) => {
          e.preventDefault(); e.stopPropagation();
          el.classList.add('pressed');
          sendControl({ t: 'mouse_btn', ev: 'down', btn: btnName });
        }, { passive: false });
        el.addEventListener('touchend', (e) => {
          e.preventDefault(); e.stopPropagation();
          el.classList.remove('pressed');
          sendControl({ t: 'mouse_btn', ev: 'up', btn: btnName });
        }, { passive: false });
        el.addEventListener('mousedown', (e) => {
          e.stopPropagation();
          el.classList.add('pressed');
          sendControl({ t: 'mouse_btn', ev: 'down', btn: btnName });
        });
        el.addEventListener('mouseup', (e) => {
          e.stopPropagation();
          el.classList.remove('pressed');
          sendControl({ t: 'mouse_btn', ev: 'up', btn: btnName });
        });
      };
      bindCornerBtn($('btn-mouse-left'), 'left');
      bindCornerBtn($('btn-mouse-right'), 'right');
      bindCornerBtn($('btn-mouse-mid'), 'middle');

      let rollerLastY = 0;
      let rollerActive = false;
      $('scroll-roller').addEventListener('touchstart', (e) => {
        e.preventDefault(); e.stopPropagation();
        rollerActive = true;
        rollerLastY = e.touches[0].clientY;
      }, { passive: false });
      $('scroll-roller').addEventListener('touchmove', (e) => {
        if (!rollerActive) return;
        e.preventDefault(); e.stopPropagation();
        const dy = e.touches[0].clientY - rollerLastY;
        rollerLastY = e.touches[0].clientY;
        sendControl({ t: 'wheel', dy: Math.round(-dy * 6) });
      }, { passive: false });
      $('scroll-roller').addEventListener('touchend', () => { rollerActive = false; });

      setupKeyboardDock();
      setupControlCenter();

      window.__UU_DEBUG = {
        getState: () => ({
          mode: state.touchEngine ? state.touchEngine.mode : state.engine,
          engine: state.engine,
          origW: state.origW,
          origH: state.origH,
          canvasW: $('nnf2-canvas').width,
          canvasH: $('nnf2-canvas').height,
          canvasRect: $('nnf2-canvas').getBoundingClientRect().toJSON(),
          cursorX: state.touchEngine ? state.touchEngine.cursorX : 0,
          cursorY: state.touchEngine ? state.touchEngine.cursorY : 0,
          cursorNorm: state.touchEngine ? state.touchEngine.getCursorNorm() : null,
          cursorVisible: !$('virtual-cursor').classList.contains('hidden'),
          vmExpanded: state.vmExpanded,
          vmPanelRect: $('vm-panel').getBoundingClientRect().toJSON(),
          fps: state.fps,
          smoothFps: state.smoothFps,
          maxWidth: state.maxWidth,
          quality: state.quality,
          rttMs: state.rttMs,
          hudText: $('stats-hud').textContent.replace(/\s+/g, ' ').trim(),
        }),
      };
    }

    state.touchEngine.sensitivity = sens;
    setControlMode(defaultMode);
    $('stats-hud').classList.toggle('hidden', !state.showHud);
    setSwitchState($('sw-thumb-mouse'), state.showThumbMouse);
    setSwitchState($('sw-corner-btns'), state.showCornerBtns);
    refreshVirtualMouseVisibility();
  }

  function setControlMode(mode) {
    state.viewOnly = (mode === 'view_only');
    state.touchEngine.setMode(mode);
    const labelMap = {
      touch_mode: '触控',
      pointer_mode: '指针',
      mode_vk: '游戏键',
      view_only: '仅观看',
    };
    $('hud-mode').textContent = labelMap[mode] || mode;
    $('tb-mode-label').textContent = mode === 'touch_mode' ? '屏幕触控' : mode === 'pointer_mode' ? '鼠标指针' : '游戏键';

    document.querySelectorAll('#cc-mode-tabs .seg-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.mode === mode);
    });
    $('mouse-corner-layer').classList.toggle('hidden', !state.showCornerBtns || mode === 'mode_vk' || mode === 'view_only');
    $('vk-layer').classList.toggle('hidden', mode !== 'mode_vk');
    setSwitchState($('sw-vk-layer'), mode === 'mode_vk');
    setSwitchState($('sw-view-only'), state.viewOnly);
    $('cc-viewonly').classList.toggle('active', state.viewOnly);
    refreshVirtualMouseVisibility();

    if (mode === 'mode_vk' && !state.vkLoaded) {
      loadVirtualKeys();
    }
  }

  function toggleAudio() {
    const v = $('remote-video');
    state.audioMuted = !state.audioMuted;
    v.muted = state.audioMuted;
    $('cc-audio').classList.toggle('active', !state.audioMuted);
    $('tb-audio-ico').textContent = state.audioMuted ? '🔇' : '🔊';
    $('tb-audio-label').textContent = state.audioMuted ? '静音' : '声音';
    showToast(state.audioMuted ? '已静音' : '已开启声音');
  }

  function handleRemoteImeEvent(ime) {
    if (!ime || state.viewOnly) return;
    const seq = typeof ime.seq === 'number' ? ime.seq : 0;
    if (seq > 0 && seq <= state.lastImeSeq) return;
    if (seq > 0) state.lastImeSeq = seq;
    if (typeof ime.ny === 'number') state.imeFocusNy = ime.ny;
    if (ime.open) {
      state.kbOpenedByAuto = true;
      toggleKeyboardDock(true, true);
    } else if (state.kbOpenedByAuto) {
      state.kbOpenedByAuto = false;
      toggleKeyboardDock(false);
    }
  }

  function toggleKeyboardDock(forceShow, fromAuto = false) {
    const dock = $('keyboard-dock');
    const willShow = typeof forceShow === 'boolean' ? forceShow : dock.classList.contains('hidden');
    if (!fromAuto) state.kbOpenedByAuto = false;
    dock.classList.toggle('hidden', !willShow);
    state.touchEngine.setKeyboardInset(willShow ? (dock.offsetHeight || 160) : 0, state.imeFocusNy);
    if (willShow) {
      setTimeout(() => $('ime-input').focus(), 40);
    } else {
      $('ime-input').blur();
    }
  }

  function activeModifiersList() {
    const out = [];
    for (const [k, v] of Object.entries(state.mods)) {
      if (v > 0) out.push(k);
    }
    return out;
  }

  function consumeStickyModifiers() {
    let changed = false;
    for (const k of Object.keys(state.mods)) {
      if (state.mods[k] === 1) {
        state.mods[k] = 0;
        changed = true;
      }
    }
    if (changed) refreshModifierUI();
  }

  function refreshModifierUI() {
    document.querySelectorAll('.kb-mod').forEach((btn) => {
      const m = btn.dataset.mod;
      const st = state.mods[m] || 0;
      btn.classList.toggle('sticky', st === 1);
      btn.classList.toggle('locked', st === 2);
    });
  }

  function setupKeyboardDock() {
    document.querySelectorAll('.kb-mod').forEach((btn) => {
      const mod = btn.dataset.mod;
      let timer = null;
      let didLock = false;
      const onStart = (e) => {
        e.preventDefault();
        didLock = false;
        timer = setTimeout(() => {
          didLock = true;
          state.mods[mod] = state.mods[mod] === 2 ? 0 : 2;
          refreshModifierUI();
        }, 300);
      };
      const onEnd = (e) => {
        e.preventDefault();
        clearTimeout(timer);
        if (!didLock) {
          state.mods[mod] = state.mods[mod] > 0 ? 0 : 1;
          refreshModifierUI();
        }
      };
      btn.addEventListener('touchstart', onStart, { passive: false });
      btn.addEventListener('touchend', onEnd, { passive: false });
      btn.addEventListener('click', (e) => {
        if (e.detail === 0) return;
        state.mods[mod] = state.mods[mod] > 0 ? 0 : 1;
        refreshModifierUI();
      });
    });

    document.querySelectorAll('.kb-key').forEach((btn) => {
      btn.onclick = () => {
        const mods = activeModifiersList();
        sendControl({ t: 'key', k: btn.dataset.key, ev: 'tap', mods });
        consumeStickyModifiers();
      };
    });

    document.querySelectorAll('.kb-macro').forEach((btn) => {
      btn.onclick = () => sendControl({ t: 'shortcut', a: btn.dataset.macro });
    });

    const inp = $('ime-input');
    let isComposing = false;
    const flushLiveText = () => {
      const val = inp.value;
      if (!val) return;
      const mods = activeModifiersList();
      if (mods.length > 0 && val.length === 1 && /^[a-zA-Z0-9]$/.test(val)) {
        sendControl({ t: 'key', k: val.toUpperCase(), ev: 'tap', mods });
        consumeStickyModifiers();
      } else {
        sendControl({ t: 'text', s: val });
      }
      inp.value = '';
    };
    const sendIme = () => {
      if (inp.value) {
        flushLiveText();
      } else {
        sendControl({ t: 'key', k: 'ENTER', ev: 'tap', mods: activeModifiersList() });
        consumeStickyModifiers();
      }
    };
    inp.addEventListener('compositionstart', () => { isComposing = true; });
    inp.addEventListener('compositionend', () => {
      isComposing = false;
      setTimeout(flushLiveText, 0);
    });
    inp.addEventListener('input', () => {
      if (!isComposing && inp.value) flushLiveText();
    });
    $('btn-ime-send').onclick = sendIme;
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing && !isComposing) {
        e.preventDefault();
        sendIme();
      } else if (e.key === 'Backspace' && !inp.value && !e.isComposing && !isComposing) {
        e.preventDefault();
        sendControl({ t: 'key', k: 'BACKSPACE', ev: 'tap', mods: activeModifiersList() });
        consumeStickyModifiers();
      }
    });
    $('btn-close-kb').onclick = () => toggleKeyboardDock(false);
    $('btn-toggle-fullkb').onclick = async () => {
      const grid = $('full-kb-grid');
      const willOpen = grid.classList.contains('hidden');
      grid.classList.toggle('hidden', !willOpen);
      if (willOpen && !state.kbLoaded) await loadFullKeyboard();
      state.touchEngine.setKeyboardInset($('keyboard-dock').offsetHeight);
    };
  }

  async function loadFullKeyboard() {
    state.kbLoaded = true;
    try {
      const res = await fetch('/nn/assets/keyboard/remote_keyboard_main_win.json');
      const data = await res.json();
      const grid = $('full-kb-grid');
      grid.innerHTML = '';
      (data.keyRowList || []).forEach((row) => {
        const rowEl = document.createElement('div');
        rowEl.className = 'full-kb-row';
        (row.keyItemList || []).forEach((item) => {
          const kbtn = document.createElement('button');
          kbtn.className = 'full-kb-key' + (item.style === 'functional' ? ' fn' : '');
          kbtn.style.flex = String(item.width || 1);
          kbtn.textContent = item.displayName || '';
          kbtn.onclick = () => {
            const mods = activeModifiersList();
            // 符号面板直接显示 shifted 字符（!@#…），按键时必须带上 Shift
            if (item.forceShift && !mods.includes('SHIFT')) mods.push('SHIFT');
            if (item.keyCode) {
              sendControl({ t: 'key', k: item.keyCode, ev: 'tap', mods });
            } else if (item.displayName) {
              sendControl({ t: 'text', s: item.displayName });
            }
            consumeStickyModifiers();
          };
          rowEl.appendChild(kbtn);
        });
        grid.appendChild(rowEl);
      });
    } catch (e) {}
  }

  async function loadVirtualKeys() {
    state.vkLoaded = true;
    try {
      const res = await fetch('/nn/assets/default_vk_plan.json');
      const plans = await res.json();
      const plan = plans[0];
      const layer = $('vk-layer');
      layer.innerHTML = '';

      (plan.virtual_keys || []).forEach((vk) => {
        const rx = vk.icon?.position?.rel_x ?? 50;
        const ry = vk.icon?.position?.rel_y ?? 50;
        const r = vk.icon?.radius ?? 18;
        if (vk.type === 'direction_swipehold') {
          const pad = document.createElement('div');
          pad.className = 'vk-joystick';
          pad.style.left = `${rx}%`;
          pad.style.top = `${ry}%`;
          pad.style.width = `${r * 2}px`;
          pad.style.height = `${r * 2}px`;
          const knob = document.createElement('div');
          knob.className = 'vk-knob';
          pad.appendChild(knob);

          let activeKeys = new Set();
          const updateDir = (cx, cy) => {
            const box = pad.getBoundingClientRect();
            const dx = cx - (box.left + box.width / 2);
            const dy = cy - (box.top + box.height / 2);
            const dist = Math.min(r * 0.65, Math.hypot(dx, dy));
            const ang = Math.atan2(dy, dx);
            knob.style.transform = `translate(${Math.cos(ang) * dist}px, ${Math.sin(ang) * dist}px)`;
            const next = new Set();
            if (dist > 14) {
              if (dy < -12) next.add('W');
              if (dy > 12) next.add('S');
              if (dx < -12) next.add('A');
              if (dx > 12) next.add('D');
            }
            for (const k of activeKeys) if (!next.has(k)) sendControl({ t: 'key', k, ev: 'up' });
            for (const k of next) if (!activeKeys.has(k)) sendControl({ t: 'key', k, ev: 'down' });
            activeKeys = next;
          };
          const clearDir = () => {
            knob.style.transform = '';
            for (const k of activeKeys) sendControl({ t: 'key', k, ev: 'up' });
            activeKeys.clear();
          };
          pad.addEventListener('touchstart', (e) => { e.preventDefault(); e.stopPropagation(); updateDir(e.touches[0].clientX, e.touches[0].clientY); }, { passive: false });
          pad.addEventListener('touchmove', (e) => { e.preventDefault(); e.stopPropagation(); updateDir(e.touches[0].clientX, e.touches[0].clientY); }, { passive: false });
          pad.addEventListener('touchend', (e) => { e.stopPropagation(); clearDir(); });
          layer.appendChild(pad);
        } else if (vk.type === 'single_key') {
          const btn = document.createElement('button');
          btn.className = 'vk-btn';
          btn.style.left = `${rx}%`;
          btn.style.top = `${ry}%`;
          btn.style.width = `${r * 2}px`;
          btn.style.height = `${r * 2}px`;
          btn.textContent = vk.display_name || vk.label;
          const sendKey = (ev) => {
            if (vk.label === 'MOUSE_PRIMARY') sendControl({ t: 'mouse_btn', ev, btn: 'left' });
            else if (vk.label === 'MOUSE_SECONDARY') sendControl({ t: 'mouse_btn', ev, btn: 'right' });
            else sendControl({ t: 'key', k: vk.label.replace('_LEFT', ''), ev });
          };
          btn.addEventListener('touchstart', (e) => { e.preventDefault(); e.stopPropagation(); btn.classList.add('pressed'); sendKey('down'); }, { passive: false });
          btn.addEventListener('touchend', (e) => { e.preventDefault(); e.stopPropagation(); btn.classList.remove('pressed'); sendKey('up'); }, { passive: false });
          layer.appendChild(btn);
        }
      });
    } catch (e) {}
  }

  function setupControlCenter() {
    $('control-center-backdrop').addEventListener('click', (e) => {
      if (e.target === $('control-center-backdrop')) $('control-center-backdrop').classList.add('hidden');
    });
    $('cc-close-btn').onclick = () => $('control-center-backdrop').classList.add('hidden');

    $('cc-quit').onclick = () => quitDesktop();
    $('cc-audio').onclick = () => toggleAudio();
    $('cc-rotate').onclick = () => {
      state.rotationDeg = (state.rotationDeg + 90) % 360;
      const target = state.engine === 'nnf2' ? $('nnf2-canvas') : $('remote-video');
      target.style.transform = state.rotationDeg ? `rotate(${state.rotationDeg}deg)` : '';
    };
    $('cc-viewonly').onclick = () => {
      setControlMode(state.viewOnly ? 'touch_mode' : 'view_only');
    };
    $('cc-hud').onclick = () => {
      state.showHud = !state.showHud;
      localStorage.setItem('nn_show_hud', state.showHud ? '1' : '0');
      $('stats-hud').classList.toggle('hidden', !state.showHud);
      $('cc-hud').classList.toggle('active', state.showHud);
    };

    document.querySelectorAll('#cc-mode-tabs .seg-btn').forEach((btn) => {
      btn.onclick = () => setControlMode(btn.dataset.mode);
    });

    $('sw-thumb-mouse').onclick = () => {
      state.showThumbMouse = !state.showThumbMouse;
      localStorage.setItem('nn_thumb_mouse', state.showThumbMouse ? '1' : '0');
      setSwitchState($('sw-thumb-mouse'), state.showThumbMouse);
      refreshVirtualMouseVisibility();
    };
    $('sw-corner-btns').onclick = () => {
      state.showCornerBtns = !state.showCornerBtns;
      localStorage.setItem('nn_corner_btns', state.showCornerBtns ? '1' : '0');
      setSwitchState($('sw-corner-btns'), state.showCornerBtns);
      $('mouse-corner-layer').classList.toggle('hidden', !state.showCornerBtns || state.touchEngine.mode === 'view_only');
    };
    $('sw-vk-layer').onclick = () => {
      setControlMode(state.touchEngine.mode === 'mode_vk' ? 'touch_mode' : 'mode_vk');
    };
    $('sw-view-only').onclick = () => {
      setControlMode(state.viewOnly ? 'touch_mode' : 'view_only');
    };

    const subpanels = {
      'cell-display': 'cc-subpanel-display',
      'cell-safety': 'cc-subpanel-safety',
      'cell-shortcuts': 'cc-subpanel-shortcuts',
    };
    Object.entries(subpanels).forEach(([cellId, panelId]) => {
      $(cellId).onclick = () => {
        Object.values(subpanels).forEach((pid) => $(pid).classList.add('hidden'));
        Object.keys(subpanels).forEach((cid) => $(cid).classList.remove('active'));
        $(panelId).classList.remove('hidden');
        $(cellId).classList.add('active');
      };
    });

    $('cell-files').onclick = () => {
      $('control-center-backdrop').classList.add('hidden');
      $('stream-shell').classList.add('hidden');
      $('home-shell').classList.remove('hidden');
      switchTab('tab-files');
    };

    $('btn-adapt-phone').onclick = () => adaptPhoneResolution();
    $('btn-restore-res').onclick = async () => {
      const r = await apiFetch('/displays/mode', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'restore' }) });
      showToast(r.ok ? '已恢复电脑原始分辨率' : '恢复失败');
    };
    $('btn-reset-zoom').onclick = () => state.touchEngine.resetZoom();

    $('btn-engine-nnf2').onclick = () => {
      $('btn-engine-nnf2').classList.add('active');
      $('btn-engine-rtc').classList.remove('active');
      startNnf2Stream();
      showToast('已切换至高速增量流');
    };
    $('btn-engine-rtc').onclick = () => {
      $('btn-engine-rtc').classList.add('active');
      $('btn-engine-nnf2').classList.remove('active');
      startWebRTC();
      showToast('已切换至 WebRTC');
    };

    document.querySelectorAll('#cc-quality-chips .chip-btn').forEach((b) => {
      b.onclick = () => {
        document.querySelectorAll('#cc-quality-chips .chip-btn').forEach((x) => x.classList.remove('active'));
        b.classList.add('active');
        state.maxWidth = parseInt(b.dataset.w, 10);
        state.quality = parseInt(b.dataset.q || '70', 10);
        sendControl({ t: 'stream_cfg', display_index: state.displayIndex, max_width: state.maxWidth, quality: state.quality, fps: state.fps });
        showToast(`画质已生效: ${b.textContent}`);
      };
    });

    document.querySelectorAll('#cc-fps-chips .chip-btn').forEach((b) => {
      b.onclick = () => {
        document.querySelectorAll('#cc-fps-chips .chip-btn').forEach((x) => x.classList.remove('active'));
        b.classList.add('active');
        state.fps = parseInt(b.dataset.fps, 10);
        sendControl({ t: 'stream_cfg', display_index: state.displayIndex, max_width: state.maxWidth, quality: state.quality, fps: state.fps });
        showToast(`帧率上限: ${state.fps} FPS`);
      };
    });

    $('sw-privacy-screen').onclick = async () => {
      const next = !state.privacyEnabled;
      try {
        const res = await apiFetch('/displays/mode', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'privacy', enabled: next }),
        });
        state.privacyEnabled = !!res.enabled;
        setSwitchState($('sw-privacy-screen'), state.privacyEnabled);
        showToast(state.privacyEnabled ? '已开启防窥黑屏' : '已关闭防窥模式');
      } catch (e) { showToast('防窥模式切换失败'); }
    };

    $('btn-pull-clip').onclick = async () => {
      const res = await apiFetch('/clipboard');
      if (navigator.clipboard && res.text) {
        navigator.clipboard.writeText(res.text).catch(() => {});
      }
      showToast(res.text ? `已复制: ${res.text.slice(0, 28)}` : '电脑剪贴板为空');
    };
    $('btn-push-clip').onclick = async () => {
      const val = $('clip-push-input').value;
      if (!val) return;
      await apiFetch('/clipboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: val }) });
      $('clip-push-input').value = '';
      showToast('已推送至电脑剪贴板');
    };

    document.querySelectorAll('.sys-act').forEach((b) => {
      b.onclick = async () => {
        await apiFetch('/system/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: b.dataset.act }) });
        showToast(`已执行: ${b.textContent}`);
      };
    });
  }

  function renderDisplayList(displays) {
    const box = $('cc-display-list');
    if (!box) return;
    box.innerHTML = '';
    displays.forEach((d, idx) => {
      const btn = document.createElement('button');
      btn.className = 'chip-btn' + (idx === state.displayIndex ? ' active' : '');
      btn.textContent = `屏幕 ${idx + 1} (${d.width}×${d.height})`;
      btn.onclick = () => {
        state.displayIndex = idx;
        renderDisplayList(displays);
        sendControl({ t: 'stream_cfg', display_index: idx, max_width: state.maxWidth, quality: state.quality, fps: state.fps });
        showToast(`已切换至屏幕 ${idx + 1}`);
      };
      box.appendChild(btn);
    });
  }

  async function adaptPhoneResolution() {
    const pw = Math.round(window.screen.width * (window.devicePixelRatio || 2));
    const ph = Math.round(window.screen.height * (window.devicePixelRatio || 2));
    try {
      const r = await apiFetch('/displays/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'adapt', width: Math.max(pw, ph), height: Math.min(pw, ph), fps: state.fps }),
      });
      if (r.ok) showToast(`已适配手机比例: ${r.width}×${r.height}`);
    } catch (e) {}
  }

  // ====== File Browser ======
  async function loadFiles(path = '') {
    try {
      const data = await apiFetch(`/files/list?path=${encodeURIComponent(path)}`);
      state.currentDir = data.path || '';
      state.parentDir = data.parent || '';
      $('current-path-label').textContent = state.currentDir || 'nn快传目录';

      if (data.shortcuts) {
        const bar = $('file-shortcuts');
        bar.innerHTML = '';
        data.shortcuts.forEach((sc) => {
          const b = document.createElement('button');
          b.className = 'chip-btn';
          b.textContent = sc.name;
          b.onclick = () => loadFiles(sc.path);
          bar.appendChild(b);
        });
      }

      const list = $('file-list');
      list.innerHTML = '';
      (data.entries || []).forEach((item) => {
        const row = document.createElement('div');
        row.className = 'file-row';
        const left = document.createElement('div');
        left.className = 'file-row-left';
        left.innerHTML = `<span>${item.is_dir ? '📁' : '📄'}</span><span class="file-name">${item.name}</span>`;
        const right = document.createElement('span');
        right.className = 'file-size';
        right.textContent = item.is_dir ? '打开 ›' : formatBytes(item.size);
        row.appendChild(left);
        row.appendChild(right);
        row.onclick = () => {
          if (item.is_dir) {
            loadFiles(item.path);
          } else {
            const dlUrl = `${apiPrefix()}/files/download?path=${encodeURIComponent(item.path)}&token=${encodeURIComponent(state.token)}`;
            window.open(dlUrl, '_blank');
          }
        };
        list.appendChild(row);
      });
    } catch (e) {
      showToast('读取电脑目录失败');
    }
  }

  function formatBytes(b) {
    if (b < 1024) return `${b} B`;
    if (b < 1048576) return `${(b / 1024).toFixed(1)} KB`;
    if (b < 1073741824) return `${(b / 1048576).toFixed(1)} MB`;
    return `${(b / 1073741824).toFixed(2)} GB`;
  }

  function switchTab(tabId) {
    document.querySelectorAll('.tab-page').forEach((p) => p.classList.toggle('active', p.id === tabId));
    document.querySelectorAll('.nav-item').forEach((n) => n.classList.toggle('active', n.dataset.tab === tabId));
    if (tabId === 'tab-files' && state.token) loadFiles(state.currentDir);
  }

  function initHome() {
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });

    $('btn-enter-desktop').onclick = () => enterDesktop();
    $('btn-quick-files').onclick = () => switchTab('tab-files');
    $('btn-quick-lock').onclick = async () => {
      await apiFetch('/system/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'lock_screen' }) });
      showToast('已发送锁屏指令');
    };
    $('btn-quick-more').onclick = () => switchTab('tab-profile');
    $('btn-refresh-preview').onclick = () => refreshPreview();
    $('btn-reprobe').onclick = () => probeBestRoute();
    $('btn-file-up').onclick = () => { if (state.parentDir) loadFiles(state.parentDir); };

    $('file-upload-input').onchange = async (e) => {
      const files = Array.from(e.target.files || []);
      if (!files.length) return;
      $('upload-progress').classList.remove('hidden');
      for (let i = 0; i < files.length; i++) {
        const f = files[i];
        $('upload-status-text').textContent = `正在上传 (${i + 1}/${files.length}): ${f.name}`;
        $('upload-progress-fill').style.width = `${Math.round(((i + 0.5) / files.length) * 100)}%`;
        const fd = new FormData();
        fd.append('file', f);
        await apiFetch('/files/upload', { method: 'POST', body: fd });
      }
      $('upload-progress-fill').style.width = '100%';
      setTimeout(() => $('upload-progress').classList.add('hidden'), 1000);
      loadFiles(state.currentDir);
      showToast('上传完成');
      e.target.value = '';
    };

    $('btn-copy-link').onclick = () => {
      const link = `${window.location.origin}/nn/?token=${encodeURIComponent(state.token)}`;
      if (navigator.clipboard) navigator.clipboard.writeText(link).catch(() => {});
      showToast('已复制直连链接');
    };

    $('cfg-token').value = state.token;
    $('cfg-lan-host').value = state.lanHost;
    $('cfg-default-mode').value = localStorage.getItem('nn_default_mode') || 'touch_mode';
    const sensVal = localStorage.getItem('nn_sensitivity') || '1.35';
    $('cfg-sensitivity').value = sensVal;
    $('cfg-sens-val').textContent = `${sensVal}x（含非线性加速）`;
    setSwitchState($('sw-auto-adapt'), state.autoAdapt);
    setSwitchState($('sw-default-hud'), state.showHud);

    $('cfg-sensitivity').oninput = (e) => {
      $('cfg-sens-val').textContent = `${e.target.value}x（含非线性加速）`;
    };
    $('sw-auto-adapt').onclick = () => {
      state.autoAdapt = !state.autoAdapt;
      setSwitchState($('sw-auto-adapt'), state.autoAdapt);
    };
    $('sw-default-hud').onclick = () => {
      state.showHud = !state.showHud;
      setSwitchState($('sw-default-hud'), state.showHud);
    };
    $('btn-save-settings').onclick = () => {
      state.token = $('cfg-token').value.trim();
      state.lanHost = $('cfg-lan-host').value.trim();
      localStorage.setItem('nn_token', state.token);
      localStorage.setItem('nn_lan_host', state.lanHost);
      localStorage.setItem('nn_default_mode', $('cfg-default-mode').value);
      localStorage.setItem('nn_sensitivity', $('cfg-sensitivity').value);
      localStorage.setItem('nn_auto_adapt', state.autoAdapt ? '1' : '0');
      localStorage.setItem('nn_show_hud', state.showHud ? '1' : '0');
      showToast('设置已保存，正在重连...');
      probeBestRoute();
    };

    // UI Moments theme toggle with View Transitions cross-fade
    const themeBtn = $('btn-theme-toggle');
    if (themeBtn) {
      themeBtn.onclick = () => {
        const cur = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
        const next = cur === 'dark' ? 'light' : 'dark';
        const applyTheme = () => {
          document.documentElement.dataset.theme = next;
          try { localStorage.setItem('nn_theme', next); } catch (e) {}
          const meta = $('meta-theme-color');
          if (meta) meta.setAttribute('content', next === 'dark' ? '#0b0b0c' : '#fafafa');
        };
        const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        if (!reduceMotion && typeof document.startViewTransition === 'function') {
          document.startViewTransition(applyTheme);
        } else {
          applyTheme();
        }
      };
    }

    // Keyboard accessibility: Escape closes Control Center / toolbar
    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const cc = $('control-center-backdrop');
        if (cc && !cc.classList.contains('hidden')) {
          cc.classList.add('hidden');
          const fb = $('float-ball');
          if (fb) fb.focus();
        }
      }
    });

    if (IS_EMBED) {
      $('home-shell').classList.add('hidden');
      $('stream-shell').classList.remove('hidden');
      ['float-ball', 'compact-toolbar', 'mouse-corner-layer', 'vm-ball', 'vm-panel', 'stats-hud', 'toast', 'virtual-cursor'].forEach((id) => {
        if ($(id)) $(id).style.display = 'none';
      });
      state.displayIndex = parseInt(urlParams.get('display') || '0', 10) || 0;
      state.fps = parseInt(urlParams.get('fps') || '60', 10) || 60;
      state.maxWidth = parseInt(urlParams.get('max_width') || '1920', 10) || 1920;
      if (urlParams.get('api_prefix')) state.baseApiUrl = urlParams.get('api_prefix');
      window.NnNativeBridge = {
        sendControl: (obj) => sendControl(obj),
        setConfig: (disp, fps, maxW, bitrateBps) => {
          state.displayIndex = disp;
          state.fps = fps;
          state.maxWidth = maxW;
          sendControl({ t: 'stream_cfg', display_index: disp, fps, max_width: maxW, bitrate_bps: bitrateBps || 8000000 });
        },
        setMuted: (m) => {
          const v = $('remote-video');
          if (v) v.muted = !!m;
        },
        restart: () => startNnf2Stream(),
        close: () => { closeNnf2Stream(); closeWebRTC(); },
      };
      connectControlWs();
      startNnf2Stream();
    } else {
      probeBestRoute();
      state.previewTimer = setInterval(refreshPreview, 6000);
      if (urlParams.get('autostream') === '1' && state.token) {
        setTimeout(() => enterDesktop(), 350);
      }
    }
  }

  initHome();
})();
