package com.yg.nnremote.ui;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.SparseArray;
import android.view.MotionEvent;
import android.view.VelocityTracker;
import android.view.ViewConfiguration;

/**
 * 触控手势引擎（指针模式 / 触控模式）。
 *
 * 关键行为：
 *  - 指针模式：单指零门槛 1:1 移动光标；轻点 = 左键单击；300ms 静止长按 = 左键按住拖拽；
 *    双指同时轻点 / 移动中另一指轻点 / 拖拽中另一指轻点 = 右键；双指同向滑动 = 滚轮；双指张合 = 缩放。
 *  - 触控模式：轻点 = 在该点左键单击（300ms 内近距离二次轻点吸附到上次坐标）；
 *    单指滑动 = 左键拖拽（画面放大或键盘弹出时改为平移画面）；300ms 长按 = 左键按住拖拽；
 *    按住一指 + 另一指轻点 = 右键。
 *  - 双击就是两次独立单击，不会额外发送 dblclick。
 *  - 第二指加入/离开不会冻结单指移动：按 pointerId 追踪，剩下的手指继续接管。
 */
public class NnGestureEngine {

    public interface Host {
        /** "pointer_mode" | "touch_mode" | "mode_vk" | "view_only" */
        String controlMode();
        boolean isKeyboardOpen();
        float viewScale();
        boolean pinchEnabled();
        boolean isPointInVideo(float x, float y);
        boolean isCursorInVideo();

        void stopFling();
        /** 指针模式：光标相对移动（原始 px，1:1）。 */
        void pointerMove(float dx, float dy);
        void pointerFling(float vx, float vy);
        /** 指针模式：在当前光标位置按下/抬起。 */
        void pointerButton(String btn, boolean down);
        /** 指针模式：在当前光标位置单击。 */
        void pointerClick(String btn);

        /** 触控模式：在屏幕坐标处按下/抬起。 */
        void touchButton(float x, float y, String btn, boolean down);
        void touchMoveTo(float x, float y);
        void touchClick(float x, float y, String btn);

        /** 滚轮：dx 为水平，dy 为垂直，单位与 Windows WHEEL_DELTA 相同（正 dy = 向上滚）。 */
        void wheel(int dx, int dy);
        void scaleBy(float factor, float focusX, float focusY);
        void panBy(float dx, float dy);
        /** 所有手指抬起：缩放回弹。 */
        void gestureEnd();
    }

    private static final long TAP_TIMEOUT = 300L;
    private static final long LONG_PRESS = 300L;
    private static final long DOUBLE_TAP = 300L;

    private enum State {
        IDLE, PENDING,
        POINTER_MOVE, POINTER_DRAG,
        TOUCH_MOVE, TOUCH_DRAG, TOUCH_PAN,
        TWO_PENDING, ZOOM, SCROLL,
        IGNORE
    }

    private static final class Ptr {
        float downX, downY, lastX, lastY;
        long downTime;
    }

    private final Host host;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final float touchSlop, tapSlop, dp, minFling;
    private final float shortSide;

    private State state = State.IDLE;
    private final SparseArray<Ptr> ptrs = new SparseArray<>();
    private int primaryId = -1;
    private VelocityTracker velocity;

    // 第二指轻点（右键）候选
    private int secId = -1;
    private long secDownTime;
    private float secDownX, secDownY;

    // 双指分类与缩放
    private float lastPinchDist = -1f, lastFocusX, lastFocusY;

    // 触控模式双击吸附
    private long lastTapTime;
    private float lastTapX, lastTapY;

    // 当前拖拽所在点（触控模式）
    private float dragX, dragY;

    private final Runnable longPressTask = this::onLongPress;

    public NnGestureEngine(Context ctx, Host host) {
        this.host = host;
        ViewConfiguration vc = ViewConfiguration.get(ctx);
        touchSlop = vc.getScaledTouchSlop();
        tapSlop = touchSlop / 2f;
        minFling = vc.getScaledMinimumFlingVelocity();
        dp = ctx.getResources().getDisplayMetrics().density;
        android.util.DisplayMetrics dm = ctx.getResources().getDisplayMetrics();
        shortSide = Math.min(dm.widthPixels, dm.heightPixels);
    }

    private boolean isTouchMode() {
        return "touch_mode".equals(host.controlMode());
    }

    private boolean isViewOnly() {
        return "view_only".equals(host.controlMode());
    }

    public boolean onTouchEvent(MotionEvent ev) {
        if (velocity == null) velocity = VelocityTracker.obtain();
        velocity.addMovement(ev);
        int action = ev.getActionMasked();
        switch (action) {
            case MotionEvent.ACTION_DOWN: onDown(ev); break;
            case MotionEvent.ACTION_POINTER_DOWN: onPointerDown(ev); break;
            case MotionEvent.ACTION_MOVE: onMove(ev); break;
            case MotionEvent.ACTION_POINTER_UP: onPointerUp(ev); break;
            case MotionEvent.ACTION_UP: onUp(ev); break;
            case MotionEvent.ACTION_CANCEL: onCancel(); break;
            default: break;
        }
        return true;
    }

    // ---------------------------------------------------------------- DOWN

    private void onDown(MotionEvent ev) {
        host.stopFling();
        handler.removeCallbacks(longPressTask);
        ptrs.clear();
        int idx = ev.getActionIndex();
        int id = ev.getPointerId(idx);
        Ptr p = new Ptr();
        p.downX = p.lastX = ev.getX(idx);
        p.downY = p.lastY = ev.getY(idx);
        p.downTime = ev.getEventTime();
        ptrs.put(id, p);
        primaryId = id;
        secId = -1;
        lastPinchDist = -1f;
        state = State.PENDING;
        if (!isViewOnly()) handler.postDelayed(longPressTask, LONG_PRESS);
    }

    private void onLongPress() {
        if (state != State.PENDING) return;
        Ptr p = ptrs.get(primaryId);
        if (p == null || ptrs.size() != 1) return;
        if (dist(p.lastX - p.downX, p.lastY - p.downY) > tapSlop) return;
        if (isTouchMode()) {
            if (!host.isPointInVideo(p.downX, p.downY)) return;
            state = State.TOUCH_DRAG;
            dragX = p.lastX;
            dragY = p.lastY;
            host.touchButton(dragX, dragY, "left", true);
        } else {
            state = State.POINTER_DRAG;
            host.pointerButton("left", true);
        }
    }

    private void onPointerDown(MotionEvent ev) {
        int idx = ev.getActionIndex();
        int id = ev.getPointerId(idx);
        Ptr p = new Ptr();
        p.downX = p.lastX = ev.getX(idx);
        p.downY = p.lastY = ev.getY(idx);
        p.downTime = ev.getEventTime();
        ptrs.put(id, p);

        if (ptrs.size() > 2) {
            // 三指及以上：不处理，进入忽略直到全部抬起
            endHeldButtons();
            state = State.IGNORE;
            return;
        }
        Ptr prim = ptrs.get(primaryId);
        switch (state) {
            case PENDING: {
                handler.removeCallbacks(longPressTask);
                state = State.TWO_PENDING;
                lastPinchDist = -1f;
                break;
            }
            case POINTER_MOVE:
            case POINTER_DRAG:
            case TOUCH_MOVE:
            case TOUCH_DRAG: {
                // 移动/拖拽中另一指轻点 = 右键候选
                secId = id;
                secDownTime = p.downTime;
                secDownX = p.downX;
                secDownY = p.downY;
                break;
            }
            case TOUCH_PAN:
            case ZOOM:
            case SCROLL:
            case IGNORE:
            default:
                break;
        }
        if (prim == null) primaryId = id;
    }

    // ---------------------------------------------------------------- MOVE

    private void onMove(MotionEvent ev) {
        // 计算每根手指本次的位移
        float pdx = 0f, pdy = 0f;
        boolean primaryMoved = false;
        float maxD = -1f, mdx = 0f, mdy = 0f;
        for (int i = 0; i < ev.getPointerCount(); i++) {
            int id = ev.getPointerId(i);
            Ptr p = ptrs.get(id);
            if (p == null) continue;
            float x = ev.getX(i), y = ev.getY(i);
            float dx = x - p.lastX, dy = y - p.lastY;
            p.lastX = x;
            p.lastY = y;
            if (id == primaryId) {
                pdx = dx;
                pdy = dy;
                primaryMoved = dx != 0f || dy != 0f;
            }
            float d = Math.abs(dx) + Math.abs(dy);
            if (d > maxD) {
                maxD = d;
                mdx = dx;
                mdy = dy;
            }
        }
        Ptr prim = ptrs.get(primaryId);
        if (prim == null) return;

        switch (state) {
            case PENDING: {
                float total = dist(prim.lastX - prim.downX, prim.lastY - prim.downY);
                if (isViewOnly()) {
                    if (total > touchSlop && host.viewScale() > 1.0f) state = State.TOUCH_PAN;
                    break;
                }
                if (isTouchMode()) {
                    if (total > touchSlop) {
                        handler.removeCallbacks(longPressTask);
                        if (host.viewScale() <= 1.0f && !host.isKeyboardOpen()) {
                            if (host.isPointInVideo(prim.downX, prim.downY)) {
                                state = State.TOUCH_MOVE;
                                dragX = prim.lastX;
                                dragY = prim.lastY;
                                host.touchButton(prim.downX, prim.downY, "left", true);
                                host.touchMoveTo(dragX, dragY);
                            } else {
                                state = State.IGNORE;
                            }
                        } else {
                            state = State.TOUCH_PAN;
                            host.panBy(prim.lastX - prim.downX, prim.lastY - prim.downY);
                        }
                    }
                } else {
                    // 指针模式：零门槛移动光标；超过 slop 后不再视为轻点
                    if (primaryMoved) host.pointerMove(pdx, pdy);
                    if (total > touchSlop) {
                        handler.removeCallbacks(longPressTask);
                        state = State.POINTER_MOVE;
                    }
                }
                break;
            }
            case POINTER_MOVE:
            case POINTER_DRAG:
                if (primaryMoved) host.pointerMove(pdx, pdy);
                break;
            case TOUCH_MOVE:
            case TOUCH_DRAG:
                if (primaryMoved) {
                    dragX = prim.lastX;
                    dragY = prim.lastY;
                    host.touchMoveTo(dragX, dragY);
                }
                break;
            case TOUCH_PAN:
                if (primaryMoved) host.panBy(pdx, pdy);
                break;
            case TWO_PENDING:
                classifyTwoFinger(ev);
                if (state == State.ZOOM) handleZoom(ev);
                else if (state == State.SCROLL) handleScroll(mdx, mdy);
                break;
            case ZOOM:
                handleZoom(ev);
                break;
            case SCROLL:
                handleScroll(mdx, mdy);
                break;
            default:
                break;
        }
    }

    private void classifyTwoFinger(MotionEvent ev) {
        if (ptrs.size() != 2) return;
        Ptr a = ptrs.valueAt(0), b = ptrs.valueAt(1);
        float ax = a.lastX - a.downX, ay = a.lastY - a.downY;
        float bx = b.lastX - b.downX, by = b.lastY - b.downY;
        float da = dist(ax, ay), db = dist(bx, by);
        long t = ev.getEventTime() - Math.max(a.downTime, b.downTime);
        if (da < touchSlop && db < touchSlop) return;          // 都没动：未定（可能是双指轻点）
        float still = 1f * dp;
        float lo = Math.min(da, db), hi = Math.max(da, db);
        if (lo < still && hi < shortSide / 5f && t < 500L) return; // 一指不动、另一指小幅移动：未定
        if (isViewOnly() && !host.pinchEnabled()) {
            state = State.IGNORE;
            return;
        }
        if (lo < still && hi >= 8f * dp) {
            state = host.pinchEnabled() ? State.ZOOM : State.SCROLL;
        } else {
            // 两指都有位移：夹角 > 60° 视为缩放，否则滚动
            double cos = (ax * bx + ay * by) / Math.max(1e-3, (double) da * db);
            boolean zoom = cos < 0.5; // 夹角 > 60°
            state = zoom && host.pinchEnabled() ? State.ZOOM : State.SCROLL;
        }
        if (isViewOnly() && state == State.SCROLL) state = State.ZOOM;
        lastPinchDist = -1f;
    }

    private void handleZoom(MotionEvent ev) {
        if (ptrs.size() < 2 || ev.getPointerCount() < 2) return;
        Ptr a = ptrs.valueAt(0), b = ptrs.valueAt(1);
        float d = dist(a.lastX - b.lastX, a.lastY - b.lastY);
        float fx = (a.lastX + b.lastX) / 2f, fy = (a.lastY + b.lastY) / 2f;
        if (lastPinchDist > 0f && d > 0f) {
            host.scaleBy(d / lastPinchDist, fx, fy);
            host.panBy(fx - lastFocusX, fy - lastFocusY);
        }
        lastPinchDist = d;
        lastFocusX = fx;
        lastFocusY = fy;
    }

    private void handleScroll(float dx, float dy) {
        if (isViewOnly()) return;
        if (Math.abs(dx) > Math.abs(dy)) {
            int v = wheelStep(dx);
            if (v != 0) host.wheel(-v, 0);
        } else {
            int v = wheelStep(dy);
            if (v != 0) host.wheel(0, v);
        }
    }

    /** 滚轮档位：|d|<20 → ceil(|d|)；<40 → ceil(2|d|)；否则 ceil(4|d|)；前两档上限 120。 */
    private static int wheelStep(float d) {
        float a = Math.abs(d);
        if (a < 0.01f) return 0;
        int v;
        if (a < 20f) v = Math.min(120, (int) Math.ceil(a));
        else if (a < 40f) v = Math.min(120, (int) Math.ceil(2f * a));
        else v = (int) Math.ceil(4f * a);
        return d < 0 ? -v : v;
    }

    // ---------------------------------------------------------------- UP

    private void onPointerUp(MotionEvent ev) {
        int idx = ev.getActionIndex();
        int id = ev.getPointerId(idx);
        Ptr p = ptrs.get(id);
        long now = ev.getEventTime();

        if (state == State.TWO_PENDING && p != null) {
            Ptr first = ptrs.get(primaryId);
            boolean still = true;
            for (int i = 0; i < ptrs.size(); i++) {
                Ptr q = ptrs.valueAt(i);
                if (dist(q.lastX - q.downX, q.lastY - q.downY) > touchSlop) still = false;
            }
            if (still && first != null && now - first.downTime < TAP_TIMEOUT && !isViewOnly()) {
                if (isTouchMode()) {
                    if (host.isPointInVideo(first.downX, first.downY)) host.touchClick(first.downX, first.downY, "right");
                } else {
                    host.pointerClick("right");
                }
            }
            state = State.IGNORE;
        } else if (id == secId && p != null) {
            boolean tap = now - secDownTime < TAP_TIMEOUT
                    && dist(p.lastX - secDownX, p.lastY - secDownY) <= touchSlop;
            if (tap) {
                if (state == State.POINTER_MOVE || state == State.POINTER_DRAG) {
                    host.pointerClick("right");
                } else if (state == State.TOUCH_MOVE || state == State.TOUCH_DRAG) {
                    host.touchClick(dragX, dragY, "right");
                }
            }
            secId = -1;
        }

        ptrs.remove(id);
        if (id == primaryId && ptrs.size() > 0) {
            primaryId = ptrs.keyAt(0);
            // 剩下的手指以当前位置为新起点，避免跳动
        }
        if (ptrs.size() == 1 && (state == State.ZOOM || state == State.SCROLL)) {
            // 第二指抬起后：指针模式下剩下的手指继续移动光标
            state = isTouchMode() || isViewOnly() ? State.IGNORE : State.POINTER_MOVE;
        }
        lastPinchDist = -1f;
    }

    private void onUp(MotionEvent ev) {
        handler.removeCallbacks(longPressTask);
        int idx = ev.getActionIndex();
        int id = ev.getPointerId(idx);
        Ptr p = ptrs.get(id);
        long now = ev.getEventTime();
        float x = ev.getX(idx), y = ev.getY(idx);

        switch (state) {
            case PENDING: {
                if (p == null || isViewOnly()) break;
                boolean tap = now - p.downTime < TAP_TIMEOUT
                        && dist(x - p.downX, y - p.downY) <= touchSlop;
                if (!tap) break;
                if (isTouchMode()) {
                    if (!host.isPointInVideo(x, y)) break;
                    float tx = x, ty = y;
                    if (now - lastTapTime < DOUBLE_TAP && dist(x - lastTapX, y - lastTapY) <= touchSlop) {
                        tx = lastTapX;
                        ty = lastTapY;
                    }
                    host.touchClick(tx, ty, "left");
                    lastTapTime = now;
                    lastTapX = tx;
                    lastTapY = ty;
                } else {
                    if (host.isCursorInVideo()) host.pointerClick("left");
                }
                break;
            }
            case POINTER_MOVE: {
                if (velocity != null) {
                    velocity.computeCurrentVelocity(1000);
                    float vx = velocity.getXVelocity(id), vy = velocity.getYVelocity(id);
                    if (Math.abs(vx) > minFling || Math.abs(vy) > minFling) host.pointerFling(vx, vy);
                }
                break;
            }
            case POINTER_DRAG:
                host.pointerButton("left", false);
                break;
            case TOUCH_MOVE:
            case TOUCH_DRAG:
                host.touchButton(dragX, dragY, "left", false);
                break;
            default:
                break;
        }
        reset();
        host.gestureEnd();
    }

    private void onCancel() {
        handler.removeCallbacks(longPressTask);
        endHeldButtons();
        reset();
        host.gestureEnd();
    }

    private void endHeldButtons() {
        if (state == State.POINTER_DRAG) host.pointerButton("left", false);
        else if (state == State.TOUCH_MOVE || state == State.TOUCH_DRAG) host.touchButton(dragX, dragY, "left", false);
    }

    private void reset() {
        state = State.IDLE;
        ptrs.clear();
        primaryId = -1;
        secId = -1;
        lastPinchDist = -1f;
        if (velocity != null) {
            velocity.recycle();
            velocity = null;
        }
    }

    /** 模式切换时调用，释放可能按住的按键。 */
    public void cancelAll() {
        onCancel();
    }

    private static float dist(float dx, float dy) {
        return (float) Math.hypot(dx, dy);
    }
}
