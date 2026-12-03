(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const Pair = window.NnPair;
  const Touch = window.NnTouch;
  const SVG_NS = 'http://www.w3.org/2000/svg';

  // 先提取并立刻清理 URL Hash / Query 中的一次性认证参数（防历史与 Referer 泄露）
  const urlAuth = Pair.scrubLocationUrl(window);
  const urlParams = new URLSearchParams(window.location.search);
  const IS_EMBED = urlParams.get('embed') === '1';

  // Migrate to v2.7 defaults: pointer_mode 0-lag cursor + auto IME popup + clean stage
  if (localStorage.getItem('nn_ui_ver') !== '270') {
    localStorage.setItem('nn_default_mode', 'pointer_mode');
    localStorage.setItem('nn_sensitivity', '1.45');
    localStorage.setItem('nn_thumb_mouse', '0');
    localStorage.setItem('nn_corner_btns', '0');
    localStorage.setItem('nn_show_hud', '1');
    localStorage.setItem('nn_ui_ver', '270');
  }

  const deviceStore = new Pair.DeviceStore(localStorage);
  let startupNotice = '';
  if (urlAuth.pairRaw) {
    try {
      const parsed = Pair.decodePairCode(urlAuth.pairRaw);
      deviceStore.upsertFromPair(parsed);
      startupNotice = `已导入设备：${parsed.name || '远程主机'}`;
    } catch (e) {
      startupNotice = `链接中的配对码无效：${e.message || '格式错误'}`;
    }
  } else if (urlAuth.token) {
    deviceStore.upsertManual({ token: urlAuth.token });
  }

  const activeInit = deviceStore.getActive();
  const state = {
    activeDeviceId: activeInit ? activeInit.id : '',
    token: activeInit ? activeInit.token : (localStorage.getItem('nn_token') || ''),
    lanHost: activeInit ? (activeInit.lanHosts[0] || '') : (localStorage.getItem('nn_lan_host') || ''),
    lanHosts: activeInit ? [...activeInit.lanHosts] : [],
    port: activeInit ? activeInit.port : 48080,
    httpsPort: activeInit ? activeInit.httpsPort : 48443,
    relay: activeInit ? (activeInit.relay || '') : '',
    baseApiUrl: '',
    routeLabel: '探测中...',
    hostInfo: null,
    hostPlatform: Pair.detectHostPlatform(activeInit ? { os: activeInit.os, platform_name: activeInit.platformName, version: activeInit.version } : null),
    probeSeq: 0,
    engine: 'nnf2', // nnf2 | webrtc
    pc: null,
    dc: null,
    ctrlWs: null,
    streamWs: null,
    ctrlReconnectTimer: null,
    streamReconnectTimer: null,
    reconnectCountdownTimer: null,
    ctrlReconnectAttempt: 0,
    streamReconnectAttempt: 0,
    authFailed: false,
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

  // ====== Pure DOM Linear SVG Helpers (Zero Emoji, Zero innerHTML XSS) ======
  function createSvg(viewBox, width, height, children) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', viewBox);
    svg.setAttribute('width', String(width));
    svg.setAttribute('height', String(height));
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.6');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    for (const [tag, attrs] of children) {
      const node = document.createElementNS(SVG_NS, tag);
      for (const [k, v] of Object.entries(attrs)) {
        node.setAttribute(k, String(v));
      }
      svg.appendChild(node);
    }
    return svg;
  }

  function createPlatformSvg(platformKey, size = 14) {
    if (platformKey === 'windows') {
      return createSvg('0 0 20 20', size, size, [
        ['rect', { x: 2.8, y: 2.8, width: 6.2, height: 6.2, rx: 1 }],
        ['rect', { x: 11, y: 2.8, width: 6.2, height: 6.2, rx: 1 }],
        ['rect', { x: 2.8, y: 11, width: 6.2, height: 6.2, rx: 1 }],
        ['rect', { x: 11, y: 11, width: 6.2, height: 6.2, rx: 1 }],
      ]);
    }
    if (platformKey === 'linux') {
      return createSvg('0 0 20 20', size, size, [
        ['rect', { x: 2.5, y: 3.5, width: 15, height: 13, rx: 2.2 }],
        ['path', { d: 'M6 8l2.8 2.3L6 12.6' }],
        ['path', { d: 'M10.8 12.6H14' }],
      ]);
    }
    if (platformKey === 'ohos') {
      return createSvg('0 0 20 20', size, size, [
        ['circle', { cx: 10, cy: 10, r: 6.8 }],
        ['circle', { cx: 10, cy: 10, r: 2.8 }],
        ['path', { d: 'M5.2 15.8h9.6' }],
      ]);
    }
    return createSvg('0 0 20 20', size, size, [
      ['rect', { x: 2.5, y: 3.5, width: 15, height: 10, rx: 2 }],
      ['path', { d: 'M7 16.5h6M10 13.5v3' }],
    ]);
  }

  function createActionSvg(kind, size = 15) {
    if (kind === 'edit') {
      return createSvg('0 0 20 20', size, size, [
        ['path', { d: 'M13.5 3.8l2.7 2.7-8.7 8.7H4.8v-2.7l8.7-8.7Z' }],
      ]);
    }
    if (kind === 'delete') {
      return createSvg('0 0 20 20', size, size, [
        ['path', { d: 'M4 5.5h12M8 5.5V4a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1.5' }],
        ['path', { d: 'M5.8 5.5l.7 10a1.5 1.5 0 0 0 1.5 1.4h4a1.5 1.5 0 0 0 1.5-1.4l.7-10' }],
      ]);
    }
    if (kind === 'folder') {
      return createSvg('0 0 20 20', size, size, [
        ['path', { d: 'M2.5 5.8A1.8 1.8 0 0 1 4.3 4h3.5l1.6 1.8h6.3a1.8 1.8 0 0 1 1.8 1.8v6.6a1.8 1.8 0 0 1-1.8 1.8H4.3a1.8 1.8 0 0 1-1.8-1.8V5.8Z' }],
      ]);
    }
    if (kind === 'file') {
      return createSvg('0 0 20 20', size, size, [
        ['path', { d: 'M5 3.5h6.5L15.5 7.5v9a1.2 1.2 0 0 1-1.2 1.2H5.7a1.2 1.2 0 0 1-1.2-1.2V4.7A1.2 1.2 0 0 1 5.7 3.5Z' }],
        ['path', { d: 'M11.2 3.5v4.2h4.2' }],
      ]);
    }
    if (kind === 'touch') {
      return createSvg('0 0 20 20', size, size, [
        ['circle', { cx: 10, cy: 8, r: 2.2 }],
        ['circle', { cx: 10, cy: 8, r: 5.2, 'stroke-dasharray': '2.5 2.5' }],
        ['path', { d: 'M10 10.4v6.6' }],
      ]);
    }
    if (kind === 'gamepad') {
      return createSvg('0 0 20 20', size, size, [
        ['rect', { x: 2.5, y: 5.5, width: 15, height: 9, rx: 4 }],
        ['path', { d: 'M6.8 8.3v3.4M5.1 10h3.4' }],
        ['circle', { cx: 13.5, cy: 9.2, r: 0.9, fill: 'currentColor', stroke: 'none' }],
        ['circle', { cx: 15.2, cy: 11, r: 0.9, fill: 'currentColor', stroke: 'none' }],
      ]);
    }
    // pointer
    return createSvg('0 0 20 20', size, size, [
      ['path', { d: 'M5 3.5l10 6.8-4.5 1.1-2.2 4.3L5 3.5Z' }],
    ]);
  }

  function showToast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = String(msg || '');
    el.classList.remove('hidden');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add('hidden'), 2400);
  }

  function syncActiveDeviceToState() {
    const dev = deviceStore.getActive();
    if (dev) {
      state.activeDeviceId = dev.id;
      state.token = dev.token;
      state.lanHosts = [...dev.lanHosts];
      state.lanHost = dev.lanHosts[0] || '';
      state.port = dev.port || 48080;
      state.httpsPort = dev.httpsPort || 48443;
      state.relay = dev.relay || '';
      state.hostPlatform = Pair.detectHostPlatform({
        os: dev.os,
        platform_name: dev.platformName,
        version: dev.version,
      });
    } else {
      state.activeDeviceId = '';
      state.token = '';
      state.lanHosts = [];
      state.lanHost = '';
      state.port = 48080;
      state.httpsPort = 48443;
      state.relay = '';
      state.hostPlatform = Pair.detectHostPlatform(null);
    }

    if ($('cfg-token')) $('cfg-token').value = state.token;
    if ($('cfg-lan-host')) $('cfg-lan-host').value = state.lanHost;
    if ($('cfg-relay-url')) $('cfg-relay-url').value = state.relay;
    renderDeviceList();
    applyHostPlatformUI(state.hostPlatform);
  }

  function apiPrefix() {
    if (state.baseApiUrl) return state.baseApiUrl;
    return window.location.pathname.startsWith('/nn') ? '/nn/api' : '/api';
  }

  function buildWsUrls(kind) {
    return Pair.resolveWsUrls(state.baseApiUrl, window.location, {
      kind,
      token: state.token,
      displayIndex: state.displayIndex,
      maxWidth: state.maxWidth,
      quality: state.quality,
      fps: state.fps,
    });
  }

  async function apiFetch(path, opts = {}) {
    const { raw = false, ...fetchOpts } = opts;
    const headers = Object.assign({ 'X-NN-Token': state.token }, fetchOpts.headers || {});
    const res = await fetch(`${apiPrefix()}${path}`, Object.assign({}, fetchOpts, { headers }));
    if (!res.ok) {
      const txt = await res.text().catch(() => '');
      throw new Error(`HTTP ${res.status}: ${txt.slice(0, 120)}`);
    }
    if (raw) return res;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
  }

  // ====== Multi-candidate Concurrent Route Probing ======
  async function probeBestRoute() {
    const seq = ++state.probeSeq;
    $('route-text').textContent = '并发测速中...';
    if (!state.token) {
      $('route-dot').className = 'dot offline';
      $('host-dot').className = 'dot offline';
      $('route-text').textContent = '请粘贴配对码或密钥';
      $('host-status-label').textContent = '未配置';
      $('net-type-chip').textContent = '待配置';
      $('host-rtt').textContent = '-- ms';
      return false;
    }

    const active = deviceStore.getActive() || {
      lanHosts: state.lanHosts.length ? state.lanHosts : (state.lanHost ? [state.lanHost] : []),
      port: state.port,
      httpsPort: state.httpsPort,
      relay: state.relay,
    };
    const candidates = Pair.buildProbeCandidates(active, window.location);
    if (!candidates.length) {
      $('route-dot').className = 'dot offline';
      $('route-text').textContent = '无可用探测路径';
      return false;
    }

    let authRejected = false;
    const controllers = [];
    const results = await Promise.all(candidates.map(async (cand) => {
      const ctrl = new AbortController();
      controllers.push(ctrl);
      const tid = setTimeout(() => ctrl.abort(), 3000);
      const t0 = performance.now();
      try {
        const r = await fetch(`${cand.prefix}/info`, {
          headers: { 'X-NN-Token': state.token },
          signal: ctrl.signal,
        });
        clearTimeout(tid);
        if (r.status === 401 || r.status === 403) {
          authRejected = true;
          return null;
        }
        if (!r.ok) return null;
        const info = await r.json();
        const rtt = Math.max(1, Math.round(performance.now() - t0));
        return { cand, info, rtt };
      } catch (e) {
        clearTimeout(tid);
        return null;
      }
    }));

    if (seq !== state.probeSeq) return false;

    const okList = results.filter(Boolean);
    if (okList.length > 0) {
      // 局域网/本机直连优先（RTT 相近时直连胜出），否则取最低 RTT
      okList.sort((a, b) => {
        const aDirect = a.cand.kind !== 'relay';
        const bDirect = b.cand.kind !== 'relay';
        if (aDirect !== bDirect) {
          if (aDirect && a.rtt <= b.rtt + 60) return -1;
          if (bDirect && b.rtt <= a.rtt + 60) return 1;
        }
        if (a.rtt !== b.rtt) return a.rtt - b.rtt;
        return (a.cand.priority || 0) - (b.cand.priority || 0);
      });
      const best = okList[0];
      state.baseApiUrl = best.cand.prefix;
      state.routeLabel = best.cand.label;
      state.hostInfo = best.info;
      state.rttMs = best.rtt;
      state.authFailed = false;
      if (state.activeDeviceId) {
        deviceStore.updateRuntimeInfo(state.activeDeviceId, best.info, best.rtt, best.cand.label);
      }
      renderHostCard(best.info, best.rtt, candidates.length, okList.length);
      renderDeviceList();
      return true;
    }

    $('route-dot').className = 'dot offline';
    $('host-dot').className = 'dot offline';
    $('route-text').textContent = authRejected ? '密钥校验失败' : '主机离线或不可达';
    $('host-status-label').textContent = authRejected ? '密钥错误' : '离线';
    $('net-type-chip').textContent = authRejected ? '鉴权失败' : '未连接';
    $('host-rtt').textContent = '-- ms';
    if ($('p2p-detail')) {
      $('p2p-detail').textContent = authRejected
        ? '主机拒绝了当前 Token，请重新粘贴主机最新 nn1: 配对码'
        : `已探测 ${candidates.length} 条路径，暂未连通主机`;
    }
    return false;
  }

  function applyHostPlatformUI(plat) {
    state.hostPlatform = plat || Pair.detectHostPlatform(null);
    const badge = $('host-os-badge');
    const iconBox = $('host-os-icon');
    const labelEl = $('host-os-label');
    const verEl = $('host-ver-label');
    const hasPlatform = state.hostPlatform.key !== 'unknown' || !!state.hostInfo;

    if (badge && iconBox && labelEl) {
      badge.classList.toggle('hidden', !hasPlatform);
      badge.dataset.os = state.hostPlatform.key;
      iconBox.replaceChildren(createPlatformSvg(state.hostPlatform.key, 13));
      labelEl.textContent = state.hostPlatform.label;
      if (verEl) {
        if (state.hostPlatform.version) {
          verEl.textContent = `v${state.hostPlatform.version.replace(/^v/i, '')}`;
          verEl.classList.remove('hidden');
        } else {
          verEl.textContent = '';
          verEl.classList.add('hidden');
        }
      }
    }

    const hudOs = $('hud-os');
    if (hudOs) {
      if (hasPlatform) {
        hudOs.textContent = `${state.hostPlatform.shortLabel} ·`;
        hudOs.classList.remove('hidden');
      } else {
        hudOs.classList.add('hidden');
      }
    }

    // 网页键盘工具栏与控制中心按 OS 自适应
    const isLinux = state.hostPlatform.key === 'linux';
    const isOhos = state.hostPlatform.key === 'ohos';
    const metaMod = $('kb-mod-meta');
    if (metaMod) {
      metaMod.textContent = state.hostPlatform.modMetaLabel || 'Win';
      metaMod.title = isLinux
        ? 'Super / Meta 键（单击粘滞，长按锁定）'
        : (isOhos ? 'Meta 键（单击粘滞，长按锁定）' : 'Win 键（单击粘滞，长按锁定）');
    }

    const taskBtn = $('kb-macro-task');
    if (taskBtn) taskBtn.textContent = isLinux ? '系统监视器' : '任务管理器';
    const ccTaskBtn = $('cc-act-taskmgr');
    if (ccTaskBtn) ccTaskBtn.textContent = isLinux ? '系统监视器' : '任务管理器';

    const ccTitle = $('cc-shortcuts-title');
    if (ccTitle) {
      ccTitle.textContent = hasPlatform ? `${state.hostPlatform.label} 系统快捷操作` : '系统快捷操作';
    }
    const ccClip = $('cc-clip-desc');
    if (ccClip) {
      ccClip.textContent = hasPlatform ? `获取 ${state.hostPlatform.label} 主机剪贴板文字` : '获取远程主机剪贴板文字';
    }

    const macroRow = $('kb-macro-row');
    if (macroRow) {
      macroRow.classList.toggle('is-linux', isLinux);
    }
    const hintEl = $('kb-shortcut-hint');
    if (hintEl) {
      if (isLinux) {
        hintEl.textContent = 'Linux 快捷键：Super 活动概览 · Ctrl+Alt+T 终端 · Ctrl+Shift+C/V 终端复制粘贴 · ^C 中断';
      } else if (isOhos) {
        hintEl.textContent = 'OpenHarmony：单击修饰键粘滞生效 · 长按锁定组合 · Alt+Tab 切窗';
      } else {
        hintEl.textContent = 'Windows 快捷键：Win+D 桌面 · Ctrl+Shift+Esc 任务管理器 · 单击修饰键粘滞，长按锁定';
      }
    }
  }

  function renderHostCard(info, rtt, totalCands = 1, okCands = 1) {
    const plat = Pair.detectHostPlatform(info);
    applyHostPlatformUI(plat);

    const active = deviceStore.getActive();
    const displayName = (active && active.alias)
      ? active.alias
      : (info.hostname || '我的电脑');
    const hostSuffix = (active && active.alias && info.hostname && active.alias !== info.hostname)
      ? `（${info.hostname}）`
      : '';

    $('route-dot').className = 'dot online';
    $('host-dot').className = 'dot online';
    $('route-text').textContent = state.routeLabel;
    $('host-status-label').textContent = '在线';
    $('net-type-chip').textContent = state.routeLabel;
    $('host-name').textContent = `${displayName}${hostSuffix}`;

    const primary = (info.displays || []).find((d) => d.primary) || (info.displays || [])[0];
    const dispText = primary ? `${primary.width}×${primary.height} · ${primary.fps}Hz` : '';
    const gpuText = info.gpu || `${plat.label} Desktop`;
    $('host-specs').textContent = dispText ? `${gpuText} · ${dispText}` : gpuText;
    $('host-rtt').textContent = `${rtt} ms`;

    if ($('p2p-detail')) {
      $('p2p-detail').textContent = `已从 ${totalCands} 条候选路径中择优（${okCands} 可达）· 当前：${state.routeLabel}`;
    }

    refreshPreview();
    renderDisplayList(info.displays || []);
    if (info.privacy) {
      state.privacyEnabled = !!info.privacy.enabled;
      setSwitchState($('sw-privacy-screen'), state.privacyEnabled);
    }
  }

  // ====== Multi-Device List & Native Dialog (Zero innerHTML, Zero prompt/confirm) ======
  function openDeviceDialog({ title, mode, initialValue = '', desc = '', confirmText = '确定', danger = false }) {
    return new Promise((resolve) => {
      const dlg = $('device-dialog');
      const titleEl = $('dialog-title');
      const inputEl = $('dialog-input');
      const descEl = $('dialog-desc');
      const okBtn = $('dialog-confirm-btn');
      const cancelBtn = $('dialog-cancel-btn');
      const closeBtn = $('dialog-close-btn');
      const prevFocus = document.activeElement;

      titleEl.textContent = title;
      okBtn.textContent = confirmText;
      okBtn.classList.toggle('btn-danger', !!danger);

      if (mode === 'input') {
        inputEl.classList.remove('hidden');
        inputEl.value = initialValue;
        descEl.classList.add('hidden');
      } else {
        inputEl.classList.add('hidden');
        descEl.textContent = desc;
        descEl.classList.remove('hidden');
      }

      let settled = false;
      const finish = (val) => {
        if (settled) return;
        settled = true;
        okBtn.onclick = null;
        cancelBtn.onclick = null;
        closeBtn.onclick = null;
        inputEl.onkeydown = null;
        dlg.oncancel = null;
        dlg.onclick = null;
        if (dlg.open) dlg.close();
        if (prevFocus && typeof prevFocus.focus === 'function') {
          try { prevFocus.focus(); } catch (e) {}
        }
        resolve(val);
      };

      okBtn.onclick = () => finish(mode === 'input' ? inputEl.value : true);
      cancelBtn.onclick = () => finish(null);
      closeBtn.onclick = () => finish(null);
      dlg.onclick = (e) => {
        if (e.target === dlg) finish(null);
      };
      dlg.oncancel = (e) => {
        e.preventDefault();
        finish(null);
      };
      inputEl.onkeydown = (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          finish(inputEl.value);
        }
      };

      if (typeof dlg.showModal === 'function') {
        dlg.showModal();
      } else {
        dlg.setAttribute('open', 'open');
      }
      if (mode === 'input') {
        setTimeout(() => { inputEl.focus(); inputEl.select(); }, 20);
      } else {
        setTimeout(() => okBtn.focus(), 20);
      }
    });
  }

  function renderDeviceList() {
    const listEl = $('device-list');
    const emptyEl = $('device-empty');
    const countEl = $('device-count-badge');
    if (!listEl) return;

    const devices = deviceStore.list();
    if (countEl) countEl.textContent = String(devices.length);
    listEl.replaceChildren();
    if (emptyEl) emptyEl.classList.toggle('hidden', devices.length > 0);

    devices.forEach((dev) => {
      const isActive = dev.id === state.activeDeviceId;
      const plat = Pair.detectHostPlatform({ os: dev.os, platform_name: dev.platformName, version: dev.version });

      const row = document.createElement('div');
      row.className = 'device-row' + (isActive ? ' active' : '');
      row.setAttribute('role', 'listitem');

      const mainBtn = document.createElement('button');
      mainBtn.type = 'button';
      mainBtn.className = 'device-row-main';
      mainBtn.setAttribute('aria-pressed', isActive ? 'true' : 'false');

      const iconWrap = document.createElement('span');
      iconWrap.className = 'device-os-avatar';
      iconWrap.dataset.os = plat.key;
      iconWrap.appendChild(createPlatformSvg(plat.key, 16));

      const textWrap = document.createElement('span');
      textWrap.className = 'device-row-info';

      const titleLine = document.createElement('span');
      titleLine.className = 'device-row-title';
      const nameSpan = document.createElement('span');
      nameSpan.className = 'device-row-name';
      nameSpan.textContent = dev.alias || dev.hostname || '未命名主机';
      titleLine.appendChild(nameSpan);

      if (isActive) {
        const curTag = document.createElement('span');
        curTag.className = 'active-pill';
        curTag.textContent = '当前';
        titleLine.appendChild(curTag);
      }

      const subLine = document.createElement('span');
      subLine.className = 'device-row-sub';
      const metaParts = [];
      if (plat.key !== 'unknown') metaParts.push(plat.shortLabel);
      if (dev.lanHosts && dev.lanHosts.length) {
        metaParts.push(dev.lanHosts.length > 1 ? `${dev.lanHosts[0]} +${dev.lanHosts.length - 1}` : dev.lanHosts[0]);
      } else if (dev.relay) {
        metaParts.push('中继');
      } else if (dev.hostname && dev.hostname !== dev.alias) {
        metaParts.push(dev.hostname);
      }
      if (typeof dev.lastRtt === 'number') {
        metaParts.push(`${dev.lastRtt} ms`);
      }
      subLine.textContent = metaParts.join(' · ') || '本地会话';

      textWrap.appendChild(titleLine);
      textWrap.appendChild(subLine);
      mainBtn.appendChild(iconWrap);
      mainBtn.appendChild(textWrap);

      mainBtn.onclick = () => {
        if (dev.id === state.activeDeviceId) {
          probeBestRoute();
          return;
        }
        deviceStore.setActive(dev.id);
        state.baseApiUrl = '';
        state.hostInfo = null;
        syncActiveDeviceToState();
        showToast(`已切换至 ${dev.alias || dev.hostname || '主机'}`);
        probeBestRoute();
      };

      const actGroup = document.createElement('div');
      actGroup.className = 'device-row-actions';

      const renameBtn = document.createElement('button');
      renameBtn.type = 'button';
      renameBtn.className = 'row-icon-btn';
      renameBtn.title = '编辑设备备注';
      renameBtn.setAttribute('aria-label', `编辑 ${dev.alias || dev.hostname || '主机'} 备注`);
      renameBtn.appendChild(createActionSvg('edit', 14));
      renameBtn.onclick = async (e) => {
        e.stopPropagation();
        const nextName = await openDeviceDialog({
          title: '编辑设备备注',
          mode: 'input',
          initialValue: dev.alias || dev.hostname || '',
          confirmText: '保存',
        });
        if (nextName === null) return;
        deviceStore.rename(dev.id, nextName);
        syncActiveDeviceToState();
        if (dev.id === state.activeDeviceId && state.hostInfo) {
          renderHostCard(state.hostInfo, state.rttMs || 1);
        }
        showToast('设备备注已更新');
      };

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'row-icon-btn danger';
      delBtn.title = '删除该设备';
      delBtn.setAttribute('aria-label', `删除 ${dev.alias || dev.hostname || '主机'}`);
      delBtn.appendChild(createActionSvg('delete', 14));
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        const confirmed = await openDeviceDialog({
          title: '删除已保存设备',
          mode: 'confirm',
          desc: `确认从本地列表中移除「${dev.alias || dev.hostname || '未命名主机'}」？删除后需重新粘贴配对码方可连接。`,
          confirmText: '确认删除',
          danger: true,
        });
        if (!confirmed) return;
        const wasActive = dev.id === state.activeDeviceId;
        deviceStore.remove(dev.id);
        if (wasActive) {
          state.baseApiUrl = '';
          state.hostInfo = null;
        }
        syncActiveDeviceToState();
        showToast('已删除设备');
        if (wasActive) probeBestRoute();
      };

      actGroup.appendChild(renameBtn);
      actGroup.appendChild(delBtn);

      row.appendChild(mainBtn);
      row.appendChild(actGroup);
      listEl.appendChild(row);
    });
  }

  function importPairCodeFromText(rawText, aliasOverride) {
    const parsed = Pair.decodePairCode(rawText);
    const saved = deviceStore.upsertFromPair(parsed, aliasOverride);
    state.baseApiUrl = '';
    state.hostInfo = null;
    syncActiveDeviceToState();
    showToast(`已导入 ${saved.alias || saved.hostname || '远程主机'}，正在测速连接...`);
    probeBestRoute();
    return saved;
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

  // ====== Non-blocking Reconnect Banner ======
  function hideReconnectBanner() {
    clearInterval(state.reconnectCountdownTimer);
    state.reconnectCountdownTimer = null;
    const banner = $('reconnect-banner');
    if (banner) {
      banner.classList.add('hidden');
      banner.classList.remove('error');
    }
  }

  function showReconnectBanner({ authError = false, attempt = 1, delayMs = 1000 }) {
    if (IS_EMBED || $('stream-shell').classList.contains('hidden')) return;
    const banner = $('reconnect-banner');
    const textEl = $('reconnect-text');
    const btnEl = $('btn-reconnect-now');
    if (!banner || !textEl || !btnEl) return;

    clearInterval(state.reconnectCountdownTimer);
    state.reconnectCountdownTimer = null;
    banner.classList.remove('hidden');
    banner.classList.toggle('error', !!authError);

    if (authError) {
      textEl.textContent = '连接密钥无效或已过期，请更新配对码';
      btnEl.textContent = '更换密钥';
      return;
    }

    btnEl.textContent = '立即重连';
    const targetTs = Date.now() + Math.max(500, delayMs);
    const renderTick = () => {
      const remainSec = Math.max(1, Math.ceil((targetTs - Date.now()) / 1000));
      textEl.textContent = `连接已断开，第 ${attempt} 次重连 (${remainSec}s)`;
    };
    renderTick();
    state.reconnectCountdownTimer = setInterval(renderTick, 500);
  }

  function isStreamConnected() {
    const ctrlOk = state.ctrlWs && state.ctrlWs.readyState === WebSocket.OPEN;
    const mediaOk = state.engine === 'webrtc'
      ? (state.pc && (state.pc.connectionState === 'connected' || state.pc.iceConnectionState === 'connected'))
      : (state.streamWs && state.streamWs.readyState === WebSocket.OPEN);
    return !!(ctrlOk && mediaOk);
  }

  function triggerImmediateReconnect() {
    if (state.authFailed) {
      quitDesktop();
      switchTab('tab-profile');
      return;
    }
    if ($('stream-shell').classList.contains('hidden')) return;
    clearTimeout(state.ctrlReconnectTimer);
    clearTimeout(state.streamReconnectTimer);
    state.ctrlReconnectAttempt = 0;
    state.streamReconnectAttempt = 0;
    const textEl = $('reconnect-text');
    if (textEl) textEl.textContent = '正在重新建立连接...';
    connectControlWs();
    if (state.engine === 'webrtc') {
      startWebRTC().catch(() => {});
    } else {
      startNnf2Stream();
    }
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

  const CURSOR_NAMES = [
    'arrow', 'ibeam', 'wait', 'cross', 'up_arrow',
    'size_nwse', 'size_nesw', 'size_we', 'size_ns', 'size_all',
    'no', 'hand', 'app_starting', 'help',
  ];
  const VALID_CURSOR_SHAPES = new Set([...CURSOR_NAMES, 'person', 'pin']);

  function updateCursorAsset(shape) {
    const safeShape = (typeof shape === 'string' && VALID_CURSOR_SHAPES.has(shape)) ? shape : 'arrow';
    state.cursorShape = safeShape;
    const img = $('cursor-img');
    if (!img) return;
    const target = `/nn/assets/cursors/ic_cursor_${safeShape}.webp`;
    if (!img.dataset.shape || img.dataset.shape !== safeShape) {
      img.dataset.shape = safeShape;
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
      if (state.ctrlWs !== ws) return;
      state.ctrlReconnectAttempt = 0;
      state.authFailed = false;
      if (isStreamConnected()) hideReconnectBanner();
      try {
        ws.send(JSON.stringify({
          t: 'stream_cfg',
          display_index: state.displayIndex,
          max_width: state.maxWidth,
          quality: state.quality,
          fps: state.fps,
        }));
      } catch (e) {}
    };
    ws.onmessage = (ev) => {
      if (state.ctrlWs !== ws) return;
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
    ws.onclose = (ev) => {
      // 严防旧连接异步触发重连风暴
      if (state.ctrlWs !== ws) return;
      state.ctrlWs = null;
      if ($('stream-shell').classList.contains('hidden')) return;
      if (ev && (ev.code === 4401 || ev.code === 4403)) {
        state.authFailed = true;
        showReconnectBanner({ authError: true });
        return;
      }
      state.ctrlReconnectAttempt += 1;
      const delayMs = Pair.computeBackoffDelay(state.ctrlReconnectAttempt, 900, 10000);
      showReconnectBanner({ attempt: state.ctrlReconnectAttempt, delayMs });
      clearTimeout(state.ctrlReconnectTimer);
      state.ctrlReconnectTimer = setTimeout(() => {
        if (!$('stream-shell').classList.contains('hidden') && !state.authFailed) {
          connectControlWs();
        }
      }, delayMs);
    };
  }

  function closeControlWs() {
    clearTimeout(state.ctrlReconnectTimer);
    state.ctrlReconnectTimer = null;
    if (state.ctrlWs) {
      const old = state.ctrlWs;
      state.ctrlWs = null;
      old.onopen = old.onmessage = old.onclose = old.onerror = null;
      try { old.close(); } catch (e) {}
    }
  }

  // ====== High-Speed Native NNF2 Binary Stream Engine ======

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

    ws.onopen = () => {
      if (state.streamWs !== ws) return;
      state.streamReconnectAttempt = 0;
      state.authFailed = false;
      requestNnf2Keyframe();
      if (isStreamConnected()) hideReconnectBanner();
    };

    ws.onmessage = (ev) => {
      if (state.streamWs !== ws) return;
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
          state.pendingDeltas.length = 0;
          requestNnf2Keyframe();
          return;
        }
        state.pendingDeltas.push(job);
      }
      drainDecodeQueue();
    };

    ws.onclose = (ev) => {
      if (state.streamWs !== ws) return;
      state.streamWs = null;
      if ($('stream-shell').classList.contains('hidden') || state.engine !== 'nnf2') return;
      if (ev && (ev.code === 4401 || ev.code === 4403)) {
        state.authFailed = true;
        showReconnectBanner({ authError: true });
        return;
      }
      state.streamReconnectAttempt += 1;
      const attempt = Math.max(state.streamReconnectAttempt, state.ctrlReconnectAttempt);
      const delayMs = Pair.computeBackoffDelay(state.streamReconnectAttempt, 900, 10000);
      showReconnectBanner({ attempt, delayMs });
      clearTimeout(state.streamReconnectTimer);
      state.streamReconnectTimer = setTimeout(() => {
        if (!$('stream-shell').classList.contains('hidden') && state.engine === 'nnf2' && !state.authFailed) {
          startNnf2Stream();
        }
      }, delayMs);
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
    clearTimeout(state.streamReconnectTimer);
    state.streamReconnectTimer = null;
    if (state.streamWs) {
      const old = state.streamWs;
      state.streamWs = null;
      old.onopen = old.onmessage = old.onclose = old.onerror = null;
      try { old.close(); } catch (e) {}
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
      showToast('请先粘贴 nn1: 配对码或填写连接密钥');
      switchTab('tab-profile');
      return;
    }
    state.ctrlReconnectAttempt = 0;
    state.streamReconnectAttempt = 0;
    state.authFailed = false;
    hideReconnectBanner();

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
      hideReconnectBanner();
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

    pc.onconnectionstatechange = () => {
      if (state.pc !== pc) return;
      if (pc.connectionState === 'connected') {
        hideReconnectBanner();
      } else if (pc.connectionState === 'disconnected' || pc.connectionState === 'failed') {
        showReconnectBanner({ attempt: 1, delayMs: 2000 });
      }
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
      showToast('WebRTC 连接失败，切回高速增量流');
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
      const old = state.pc;
      state.pc = null;
      old.onconnectionstatechange = null;
      try { old.close(); } catch (e) {}
    }
  }

  function quitDesktop() {
    clearInterval(state.pingTimer);
    hideReconnectBanner();
    closeNnf2Stream();
    closeWebRTC();
    closeControlWs();
    $('stream-shell').classList.add('hidden');
    $('control-center-backdrop').classList.add('hidden');
    $('home-shell').classList.remove('hidden');
    refreshPreview();
  }

  // ====== Streamlined Virtual Mouse Controller (Multi-touch identifier + touchcancel safe) ======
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
      const ins = Touch.readSafeAreaInsets(window);
      const minX = 6 + ins.left;
      const maxBallX = Math.max(minX, window.innerWidth - 38 - ins.right);
      const minY = 10 + ins.top;
      const maxBallY = Math.max(minY, window.innerHeight - 42 - ins.bottom);

      const ballLeft = Touch.clamp(x + 20, minX, maxBallX);
      const ballTop = Touch.clamp(y + 32, minY, maxBallY);
      ball.style.left = `${ballLeft}px`;
      ball.style.top = `${ballTop}px`;

      const maxPanelX = Math.max(minX, window.innerWidth - 78 - ins.right);
      const maxPanelY = Math.max(minY, window.innerHeight - 102 - ins.bottom);
      const pLeft = Touch.clamp(x, minX, maxPanelX);
      const pTop = Touch.clamp(y, minY, maxPanelY);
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

    let lastVmTouchTs = 0;

    // Collapsed 32px ball: track by activeTouchId + handle touchcancel
    let bDown = null, bDrag = false, bTouchId = null;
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
    const onBallEnd = (isCancel = false) => {
      if (!bDown) return;
      const wasDrag = bDrag;
      bDown = null;
      bDrag = false;
      bTouchId = null;
      if (!isCancel && !wasDrag) setExpanded(true);
    };
    ball.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      e.preventDefault();
      if (bTouchId !== null) return;
      const t = e.changedTouches[0];
      if (!t) return;
      bTouchId = t.identifier;
      onBallStart(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (bTouchId === null || !bDown) return;
      const t = Touch.findTouchById(e.changedTouches, bTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      onBallMove(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (bTouchId === null || !bDown) return;
      const t = Touch.findTouchById(e.changedTouches, bTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onBallEnd(false);
    }, { passive: false });
    window.addEventListener('touchcancel', (e) => {
      if (bTouchId === null || !bDown) return;
      if (Touch.findTouchById(e.changedTouches, bTouchId) || !Touch.findTouchById(e.touches, bTouchId)) {
        lastVmTouchTs = performance.now();
        onBallEnd(true);
      }
    }, { passive: false });
    ball.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || bTouchId !== null) return;
      onBallStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || bTouchId !== null) return;
      if (bDown) onBallMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650 || bTouchId !== null) return;
      onBallEnd(false);
    });

    closeBtn.onclick = (e) => {
      e.stopPropagation();
      setExpanded(false);
    };

    // Grip handle
    let gDown = null, gTouchId = null;
    const onGripStart = (cx, cy, ev) => {
      ev.stopPropagation();
      gDown = { cx, cy, x: parseFloat(panel.style.left) || 0, y: parseFloat(panel.style.top) || 0 };
    };
    const onGripMove = (cx, cy, ev) => {
      if (!gDown) return;
      ev.preventDefault();
      placeVm(gDown.x + (cx - gDown.cx), gDown.y + (cy - gDown.cy));
    };
    const onGripEnd = () => { gDown = null; gTouchId = null; };
    grip.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      e.preventDefault();
      if (gTouchId !== null) return;
      const t = e.changedTouches[0];
      if (!t) return;
      gTouchId = t.identifier;
      onGripStart(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (gTouchId === null || !gDown) return;
      const t = Touch.findTouchById(e.changedTouches, gTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      onGripMove(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (gTouchId === null || !gDown) return;
      const t = Touch.findTouchById(e.changedTouches, gTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onGripEnd();
    }, { passive: false });
    window.addEventListener('touchcancel', (e) => {
      if (gTouchId === null || !gDown) return;
      if (Touch.findTouchById(e.changedTouches, gTouchId) || !Touch.findTouchById(e.touches, gTouchId)) {
        lastVmTouchTs = performance.now();
        onGripEnd();
      }
    }, { passive: false });
    grip.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || gTouchId !== null) return;
      onGripStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || gTouchId !== null) return;
      if (gDown) onGripMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650 || gTouchId !== null) return;
      onGripEnd();
    });

    // Lower pad: smooth relative cursor movement + single/double click
    let pDown = null, pMoved = false, pLastTap = 0, pTouchId = null;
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
    const onPadEnd = (isCancel = false) => {
      if (!pDown) return;
      const wasMoved = pMoved;
      pDown = null;
      pMoved = false;
      pTouchId = null;
      if (!isCancel && !wasMoved && state.touchEngine) {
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
      if (pTouchId !== null) return;
      const t = e.changedTouches[0];
      if (!t) return;
      pTouchId = t.identifier;
      onPadStart(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (pTouchId === null || !pDown) return;
      const t = Touch.findTouchById(e.changedTouches, pTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      onPadMove(t.clientX, t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (pTouchId === null || !pDown) return;
      const t = Touch.findTouchById(e.changedTouches, pTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onPadEnd(false);
    }, { passive: false });
    window.addEventListener('touchcancel', (e) => {
      if (pTouchId === null || !pDown) return;
      if (Touch.findTouchById(e.changedTouches, pTouchId) || !Touch.findTouchById(e.touches, pTouchId)) {
        lastVmTouchTs = performance.now();
        onPadEnd(true);
      }
    }, { passive: false });
    pad.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || pTouchId !== null) return;
      onPadStart(e.clientX, e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || pTouchId !== null) return;
      if (pDown) onPadMove(e.clientX, e.clientY, e);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650 || pTouchId !== null) return;
      onPadEnd(false);
    });

    // Left / Right keys (multi-touch identifier + touchcancel release prevents stuck button)
    const bindVmKey = (el, btnName) => {
      let kDown = null, kTouchId = null;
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
        kTouchId = null;
        el.classList.remove('pressed');
        state.touchEngine && state.touchEngine.clickAtCursor('up_abs', btnName);
      };
      el.addEventListener('touchstart', (e) => {
        lastVmTouchTs = performance.now();
        if (kTouchId !== null) return;
        const t = e.changedTouches[0];
        if (!t) return;
        kTouchId = t.identifier;
        start(t.clientX, t.clientY, e);
      }, { passive: false });
      window.addEventListener('touchmove', (e) => {
        if (kTouchId === null || !kDown) return;
        const t = Touch.findTouchById(e.changedTouches, kTouchId);
        if (!t) return;
        lastVmTouchTs = performance.now();
        move(t.clientX, t.clientY);
      }, { passive: false });
      window.addEventListener('touchend', (e) => {
        if (kTouchId === null || !kDown) return;
        const t = Touch.findTouchById(e.changedTouches, kTouchId);
        if (!t) return;
        lastVmTouchTs = performance.now();
        e.preventDefault();
        end();
      }, { passive: false });
      window.addEventListener('touchcancel', (e) => {
        if (kTouchId === null || !kDown) return;
        if (Touch.findTouchById(e.changedTouches, kTouchId) || !Touch.findTouchById(e.touches, kTouchId)) {
          lastVmTouchTs = performance.now();
          end();
        }
      }, { passive: false });
      el.addEventListener('mousedown', (e) => {
        if (performance.now() - lastVmTouchTs < 650 || kTouchId !== null) return;
        start(e.clientX, e.clientY, e);
      });
      window.addEventListener('mousemove', (e) => {
        if (performance.now() - lastVmTouchTs < 650 || kTouchId !== null) return;
        if (kDown) move(e.clientX, e.clientY);
      });
      window.addEventListener('mouseup', () => {
        if (performance.now() - lastVmTouchTs < 650 || kTouchId !== null) return;
        end();
      });
    };
    bindVmKey(leftBtn, 'left');
    bindVmKey(rightBtn, 'right');

    // Middle wheel: scroll or tap for middle click
    let wDown = null, wMoved = false, wTouchId = null;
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
    const onWEnd = (isCancel = false) => {
      if (!wDown) return;
      const wasMoved = wMoved;
      wDown = null;
      wMoved = false;
      wTouchId = null;
      if (!isCancel && !wasMoved && state.touchEngine) {
        state.touchEngine.clickAtCursor('click_abs', 'middle');
      }
    };
    wheel.addEventListener('touchstart', (e) => {
      lastVmTouchTs = performance.now();
      if (wTouchId !== null) return;
      const t = e.changedTouches[0];
      if (!t) return;
      wTouchId = t.identifier;
      onWStart(t.clientY, e);
    }, { passive: false });
    window.addEventListener('touchmove', (e) => {
      if (wTouchId === null || !wDown) return;
      const t = Touch.findTouchById(e.changedTouches, wTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      onWMove(t.clientY);
    }, { passive: false });
    window.addEventListener('touchend', (e) => {
      if (wTouchId === null || !wDown) return;
      const t = Touch.findTouchById(e.changedTouches, wTouchId);
      if (!t) return;
      lastVmTouchTs = performance.now();
      e.preventDefault();
      onWEnd(false);
    }, { passive: false });
    window.addEventListener('touchcancel', (e) => {
      if (wTouchId === null || !wDown) return;
      if (Touch.findTouchById(e.changedTouches, wTouchId) || !Touch.findTouchById(e.touches, wTouchId)) {
        lastVmTouchTs = performance.now();
        onWEnd(true);
      }
    }, { passive: false });
    wheel.addEventListener('mousedown', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || wTouchId !== null) return;
      onWStart(e.clientY, e);
    });
    window.addEventListener('mousemove', (e) => {
      if (performance.now() - lastVmTouchTs < 650 || wTouchId !== null) return;
      if (wDown) onWMove(e.clientY);
    });
    window.addEventListener('mouseup', () => {
      if (performance.now() - lastVmTouchTs < 650 || wTouchId !== null) return;
      onWEnd(false);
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
    const defaultMode = localStorage.getItem('nn_default_mode') || 'pointer_mode';
    const sens = parseFloat(localStorage.getItem('nn_sensitivity') || '1.45');

    if (!streamUIInitialized) {
      streamUIInitialized = true;
      state.touchEngine = new Touch.StreamTouchEngine({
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

      const floatBallEl = $('float-ball');
      state.floatBall = new Touch.FloatingBallController(floatBallEl, () => {
        $('compact-toolbar').classList.toggle('hidden');
      });
      floatBallEl.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          $('compact-toolbar').classList.toggle('hidden');
        }
      });

      const reconnBtn = $('btn-reconnect-now');
      if (reconnBtn) {
        reconnBtn.onclick = () => triggerImmediateReconnect();
      }
      window.addEventListener('online', () => {
        if (!$('stream-shell').classList.contains('hidden') && !isStreamConnected() && !state.authFailed) {
          triggerImmediateReconnect();
        }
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
        let activeId = null;
        let mousePressed = false;
        const releaseTouch = () => {
          if (activeId === null) return;
          activeId = null;
          el.classList.remove('pressed');
          sendControl({ t: 'mouse_btn', ev: 'up', btn: btnName });
        };
        el.addEventListener('touchstart', (e) => {
          e.preventDefault(); e.stopPropagation();
          if (activeId !== null) return;
          const t = e.changedTouches[0];
          if (!t) return;
          activeId = t.identifier;
          el.classList.add('pressed');
          sendControl({ t: 'mouse_btn', ev: 'down', btn: btnName });
        }, { passive: false });
        el.addEventListener('touchend', (e) => {
          if (activeId === null || !Touch.findTouchById(e.changedTouches, activeId)) return;
          e.preventDefault(); e.stopPropagation();
          releaseTouch();
        }, { passive: false });
        el.addEventListener('touchcancel', (e) => {
          if (activeId === null) return;
          if (Touch.findTouchById(e.changedTouches, activeId) || !Touch.findTouchById(e.touches, activeId)) {
            releaseTouch();
          }
        }, { passive: false });
        el.addEventListener('mousedown', (e) => {
          e.stopPropagation();
          mousePressed = true;
          el.classList.add('pressed');
          sendControl({ t: 'mouse_btn', ev: 'down', btn: btnName });
        });
        const releaseMouse = (e) => {
          if (!mousePressed) return;
          e && e.stopPropagation && e.stopPropagation();
          mousePressed = false;
          el.classList.remove('pressed');
          sendControl({ t: 'mouse_btn', ev: 'up', btn: btnName });
        };
        el.addEventListener('mouseup', releaseMouse);
        window.addEventListener('mouseup', releaseMouse);
      };
      bindCornerBtn($('btn-mouse-left'), 'left');
      bindCornerBtn($('btn-mouse-right'), 'right');
      bindCornerBtn($('btn-mouse-mid'), 'middle');

      let rollerLastY = 0;
      let rollerTouchId = null;
      const rollerEl = $('scroll-roller');
      rollerEl.addEventListener('touchstart', (e) => {
        e.preventDefault(); e.stopPropagation();
        if (rollerTouchId !== null) return;
        const t = e.changedTouches[0];
        if (!t) return;
        rollerTouchId = t.identifier;
        rollerLastY = t.clientY;
      }, { passive: false });
      rollerEl.addEventListener('touchmove', (e) => {
        if (rollerTouchId === null) return;
        const t = Touch.findTouchById(e.changedTouches, rollerTouchId);
        if (!t) return;
        e.preventDefault(); e.stopPropagation();
        const dy = t.clientY - rollerLastY;
        rollerLastY = t.clientY;
        sendControl({ t: 'wheel', dy: Math.round(-dy * 6) });
      }, { passive: false });
      const endRoller = (e) => {
        if (rollerTouchId === null) return;
        if (Touch.findTouchById(e.changedTouches, rollerTouchId) || !Touch.findTouchById(e.touches, rollerTouchId)) {
          rollerTouchId = null;
        }
      };
      rollerEl.addEventListener('touchend', endRoller);
      rollerEl.addEventListener('touchcancel', endRoller);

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
    applyHostPlatformUI(state.hostPlatform);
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
    const tbModeIco = $('tb-mode-ico');
    if (tbModeIco) {
      const icoKind = mode === 'touch_mode' ? 'touch' : (mode === 'mode_vk' ? 'gamepad' : 'pointer');
      tbModeIco.replaceChildren(createActionSvg(icoKind, 16));
    }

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
    const audioBox = $('tb-audio-ico');
    if (audioBox) {
      const offSvg = audioBox.querySelector('.ico-vol-off');
      const onSvg = audioBox.querySelector('.ico-vol-on');
      if (offSvg) offSvg.classList.toggle('hidden', !state.audioMuted);
      if (onSvg) onSvg.classList.toggle('hidden', state.audioMuted);
    }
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
      btn.setAttribute('aria-pressed', st > 0 ? 'true' : 'false');
    });
  }

  function sendComboButton(btn) {
    const key = btn.dataset.comboKey;
    const extraMods = (btn.dataset.comboMods || '').split(',').map((s) => s.trim()).filter(Boolean);
    const mergedMods = Array.from(new Set([...activeModifiersList(), ...extraMods]));
    if (key) {
      sendControl({ t: 'key', k: key, ev: 'tap', mods: mergedMods });
      consumeStickyModifiers();
    }
  }

  function setupKeyboardDock() {
    document.querySelectorAll('.kb-mod').forEach((btn) => {
      const mod = btn.dataset.mod;
      let timer = null;
      let didLock = false;
      let touchId = null;
      let lastTouchTs = 0;
      const onStart = (e) => {
        e.preventDefault();
        lastTouchTs = performance.now();
        if (touchId !== null) return;
        const t = e.changedTouches && e.changedTouches[0];
        touchId = t ? t.identifier : 0;
        didLock = false;
        clearTimeout(timer);
        timer = setTimeout(() => {
          didLock = true;
          state.mods[mod] = state.mods[mod] === 2 ? 0 : 2;
          refreshModifierUI();
        }, 300);
      };
      const onEnd = (e) => {
        if (touchId === null) return;
        if (e.changedTouches && !Touch.findTouchById(e.changedTouches, touchId)) return;
        e.preventDefault();
        lastTouchTs = performance.now();
        touchId = null;
        clearTimeout(timer);
        if (!didLock) {
          state.mods[mod] = state.mods[mod] > 0 ? 0 : 1;
          refreshModifierUI();
        }
      };
      const onCancel = () => {
        lastTouchTs = performance.now();
        touchId = null;
        clearTimeout(timer);
      };
      btn.addEventListener('touchstart', onStart, { passive: false });
      btn.addEventListener('touchend', onEnd, { passive: false });
      btn.addEventListener('touchcancel', onCancel, { passive: false });
      btn.addEventListener('click', () => {
        // 仅过滤触摸后的合成 click，保留键盘 Enter/Space (detail === 0) 可达性
        if (performance.now() - lastTouchTs < 650) return;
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

    document.querySelectorAll('.kb-combo').forEach((btn) => {
      btn.onclick = () => {
        sendComboButton(btn);
        if (btn.closest('#cc-subpanel-shortcuts')) {
          showToast(`已发送: ${btn.textContent}`);
        }
      };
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
      grid.replaceChildren();
      (data.keyRowList || []).forEach((row) => {
        const rowEl = document.createElement('div');
        rowEl.className = 'full-kb-row';
        (row.keyItemList || []).forEach((item) => {
          const kbtn = document.createElement('button');
          kbtn.type = 'button';
          kbtn.className = 'full-kb-key' + (item.style === 'functional' ? ' fn' : '');
          kbtn.style.flex = String(item.width || 1);
          kbtn.textContent = item.displayName || '';
          kbtn.onclick = () => {
            const mods = activeModifiersList();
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
      layer.replaceChildren();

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
          let joyTouchId = null;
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
            joyTouchId = null;
            knob.style.transform = '';
            for (const k of activeKeys) sendControl({ t: 'key', k, ev: 'up' });
            activeKeys.clear();
          };
          pad.addEventListener('touchstart', (e) => {
            e.preventDefault(); e.stopPropagation();
            if (joyTouchId !== null) return;
            const t = e.changedTouches[0];
            if (!t) return;
            joyTouchId = t.identifier;
            updateDir(t.clientX, t.clientY);
          }, { passive: false });
          pad.addEventListener('touchmove', (e) => {
            if (joyTouchId === null) return;
            const t = Touch.findTouchById(e.changedTouches, joyTouchId);
            if (!t) return;
            e.preventDefault(); e.stopPropagation();
            updateDir(t.clientX, t.clientY);
          }, { passive: false });
          const endJoy = (e) => {
            if (joyTouchId === null) return;
            if (Touch.findTouchById(e.changedTouches, joyTouchId) || !Touch.findTouchById(e.touches, joyTouchId)) {
              e.stopPropagation();
              clearDir();
            }
          };
          pad.addEventListener('touchend', endJoy);
          pad.addEventListener('touchcancel', endJoy);
          layer.appendChild(pad);
        } else if (vk.type === 'single_key') {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'vk-btn';
          btn.style.left = `${rx}%`;
          btn.style.top = `${ry}%`;
          btn.style.width = `${r * 2}px`;
          btn.style.height = `${r * 2}px`;
          btn.textContent = vk.display_name || vk.label;
          let btnTouchId = null;
          const sendKey = (ev) => {
            if (vk.label === 'MOUSE_PRIMARY') sendControl({ t: 'mouse_btn', ev, btn: 'left' });
            else if (vk.label === 'MOUSE_SECONDARY') sendControl({ t: 'mouse_btn', ev, btn: 'right' });
            else sendControl({ t: 'key', k: vk.label.replace('_LEFT', ''), ev });
          };
          btn.addEventListener('touchstart', (e) => {
            e.preventDefault(); e.stopPropagation();
            if (btnTouchId !== null) return;
            const t = e.changedTouches[0];
            if (!t) return;
            btnTouchId = t.identifier;
            btn.classList.add('pressed');
            sendKey('down');
          }, { passive: false });
          const endBtn = (e) => {
            if (btnTouchId === null) return;
            if (Touch.findTouchById(e.changedTouches, btnTouchId) || !Touch.findTouchById(e.touches, btnTouchId)) {
              e.preventDefault(); e.stopPropagation();
              btnTouchId = null;
              btn.classList.remove('pressed');
              sendKey('up');
            }
          };
          btn.addEventListener('touchend', endBtn, { passive: false });
          btn.addEventListener('touchcancel', endBtn, { passive: false });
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
      try {
        const r = await apiFetch('/displays/mode', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'restore' }) });
        showToast(r.ok ? '已恢复电脑原始分辨率' : '恢复失败');
      } catch (e) { showToast('恢复分辨率失败'); }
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
      try {
        const res = await apiFetch('/clipboard');
        if (navigator.clipboard && res.text) {
          navigator.clipboard.writeText(res.text).catch(() => {});
        }
        showToast(res.text ? `已复制: ${res.text.slice(0, 28)}` : '电脑剪贴板为空');
      } catch (e) { showToast('读取剪贴板失败'); }
    };
    $('btn-push-clip').onclick = async () => {
      const val = $('clip-push-input').value;
      if (!val) return;
      try {
        await apiFetch('/clipboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: val }) });
        $('clip-push-input').value = '';
        showToast('已推送至电脑剪贴板');
      } catch (e) { showToast('推送剪贴板失败'); }
    };

    document.querySelectorAll('.sys-act').forEach((b) => {
      b.onclick = async () => {
        try {
          await apiFetch('/system/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: b.dataset.act }) });
          showToast(`已执行: ${b.textContent}`);
        } catch (e) { showToast('指令执行失败'); }
      };
    });
  }

  function renderDisplayList(displays) {
    const box = $('cc-display-list');
    if (!box) return;
    box.replaceChildren();
    displays.forEach((d, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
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

  // ====== File Browser (XSS-safe pure DOM + Header-authenticated Blob download) ======
  async function downloadRemoteFile(item) {
    try {
      showToast(`正在下载: ${item.name}`);
      const res = await apiFetch(`/files/download?path=${encodeURIComponent(item.path)}`, { raw: true });
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objUrl;
      a.download = item.name || 'download';
      a.rel = 'noopener noreferrer';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
    } catch (e) {
      showToast(`下载失败: ${item.name}`);
    }
  }

  async function loadFiles(path = '') {
    try {
      const data = await apiFetch(`/files/list?path=${encodeURIComponent(path)}`);
      state.currentDir = data.path || '';
      state.parentDir = data.parent || '';
      $('current-path-label').textContent = state.currentDir || 'nn快传目录';

      if (data.shortcuts) {
        const bar = $('file-shortcuts');
        bar.replaceChildren();
        data.shortcuts.forEach((sc) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'chip-btn';
          b.textContent = sc.name;
          b.onclick = () => loadFiles(sc.path);
          bar.appendChild(b);
        });
      }

      const list = $('file-list');
      list.replaceChildren();
      (data.entries || []).forEach((item) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'file-row';

        const left = document.createElement('span');
        left.className = 'file-row-left';

        const icoWrap = document.createElement('span');
        icoWrap.className = 'file-ico' + (item.is_dir ? ' is-dir' : '');
        icoWrap.appendChild(createActionSvg(item.is_dir ? 'folder' : 'file', 16));

        const nameSpan = document.createElement('span');
        nameSpan.className = 'file-name';
        nameSpan.textContent = item.name || '';

        left.appendChild(icoWrap);
        left.appendChild(nameSpan);

        const right = document.createElement('span');
        right.className = 'file-size';
        right.textContent = item.is_dir ? '打开 ›' : formatBytes(item.size);

        row.appendChild(left);
        row.appendChild(right);
        row.onclick = () => {
          if (item.is_dir) {
            loadFiles(item.path);
          } else {
            downloadRemoteFile(item);
          }
        };
        list.appendChild(row);
      });
    } catch (e) {
      showToast('读取电脑目录失败');
    }
  }

  function formatBytes(b) {
    const n = Number(b) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1073741824) return `${(n / 1048576).toFixed(1)} MB`;
    return `${(n / 1073741824).toFixed(2)} GB`;
  }

  function switchTab(tabId) {
    document.querySelectorAll('.tab-page').forEach((p) => p.classList.toggle('active', p.id === tabId));
    document.querySelectorAll('.nav-item').forEach((n) => n.classList.toggle('active', n.dataset.tab === tabId));
    if (tabId === 'tab-files' && state.token) loadFiles(state.currentDir);
  }

  function setupPairImportUI() {
    const openBtn = $('btn-open-pair-import');
    const panel = $('pair-import-panel');
    const codeInput = $('pair-code-input');
    const aliasInput = $('pair-alias-input');
    const previewEl = $('pair-preview');
    const submitBtn = $('btn-pair-import-submit');
    const cancelBtn = $('btn-pair-import-cancel');

    const setPanelOpen = (open) => {
      if (!panel || !openBtn) return;
      panel.classList.toggle('hidden', !open);
      openBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open && codeInput) {
        setTimeout(() => codeInput.focus(), 20);
      }
    };

    const updateLivePreview = () => {
      if (!previewEl || !codeInput) return;
      const val = codeInput.value.trim();
      if (!val) {
        previewEl.classList.add('hidden');
        previewEl.classList.remove('error', 'ok');
        previewEl.textContent = '';
        return;
      }
      try {
        const parsed = Pair.decodePairCode(val);
        const parts = [`主机: ${parsed.name || '未命名'}`];
        if (parsed.lan.length) parts.push(`局域网: ${parsed.lan.join(', ')}`);
        if (parsed.relay) parts.push('含加密中继');
        previewEl.textContent = parts.join(' · ');
        previewEl.classList.remove('hidden', 'error');
        previewEl.classList.add('ok');
        if (aliasInput && !aliasInput.value && parsed.name) {
          aliasInput.placeholder = `备注名（默认: ${parsed.name}）`;
        }
      } catch (e) {
        previewEl.textContent = e.message || '配对码格式无效';
        previewEl.classList.remove('hidden', 'ok');
        previewEl.classList.add('error');
      }
    };

    if (openBtn) {
      openBtn.onclick = () => setPanelOpen(panel.classList.contains('hidden'));
    }
    if (cancelBtn) {
      cancelBtn.onclick = () => setPanelOpen(false);
    }
    if (codeInput) {
      codeInput.addEventListener('input', updateLivePreview);
    }
    if (submitBtn) {
      submitBtn.onclick = () => {
        try {
          const alias = aliasInput ? aliasInput.value.trim() : '';
          importPairCodeFromText(codeInput.value, alias || undefined);
          codeInput.value = '';
          if (aliasInput) aliasInput.value = '';
          updateLivePreview();
          setPanelOpen(false);
        } catch (e) {
          showToast(e.message || '配对码解析失败');
        }
      };
    }

    // Tab 4 设置页快捷配对码导入 & 复制当前配对码
    const cfgPairBtn = $('btn-cfg-import-pair');
    const cfgPairInput = $('cfg-pair-code');
    if (cfgPairBtn && cfgPairInput) {
      cfgPairBtn.onclick = () => {
        try {
          importPairCodeFromText(cfgPairInput.value);
          cfgPairInput.value = '';
          switchTab('tab-device');
        } catch (e) {
          showToast(e.message || '配对码解析失败');
        }
      };
    }
    const copyPairBtn = $('btn-cfg-copy-pair');
    if (copyPairBtn) {
      copyPairBtn.onclick = () => {
        const active = deviceStore.getActive();
        const code = active ? (active.pairCode || Pair.encodePairCode(active)) : '';
        if (!code) {
          showToast('当前尚未配置有效设备');
          return;
        }
        if (navigator.clipboard) navigator.clipboard.writeText(code).catch(() => {});
        showToast('已复制 nn1: 配对码（含令牌，请妥善保管）');
      };
    }
  }

  function initHome() {
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });

    setupPairImportUI();
    syncActiveDeviceToState();

    $('btn-enter-desktop').onclick = () => enterDesktop();
    $('btn-quick-files').onclick = () => switchTab('tab-files');
    $('btn-quick-lock').onclick = async () => {
      try {
        await apiFetch('/system/action', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'lock_screen' }) });
        showToast('已发送锁屏指令');
      } catch (e) { showToast('锁屏指令发送失败'); }
    };
    $('btn-quick-more').onclick = () => switchTab('tab-profile');
    $('btn-refresh-preview').onclick = () => refreshPreview();
    $('btn-reprobe').onclick = () => probeBestRoute();
    $('btn-file-up').onclick = () => { if (state.parentDir) loadFiles(state.parentDir); };

    $('file-upload-input').onchange = async (e) => {
      const files = Array.from(e.target.files || []);
      if (!files.length) return;
      const progressBox = $('upload-progress');
      const statusText = $('upload-status-text');
      const fillEl = $('upload-progress-fill');
      progressBox.classList.remove('hidden');
      fillEl.style.width = '0%';
      let uploaded = 0;
      try {
        for (let i = 0; i < files.length; i++) {
          const f = files[i];
          statusText.textContent = `正在上传 (${i + 1}/${files.length}): ${f.name}`;
          fillEl.style.width = `${Math.round(((i + 0.5) / files.length) * 100)}%`;
          const fd = new FormData();
          fd.append('file', f);
          await apiFetch('/files/upload', { method: 'POST', body: fd });
          uploaded += 1;
        }
        fillEl.style.width = '100%';
        statusText.textContent = `已上传 ${uploaded} 个文件`;
        loadFiles(state.currentDir);
        showToast('上传完成');
      } catch (err) {
        showToast(`上传中断（已完成 ${uploaded}/${files.length}）`);
      } finally {
        e.target.value = '';
        setTimeout(() => {
          progressBox.classList.add('hidden');
          fillEl.style.width = '0%';
        }, 900);
      }
    };

    $('btn-copy-link').onclick = () => {
      if (!state.token) {
        showToast('请先导入配对码或填写 Token');
        return;
      }
      const active = deviceStore.getActive();
      const pairCode = active ? (active.pairCode || Pair.encodePairCode(active)) : '';
      // 使用 URL fragment (#pair= / #token=) 避免 Token 泄露给服务端日志或 Referer
      const frag = pairCode
        ? `#pair=${encodeURIComponent(pairCode)}`
        : `#token=${encodeURIComponent(state.token)}`;
      const link = `${window.location.origin}/nn/${frag}`;
      if (navigator.clipboard) navigator.clipboard.writeText(link).catch(() => {});
      showToast('已复制安全直连链接（打开后自动清除地址栏）');
    };

    $('cfg-default-mode').value = localStorage.getItem('nn_default_mode') || 'pointer_mode';
    const sensVal = localStorage.getItem('nn_sensitivity') || '1.45';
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
      const rawToken = $('cfg-token').value.trim();
      const rawLan = $('cfg-lan-host').value.trim();
      const rawRelay = $('cfg-relay-url') ? $('cfg-relay-url').value.trim() : '';

      localStorage.setItem('nn_default_mode', $('cfg-default-mode').value);
      localStorage.setItem('nn_sensitivity', $('cfg-sensitivity').value);
      localStorage.setItem('nn_auto_adapt', state.autoAdapt ? '1' : '0');
      localStorage.setItem('nn_show_hud', state.showHud ? '1' : '0');

      // 兼容用户在 Token 框直接粘贴 nn1: 配对码
      if (/^nn1:/i.test(rawToken)) {
        try {
          importPairCodeFromText(rawToken);
          return;
        } catch (e) {
          showToast(e.message || '配对码解析失败');
          return;
        }
      }

      if (rawRelay && !Pair.validateRelayUrl(rawRelay)) {
        showToast('中继地址格式无效，必须为 https:// 地址');
        return;
      }

      deviceStore.upsertManual({
        token: rawToken,
        lanHost: rawLan,
        relay: rawRelay,
      });
      state.baseApiUrl = '';
      state.hostInfo = null;
      syncActiveDeviceToState();
      showToast('设置已保存，正在并发测速...');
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

    // Keyboard accessibility: Escape closes Control Center / toolbar / import panel
    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const cc = $('control-center-backdrop');
        if (cc && !cc.classList.contains('hidden')) {
          cc.classList.add('hidden');
          const fb = $('float-ball');
          if (fb) fb.focus();
          return;
        }
        const tb = $('compact-toolbar');
        if (tb && !tb.classList.contains('hidden')) {
          tb.classList.add('hidden');
          const fb = $('float-ball');
          if (fb) fb.focus();
          return;
        }
        const pairPanel = $('pair-import-panel');
        if (pairPanel && !pairPanel.classList.contains('hidden')) {
          pairPanel.classList.add('hidden');
          const openBtn = $('btn-open-pair-import');
          if (openBtn) {
            openBtn.setAttribute('aria-expanded', 'false');
            openBtn.focus();
          }
        }
      }
    });

    if (IS_EMBED) {
      $('home-shell').classList.add('hidden');
      $('stream-shell').classList.remove('hidden');
      ['float-ball', 'compact-toolbar', 'mouse-corner-layer', 'vm-ball', 'vm-panel', 'stats-hud', 'toast', 'virtual-cursor', 'reconnect-banner'].forEach((id) => {
        if ($(id)) $(id).style.display = 'none';
      });
      state.displayIndex = parseInt(urlParams.get('display') || '0', 10) || 0;
      state.fps = parseInt(urlParams.get('fps') || '60', 10) || 60;
      state.maxWidth = parseInt(urlParams.get('max_width') || '1920', 10) || 1920;
      const rawApiPrefix = urlParams.get('api_prefix');
      if (rawApiPrefix) {
        const safePrefix = Pair.sanitizeEmbedApiPrefix(rawApiPrefix, window.location);
        if (safePrefix) state.baseApiUrl = safePrefix;
      }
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
      if (startupNotice) showToast(startupNotice);
      probeBestRoute();
      state.previewTimer = setInterval(refreshPreview, 6000);
      if (urlAuth.autostream && state.token) {
        setTimeout(() => enterDesktop(), 350);
      }
    }
  }

  initHome();
})();
