import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../entry/src/main/cpp/kaihong-viewer.js', import.meta.url), 'utf8');

function viewer() {
  const token = '7'.repeat(64);
  const elements = new Map();
  const sockets = [];
  const timers = [];
  let clearedUrl;
  let frameCount = 0;
  class Element {
    events = new Map();
    width = 1;
    height = 1;
    addEventListener(type, listener) { this.events.set(type, listener); }
    getContext() { return { drawImage() { frameCount++; } }; }
    getBoundingClientRect() { return { left: 40, top: 20, width: 200, height: 100 }; }
    focus() {}
    setPointerCapture() {}
    event(type, value = {}) { return this.events.get(type)?.({ preventDefault() {}, ...value }); }
  }
  class WebSocket {
    static OPEN = 1;
    readyState = 1;
    bufferedAmount = 0;
    sent = [];
    constructor(url) { this.url = url; sockets.push(this); }
    close() { this.readyState = 3; }
    send(data) { this.sent.push(JSON.parse(data)); }
    message(data) { this.onmessage({ data }); }
  }
  const document = { getElementById: (id) => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  } };
  const window = new Element();
  runInNewContext(source, {
    document, window, WebSocket, URLSearchParams, ArrayBuffer, Blob,
    location: { protocol: 'http:', host: '192.168.5.18:48080', pathname: '/', hash: `#token=${token}` },
    history: { replaceState: (_state, _title, url) => { clearedUrl = url; } },
    createImageBitmap: async () => ({ width: 400, height: 200, close() {} }),
    performance: { now: () => 25 },
    setInterval: (fn) => timers.push(fn), clearInterval() {},
  });
  const screen = elements.get('screen');
  const [control, video] = sockets;
  const array = new ArrayBuffer(30);
  const header = new DataView(array);
  header.setUint32(0, 0x4e4e4632);
  header.setUint8(21, 2);
  header.setUint32(22, 4);
  const drawFrame = async (data = array) => {
    video.message(data);
    await new Promise(setImmediate);
  };
  return { token, clearedUrl, window, screen, control, video, drawFrame, frameCount: () => frameCount };
}

const position = { clientX: 140, clientY: 70, pointerId: 1, button: 0 };
const approve = (ws) => ws.message('{"t":"pong","input_allowed":true}');

test('desktop input requires both a decoded NNF2 frame and host keyboard authorization', async () => {
  const v = viewer();
  assert.equal(v.clearedUrl, '/');
  assert.equal(v.control.url, `ws://192.168.5.18:48080/ws/control?token=${v.token}`);
  v.screen.event('keydown', { code: 'Digit1' });
  await v.drawFrame(new ArrayBuffer(26));
  assert.equal(v.frameCount(), 0);
  await v.drawFrame();
  assert.equal(v.frameCount(), 1);
  v.screen.event('pointerdown', position);
  v.screen.event('keydown', { code: 'Digit1' });
  assert.deepEqual(v.control.sent, []);
  approve(v.control);
  v.screen.event('keydown', { code: 'Digit1' });
  v.screen.event('keyup', { code: 'Digit1' });
  assert.deepEqual(v.control.sent, [
    { t: 'key', k: '0x31', ev: 'down' }, { t: 'key', k: '0x31', ev: 'up' },
  ]);
});

test('blur releases dragged buttons and held physical keys even when moves are queued', async () => {
  const v = viewer();
  await v.drawFrame();
  approve(v.control);
  v.screen.event('pointerdown', position);
  v.screen.event('keydown', { code: 'ShiftLeft' });
  v.control.bufferedAmount = 9000;
  v.screen.event('pointermove', { ...position, clientX: 190 });
  v.window.event('blur');
  assert.deepEqual(v.control.sent, [
    { t: 'mouse_abs', ev: 'down_abs', btn: 'left', nx: 0.5, ny: 0.5 },
    { t: 'key', k: '0xa0', ev: 'down' },
    { t: 'mouse_abs', ev: 'up_abs', btn: 'left', nx: 0.75, ny: 0.5 },
    { t: 'key', k: '0xa0', ev: 'up' },
  ]);
});
