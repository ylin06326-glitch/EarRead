package com.earread.podcast.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/** 贴着圆屏边缘画的一圈播放进度环：系统蓝弧线 + 轻微光晕 + 小圆点。 */
public class RingView extends View {
    private final Paint pTrack = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pGlow = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pProg = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pKnob = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF oval = new RectF();
    private float progress = 0f;
    private float dim = 1f;
    private float sw;

    public RingView(Context c) {
        super(c);
        sw = Ui.dp(c, 3.0f);
        pTrack.setStyle(Paint.Style.STROKE);
        pTrack.setStrokeCap(Paint.Cap.ROUND);
        pTrack.setStrokeWidth(sw);
        pTrack.setColor(0xFF2C2C2E);

        pGlow.setStyle(Paint.Style.STROKE);
        pGlow.setStrokeCap(Paint.Cap.ROUND);
        pGlow.setStrokeWidth(sw + Ui.dp(c, 5f));
        pGlow.setColor(Ui.ACCENT);

        pProg.setStyle(Paint.Style.STROKE);
        pProg.setStrokeCap(Paint.Cap.ROUND);
        pProg.setStrokeWidth(sw);
        pProg.setColor(Ui.ACCENT);

        pKnob.setStyle(Paint.Style.FILL);
        pKnob.setColor(0xFFFFFFFF);
    }

    public void setProgress(float f) {
        f = Math.max(0f, Math.min(1f, f));
        if (Math.abs(f - progress) > 0.0004f) {
            progress = f;
            invalidate();
        }
    }

    /** 暂停时整圈变暗一点。 */
    public void setDim(boolean d) {
        float v = d ? 0.45f : 1f;
        if (v != dim) {
            dim = v;
            invalidate();
        }
    }

    @Override
    protected void onDraw(Canvas canvas) {
        float w = getWidth(), h = getHeight();
        float cx = w / 2f, cy = h / 2f;
        float r = Math.min(w, h) / 2f - sw / 2f - 1f;
        oval.set(cx - r, cy - r, cx + r, cy + r);

        canvas.drawArc(oval, 0f, 360f, false, pTrack);

        int alpha = (int) (255 * dim);
        if (progress > 0.0006f) {
            float sweep = 360f * progress;
            pGlow.setAlpha((int) (alpha * 0.22f));
            canvas.drawArc(oval, -90f, sweep, false, pGlow);
            pProg.setAlpha(alpha);
            canvas.drawArc(oval, -90f, sweep, false, pProg);

            double a = Math.toRadians(-90.0 + sweep);
            float kx = (float) (cx + r * Math.cos(a));
            float ky = (float) (cy + r * Math.sin(a));
            pKnob.setAlpha(alpha);
            canvas.drawCircle(kx, ky, Ui.dp(getContext(), 2.4f), pKnob);
        }
    }
}