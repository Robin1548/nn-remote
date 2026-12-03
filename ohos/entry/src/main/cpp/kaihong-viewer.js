(() => {
  'use strict';
  const canvas = document.getElementById('screen');
  const status = document.getElementById('status');
  const placeholder = document.getElementById('placeholder');
  const field = document.getElementById('token');
  const connect = document.getElementById('open');
  const disconnect = document.getElementById('close');
  const ctx = canvas.getContext('2d', { alpha: false });
  const keys = new Set();
  const buttons = new Map();
  const buttonNames = ['left', 'middle', 'right'];
  let session;
  let decoding = false;
  let pending;

  const namedKeys = {
    Backspace: 8, Tab: 9, Enter: 13, Escape: 27, Space: 32, PageUp: 33, PageDown: 34, End: 35, Home: 36,
    ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Insert: 45, Delete: 46, CapsLock: 20,
    ShiftLeft: 160, ShiftRight: 161, ControlLeft: 162, ControlRight: 163, AltLeft: 164, AltRight: 165,
    MetaLeft: 91, MetaRight: 92, Semicolon: 186, Equal: 187, Comma: 188, Minus: 189, Period: 190, Slash: 191,
    Backquote: 192, BracketLeft: 219, Backslash: 220, BracketRight: 221, Quote: 222,
    NumpadEnter: 13, NumpadMultiply: 106, NumpadAdd: 107, NumpadSubtract: 109, NumpadDecimal: 110, NumpadDivide: 111
  };

  function virtualKey(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    if (/^Numpad[0-9]$/.test(code)) return 96 + Number(code.slice(6));
    if (/^F(?:[1-9]|1[0-2])$/.test(code)) return 111 + Number(code.slice(1));
    return namedKeys[code] || 0;
  }

  function wireKey(code) {
    const vk = virtualKey(code);
    // Raw Windows VKs go on the wire as hex strings; integers are Android KeyEvents.
    return vk ? '0x' + vk.toString(16) : '';
  }

  function send(message, move = false) {
    const ws = session?.control;
    if (ws?.readyState !== WebSocket.OPEN || (move && ws.bufferedAmount > 2048)) return false;
    ws.send(JSON.stringify(message));
    return true;
  }

  function releaseButtons() {
    for (const [btn, position] of buttons) send({ t: 'mouse_abs', ev: 'up_abs', btn, ...position });
    buttons.clear();
  }

  function releaseInput() {
    releaseButtons();
    for (const key of keys) send({ t: 'key', k: key, ev: 'up' });
    keys.clear();
  }

  function renderStatus() {
    if (!session) return;
    status.textContent = session.firstFrame === null ? '等待开鸿画面' :
      `${canvas.width} × ${canvas.height} · 首帧 ${session.firstFrame} ms · ${session.input ? '键鼠已授权' :
        session.controlClosed ? '仅查看画面' : '请在开鸿端允许键鼠'}`;
  }

  function end(message = '已断开') {
    releaseInput();
    if (session) {
      clearInterval(session.poll);
      session.control?.close();
      session.video?.close();
    }
    session = undefined;
    pending = undefined;
    canvas.hidden = true;
    placeholder.hidden = false;
    connect.disabled = false;
    disconnect.disabled = true;
    status.textContent = message;
  }

  async function draw() {
    if (decoding) return;
    decoding = true;
    try {
      while (pending) {
        const { owner, bytes } = pending;
        pending = undefined;
        const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' })).catch(() => null);
        if (!bitmap) continue;
        try {
          if (owner !== session) continue;
          if (canvas.width !== bitmap.width) canvas.width = bitmap.width;
          if (canvas.height !== bitmap.height) canvas.height = bitmap.height;
          ctx.drawImage(bitmap, 0, 0);
          if (owner.firstFrame === null) {
            owner.firstFrame = Math.round(performance.now() - owner.started);
            canvas.hidden = false;
            placeholder.hidden = true;
            renderStatus();
          }
        } finally { bitmap.close(); }
      }
    } finally { decoding = false; }
  }

  function start(token) {
    if (!/^[a-f0-9]{64}$/.test(token)) { status.textContent = '共享密钥无效，请重新复制开鸿端的链接'; return; }
    end('正在连接');
    const query = `?token=${encodeURIComponent(token)}`;
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const base = `${proto}://${location.host}/ws/`;
    const owner = { started: performance.now(), firstFrame: null, input: false, controlClosed: false };
    session = owner;
    connect.disabled = true;
    disconnect.disabled = false;
    owner.control = new WebSocket(`${base}control${query}`);
    owner.control.onclose = () => {
      if (session !== owner) return;
      releaseInput();
      owner.input = false;
      owner.controlClosed = true;
      renderStatus();
    };
    owner.control.onmessage = ({ data }) => {
      if (session !== owner) return;
      try {
        const msg = JSON.parse(data);
        if (msg.t === 'pong') {
          if (owner.input && !msg.input_allowed) releaseInput();
          owner.input = msg.input_allowed === true;
          renderStatus();
        }
      } catch (_) { /* Ignore messages outside the control protocol. */ }
    };
    owner.poll = setInterval(() => {
      if (session !== owner) return;
      if (owner.firstFrame === null && performance.now() - owner.started > 8000) {
        end('未收到画面，请检查开鸿是否正在共享');
        return;
      }
      send({ t: 'ping', ts: Date.now() });
    }, 500);
    owner.video = new WebSocket(`${base}stream${query}`);
    owner.video.binaryType = 'arraybuffer';
    owner.video.onmessage = ({ data }) => {
      if (session !== owner || !(data instanceof ArrayBuffer) || data.byteLength < 27) return;
      const header = new DataView(data);
      if (header.getUint32(0) !== 0x4e4e4632 || header.getUint8(21) !== 2 ||
          header.getUint32(22) !== data.byteLength - 26) return;
      pending = { owner, bytes: new Uint8Array(data, 26) };
      void draw();
    };
    owner.video.onclose = () => {
      if (session === owner) end('连接已结束，请检查开鸿共享状态或链接是否过期');
    };
  }

  function point(e) {
    const rect = canvas.getBoundingClientRect();
    const scale = Math.min(rect.width / canvas.width, rect.height / canvas.height);
    const w = canvas.width * scale;
    const h = canvas.height * scale;
    const clamp = (n) => Math.max(0, Math.min(1, n));
    return { nx: clamp((e.clientX - rect.left - (rect.width - w) / 2) / w),
      ny: clamp((e.clientY - rect.top - (rect.height - h) / 2) / h) };
  }

  function canSendInput() { return session?.input && session.firstFrame !== null; }

  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    if (!canSendInput() || !buttonNames[e.button]) return;
    e.preventDefault();
    canvas.focus({ preventScroll: true });
    canvas.setPointerCapture(e.pointerId);
    const btn = buttonNames[e.button];
    const pos = point(e);
    if (send({ t: 'mouse_abs', ev: 'down_abs', btn, ...pos })) buttons.set(btn, pos);
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!canSendInput()) return;
    const pos = point(e);
    for (const btn of buttons.keys()) buttons.set(btn, pos);
    send({ t: 'mouse_abs', ev: 'move_abs', ...pos }, true);
  });
  canvas.addEventListener('pointerup', (e) => {
    const btn = buttonNames[e.button];
    if (buttons.delete(btn)) send({ t: 'mouse_abs', ev: 'up_abs', btn, ...point(e) });
  });
  canvas.addEventListener('lostpointercapture', releaseButtons);
  canvas.addEventListener('wheel', (e) => {
    if (!canSendInput()) return;
    e.preventDefault();
    send({ t: 'mouse_abs', ev: 'move_abs', ...point(e) }, true);
    send({ t: 'wheel', dx: Math.round(e.deltaX), dy: Math.round(-e.deltaY) });
  }, { passive: false });
  canvas.addEventListener('keydown', (e) => {
    const k = wireKey(e.code);
    if (!canSendInput() || e.isComposing || !k) return;
    if (e.code === 'Tab' && e.shiftKey) { releaseInput(); return; }
    e.preventDefault();
    if (send({ t: 'key', k, ev: 'down' })) keys.add(k);
  });
  canvas.addEventListener('keyup', (e) => {
    const k = wireKey(e.code);
    if (!keys.delete(k)) return;
    e.preventDefault();
    send({ t: 'key', k, ev: 'up' });
  });
  canvas.addEventListener('blur', releaseInput);
  window.addEventListener('blur', releaseInput);
  window.addEventListener('pagehide', () => end());
  disconnect.onclick = () => end();
  document.getElementById('connect').onsubmit = (e) => {
    e.preventDefault();
    const value = field.value.trim();
    const fragment = value.includes('#') ? value.slice(value.indexOf('#') + 1) : '';
    start(new URLSearchParams(fragment).get('token') || value);
    field.value = '';
  };
  const linkToken = new URLSearchParams(location.hash.slice(1)).get('token');
  if (linkToken) {
    history.replaceState(null, '', location.pathname);
    start(linkToken);
  }
})();
