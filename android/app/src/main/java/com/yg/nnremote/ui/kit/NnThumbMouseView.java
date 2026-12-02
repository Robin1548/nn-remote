package com.yg.nnremote.ui.kit;

import android.annotation.SuppressLint;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.widget.FrameLayout;
import android.widget.ImageView;

import com.yg.nnremote.R;

/**
 * 触控模式下的虚拟鼠标面板。
 *
 * 收起：36dp 小球（默认贴左边缘、垂直居中），可拖动，轻点在原地展开面板。
 * 展开：面板左上角箭头即电脑光标。按面板任意处移动超过 slop 即拖动面板（同时按下的键保持按住 = 拖拽），
 *       箭头只能落在画面内；面板被边界挡住时把超出量推画面，按住不动时每 50ms 再推 10px。
 *       左/右/中键：按下即在箭头处按下，松手（含拖动后松手）抬起；按下期间箭头图标切换为对应键高亮。
 *       滚轮钮：按下后面板隐藏，原位上移 26dp 出现十字滚动盘，手指拖动小球——偏离中心比例 × 120 每 50ms 发一次滚轮
 *       （横向=水平滚动，纵向=垂直滚动）；松手小球回中，面板回到滚动盘位置。
 *       关闭：小球回到面板位置。展开时不移动光标，首次拖动才同步。
 */
public class NnThumbMouseView extends FrameLayout {

    public interface Host {
        /** 光标绝对位置（本视图坐标系 = 画面区坐标系）。 */
        void moveCursorTo(float x, float y);
        void button(String btn, boolean down, float x, float y);
        /** 滚轮：dx 正=向右，dy 正=向上（WHEEL_DELTA 单位）。 */
        void wheel(int dx, int dy);
        /** 平移画面（正 dx = 画面向右移）。 */
        void panBy(float dx, float dy);
        /** 当前画面内容矩形 {l, t, r, b}（本视图坐标系）。 */
        float[] contentRect();
        void onExpandedChanged(boolean expanded);
    }

    private static final long TICK_MS = 50L;
    private static final float EDGE_STEP_PX = 10f;
    private static final int WHEEL_UNIT = 120;

    private final float d;
    private final int slop;
    private final Handler ui = new Handler(Looper.getMainLooper());

    private final ImageView ball;
    private final FrameLayout panel;
    private final ImageView mouseIv, leftBtn, rightBtn, scrollBtn, middleBtn, bottomBtn, closeIv;
    private final FrameLayout roller;
    private final ImageView rollerBar, rollerBall;

    private Host host;
    private boolean expanded;
    private int edgeW, edgeH;

    // 箭头尖在 mouseIv 内的位置（drawable/co: M2.1,1.522）
    private final float tipX, tipY;

    public NnThumbMouseView(Context c) {
        super(c);
        d = Ui.dpf(c, 1);
        slop = ViewConfiguration.get(c).getScaledTouchSlop();
        setClipChildren(false);
        tipX = 2.1f * d;
        tipY = 1.5f * d;

        ball = new ImageView(c);
        ball.setImageResource(R.drawable.nn_ic_ho);
        int p = Ui.dp(c, 2);
        ball.setPadding(p, p, p, p);
        addView(ball, new LayoutParams(Ui.dp(c, 36), Ui.dp(c, 36)));

        // 面板 clickLayout：箭头 24 | 左键 55×70 | 右键 55×70 | 关闭 24；下半身 108 宽（上移 2dp）；滚轮钮 28×36（距顶 11）；中键其下 8dp
        panel = new FrameLayout(c);
        panel.setClipChildren(false);
        panel.setVisibility(GONE);
        addView(panel, new LayoutParams(Ui.dp(c, 156), Ui.dp(c, 119)));
        bottomBtn = img(panel, R.drawable.nn_ic_f7, 24, 68, 108, 51);
        mouseIv = img(panel, R.drawable.nn_ic_co, 0, 0, 24, 24);
        leftBtn = img(panel, R.drawable.nn_ic_oi, 24, 0, 55, 70);
        rightBtn = img(panel, R.drawable.nn_ic_pj, 24 + 108 - 55, 0, 55, 70);
        closeIv = img(panel, R.drawable.nn_ic_f4, 24 + 108, 0, 24, 24);
        scrollBtn = img(panel, R.drawable.nn_ic_jb, 24 + (108 - 28) / 2f, 11, 28, 36);
        middleBtn = img(panel, R.drawable.nn_ic_am, 24 + (108 - 28) / 2f, 11 + 36 + 8, 28, 28);

        // 滚动盘 ScrollBallRollerView：左右各 24dp 内边距，110dp 十字盘 + 30dp 小球
        roller = new FrameLayout(c);
        roller.setClipChildren(false);
        roller.setVisibility(GONE);
        addView(roller, new LayoutParams(Ui.dp(c, 110 + 48), Ui.dp(c, 110)));
        rollerBar = img(roller, R.drawable.nn_ic_oo, 24, 0, 110, 110);
        rollerBall = img(roller, R.drawable.nn_ic_fq, 24 + 40, 40, 30, 30);

        bindBall();
        bindPanel();
    }

    private ImageView img(FrameLayout parent, int res, float x, float y, float w, float h) {
        ImageView v = new ImageView(getContext());
        v.setImageResource(res);
        v.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LayoutParams lp = new LayoutParams(Math.round(w * d), Math.round(h * d));
        lp.leftMargin = Math.round(x * d);
        lp.topMargin = Math.round(y * d);
        parent.addView(v, lp);
        return v;
    }

    public void setHost(Host h) { this.host = h; }

    public boolean isExpanded() { return expanded; }

    /** 父容器（画面区）尺寸变化：只夹取，不重置位置。 */
    public void setBounds(int w, int h) {
        edgeW = w;
        edgeH = h;
        clampInto(ball);
        clampInto(panel);
    }

    /** 默认位置：小球贴左边缘、垂直居中。 */
    public void placeDefault(int w, int h, boolean portrait) {
        edgeW = w;
        edgeH = h;
        float bh = Ui.dpf(getContext(), 36);
        ball.setX(0f);
        ball.setY(Math.max(0f, (h - bh) / 2f));
        clampInto(ball);
        if (expanded) clampPanel();
    }

    public void setExpanded(boolean e) {
        if (expanded == e) return;
        expanded = e;
        stopEdgePush();
        stopWheel();
        if (e) {
            // 原地展开：面板左上角 = 小球左上角
            panel.setX(ball.getX());
            panel.setY(ball.getY());
            clampInto(panel);
            ball.setVisibility(GONE);
            roller.setVisibility(GONE);
            panel.setVisibility(VISIBLE);
        } else {
            releaseAllButtons();
            View from = roller.getVisibility() == VISIBLE ? roller : panel;
            ball.setX(from.getX());
            ball.setY(from.getY());
            clampInto(ball);
            panel.setVisibility(GONE);
            roller.setVisibility(GONE);
            ball.setVisibility(VISIBLE);
        }
        if (host != null) host.onExpandedChanged(e);
    }

    private float pointerX() { return panel.getX() + tipX; }
    private float pointerY() { return panel.getY() + tipY; }

    private static float clamp(float v, float lo, float hi) {
        return hi < lo ? lo : Math.max(lo, Math.min(hi, v));
    }

    /** 整个视图范围内夹取（小球、滚动盘用）。 */
    private void clampInto(View v) {
        if (edgeW <= 0 || edgeH <= 0) return;
        float w = v.getWidth() > 0 ? v.getWidth() : v.getLayoutParams().width;
        float h = v.getHeight() > 0 ? v.getHeight() : v.getLayoutParams().height;
        v.setX(clamp(v.getX(), 0f, edgeW - w));
        v.setY(clamp(v.getY(), 0f, edgeH - h));
    }

    private float panelW() { return panel.getWidth() > 0 ? panel.getWidth() : panel.getLayoutParams().width; }
    private float panelH() { return panel.getHeight() > 0 ? panel.getHeight() : panel.getLayoutParams().height; }

    /** 拖动范围：面板左上角 ∈ [max(0,画面左), min(画面右, 视图宽-面板宽)]，纵向同理。 */
    private float[] panelLimits() {
        float[] cr = host != null ? host.contentRect() : null;
        if (cr == null) cr = new float[]{0f, 0f, edgeW, edgeH};
        float minX = Math.max(0f, cr[0]);
        float minY = Math.max(0f, cr[1]);
        float maxX = Math.min(Math.min(cr[2], edgeW), edgeW - panelW());
        float maxY = Math.min(Math.min(cr[3], edgeH), edgeH - panelH());
        return new float[]{minX, minY, Math.max(minX, maxX), Math.max(minY, maxY)};
    }

    private void clampPanel() {
        if (edgeW <= 0 || edgeH <= 0) return;
        float[] lim = panelLimits();
        panel.setX(clamp(panel.getX(), lim[0], lim[2]));
        panel.setY(clamp(panel.getY(), lim[1], lim[3]));
    }

    // ================= 小球 =================

    @SuppressLint("ClickableViewAccessibility")
    private void bindBall() {
        final float[] s = new float[4];
        final boolean[] drag = new boolean[1];
        ball.setOnTouchListener((v, ev) -> {
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    s[0] = ev.getRawX(); s[1] = ev.getRawY();
                    s[2] = v.getX(); s[3] = v.getY();
                    drag[0] = false;
                    return true;
                case MotionEvent.ACTION_MOVE: {
                    float dx = ev.getRawX() - s[0], dy = ev.getRawY() - s[1];
                    if (!drag[0] && Math.hypot(dx, dy) > slop) drag[0] = true;
                    if (drag[0]) {
                        v.setX(s[2] + dx);
                        v.setY(s[3] + dy);
                        clampInto(v);
                    }
                    return true;
                }
                case MotionEvent.ACTION_UP:
                    if (!drag[0]) setExpanded(true);
                    return true;
                default:
                    return true;
            }
        });
    }

    // ================= 面板：按键 + 拖动 =================

    private boolean leftDown, rightDown, middleDown;
    private float downRawX, downRawY, panelStartX, panelStartY;
    private boolean dragging;
    /** 最近一次手指请求的箭头位置（未夹取）。 */
    private float reqX, reqY;
    private float lastOverX, lastOverY;
    private int touchingPointers;

    @SuppressLint("ClickableViewAccessibility")
    private void bindPanel() {
        closeIv.setOnClickListener(v -> setExpanded(false));
        OnTouchListener t = this::onPanelTouch;
        bottomBtn.setOnTouchListener(t);
        mouseIv.setOnTouchListener(t);
        leftBtn.setOnTouchListener(t);
        rightBtn.setOnTouchListener(t);
        middleBtn.setOnTouchListener(t);
        scrollBtn.setOnTouchListener(this::onScrollBtnTouch);
    }

    private boolean onPanelTouch(View v, MotionEvent ev) {
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                touchingPointers = 1;
                downRawX = ev.getRawX();
                downRawY = ev.getRawY();
                panelStartX = panel.getX();
                panelStartY = panel.getY();
                reqX = panelStartX;
                reqY = panelStartY;
                lastOverX = lastOverY = 0f;
                dragging = false;
                v.setPressed(true);
                if (v == leftBtn) {
                    leftDown = true;
                    mouseIv.setImageResource(R.drawable.nn_ic_em);
                    if (host != null) host.button("left", true, pointerX(), pointerY());
                } else if (v == rightBtn) {
                    rightDown = true;
                    mouseIv.setImageResource(R.drawable.nn_ic_d6);
                    if (host != null) host.button("right", true, pointerX(), pointerY());
                } else if (v == middleBtn) {
                    middleDown = true;
                    mouseIv.setImageResource(R.drawable.nn_ic_ku);
                    if (host != null) host.button("middle", true, pointerX(), pointerY());
                }
                return true;
            case MotionEvent.ACTION_MOVE: {
                float dx = ev.getRawX() - downRawX, dy = ev.getRawY() - downRawY;
                if (!dragging && Math.hypot(dx, dy) > slop) dragging = true;
                if (dragging) dragPanelTo(panelStartX + dx, panelStartY + dy);
                return true;
            }
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                touchingPointers = 0;
                v.setPressed(false);
                stopEdgePush();
                releaseAllButtons();
                return true;
            default:
                return true;
        }
    }

    private void releaseAllButtons() {
        boolean any = leftDown || rightDown || middleDown;
        if (leftDown) {
            leftDown = false;
            leftBtn.setPressed(false);
            if (host != null) host.button("left", false, pointerX(), pointerY());
        }
        if (rightDown) {
            rightDown = false;
            rightBtn.setPressed(false);
            if (host != null) host.button("right", false, pointerX(), pointerY());
        }
        if (middleDown) {
            middleDown = false;
            middleBtn.setPressed(false);
            if (host != null) host.button("middle", false, pointerX(), pointerY());
        }
        bottomBtn.setPressed(false);
        if (any) mouseIv.setImageResource(R.drawable.nn_ic_co);
    }

    /** 面板夹取，光标跟箭头，边界超出量推画面。 */
    private void dragPanelTo(float wantX, float wantY) {
        reqX = wantX;
        reqY = wantY;
        float[] lim = panelLimits();
        panel.setX(clamp(wantX, lim[0], lim[2]));
        panel.setY(clamp(wantY, lim[1], lim[3]));
        syncCursorToTarget();
        // 超出量（被边界挡住的手指位移）
        float overX = wantX < lim[0] ? wantX - lim[0] : (wantX > lim[2] ? wantX - lim[2] : 0f);
        float overY = wantY < lim[1] ? wantY - lim[1] : (wantY > lim[3] ? wantY - lim[3] : 0f);
        float incX = overX - lastOverX, incY = overY - lastOverY;
        lastOverX = overX;
        lastOverY = overY;
        // 超出部分的新增量直接推画面（画面朝手指反方向露出）
        if ((overX != 0f && Math.signum(incX) == Math.signum(overX)) || (overY != 0f && Math.signum(incY) == Math.signum(overY))) {
            pushContent(overX != 0f && Math.signum(incX) == Math.signum(overX) ? -incX : 0f,
                    overY != 0f && Math.signum(incY) == Math.signum(overY) ? -incY : 0f);
        }
        if (overX != 0f || overY != 0f) startEdgePush(-Math.signum(overX) * EDGE_STEP_PX, -Math.signum(overY) * EDGE_STEP_PX);
        else stopEdgePush();
    }

    /** 光标 = 请求位置（夹在画面内），面板被挡住时光标仍可继续走到画面边缘。 */
    private void syncCursorToTarget() {
        if (host == null) return;
        float[] cr = host.contentRect();
        float x = reqX + tipX, y = reqY + tipY;
        if (cr != null) {
            x = clamp(x, Math.max(0f, cr[0]), Math.min(edgeW, cr[2]) - 1f);
            y = clamp(y, Math.max(0f, cr[1]), Math.min(edgeH, cr[3]) - 1f);
        }
        host.moveCursorTo(x, y);
    }

    /** 推画面：只有画面在该方向确实超出视图时才推，推完重新同步光标。返回是否推动。 */
    private boolean pushContent(float dx, float dy) {
        if (host == null) return false;
        float[] cr = host.contentRect();
        if (cr == null) return false;
        float px = 0f, py = 0f;
        if (dx > 0f && cr[0] < 0f) px = Math.min(dx, -cr[0]);
        else if (dx < 0f && cr[2] > edgeW) px = Math.max(dx, edgeW - cr[2]);
        if (dy > 0f && cr[1] < 0f) py = Math.min(dy, -cr[1]);
        else if (dy < 0f && cr[3] > edgeH) py = Math.max(dy, edgeH - cr[3]);
        if (px == 0f && py == 0f) return false;
        host.panBy(px, py);
        clampPanel();
        syncCursorToTarget();
        return true;
    }

    private float edgeStepX, edgeStepY;
    private final Runnable edgeTick = new Runnable() {
        @Override public void run() {
            if (touchingPointers == 0 || !expanded) return;
            if (pushContent(edgeStepX, edgeStepY)) ui.postDelayed(this, TICK_MS);
        }
    };

    private void startEdgePush(float sx, float sy) {
        boolean changed = sx != edgeStepX || sy != edgeStepY;
        edgeStepX = sx;
        edgeStepY = sy;
        if (changed) {
            ui.removeCallbacks(edgeTick);
            ui.postDelayed(edgeTick, TICK_MS);
        }
    }

    private void stopEdgePush() {
        edgeStepX = edgeStepY = 0f;
        ui.removeCallbacks(edgeTick);
    }

    // ================= 滚轮钮 → 十字滚动盘 =================

    private float rateX, rateY;
    private float rollStartX, rollStartY;
    private boolean rollTracking;

    private final Runnable wheelTick = new Runnable() {
        @Override public void run() {
            if (host == null || (rateX == 0f && rateY == 0f)) return;
            int wx = Math.round(rateX * WHEEL_UNIT);
            int wy = Math.round(-rateY * WHEEL_UNIT);
            if (wx != 0) host.wheel(wx, 0);
            if (wy != 0) host.wheel(0, wy);
            ui.postDelayed(this, TICK_MS);
        }
    };

    private void setRates(float rx, float ry) {
        boolean wasIdle = rateX == 0f && rateY == 0f;
        rateX = rx;
        rateY = ry;
        if (rx == 0f && ry == 0f) {
            ui.removeCallbacks(wheelTick);
        } else if (wasIdle) {
            ui.removeCallbacks(wheelTick);
            ui.post(wheelTick);
        }
    }

    private void stopWheel() {
        rateX = rateY = 0f;
        rollTracking = false;
        ui.removeCallbacks(wheelTick);
        centerRollerBall();
    }

    private void centerRollerBall() {
        rollerBall.setTranslationX(0f);
        rollerBall.setTranslationY(0f);
    }

    private boolean onScrollBtnTouch(View v, MotionEvent ev) {
        float lift = 26f * d;
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN: {
                float rx = panel.getX(), ry = panel.getY() - lift;
                panel.setVisibility(GONE);
                roller.setX(rx);
                roller.setY(ry);
                roller.setVisibility(VISIBLE);
                clampInto(roller);
                centerRollerBall();
                forwardToRoller(ev);
                return true;
            }
            case MotionEvent.ACTION_MOVE:
                forwardToRoller(ev);
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL: {
                forwardToRoller(ev);
                roller.setVisibility(GONE);
                panel.setX(roller.getX());
                panel.setY(roller.getY() + lift);
                clampPanel();
                panel.setVisibility(VISIBLE);
                v.setPressed(false);
                return true;
            }
            default:
                return true;
        }
    }

    /** 十字滚动盘：横向/纵向二选一，小球只能沿十字轨道走，偏移比例即滚动速率。 */
    private void forwardToRoller(MotionEvent ev) {
        // 滚动盘可能刚显示还未布局：用位置推算
        float barLeft = roller.getX() + 24f * d, barTop = roller.getY();
        int[] me = new int[2];
        getLocationOnScreen(me);
        float x = ev.getRawX() - me[0] - barLeft;
        float y = ev.getRawY() - me[1] - barTop;
        float bar = 110f * d, b = 30f * d, band = 38f * d, f = 0.2f;
        float travel = bar - b;
        float center = travel / 2f;
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                rollStartX = x;
                rollStartY = y;
                rollTracking = true;
                return;
            case MotionEvent.ACTION_MOVE: {
                if (!rollTracking) return;
                float adx = Math.abs(x - rollStartX), ady = Math.abs(y - rollStartY);
                float ballX = center + rollerBall.getTranslationX();
                float ballY = center + rollerBall.getTranslationY();
                if (adx > ady) {
                    if (ballY + f * b > band && ballY + (1 - f) * b < bar - band) {
                        float nx = clamp(x - b / 2f, 0f, travel);
                        rollerBall.setTranslationX(nx - center);
                        rollerBall.setTranslationY(0f);
                        setRates(((nx + b / 2f) - bar / 2f) * 2f / travel, 0f);
                    }
                } else if (ady > adx) {
                    if (ballX + f * b > band && ballX + (1 - f) * b < bar - band) {
                        float ny = clamp(y - b / 2f, 0f, travel);
                        rollerBall.setTranslationY(ny - center);
                        rollerBall.setTranslationX(0f);
                        setRates(0f, ((ny + b / 2f) - bar / 2f) * 2f / travel);
                    }
                }
                return;
            }
            default:
                stopWheel();
        }
    }

    @Override
    protected void onDetachedFromWindow() {
        super.onDetachedFromWindow();
        ui.removeCallbacksAndMessages(null);
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        return false; // 空白处不拦截，交给下层手势层
    }
}
