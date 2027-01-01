package com.earread.podcast.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * 贴着圆屏边缘的弧形音量条：转表冠调音量时浮现，白色弧线从顶部顺时针扫过，
 * 弧长 = 当前音量百分比，末端一个小圆点。画在播放进度环内侧一圈，
 * 白色和进度环的系统蓝区分开；只在调节时出现，1.2 秒后淡出，静止零开销。
 */
public class VolumeArcView extends View {
    private final Paint pArc = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pGlow = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pKnob = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF oval = new RectF();
    private float vol = 1f;
    private float sw;
    private float inset;

    public VolumeArcView(Context c) {
        super(c);
        sw = Ui.dp(c, 3.4f);
        inset = Ui.dp(c, 7.5f);   // 比进度环再往里一圈，两条弧不打架
        pArc.setStyle(Paint.Style.STROKE);
        pArc.setStrokeCap(Paint.Cap.ROUND);
        pArc.setStrokeWidth(sw);
        pArc.setColor(0xFFFFFFFF);

        pGlow.setStyle(Paint.Style.STROKE);
        pGlow.setStrokeCap(Paint.Cap.ROUND);
        pGlow.setStrokeWidth(sw + Ui.dp(c, 4f));
        pGlow.setColor(0xFFFFFFFF);

        pKnob.setStyle(Paint.Style.FILL);
        pKnob.setColor(0xFFFFFFFF);

        setAlpha(0f);   // 默认隐藏，调音量时才浮现
    }

    public void setVolume(float f) {
        f = Math.max(0f, Math.min(1f, f));
        if (Math.abs(f - vol) > 0.0004f) {
            vol = f;
            invalidate();
        }
    }

    @Override
    protected void onDraw(Canvas canvas) {
        if (getAlpha() <= 0.01f) return;
        float w = getWidth(), h = getHeight();
        float cx = w / 2f, cy = h / 2f;
        float r = Math.min(w, h) / 2f - sw / 2f - 1f - inset;
        oval.set(cx - r, cy - r, cx + r, cy + r);

        if (vol > 0.004f) {
            float sweep = 360f * vol;
            pGlow.setAlpha(40);
            canvas.drawArc(oval, -90f, sweep, false, pGlow);
            canvas.drawArc(oval, -90f, sweep, false, pArc);

            double a = Math.toRadians(-90.0 + sweep);
            float kx = (float) (cx + r * Math.cos(a));
            float ky = (float) (cy + r * Math.sin(a));
            canvas.drawCircle(kx, ky, Ui.dp(getContext(), 2.6f), pKnob);
        } else {
            // 音量 0：顶部画一个小灰点，表示「静音」而不是没显示
            pKnob.setColor(0xFF98989F);
            canvas.drawCircle(cx, cy - r, Ui.dp(getContext(), 2.6f), pKnob);
            pKnob.setColor(0xFFFFFFFF);
        }
    }
}