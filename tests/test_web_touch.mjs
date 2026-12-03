import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../web/touch-engine.js', import.meta.url), 'utf8');

function surface() {
  const handlers = new Map();
  return {
    style: {},
    classList: { add() {}, remove() {} },
    addEventListener(type, listener) { handlers.set(type, listener); },
    fire(type, fields) {
      handlers.get(type)?.({ preventDefault() {}, stopPropagation() {}, ...fields });
    },
  };
}

function fixture() {
  const window = Object.assign(surface(), { innerWidth: 400, innerHeight: 700 });
  const el = surface();
  let clock = 1_000;
  let taps = 0;
  vm.runInNewContext(source, {
    window,
    performance: { now: () => clock },
    localStorage: { getItem: () => null, setItem() {} },
    setTimeout: () => 1,
    clearTimeout() {},
  });
  const controller = new window.NnTouch.FloatingBallController(el, () => taps++);
  return { window, el, controller, taps: () => taps, tick: () => { clock += 50; } };
}

const touch = (identifier, clientX = 350, clientY = 200) => ({ identifier, clientX, clientY });

test('lifting another finger does not tap or end the ball gesture', () => {
  const { window, el, controller, taps, tick } = fixture();
  const first = touch(1);
  const second = touch(2);
  el.fire('touchstart', { touches: [first], changedTouches: [first] });
  tick();
  window.fire('touchend', { touches: [first], changedTouches: [second] });
  assert.equal(taps(), 0);
  assert.notEqual(controller.downTime, 0);
  window.fire('touchend', { touches: [], changedTouches: [first] });
  assert.equal(taps(), 1);
  assert.equal(controller.downTime, 0);
});

test('a cancelled tap resets the floating ball without opening the toolbar', () => {
  const { window, el, controller, taps } = fixture();
  const first = touch(1);
  el.fire('touchstart', { touches: [first], changedTouches: [first] });
  window.fire('touchcancel', { touches: [], changedTouches: [first] });
  assert.equal(taps(), 0);
  assert.equal(controller.downTime, 0);

  el.fire('touchstart', { touches: [first], changedTouches: [first] });
  window.fire('touchend', { touches: [], changedTouches: [first] });
  assert.equal(taps(), 1);
});

test('a cancelled drag stops moving the ball and snaps back to an edge', () => {
  const { window, el, controller, taps } = fixture();
  const first = touch(1);
  const moved = touch(1, 275, 200);
  el.fire('touchstart', { touches: [first], changedTouches: [first] });
  window.fire('touchmove', { touches: [moved] });
  assert.equal(controller.dragging, true);
  window.fire('touchcancel', { touches: [], changedTouches: [moved] });
  assert.equal(controller.dragging, false);
  assert.equal(controller.downTime, 0);
  assert.equal(el.style.left, '354px');
  assert.equal(taps(), 0);
});
