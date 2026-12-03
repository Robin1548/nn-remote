package com.yg.nnremote.ui.kit;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.text.InputType;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import androidx.annotation.DrawableRes;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import com.yg.nnremote.R;

/**
 * UI Moments 静奢自定义底部抽屉 / 圆角模态卡片对话框：
 * - 彻底取代粗陋系统裸 AlertDialog；
 * - 支持浅色单色层（MainActivity）与深炭单色层（StreamActivity）无缝配对；
 * - 所有操作项与按钮触控热区 >= 46dp，带 nn_press_scale 弹簧反馈与 nn_ease 入场动效；
 * - 纯矢量图标、9% 发丝描边、等宽数字对齐。
 */
public final class NnSheetDialog {

    private NnSheetDialog() {}

    public static final class ActionItem {
        @DrawableRes public final int iconRes;
        public final String title;
        public final String subtitle;
        public final boolean destructive;
        public final boolean accent;
        public final Runnable onClick;

        public ActionItem(@DrawableRes int iconRes, String title, String subtitle,
                          boolean accent, boolean destructive, Runnable onClick) {
            this.iconRes = iconRes;
            this.title = title;
            this.subtitle = subtitle;
            this.accent = accent;
            this.destructive = destructive;
            this.onClick = onClick;
        }
    }

    public static Dialog showActionSheet(Context ctx, boolean dark, String title, String subtitle,
                                         ActionItem... items) {
        final Dialog dlg = createSheetDialog(ctx, dark, true);
        LinearLayout sheet = buildSheetShell(ctx, dark, title, subtitle);

        int lineCol = dark ? Ui.DARK_LINE : Ui.LIGHT_LINE;
        int rippleCol = dark ? 0x22FAFAFA : 0x1418181B;
        int titleCol = dark ? Ui.TEXT : Ui.LIGHT_TEXT;
        int subCol = dark ? Ui.TEXT_50 : Ui.LIGHT_TEXT_3;
        int rowBg = dark ? Ui.DARK_RAISED : Ui.LIGHT_SURFACE;

        LinearLayout listCard = new LinearLayout(ctx);
        listCard.setOrientation(LinearLayout.VERTICAL);
        listCard.setBackground(Ui.roundStroke(rowBg, lineCol, Math.max(1, Ui.dp(ctx, 0.75f)), Ui.dpf(ctx, 14)));
        LinearLayout.LayoutParams lclp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lclp.topMargin = Ui.dp(ctx, 14);
        listCard.setLayoutParams(lclp);

        for (int i = 0; i < items.length; i++) {
            ActionItem it = items[i];
            if (it == null) continue;
            if (listCard.getChildCount() > 0) {
                View div = new View(ctx);
                div.setBackgroundColor(lineCol);
                LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, Ui.dp(ctx, 0.75f)));
                dlp.leftMargin = Ui.dp(ctx, 48);
                dlp.rightMargin = Ui.dp(ctx, 14);
                listCard.addView(div, dlp);
            }
            LinearLayout row = new LinearLayout(ctx);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setMinimumHeight(Ui.dp(ctx, 52));
            row.setPadding(Ui.dp(ctx, 14), Ui.dp(ctx, 10), Ui.dp(ctx, 14), Ui.dp(ctx, 10));
            row.setClickable(true);
            row.setFocusable(true);
            row.setBackground(Ui.rippleMaskOnly(rippleCol));

            int fg = it.destructive ? Ui.RED : (it.accent ? Ui.BRAND : titleCol);

            if (it.iconRes != 0) {
                ImageView iv = new ImageView(ctx);
                iv.setImageResource(it.iconRes);
                iv.setColorFilter(fg);
                LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(Ui.dp(ctx, 18), Ui.dp(ctx, 18));
                ilp.rightMargin = Ui.dp(ctx, 14);
                row.addView(iv, ilp);
            }

            LinearLayout texts = new LinearLayout(ctx);
            texts.setOrientation(LinearLayout.VERTICAL);
            TextView tvTitle = Ui.text(ctx, it.title, 15, fg);
            if (it.accent || it.destructive) Ui.bold(tvTitle);
            texts.addView(tvTitle);
            if (!TextUtils.isEmpty(it.subtitle)) {
                TextView tvSub = Ui.text(ctx, it.subtitle, 12, subCol);
                LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                slp.topMargin = Ui.dp(ctx, 3);
                texts.addView(tvSub, slp);
            }
            row.addView(texts, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

            row.setOnClickListener(v -> {
                dlg.dismiss();
                if (it.onClick != null) it.onClick.run();
            });
            listCard.addView(row);
        }
        sheet.addView(listCard);

        TextView btnCancel = makeButton(ctx, "取消", dark, false, false);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(ctx, 46));
        clp.topMargin = Ui.dp(ctx, 12);
        btnCancel.setLayoutParams(clp);
        btnCancel.setOnClickListener(v -> dlg.dismiss());
        sheet.addView(btnCancel);

        attachAndShow(dlg, sheet, true);
        return dlg;
    }

    public static Dialog showConfirm(Context ctx, boolean dark, String title, String message,
                                     String positiveText, boolean destructive, Runnable onConfirm) {
        final Dialog dlg = createSheetDialog(ctx, dark, false);
        LinearLayout card = buildCardShell(ctx, dark, title, message);

        LinearLayout btnRow = new LinearLayout(ctx);
        btnRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.topMargin = Ui.dp(ctx, 18);
        btnRow.setLayoutParams(rlp);

        TextView btnCancel = makeButton(ctx, "取消", dark, false, false);
        LinearLayout.LayoutParams lpL = new LinearLayout.LayoutParams(0, Ui.dp(ctx, 46), 1f);
        lpL.rightMargin = Ui.dp(ctx, 10);
        btnCancel.setLayoutParams(lpL);
        btnCancel.setOnClickListener(v -> dlg.dismiss());

        TextView btnOk = makeButton(ctx, positiveText, dark, !destructive, destructive);
        LinearLayout.LayoutParams lpR = new LinearLayout.LayoutParams(0, Ui.dp(ctx, 46), 1f);
        btnOk.setLayoutParams(lpR);
        btnOk.setOnClickListener(v -> {
            dlg.dismiss();
            if (onConfirm != null) onConfirm.run();
        });

        btnRow.addView(btnCancel);
        btnRow.addView(btnOk);
        card.addView(btnRow);

        attachAndShow(dlg, card, false);
        return dlg;
    }

    public static Dialog showInfo(Context ctx, boolean dark, String title, String body, String buttonText) {
        final Dialog dlg = createSheetDialog(ctx, dark, false);
        LinearLayout card = buildCardShell(ctx, dark, title, null);

        // 限制正文 ScrollView 最大高度（屏幕高度 50%），防止横屏串流时把底部按钮顶出可视区
        final int maxBodyH = Math.max(Ui.dp(ctx, 120),
                Math.round(ctx.getResources().getDisplayMetrics().heightPixels * 0.50f));
        ScrollView sv = new ScrollView(ctx) {
            @Override
            protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
                int cappedH = MeasureSpec.makeMeasureSpec(maxBodyH, MeasureSpec.AT_MOST);
                super.onMeasure(widthMeasureSpec, cappedH);
            }
        };
        sv.setVerticalScrollBarEnabled(true);
        LinearLayout.LayoutParams svlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        svlp.topMargin = Ui.dp(ctx, 12);

        TextView tvBody = Ui.text(ctx, body, 13.5f, dark ? Ui.TEXT_70 : Ui.LIGHT_TEXT_2);
        tvBody.setLineSpacing(Ui.dpf(ctx, 5), 1f);
        sv.addView(tvBody);
        card.addView(sv, svlp);

        TextView btnOk = makeButton(ctx, buttonText, dark, true, false);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(ctx, 46));
        blp.topMargin = Ui.dp(ctx, 16);
        btnOk.setLayoutParams(blp);
        btnOk.setOnClickListener(v -> dlg.dismiss());
        card.addView(btnOk);

        attachAndShow(dlg, card, false);
        return dlg;
    }

    public interface TextSubmit {
        /** 返回 null 或空字符串表示通过并关闭弹窗；返回错误文案则留在弹窗内提示。 */
        String onSubmit(String value);
    }

    public static Dialog showTextInput(Context ctx, boolean dark, String title, String subtitle,
                                       String hint, String initialValue, String okLabel,
                                       TextSubmit onSubmit) {
        final Dialog dlg = createSheetDialog(ctx, dark, true);
        LinearLayout sheet = buildSheetShell(ctx, dark, title, subtitle);

        EditText et = makeInput(ctx, dark, hint, false);
        if (initialValue != null) {
            et.setText(initialValue);
            et.setSelection(initialValue.length());
        }
        LinearLayout.LayoutParams elp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(ctx, 48));
        elp.topMargin = Ui.dp(ctx, 14);
        sheet.addView(et, elp);

        TextView tvErr = Ui.text(ctx, "", 12, Ui.RED);
        tvErr.setVisibility(View.GONE);
        LinearLayout.LayoutParams errLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        errLp.topMargin = Ui.dp(ctx, 6);
        sheet.addView(tvErr, errLp);

        LinearLayout btnRow = new LinearLayout(ctx);
        btnRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.topMargin = Ui.dp(ctx, 16);
        btnRow.setLayoutParams(rlp);

        TextView btnCancel = makeButton(ctx, "取消", dark, false, false);
        LinearLayout.LayoutParams lpL = new LinearLayout.LayoutParams(0, Ui.dp(ctx, 46), 1f);
        lpL.rightMargin = Ui.dp(ctx, 10);
        btnCancel.setLayoutParams(lpL);
        btnCancel.setOnClickListener(v -> dlg.dismiss());

        TextView btnOk = makeButton(ctx, okLabel, dark, true, false);
        btnOk.setLayoutParams(new LinearLayout.LayoutParams(0, Ui.dp(ctx, 46), 1f));
        btnOk.setOnClickListener(v -> {
            String err = onSubmit == null ? null : onSubmit.onSubmit(et.getText().toString().trim());
            if (TextUtils.isEmpty(err)) {
                dlg.dismiss();
            } else {
                tvErr.setText(err);
                tvErr.setVisibility(View.VISIBLE);
            }
        });

        btnRow.addView(btnCancel);
        btnRow.addView(btnOk);
        sheet.addView(btnRow);

        attachAndShow(dlg, sheet, true);
        return dlg;
    }

    public static Dialog showCustomSheet(Context ctx, boolean dark, String title, String subtitle, View customContent) {
        final Dialog dlg = createSheetDialog(ctx, dark, true);
        LinearLayout sheet = buildSheetShell(ctx, dark, title, subtitle);
        if (customContent != null) {
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            clp.topMargin = Ui.dp(ctx, 14);
            sheet.addView(customContent, clp);
        }
        attachAndShow(dlg, sheet, true);
        return dlg;
    }

    // ---- 公共控件构造器（供 MainActivity 复用） ----

    public static EditText makeInput(Context ctx, boolean dark, String hint, boolean multilineMono) {
        EditText et = new EditText(ctx);
        et.setHint(hint);
        et.setTextSize(TypedValue.COMPLEX_UNIT_SP, multilineMono ? 13f : 15f);
        et.setTextColor(dark ? Ui.TEXT : Ui.LIGHT_TEXT);
        et.setHintTextColor(dark ? Ui.TEXT_50 : Ui.LIGHT_TEXT_3);
        int bg = dark ? Ui.DARK_RAISED : Ui.LIGHT_SURFACE;
        int line = dark ? Ui.DARK_LINE_STRONG : Ui.LIGHT_LINE_STRONG;
        et.setBackground(Ui.roundStroke(bg, line, Math.max(1, Ui.dp(ctx, 0.75f)), Ui.dpf(ctx, 12)));
        int ph = Ui.dp(ctx, 14);
        int pv = Ui.dp(ctx, 11);
        et.setPadding(ph, pv, ph, pv);
        if (multilineMono) {
            Ui.mono(et);
            et.setSingleLine(false);
            et.setMaxLines(4);
            et.setMinLines(3);
            et.setGravity(Gravity.TOP | Gravity.START);
            et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        } else {
            et.setSingleLine(true);
        }
        return et;
    }

    public static TextView makeButton(Context ctx, String label, boolean dark, boolean primary, boolean destructive) {
        TextView b = Ui.text(ctx, label, 14.5f, Color.WHITE);
        Ui.bold(b);
        b.setGravity(Gravity.CENTER);
        b.setClickable(true);
        b.setFocusable(true);
        b.setMinimumHeight(Ui.dp(ctx, 46));
        int fill;
        int fg;
        int stroke = 0;
        int ripple;
        if (destructive) {
            fill = Ui.RED;
            fg = Color.WHITE;
            ripple = 0x33FFFFFF;
        } else if (primary) {
            fill = Ui.BRAND;
            fg = Color.WHITE;
            ripple = 0x33FFFFFF;
        } else {
            fill = dark ? Ui.DARK_RAISED : Ui.LIGHT_PILL;
            fg = dark ? Ui.TEXT : Ui.LIGHT_TEXT;
            stroke = dark ? Ui.DARK_LINE : Ui.LIGHT_LINE;
            ripple = dark ? 0x22FAFAFA : 0x1418181B;
        }
        b.setTextColor(fg);
        b.setBackground(Ui.rippleRound(ripple, fill, stroke, Math.max(1, Ui.dp(ctx, 0.75f)), Ui.dpf(ctx, 12)));
        Ui.applyPressScale(b);
        return b;
    }

    private static Dialog createSheetDialog(Context ctx, boolean dark, boolean bottom) {
        Dialog dlg = new Dialog(ctx);
        dlg.requestWindowFeature(Window.FEATURE_NO_TITLE);
        dlg.setCanceledOnTouchOutside(true);
        Window w = dlg.getWindow();
        if (w != null) {
            w.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            w.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
            WindowManager.LayoutParams lp = w.getAttributes();
            lp.dimAmount = dark ? 0.56f : 0.38f;
            lp.gravity = bottom ? Gravity.BOTTOM : Gravity.CENTER;
            w.setAttributes(lp);
            w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        }
        return dlg;
    }

    private static LinearLayout buildSheetShell(Context ctx, boolean dark, String title, String subtitle) {
        LinearLayout sheet = new LinearLayout(ctx);
        sheet.setOrientation(LinearLayout.VERTICAL);
        int bg = dark ? Ui.DARK_SURFACE : Ui.LIGHT_CARD;
        int stroke = dark ? Ui.DARK_LINE_STRONG : Ui.LIGHT_LINE;
        // 悬浮圆角卡片抽屉：四边完整 20dp 圆角 + 发丝描边，无贴边割裂线
        sheet.setBackground(Ui.roundStroke(bg, stroke, Math.max(1, Ui.dp(ctx, 0.75f)), Ui.dpf(ctx, 20)));
        sheet.setPadding(Ui.dp(ctx, 20), Ui.dp(ctx, 10), Ui.dp(ctx, 20), Ui.dp(ctx, 18));

        // 顶部柔和握把
        View handle = new View(ctx);
        handle.setBackground(Ui.round(dark ? 0x38FAFAFA : 0x2818181B, Ui.dpf(ctx, 2)));
        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(Ui.dp(ctx, 36), Ui.dp(ctx, 4));
        hlp.gravity = Gravity.CENTER_HORIZONTAL;
        hlp.bottomMargin = Ui.dp(ctx, 14);
        sheet.addView(handle, hlp);

        if (!TextUtils.isEmpty(title)) {
            TextView tvTitle = Ui.text(ctx, title, 17, dark ? Ui.TEXT : Ui.LIGHT_TEXT);
            Ui.bold(tvTitle);
            sheet.addView(tvTitle);
        }
        if (!TextUtils.isEmpty(subtitle)) {
            TextView tvSub = Ui.text(ctx, subtitle, 12.5f, dark ? Ui.TEXT_50 : Ui.LIGHT_TEXT_3);
            tvSub.setLineSpacing(Ui.dpf(ctx, 3), 1f);
            LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            slp.topMargin = Ui.dp(ctx, 5);
            sheet.addView(tvSub, slp);
        }
        return sheet;
    }

    private static LinearLayout buildCardShell(Context ctx, boolean dark, String title, String message) {
        LinearLayout card = new LinearLayout(ctx);
        card.setOrientation(LinearLayout.VERTICAL);
        int bg = dark ? Ui.DARK_SURFACE : Ui.LIGHT_CARD;
        int stroke = dark ? Ui.DARK_LINE_STRONG : Ui.LIGHT_LINE;
        card.setBackground(Ui.roundStroke(bg, stroke, Math.max(1, Ui.dp(ctx, 0.75f)), Ui.dpf(ctx, 20)));
        card.setPadding(Ui.dp(ctx, 20), Ui.dp(ctx, 20), Ui.dp(ctx, 20), Ui.dp(ctx, 18));

        if (!TextUtils.isEmpty(title)) {
            TextView tvTitle = Ui.text(ctx, title, 17, dark ? Ui.TEXT : Ui.LIGHT_TEXT);
            Ui.bold(tvTitle);
            card.addView(tvTitle);
        }
        if (!TextUtils.isEmpty(message)) {
            TextView tvMsg = Ui.text(ctx, message, 13.5f, dark ? Ui.TEXT_70 : Ui.LIGHT_TEXT_2);
            tvMsg.setLineSpacing(Ui.dpf(ctx, 4), 1f);
            LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            mlp.topMargin = Ui.dp(ctx, 10);
            card.addView(tvMsg, mlp);
        }
        return card;
    }

    private static void attachAndShow(Dialog dlg, View content, boolean bottom) {
        Context ctx = content.getContext();
        FrameLayout wrapper = new FrameLayout(ctx);
        if (bottom) {
            int side = Ui.dp(ctx, 10);
            int maxW = Math.min(Ui.dp(ctx, 460),
                    ctx.getResources().getDisplayMetrics().widthPixels - side * 2);
            FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                    maxW, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
            lp.setMargins(side, side, side, side);
            wrapper.addView(content, lp);
            // 动态追加全面屏底部导航条 / 手势条 Inset，避免遮挡按钮
            ViewCompat.setOnApplyWindowInsetsListener(wrapper, (v, insets) -> {
                Insets nav = insets.getInsets(WindowInsetsCompat.Type.navigationBars());
                v.setPadding(0, 0, 0, Math.max(0, nav.bottom));
                return insets;
            });
        } else {
            int maxW = Math.min(Ui.dp(ctx, 380), ctx.getResources().getDisplayMetrics().widthPixels - Ui.dp(ctx, 40));
            FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                    maxW, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.gravity = Gravity.CENTER;
            wrapper.addView(content, lp);
        }
        dlg.setContentView(wrapper);
        if (bottom) {
            ViewCompat.requestApplyInsets(wrapper);
        }
        Window w = dlg.getWindow();
        if (w != null) {
            w.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        }

        // UI Moments ease 入场动效
        content.setAlpha(0f);
        if (bottom) {
            content.setTranslationY(Ui.dpf(ctx, 36));
        } else {
            content.setScaleX(0.95f);
            content.setScaleY(0.95f);
            content.setTranslationY(Ui.dpf(ctx, 12));
        }
        dlg.show();
        content.animate()
                .alpha(1f)
                .translationY(0f)
                .scaleX(1f)
                .scaleY(1f)
                .setDuration(240L)
                .setInterpolator(Ui.ease(ctx))
                .start();
    }
}
