package com.earread.podcast.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.util.TypedValue;
import android.view.View;
import android.view.Window;
import android.widget.TextView;

import java.io.File;

/** 一些画界面的小工具：dp 换算、全屏、圆角背景、文字控件、克制的转场动效。 */
public final class Ui {
    // iOS 深色模式色板：层级靠字号字重和分组灰阶，强调色只留系统蓝一个
    public static final int ACCENT = 0xFF0A84FF;     // iOS 系统蓝（深色）
    public static final int TEXT = 0xFFFFFFFF;       // 主文字
    public static final int TEXT2 = 0xFF98989F;      // 次要文字（secondaryLabel）
    public static final int TEXT3 = 0xFF6C6C70;      // 三级文字（tertiaryLabel）
    public static final int CARD = 0xFF1C1C1E;       // 分组卡片底
    public static final int FILL = 0xFF2C2C2E;       // 提升层：胶囊 / 按钮 / 输入底
    public static final int SEPARATOR = 0xFF38383A;  // 分隔线
    public static final int HIGHLIGHT = 0x330A84FF;  // 当前行高亮：淡系统蓝
    public static final int ORANGE = 0xFFFF9F0A;     // iOS 橙（离线 / 等待）
    public static final int RIPPLE = 0x330A84FF;     // 按压波纹：淡系统蓝

    private Ui() {
    }

    /** 进入缓动：轻微过冲的弹簧近似（spatial-motion 规范的 0.32,0.72,0,1）。 */
    public static android.view.animation.Interpolator ease() {
        return new android.view.animation.PathInterpolator(0.32f, 0.72f, 0f, 1f);
    }

    /** 手势收尾 / 回弹补齐缓动。 */
    public static android.view.animation.Interpolator settle() {
        return new android.view.animation.PathInterpolator(0.22f, 1f, 0.36f, 1f);
    }

    /** 退出缓动：带轻微加速（spatial-motion 规范：退出不用弹簧，先慢后快离场）。 */
    public static android.view.animation.Interpolator exit() {
        return new android.view.animation.PathInterpolator(0.4f, 0f, 1f, 1f);
    }

    /**
     * 系统「减弱动态效果」： animator 时长缩放被设为 0 时视为开启。
     * 开启后所有自主播放的动效降级为 200ms 淡入淡出（手势跟手部分保留）。
     */
    public static boolean reduce(Context c) {
        try {
            return android.provider.Settings.Global.getFloat(c.getContentResolver(),
                    android.provider.Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f;
        } catch (Throwable t) {
            return false;
        }
    }

    // ------------------------------------------------------------------ 表冠震动反馈
    // 所有表冠交互都带触感：滚动/音量用轻「嗒」（TICK），切卡用稍实的「咔」（CLICK）。
    // 连续滚动时节流，避免马达一直嗡嗡响；静止零开销。

    private static android.os.Vibrator sVib;
    private static long sLastTick = 0L;
    private static long sLastClick = 0L;

    private static android.os.Vibrator vib(Context c) {
        if (sVib == null) {
            try {
                sVib = (android.os.Vibrator) c.getApplicationContext()
                        .getSystemService(Context.VIBRATOR_SERVICE);
            } catch (Throwable ignored) {
            }
        }
        return sVib;
    }

    /** 轻刻度震：音量无极调节 / 字幕滚动 / 总结滚动，每 45ms 最多一次。 */
    public static void tick(Context c) {
        long now = android.os.SystemClock.uptimeMillis();
        if (now - sLastTick < 45) return;
        sLastTick = now;
        android.os.Vibrator v = vib(c);
        if (v == null || !v.hasVibrator()) return;
        try {
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                v.vibrate(android.os.VibrationEffect.createPredefined(
                        android.os.VibrationEffect.EFFECT_TICK));
            } else {
                v.vibrate(android.os.VibrationEffect.createOneShot(10, 90));
            }
        } catch (Throwable ignored) {
        }
    }

    /** 实刻度震：切换专辑卡片这类「一档到位」的动作，每 120ms 最多一次。 */
    public static void click(Context c) {
        long now = android.os.SystemClock.uptimeMillis();
        if (now - sLastClick < 120) return;
        sLastClick = now;
        android.os.Vibrator v = vib(c);
        if (v == null || !v.hasVibrator()) return;
        try {
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                v.vibrate(android.os.VibrationEffect.createPredefined(
                        android.os.VibrationEffect.EFFECT_CLICK));
            } else {
                v.vibrate(android.os.VibrationEffect.createOneShot(18, 160));
            }
        } catch (Throwable ignored) {
        }
    }

    /**
     * 克制的页面进入动效：0.96→1 轻缩放 + 淡入，280ms。
     * 只在进页面时动一次，静止零开销；ViewPropertyAnimator 天然可被下一次动画打断。
     */
    public static void enter(View v) {
        if (reduce(v.getContext())) {
            v.setAlpha(0f);
            v.animate().alpha(1f).setDuration(200).start();
            return;
        }
        v.setAlpha(0f);
        v.setScaleX(0.96f);
        v.setScaleY(0.96f);
        v.animate().alpha(1f).scaleX(1f).scaleY(1f)
                .setDuration(280).setInterpolator(ease()).start();
    }

    /** 模态感的进入（总结页）：从下方 24dp 浮上来 + 淡入，300ms。 */
    public static void enterSheet(View v) {
        v.setAlpha(0f);
        v.setTranslationY(dp(v.getContext(), 24));
        v.animate().alpha(1f).translationY(0f)
                .setDuration(300).setInterpolator(ease()).start();
    }

    /** 空间景深模态卡：从屏幕下方浮上来（80dp）+ 0.96→1 轻缩放 + 淡入，380ms 弹簧。 */
    public static void enterModal(View v) {
        if (reduce(v.getContext())) {
            v.setAlpha(0f);
            v.animate().alpha(1f).setDuration(200).start();
            return;
        }
        v.setAlpha(0f);
        v.setTranslationY(dp(v.getContext(), 80));
        v.setScaleX(0.96f);
        v.setScaleY(0.96f);
        v.animate().alpha(1f).translationY(0f).scaleX(1f).scaleY(1f)
                .setDuration(380).setInterpolator(ease()).start();
    }

    /** 只有上方两个圆角的底（模态卡片用）。 */
    public static GradientDrawable roundTop(int fill, float radiusPx) {
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.RECTANGLE);
        g.setColor(fill);
        g.setCornerRadii(new float[]{radiusPx, radiusPx, radiusPx, radiusPx, 0, 0, 0, 0});
        return g;
    }

    public static float dp(Context c, float v) {
        return v * c.getResources().getDisplayMetrics().density;
    }

    public static int dpi(Context c, float v) {
        return Math.round(dp(c, v));
    }

    /** 隐藏状态栏/导航栏，内容铺满整个圆屏。 */
    public static void immersive(Window w) {
        w.getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    }

    public static GradientDrawable round(int fill, float radiusPx) {
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.RECTANGLE);
        g.setColor(fill);
        g.setCornerRadius(radiusPx);
        return g;
    }

    public static GradientDrawable circle(int fill) {
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.OVAL);
        g.setColor(fill);
        return g;
    }

    public static Drawable rippleOn(Drawable content, int rippleColor) {
        return new RippleDrawable(ColorStateList.valueOf(rippleColor), content, null);
    }

    public static TextView text(Context c, CharSequence s, float sp, int color) {
        TextView tv = new TextView(c);
        tv.setText(s);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        tv.setTextColor(color);
        tv.setIncludeFontPadding(false);
        return tv;
    }

    public static TextView medium(Context c, CharSequence s, float sp, int color) {
        TextView tv = text(c, s, sp, color);
        tv.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return tv;
    }

    /** 毫秒 → "mm:ss" 或 "h:mm:ss" */
    public static String fmtTime(long ms) {
        if (ms < 0) ms = 0;
        long total = ms / 1000;
        long h = total / 3600;
        long m = (total % 3600) / 60;
        long s = total % 60;
        if (h > 0) return String.format("%d:%02d:%02d", h, m, s);
        return String.format("%02d:%02d", m, s);
    }

    // ------------------------------------------------------------------ 封面图

    /** 读封面图：按 maxPx 降采样（省内存），读不到或坏图返回 null。 */
    public static Bitmap loadCover(File f, int maxPx) {
        if (f == null || !f.isFile()) return null;
        try {
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(f.getAbsolutePath(), o);
            int w = o.outWidth, h = o.outHeight;
            if (w <= 0 || h <= 0) return null;
            int sample = 1;
            while (w / (sample * 2) >= maxPx && h / (sample * 2) >= maxPx) sample *= 2;
            BitmapFactory.Options o2 = new BitmapFactory.Options();
            o2.inSampleSize = sample;
            o2.inPreferredConfig = Bitmap.Config.ARGB_8888;
            return BitmapFactory.decodeFile(f.getAbsolutePath(), o2);
        } catch (Throwable t) {
            return null;
        }
    }

    // 封面成品位图内存缓存：key=路径|尺寸|圆角。切换页面/转场时直接命中，
    // 不再在主线程现解码 JPEG + 现裁圆角（那是共享元素转场「卡一下」的主因）。
    private static final android.util.LruCache<String, Bitmap> COVER_CACHE =
            new android.util.LruCache<String, Bitmap>(24);

    /** 直接拿「裁好圆角、缩到目标尺寸」的封面成品位图，命中缓存零解码。读不到返回 null。 */
    public static Bitmap coverRounded(Context c, File f, int sizePx, float radiusDp) {
        if (f == null || !f.isFile()) return null;
        String key = f.getAbsolutePath() + "|" + sizePx + "|" + radiusDp;
        Bitmap hit = COVER_CACHE.get(key);
        if (hit != null) return hit;
        Bitmap bm = loadCover(f, Math.max(256, sizePx));
        if (bm == null) return null;
        bm = squareCrop(bm);
        if (bm.getWidth() != sizePx || bm.getHeight() != sizePx) {
            bm = Bitmap.createScaledBitmap(bm, sizePx, sizePx, true);
        }
        Bitmap out = rounded(bm, dp(c, radiusDp));
        if (out != null) COVER_CACHE.put(key, out);
        return out;
    }
    public static Bitmap squareCrop(Bitmap src) {
        if (src == null) return null;
        try {
            int w = src.getWidth(), h = src.getHeight();
            if (w == h) return src;
            int s = Math.min(w, h);
            return Bitmap.createBitmap(src, (w - s) / 2, (h - s) / 2, s, s);
        } catch (Throwable t) {
            return src;
        }
    }

    /** 把方形图裁成圆角方形（radius 为像素）。 */
    public static Bitmap rounded(Bitmap src, float radiusPx) {
        if (src == null) return null;
        try {
            int w = src.getWidth(), h = src.getHeight();
            Bitmap out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            Canvas c = new Canvas(out);
            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            p.setShader(new BitmapShader(src, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP));
            c.drawRoundRect(new RectF(0, 0, w, h), radiusPx, radiusPx, p);
            return out;
        } catch (Throwable t) {
            return src;
        }
    }

    /** 没有封面时的占位渐变底（iOS 深灰阶，和 App 主题一致）。 */
    public static GradientDrawable placeholder(int radiusPx) {
        GradientDrawable g = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xFF3A3A3C, 0xFF1C1C1E});
        g.setCornerRadius(radiusPx);
        return g;
    }

    public static String firstChar(String s) {
        if (s == null) return "?";
        String t = s.trim();
        if (t.isEmpty()) return "?";
        return t.substring(0, 1).toUpperCase();
    }
}