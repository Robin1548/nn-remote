(function (root, factory) {
  'use strict';
  const api = factory(root);
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.NnTouch = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : this), function (global) {
  'use strict';

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function findTouchById(touchList, id) {
    if (!touchList || id === null || id === undefined) return null;
    for (let i = 0; i < touchList.length; i++) {
      const t = touchList[i];
      if (t && t.identifier === id) return t;
    }
    return null;
  }

  let _safeProbeEl = null;
  function readSafeAreaInsets(win) {
    const zero = { top: 0, bottom: 0, left: 0, right: 0 };
    if (!win || !win.document || !win.document.body || typeof win.getComputedStyle !== 'function') {
      return zero;
    }
    try {
      if (!_safeProbeEl || !_safeProbeEl.isConnected) {
        _safeProbeEl = win.document.createElement('div');
        _safeProbeEl.setAttribute('aria-hidden', 'true');
        _safeProbeEl.style.cssText = [
          'position:fixed',
          'left:-9999px',
          'top:-9999px',
          'width:0',
          'height:0',
          'visibility:hidden',
          'pointer-events:none',
          'padding-top:env(safe-area-inset-top, 0px)',
          'padding-bottom:env(safe-area-inset-bottom, 0px)',
          'padding-left:env(safe-area-inset-left, 0px)',
          'padding-right:env(safe-area-inset-right, 0px)',
        ].join(';');
        win.document.body.appendChild(_safeProbeEl);
      }
      const cs = win.getComputedStyle(_safeProbeEl);
      return {
        top: Math.max(0, parseFloat(cs.paddingTop) || 0),
        bottom: Math.max(0, parseFloat(cs.paddingBottom) || 0),
        left: Math.max(0, parseFloat(cs.paddingLeft) || 0),
        right: Math.max(0, parseFloat(cs.paddingRight) || 0),
      };
    } catch (e) {
      return zero;
    }
  }

  class FloatingBallController {
    constructor(el, onTap, opts = {}) {
      this.el = el;
      this.onTap = onTap;
      this.win = opts.win || (typeof window !== 'undefined' ? window : null);
      this.storage = opts.storage !== undefined
        ? opts.storage
        : (typeof localStorage !== 'undefined' ? localStorage : null);
      this.now = opts.now || (() => (
        typeof performance !== 'undefined' && typeof performance.now === 'function'
          ? performance.now()
          : Date.now()
      ));
      this.setTimeoutFn = opts.setTimeout || setTimeout;
      this.clearTimeoutFn = opts.clearTimeout || clearTimeout;
      this.getSafeInsets = opts.getSafeInsets || (() => readSafeAreaInsets(this.win));

      this.state = 0; // 0 IDLE_DIM, 1 ACTIVE, 2 DRAGGING, 3 SNAPPING
      this.idleTimer = null;
      this.snapTimer = null;
      this.startX = 0;
      this.startY = 0;
      this.origLeft = 0;
      this.origTop = 0;
      this.downTime = 0;
      this.dragging = false;
      this.activeTouchId = null;
      this.mouseActive = false;
      this._lastTouchTs = 0;
      this._cleanups = [];

      this.pos = this._loadPos();
      this._applySavedPos();
      this._bind();
      this._scheduleIdle();
    }

    _loadPos() {
      try {
        const raw = this.storage && this.storage.getItem('nn_ball_pos');
        if (raw) return JSON.parse(raw);
      } catch (e) {}
      return { edge: 3, ratioX: 1.0, ratioY: 0.36 };
    }

    _savePos(edge, ratioX, ratioY) {
      this.pos = { edge, ratioX, ratioY };
      try {
        if (this.storage) this.storage.setItem('nn_ball_pos', JSON.stringify(this.pos));
      } catch (e) {}
    }

    _bounds() {
      const w = (this.win && this.win.innerWidth) || 390;
      const h = (this.win && this.win.innerHeight) || 844;
      const insets = this.getSafeInsets() || { top: 0, bottom: 0, left: 0, right: 0 };
      const minX = 6 + (insets.left || 0);
      const maxX = Math.max(minX, w - 46 - (insets.right || 0));
      const minY = 14 + (insets.top || 0);
      const maxY = Math.max(minY, h - 54 - (insets.bottom || 0));
      return { minX, maxX, minY, maxY };
    }

    _applySavedPos() {
      const b = this._bounds();
      const left = clamp(b.minX + (b.maxX - b.minX) * (this.pos.ratioX ?? 1), b.minX, b.maxX);
      const top = clamp(b.minY + (b.maxY - b.minY) * (this.pos.ratioY ?? 0.36), b.minY, b.maxY);
      this.el.style.left = `${left}px`;
      this.el.style.top = `${top}px`;
    }

    _scheduleIdle() {
      this.clearTimeoutFn(this.idleTimer);
      this.idleTimer = this.setTimeoutFn(() => {
        if (this.state === 1 || this.state === 3) {
          this.state = 0;
          this.el.classList.add('idle');
          this.el.classList.remove('active', 'snapping');
        }
      }, 2000);
    }

    _wake() {
      this.clearTimeoutFn(this.idleTimer);
      this.clearTimeoutFn(this.snapTimer);
      this.state = 1;
      this.el.classList.remove('idle', 'snapping');
      this.el.classList.add('active');
    }

    _addListener(target, type, fn, opts) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, fn, opts);
      this._cleanups.push(() => {
        if (typeof target.removeEventListener === 'function') {
          target.removeEventListener(type, fn, opts);
        }
      });
    }

    _cancelGesture() {
      if (this.activeTouchId === null && !this.mouseActive && !this.downTime && !this.dragging) {
        return;
      }
      this.activeTouchId = null;
      this.mouseActive = false;
      this.downTime = 0;
      this.dragging = false;
      this._snapToNearestEdge();
    }

    _bind() {
      const onDown = (cx, cy, ev) => {
        if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
        this._wake();
        this.startX = cx;
        this.startY = cy;
        this.origLeft = parseFloat(this.el.style.left) || 0;
        this.origTop = parseFloat(this.el.style.top) || 0;
        this.downTime = this.now();
        this.dragging = false;
      };

      const onMove = (cx, cy, ev) => {
        if (!this.downTime) return;
        const dx = cx - this.startX;
        const dy = cy - this.startY;
        if (!this.dragging && Math.hypot(dx, dy) > 14) {
          this.dragging = true;
          this.state = 2;
        }
        if (this.dragging) {
          if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
          const b = this._bounds();
          this.el.style.left = `${clamp(this.origLeft + dx, b.minX, b.maxX)}px`;
          this.el.style.top = `${clamp(this.origTop + dy, b.minY, b.maxY)}px`;
        }
      };

      const onUp = () => {
        if (!this.downTime) return;
        const elapsed = this.now() - this.downTime;
        const wasDragging = this.dragging;
        this.downTime = 0;
        this.dragging = false;
        if (!wasDragging && elapsed < 450) {
          this._scheduleIdle();
          this.onTap && this.onTap();
          return;
        }
        this._snapToNearestEdge();
      };

      const onTouchStart = (e) => {
        this._lastTouchTs = this.now();
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        // 已有活跃触点按住悬浮球时忽略后续多指按下，避免打断当前拖动/点击
        if (this.activeTouchId !== null) return;
        const list = (e.changedTouches && e.changedTouches.length > 0)
          ? e.changedTouches
          : ((e.targetTouches && e.targetTouches.length > 0) ? e.targetTouches : e.touches);
        const touch = list && list[0];
        if (!touch || touch.identifier === undefined || touch.identifier === null) return;
        this.activeTouchId = touch.identifier;
        this.mouseActive = false;
        onDown(touch.clientX, touch.clientY, e);
      };

      const onTouchMove = (e) => {
        if (this.activeTouchId === null || !this.downTime) return;
        const touch = findTouchById(e.changedTouches, this.activeTouchId);
        if (!touch) return;
        this._lastTouchTs = this.now();
        onMove(touch.clientX, touch.clientY, e);
      };

      const onTouchEnd = (e) => {
        if (this.activeTouchId === null || !this.downTime) return;
        const touch = findTouchById(e.changedTouches, this.activeTouchId);
        if (!touch) return;
        this._lastTouchTs = this.now();
        if (typeof e.preventDefault === 'function') e.preventDefault();
        this.activeTouchId = null;
        onUp();
      };

      const onTouchCancel = (e) => {
        if (this.activeTouchId === null && !this.downTime && !this.dragging) return;
        const hasChanged = e && e.changedTouches && e.changedTouches.length > 0;
        if (hasChanged) {
          const canceledActive = findTouchById(e.changedTouches, this.activeTouchId);
          const stillAlive = e.touches ? findTouchById(e.touches, this.activeTouchId) : null;
          if (!canceledActive && stillAlive) {
            return;
          }
        }
        this._lastTouchTs = this.now();
        this._cancelGesture();
      };

      const onMouseDown = (e) => {
        if (this.now() - this._lastTouchTs < 650 || this.activeTouchId !== null) return;
        this.mouseActive = true;
        onDown(e.clientX, e.clientY, e);
      };
      const onMouseMove = (e) => {
        if (this.now() - this._lastTouchTs < 650 || !this.mouseActive) return;
        if (this.downTime) onMove(e.clientX, e.clientY, e);
      };
      const onMouseUp = () => {
        if (this.now() - this._lastTouchTs < 650 || !this.mouseActive) return;
        this.mouseActive = false;
        if (this.downTime) onUp();
      };
      const onBlur = () => {
        if (this.activeTouchId !== null || this.mouseActive || this.downTime || this.dragging) {
          this._cancelGesture();
        }
      };
      const onResize = () => this._applySavedPos();

      this._addListener(this.el, 'touchstart', onTouchStart, { passive: false });
      this._addListener(this.el, 'touchcancel', onTouchCancel, { passive: false });
      this._addListener(this.win, 'touchmove', onTouchMove, { passive: false });
      this._addListener(this.win, 'touchend', onTouchEnd, { passive: false });
      this._addListener(this.win, 'touchcancel', onTouchCancel, { passive: false });

      this._addListener(this.el, 'mousedown', onMouseDown);
      this._addListener(this.win, 'mousemove', onMouseMove);
      this._addListener(this.win, 'mouseup', onMouseUp);
      this._addListener(this.win, 'blur', onBlur);
      this._addListener(this.win, 'resize', onResize);
    }

    _snapToNearestEdge() {
      const b = this._bounds();
      const curX = clamp(parseFloat(this.el.style.left) || b.maxX, b.minX, b.maxX);
      const curY = clamp(parseFloat(this.el.style.top) || b.minY, b.minY, b.maxY);
      const dists = [
        { edge: 1, d: curX - b.minX, x: b.minX, y: curY },
        { edge: 2, d: curY - b.minY, x: curX, y: b.minY },
        { edge: 3, d: b.maxX - curX, x: b.maxX, y: curY },
        { edge: 4, d: b.maxY - curY, x: curX, y: b.maxY },
      ];
      dists.sort((a, z) => a.d - z.d);
      const best = dists[0];
      this.state = 3;
      this.el.classList.add('snapping');
      this.el.style.left = `${best.x}px`;
      this.el.style.top = `${best.y}px`;
      const rx = (best.x - b.minX) / Math.max(1, b.maxX - b.minX);
      const ry = (best.y - b.minY) / Math.max(1, b.maxY - b.minY);
      this._savePos(best.edge, rx, ry);
      this.clearTimeoutFn(this.snapTimer);
      this.snapTimer = this.setTimeoutFn(() => this._scheduleIdle(), 410);
    }

    destroy() {
      this.clearTimeoutFn(this.idleTimer);
      this.clearTimeoutFn(this.snapTimer);
      while (this._cleanups.length > 0) {
        const fn = this._cleanups.pop();
        try { fn(); } catch (e) {}
      }
      this.activeTouchId = null;
      this.mouseActive = false;
      this.downTime = 0;
      this.dragging = false;
    }
  }

  class StreamTouchEngine {
    constructor(opts) {
      this.stage = opts.stage;
      this.transformEl = opts.transformEl;
      this.canvasEl = opts.canvasEl;
      this.videoEl = opts.videoEl;
      this.cursorEl = opts.cursorEl;
      this.rippleLayer = opts.rippleLayer;
      this.send = opts.send;
      this.onZoomChange = opts.onZoomChange;
      this.onThreeFingerSwipe = opts.onThreeFingerSwipe;

      this.mode = 'pointer_mode';
      this.forceCursorVisible = false;
      this.touchTempCursor = false;
      this.sensitivity = 1.45;
      this.scale = 1.0;
      this.panX = 0;
      this.panY = 0;
      this.keyboardShiftY = 0;
      this.keyboardBottomInset = 0;

      // Remote desktop native pixels
      this.origW = 2560;
      this.origH = 1440;

      this.cursorX = window.innerWidth / 2;
      this.cursorY = window.innerHeight / 2;

      this.touches = new Map();
      this.gesture = 'IDLE';
      this.downTime = 0;
      this.downPos = { x: 0, y: 0 };
      this.lastPos = { x: 0, y: 0 };
      this.longPressTimer = null;
      this.lastTapTime = 0;
      this.lastTouchTapTime = 0;
      this.lastTouchTapPos = { x: 0, y: 0 };
      this.dragActive = false;
      this.twoFingerStartDist = 0;
      this.twoFingerStartScale = 1.0;
      this.twoFingerLastMid = null;
      this.twoFingerMoved = false;
      this.threeFingerStartY = 0;
      this.threeFingerTriggered = false;

      this._bindStageEvents();
      this._updateCursorDOM();
    }

    setRemoteDimensions(w, h) {
      if (w > 0 && h > 0) {
        this.origW = w;
        this.origH = h;
      }
    }

    setMode(mode) {
      this.mode = mode;
      this.touchTempCursor = false;
      this.refreshCursorVisibility();
    }

    setVirtualMouseExpanded(expanded) {
      this.forceCursorVisible = !!expanded;
      this.refreshCursorVisibility();
    }

    refreshCursorVisibility() {
      const show = (this.mode === 'pointer_mode' || this.forceCursorVisible || (this.mode === 'touch_mode' && this.touchTempCursor)) && this.mode !== 'view_only';
      this.cursorEl.classList.toggle('hidden', !show);
      if (show) {
        this._clampCursor();
      }
    }

    setKeyboardInset(px, focusNy) {
      this.keyboardBottomInset = Math.max(0, px || 0);
      if (this.keyboardBottomInset > 0) {
        const vr = this._activeMediaRect();
        const ny = clamp(typeof focusNy === 'number' ? focusNy : 0.65, 0.05, 0.95);
        const focusY = vr.top - this.keyboardShiftY + ny * vr.height;
        const safeBottom = window.innerHeight - this.keyboardBottomInset - 28;
        this.keyboardShiftY = focusY > safeBottom ? Math.max(safeBottom - focusY, -window.innerHeight * 0.65) : 0;
      } else {
        this.keyboardShiftY = 0;
      }
      this._applyTransform();
      this._clampCursor();
    }

    resetZoom() {
      this.scale = 1.0;
      this.panX = 0;
      this.panY = 0;
      this._applyTransform();
    }

    _applyTransform() {
      this.transformEl.style.transform = `translate3d(${this.panX}px, ${this.panY + this.keyboardShiftY}px, 0) scale(${this.scale})`;
      this.onZoomChange && this.onZoomChange(this.scale);
    }

    _activeMediaRect() {
      const fallbackEl = document.getElementById('fallback-stream-img');
      let el = this.stage;
      let vw = this.origW || 2560;
      let vh = this.origH || 1440;
      if (this.canvasEl && !this.canvasEl.classList.contains('hidden') && this.canvasEl.width > 0) {
        el = this.canvasEl;
      } else if (fallbackEl && fallbackEl.style.display !== 'none' && fallbackEl.naturalWidth > 0) {
        el = fallbackEl;
        vw = fallbackEl.naturalWidth;
        vh = fallbackEl.naturalHeight;
      } else if (this.videoEl && !this.videoEl.classList.contains('hidden') && this.videoEl.videoWidth > 0) {
        el = this.videoEl;
        vw = this.videoEl.videoWidth;
        vh = this.videoEl.videoHeight;
      }
      const rect = el.getBoundingClientRect();
      const boxW = rect.width || window.innerWidth;
      const boxH = rect.height || window.innerHeight;
      const ratioV = vw / Math.max(1, vh);
      const ratioB = boxW / Math.max(1, boxH);
      let drawW = boxW;
      let drawH = boxH;
      let offX = 0;
      let offY = 0;
      if (ratioB > ratioV) {
        drawW = boxH * ratioV;
        offX = (boxW - drawW) / 2;
      } else {
        drawH = boxW / ratioV;
        offY = (boxH - drawH) / 2;
      }
      return { left: rect.left + offX, top: rect.top + offY, width: drawW, height: drawH, vw, vh };
    }

    _isInMediaRect(cx, cy, pad = 14) {
      const vr = this._activeMediaRect();
      return cx >= vr.left - pad && cx <= vr.left + vr.width + pad
        && cy >= vr.top - pad && cy <= vr.top + vr.height + pad;
    }

    _clientToNorm(cx, cy) {
      const vr = this._activeMediaRect();
      const nx = clamp((cx - vr.left) / Math.max(1, vr.width), 0, 1);
      const ny = clamp((cy - vr.top) / Math.max(1, vr.height), 0, 1);
      return { nx, ny, vr };
    }

    getCursorNorm() {
      return this._clientToNorm(this.cursorX, this.cursorY);
    }

    moveCursorByDelta(dx, dy) {
      const mag = Math.hypot(dx, dy);
      const accel = 1.0 + clamp(mag / 22.0, 0, 1) * 0.65;
      this.cursorX += dx * this.sensitivity * accel;
      this.cursorY += dy * this.sensitivity * accel;
      this._clampCursor();
      this._sendCursorAbs('move_abs', 'left');
    }

    clickAtCursor(evName = 'click_abs', btn = 'left') {
      const { nx, ny } = this._clientToNorm(this.cursorX, this.cursorY);
      this.send({ t: 'mouse_abs', ev: evName, nx, ny, btn });
      if (evName === 'click_abs' || evName === 'dblclick_abs' || evName === 'rightclick_abs') {
        this._spawnRipple(this.cursorX, this.cursorY, btn === 'right');
      }
    }

    _clampCursor() {
      const vr = this._activeMediaRect();
      const margin = 4;
      const minX = Math.max(margin, vr.left);
      const maxX = Math.min(Math.max(minX, window.innerWidth - margin), Math.max(minX, vr.left + vr.width));
      const minY = Math.max(margin, vr.top);
      const bottomLimit = window.innerHeight - margin - this.keyboardBottomInset;
      const maxY = Math.min(Math.max(minY, bottomLimit), Math.max(minY, vr.top + vr.height));

      const prevX = this.cursorX;
      const prevY = this.cursorY;
      this.cursorX = clamp(this.cursorX, minX, maxX);
      this.cursorY = clamp(this.cursorY, minY, maxY);

      if (this.scale > 1.05) {
        const overflowLeft = Math.max(0, (minX + 6) - prevX);
        const overflowRight = Math.max(0, prevX - (maxX - 6));
        const overflowTop = Math.max(0, (minY + 6) - prevY);
        const overflowBottom = Math.max(0, prevY - (maxY - 6));
        const maxPanX = (window.innerWidth * (this.scale - 1)) / 2;
        const maxPanY = (window.innerHeight * (this.scale - 1)) / 2;
        if (overflowLeft > 0) this.panX = clamp(this.panX + overflowLeft * 1.8, -maxPanX, maxPanX);
        if (overflowRight > 0) this.panX = clamp(this.panX - overflowRight * 1.8, -maxPanX, maxPanX);
        if (overflowTop > 0) this.panY = clamp(this.panY + overflowTop * 1.8, -maxPanY, maxPanY);
        if (overflowBottom > 0) this.panY = clamp(this.panY - overflowBottom * 1.8, -maxPanY, maxPanY);
        if (overflowLeft || overflowRight || overflowTop || overflowBottom) {
          this._applyTransform();
        }
      }
      this._updateCursorDOM();
    }

    _updateCursorDOM() {
      this.cursorEl.style.transform = `translate3d(${this.cursorX}px, ${this.cursorY}px, 0)`;
    }

    _spawnRipple(cx, cy, isRight = false) {
      const dot = document.createElement('div');
      dot.className = 'gesture-ripple' + (isRight ? ' right' : '');
      dot.style.left = `${cx}px`;
      dot.style.top = `${cy}px`;
      this.rippleLayer.appendChild(dot);
      setTimeout(() => dot.remove(), 400);
    }

    _sendCursorAbs(ev, btn = 'left') {
      const { nx, ny } = this._clientToNorm(this.cursorX, this.cursorY);
      this.send({ t: 'mouse_abs', ev, nx, ny, btn });
    }

    _bindStageEvents() {
      const st = this.stage;
      st.addEventListener('contextmenu', (e) => e.preventDefault());

      st.addEventListener('touchstart', (e) => {
        if (this.mode === 'view_only') {
          for (const t of e.changedTouches) this.touches.set(t.identifier, { x: t.clientX, y: t.clientY });
          if (this.touches.size === 2) this._beginTwoFinger();
          return;
        }
        for (const t of e.changedTouches) {
          this.touches.set(t.identifier, { x: t.clientX, y: t.clientY });
        }

        const count = this.touches.size;
        if (count === 1) {
          const pt = Array.from(this.touches.values())[0];
          this.gesture = 'PENDING';
          this.downTime = performance.now();
          this.downPos = { x: pt.x, y: pt.y };
          this.lastPos = { x: pt.x, y: pt.y };
          this.dragActive = false;

          clearTimeout(this.longPressTimer);
          if (this.mode === 'pointer_mode' || this.mode === 'mode_vk') {
            const isDoubleTapHold = (this.downTime - this.lastTapTime) < 280;
            if (isDoubleTapHold) {
              this.dragActive = true;
              this.gesture = 'DRAG';
              this._sendCursorAbs('down_abs', 'left');
            } else {
              this.longPressTimer = setTimeout(() => {
                if (this.gesture === 'PENDING') {
                  this.dragActive = true;
                  this.gesture = 'DRAG';
                  this._sendCursorAbs('down_abs', 'left');
                }
              }, 380);
            }
          } else if (this.mode === 'touch_mode') {
            if (this._isInMediaRect(pt.x, pt.y)) {
              this.longPressTimer = setTimeout(() => {
                if (this.gesture === 'PENDING') {
                  const { nx, ny } = this._clientToNorm(this.downPos.x, this.downPos.y);
                  this.cursorX = this.downPos.x;
                  this.cursorY = this.downPos.y;
                  this._updateCursorDOM();
                  this.send({ t: 'mouse_abs', ev: 'rightclick_abs', nx, ny, btn: 'right' });
                  this._spawnRipple(this.downPos.x, this.downPos.y, true);
                  this.gesture = 'IDLE';
                }
              }, 400);
            }
          }
        } else if (count === 2) {
          clearTimeout(this.longPressTimer);
          this._beginTwoFinger();
        } else if (count >= 3) {
          clearTimeout(this.longPressTimer);
          this.gesture = 'THREE_FINGER';
          const pts = Array.from(this.touches.values());
          this.threeFingerStartY = pts.reduce((s, p) => s + p.y, 0) / pts.length;
          this.threeFingerTriggered = false;
        }
      }, { passive: false });

      st.addEventListener('touchmove', (e) => {
        e.preventDefault();
        for (const t of e.changedTouches) {
          if (this.touches.has(t.identifier)) {
            this.touches.set(t.identifier, { x: t.clientX, y: t.clientY });
          }
        }

        const pts = Array.from(this.touches.values());
        if (pts.length === 1 && this.mode !== 'view_only') {
          const pt = pts[0];
          const dx = pt.x - this.lastPos.x;
          const dy = pt.y - this.lastPos.y;
          this.lastPos = { x: pt.x, y: pt.y };

          const totalDist = Math.hypot(pt.x - this.downPos.x, pt.y - this.downPos.y);
          if (this.mode === 'pointer_mode' || this.mode === 'mode_vk') {
            if (this.gesture === 'PENDING' && totalDist > 7) {
              clearTimeout(this.longPressTimer);
              this.gesture = 'PAN';
            }
            if (this.gesture === 'PAN' || this.gesture === 'DRAG' || (this.gesture === 'PENDING' && totalDist > 1.5)) {
              this.moveCursorByDelta(dx, dy);
            }
          } else if (this.mode === 'touch_mode') {
            if (this.gesture === 'PENDING' && totalDist > 10) {
              clearTimeout(this.longPressTimer);
              this.gesture = 'PAN';
              if (this.scale <= 1.05 && !this.touchTempCursor) {
                this.touchTempCursor = true;
                this.refreshCursorVisibility();
              }
            }
            if (this.gesture === 'PAN') {
              if (this.scale > 1.05) {
                const maxPanX = (window.innerWidth * (this.scale - 1)) / 2;
                const maxPanY = (window.innerHeight * (this.scale - 1)) / 2;
                this.panX = clamp(this.panX + dx, -maxPanX, maxPanX);
                this.panY = clamp(this.panY + dy, -maxPanY, maxPanY);
                this._applyTransform();
                this._clampCursor();
              } else {
                this.moveCursorByDelta(dx, dy);
              }
            } else if (this.gesture === 'DRAG') {
              const { nx, ny } = this._clientToNorm(pt.x, pt.y);
              this.cursorX = pt.x;
              this.cursorY = pt.y;
              this._updateCursorDOM();
              this.send({ t: 'mouse_abs', ev: 'move_abs', nx, ny });
            }
          }
        } else if (pts.length === 2) {
          this._moveTwoFinger(pts);
        } else if (pts.length >= 3 && this.gesture === 'THREE_FINGER' && !this.threeFingerTriggered) {
          const avgY = pts.reduce((s, p) => s + p.y, 0) / pts.length;
          if (Math.abs(avgY - this.threeFingerStartY) > 48) {
            this.threeFingerTriggered = true;
            this.onThreeFingerSwipe && this.onThreeFingerSwipe(avgY < this.threeFingerStartY ? 'up' : 'down');
          }
        }
      }, { passive: false });

      const onEnd = (e, isCancel = false) => {
        for (const t of e.changedTouches) this.touches.delete(t.identifier);
        if (isCancel && (!e.touches || e.touches.length === 0)) {
          this.touches.clear();
        }
        clearTimeout(this.longPressTimer);

        if (this.touches.size === 0) {
          if (this.dragActive) {
            const { nx, ny } = this.mode === 'touch_mode'
              ? this._clientToNorm(this.lastPos.x, this.lastPos.y)
              : this._clientToNorm(this.cursorX, this.cursorY);
            this.send({ t: 'mouse_abs', ev: 'up_abs', nx, ny, btn: 'left' });
            this.dragActive = false;
          } else if (!isCancel && this.gesture === 'PENDING' && this.mode !== 'view_only') {
            const now = performance.now();
            if (this.mode === 'pointer_mode' || this.mode === 'mode_vk') {
              this._sendCursorAbs('click_abs', 'left');
              this.lastTapTime = now;
            } else if (this.mode === 'touch_mode' && this._isInMediaRect(this.downPos.x, this.downPos.y)) {
              const vr = this._activeMediaRect();
              this.cursorX = clamp(this.downPos.x, vr.left, vr.left + vr.width);
              this.cursorY = clamp(this.downPos.y, vr.top, vr.top + vr.height);
              this._updateCursorDOM();
              const isDbl = (now - this.lastTouchTapTime) < 320
                && Math.hypot(this.downPos.x - this.lastTouchTapPos.x, this.downPos.y - this.lastTouchTapPos.y) < 28;
              const { nx, ny } = this._clientToNorm(this.downPos.x, this.downPos.y);
              if (isDbl) {
                this.lastTouchTapTime = 0;
                this.send({ t: 'mouse_abs', ev: 'dblclick_abs', nx, ny, btn: 'left' });
              } else {
                this.lastTouchTapTime = now;
                this.lastTouchTapPos = { x: this.downPos.x, y: this.downPos.y };
                this.send({ t: 'mouse_abs', ev: 'click_abs', nx, ny, btn: 'left' });
              }
              this._spawnRipple(this.downPos.x, this.downPos.y, false);
            }
          } else if (!isCancel && this.gesture === 'TWO_FINGER' && !this.twoFingerMoved && this.mode !== 'view_only') {
            if (this.mode === 'pointer_mode') {
              this._sendCursorAbs('rightclick_abs', 'right');
            } else if (this.twoFingerLastMid) {
              const { nx, ny } = this._clientToNorm(this.twoFingerLastMid.x, this.twoFingerLastMid.y);
              this.send({ t: 'mouse_abs', ev: 'rightclick_abs', nx, ny, btn: 'right' });
              this._spawnRipple(this.twoFingerLastMid.x, this.twoFingerLastMid.y, true);
            }
          }
          this.gesture = 'IDLE';
        }
      };

      st.addEventListener('touchend', (e) => onEnd(e, false));
      st.addEventListener('touchcancel', (e) => onEnd(e, true));

      // Mouse support for desktop & embedded browser testing (guarded against synthesized touch clicks)
      this._lastStageTouchTs = 0;
      const origTouchStart = st.ontouchstart;
      st.addEventListener('touchstart', () => { this._lastStageTouchTs = performance.now(); }, { capture: true, passive: true });
      st.addEventListener('touchend', () => { this._lastStageTouchTs = performance.now(); }, { capture: true, passive: true });
      let mouseDown = false;
      let mouseBtn = 0;
      let mouseDrag = false;
      st.addEventListener('mousedown', (e) => {
        if (performance.now() - this._lastStageTouchTs < 650 || this.mode === 'view_only') return;
        mouseDown = true;
        mouseBtn = e.button;
        mouseDrag = false;
        this.downPos = { x: e.clientX, y: e.clientY };
        this.lastPos = { x: e.clientX, y: e.clientY };
        this.gesture = 'PENDING';
      });
      st.addEventListener('mousemove', (e) => {
        if (performance.now() - this._lastStageTouchTs < 650 || !mouseDown || this.mode === 'view_only') return;
        const dx = e.clientX - this.lastPos.x;
        const dy = e.clientY - this.lastPos.y;
        this.lastPos = { x: e.clientX, y: e.clientY };
        if (!mouseDrag && Math.hypot(e.clientX - this.downPos.x, e.clientY - this.downPos.y) > 5) {
          mouseDrag = true;
          this.gesture = 'DRAG';
          if (this.mode === 'touch_mode') {
            const { nx, ny } = this._clientToNorm(this.downPos.x, this.downPos.y);
            this.send({ t: 'mouse_abs', ev: 'down_abs', nx, ny, btn: 'left' });
          }
        }
        if (mouseDrag) {
          if (this.mode === 'pointer_mode') {
            this.moveCursorByDelta(dx, dy);
          } else {
            const { nx, ny } = this._clientToNorm(e.clientX, e.clientY);
            this.cursorX = e.clientX;
            this.cursorY = e.clientY;
            this._updateCursorDOM();
            this.send({ t: 'mouse_abs', ev: 'move_abs', nx, ny });
          }
        }
      });
      st.addEventListener('mouseup', (e) => {
        if (performance.now() - this._lastStageTouchTs < 650 || !mouseDown) return;
        mouseDown = false;
        if (mouseDrag) {
          const { nx, ny } = this.mode === 'touch_mode'
            ? this._clientToNorm(e.clientX, e.clientY)
            : this._clientToNorm(this.cursorX, this.cursorY);
          if (this.mode === 'touch_mode') {
            this.send({ t: 'mouse_abs', ev: 'up_abs', nx, ny, btn: 'left' });
          }
          mouseDrag = false;
        } else if (this.gesture === 'PENDING' && this.mode !== 'view_only') {
          const evName = mouseBtn === 2 ? 'rightclick_abs' : 'click_abs';
          const btnName = mouseBtn === 2 ? 'right' : 'left';
          if (this.mode === 'pointer_mode') {
            this._sendCursorAbs(evName, btnName);
          } else if (this._isInMediaRect(e.clientX, e.clientY)) {
            const vr = this._activeMediaRect();
            this.cursorX = clamp(e.clientX, vr.left, vr.left + vr.width);
            this.cursorY = clamp(e.clientY, vr.top, vr.top + vr.height);
            this._updateCursorDOM();
            const { nx, ny } = this._clientToNorm(e.clientX, e.clientY);
            this.send({ t: 'mouse_abs', ev: evName, nx, ny, btn: btnName });
            this._spawnRipple(e.clientX, e.clientY, mouseBtn === 2);
          }
        }
        this.gesture = 'IDLE';
      });
      st.addEventListener('wheel', (e) => {
        if (this.mode === 'view_only') return;
        this.send({ t: 'wheel', dy: Math.round(-e.deltaY * 1.2), dx: Math.round(e.deltaX) });
      }, { passive: true });
    }

    _beginTwoFinger() {
      const pts = Array.from(this.touches.values());
      if (pts.length < 2) return;
      this.gesture = 'TWO_FINGER';
      this.twoFingerStartDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      this.twoFingerStartScale = this.scale;
      this.twoFingerLastMid = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      this.twoFingerMoved = false;
    }

    _moveTwoFinger(pts) {
      const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      const mid = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      const distDelta = Math.abs(dist - this.twoFingerStartDist);
      const midDx = mid.x - this.twoFingerLastMid.x;
      const midDy = mid.y - this.twoFingerLastMid.y;

      if (distDelta > 18 || Math.hypot(midDx, midDy) > 8) {
        this.twoFingerMoved = true;
      }

      if (this.gesture === 'TWO_FINGER' && distDelta > 26) {
        this.gesture = 'PINCH';
      } else if (this.gesture === 'TWO_FINGER' && Math.hypot(midDx, midDy) > 10) {
        this.gesture = 'SCROLL';
      }

      if (this.gesture === 'PINCH' && this.twoFingerStartDist > 10) {
        const nextScale = clamp(this.twoFingerStartScale * (dist / this.twoFingerStartDist), 0.5, 4.0);
        const maxPanX = Math.max(0, (window.innerWidth * (nextScale - 1)) / 2);
        const maxPanY = Math.max(0, (window.innerHeight * (nextScale - 1)) / 2);
        this.scale = nextScale;
        this.panX = clamp(this.panX + midDx, -maxPanX, maxPanX);
        this.panY = clamp(this.panY + midDy, -maxPanY, maxPanY);
        this._applyTransform();
      } else if (this.gesture === 'SCROLL' && this.mode !== 'view_only') {
        if (this.scale > 1.05) {
          const maxPanX = (window.innerWidth * (this.scale - 1)) / 2;
          const maxPanY = (window.innerHeight * (this.scale - 1)) / 2;
          this.panX = clamp(this.panX + midDx, -maxPanX, maxPanX);
          this.panY = clamp(this.panY + midDy, -maxPanY, maxPanY);
          this._applyTransform();
        } else {
          this.send({ t: 'wheel', dy: Math.round(midDy * 5.0), dx: Math.round(midDx * 3.0) });
        }
      }
      this.twoFingerLastMid = mid;
    }
  }

  return { FloatingBallController, StreamTouchEngine, clamp, findTouchById, readSafeAreaInsets };
});
