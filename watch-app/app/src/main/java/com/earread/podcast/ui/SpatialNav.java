package com.earread.podcast.ui;

import android.animation.ValueAnimator;
import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Outline;
import android.view.MotionEvent;
import android.view.VelocityTracker;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewOutlineProvider;
import android.widget.FrameLayout;
import android.widget.ImageView;

import java.lang.ref.WeakReference;

/**
 * 空间动效的跨页基础设施（spatial-motion「视差侧滑返回」+「景深模态」的底层支撑）。
 *
 * 手表 App 是多个独立 Activity，做不了真正的跨页共享节点，这里用两个等价手段：
 *  1. 视差返回：离开上一页前把它整页画成一张快照，下一页左边缘右滑时，
 *     快照当「底层旧页」做 0.3 倍视差 + 由暗变亮，当前页 1:1 跟手被推走，
 *     松手补到 100% 后 finish（无系统转场），真页面正好接上快照的落点， seamless。
 *  2. 景深模态：记住上一个 resumed 页面的内容根 View（同进程同主线程），
 *     透明窗的模态页可以直接把它缩到 0.92 + 切圆角，做出「底层退后」的景深。
 *
 * 只动 transform / opacity / outline，不逐帧重排；手势全程跟手，松手弹簧补齐。
 */
public final class SpatialNav {

    private SpatialNav() {
    }

    // ------------------------------------------------------------------ 底层页登记（模态景深用）

    private static WeakReference<View> sBehind;

    /** 每个页面 onResume 时把自己的内容根登记进来，模态页拿它做「退后」的底层。 */
    public static void registerBehind(View v) {
        sBehind = new WeakReference<>(v);
    }

    public static View behindRoot() {
        return sBehind == null ? null : sBehind.get();
    }

    private static final class DepthOutline extends ViewOutlineProvider {
        float radius;

        @Override
        public void getOutline(View view, Outline outline) {
            outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), radius);
        }
    }

    private static View sOutlined;
    private static DepthOutline sOutline;

    /**
     * 底层景深：p=1 完全退后（scale 0.92 + 28dp 圆角），p=0 完全恢复。
     * 压暗交给模态页自己的遮罩层（只改 opacity），这里只管缩放和圆角。
     */
    public static void setBehindDepth(View v, float p) {
        if (v == null) return;
        float s = 1f - 0.08f * p;
        v.setScaleX(s);
        v.setScaleY(s);
        if (p <= 0.001f) {
            v.setClipToOutline(false);
            v.setOutlineProvider(ViewOutlineProvider.BACKGROUND);
            sOutlined = null;
            sOutline = null;
            return;
        }
        if (v != sOutlined || sOutline == null) {
            sOutline = new DepthOutline();
            sOutlined = v;
            v.setOutlineProvider(sOutline);
            v.setClipToOutline(true);
        }
        sOutline.radius = Ui.dp(v.getContext(), 28) * p;
        v.invalidateOutline();
    }

    // ------------------------------------------------------------------ 整页快照（视差返回的底层）

    private static Bitmap sSnap;

    /** 把当前页整页画成位图（标准 View 软件绘制路径，自定义 RingView 也支持）。 */
    public static void snapshot(Activity a) {
        try {
            View d = a.getWindow().getDecorView();
            int w = d.getWidth(), h = d.getHeight();
            if (w <= 0 || h <= 0) return;
            Bitmap b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            Canvas c = new Canvas(b);
            d.draw(c);
            if (sSnap != null) sSnap.recycle();
            sSnap = b;
        } catch (Throwable ignored) {
        }
    }

    /** 普通推页：先留快照（给下一页的视差返回当底层），再禁掉系统转场（页内自己做入场）。 */
    public static void open(Activity from, Intent i) {
        snapshot(from);
        from.startActivity(i);
        from.overridePendingTransition(0, 0);
    }

    /** 模态推页：透明窗，底层要透出来，不留快照也不加系统转场。 */
    public static void openModal(Activity from, Intent i) {
        from.startActivity(i);
        from.overridePendingTransition(0, 0);
    }

    // ------------------------------------------------------------------ 视差侧滑返回

    /**
     * 左边缘 0–24dp 热区右滑：当前页 1:1 跟手 + 圆角/投影渐显，底层快照 0.3 倍视差 + 遮罩 34%→0。
     * 完成条件 progress&gt;0.35 或速度&gt;0.5px/ms，松手弹簧补齐；否则回弹复位。可被下一次触摸打断。
     *
     * 用法：buildUi 里 root 还没 setContentView 时 new Parallax(this, root)，
     * setContentView(nav.shell())；Activity 重写 dispatchTouchEvent 先问 nav.onTouch。
     */
    public static final class Parallax {
        private final Activity a;
        private final View content;
        private final FrameLayout shell;
        private final ImageView under;
        private final View scrim;
        private final int screenW;
        private final int slop;
        private final float hotZone;

        private float downX, downY;
        private boolean tracking, active, engaged;
        private VelocityTracker vt;
        private ValueAnimator anim;

        public Parallax(Activity a, View content) {
            this.a = a;
            this.content = content;
            screenW = a.getResources().getDisplayMetrics().widthPixels;
            slop = ViewConfiguration.get(a).getScaledTouchSlop();
            hotZone = Ui.dp(a, 24);

            shell = new FrameLayout(a);
            under = new ImageView(a);
            under.setScaleType(ImageView.ScaleType.FIT_XY);
            under.setImageBitmap(sSnap);
            under.setVisibility(View.GONE);
            shell.addView(under, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
            scrim = new View(a);
            scrim.setBackgroundColor(0xFF000000);
            scrim.setAlpha(0f);
            scrim.setVisibility(View.GONE);
            shell.addView(scrim, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
            shell.addView(content, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        }

        public FrameLayout shell() {
            return shell;
        }

        /** 刚刚从「观察」转成「接管」的那一帧返回 true，调用方据此给子 View 补一个 CANCEL。 */
        public boolean pullEngaged() {
            boolean e = engaged;
            engaged = false;
            return e;
        }

        public boolean onTouch(MotionEvent e) {
            if (sSnap == null) return false;
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    if (anim != null) { anim.cancel(); anim = null; resetInstant(); }
                    tracking = e.getX() <= hotZone;
                    active = false;
                    downX = e.getX();
                    downY = e.getY();
                    if (tracking) {
                        if (vt == null) vt = VelocityTracker.obtain();
                        else vt.clear();
                        vt.addMovement(e);
                    }
                    return false; // DOWN 不消费，点击/滚动照常起步

                case MotionEvent.ACTION_MOVE:
                    if (!tracking) return false;
                    if (vt != null) vt.addMovement(e);
                    float dx = e.getX() - downX;
                    float dy = e.getY() - downY;
                    if (!active) {
                        if (dx > slop && dx > Math.abs(dy)) {
                            active = true;
                            engaged = true;
                            under.setVisibility(View.VISIBLE);
                            scrim.setVisibility(View.VISIBLE);
                        } else if (Math.abs(dy) > slop || dx < -slop) {
                            tracking = false; // 竖滚 / 左滑：交还给页面
                            return false;
                        } else {
                            return false;
                        }
                    }
                    applyDrag(Math.max(0f, dx));
                    return true;

                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    if (!tracking) return false;
                    tracking = false;
                    if (!active) return false;
                    active = false;
                    float dx2 = Math.max(0f, e.getX() - downX);
                    float vx = 0f;
                    if (vt != null) {
                        vt.addMovement(e);
                        vt.computeCurrentVelocity(1000);
                        vx = vt.getXVelocity() / 1000f; // px/ms
                        vt.recycle();
                        vt = null;
                    }
                    boolean up = e.getActionMasked() == MotionEvent.ACTION_UP;
                    float p = Math.min(1f, dx2 / screenW);
                    if (up && (p > 0.35f || vx > 0.5f)) finishBack();
                    else springBack();
                    return true;
            }
            return false;
        }

        private void applyDrag(float dx) {
            float p = Math.min(1f, dx / screenW);
            content.setTranslationX(dx);                       // 1:1 跟手
            under.setTranslationX(-screenW * 0.3f * (1f - p)); // 0.3 倍视差
            scrim.setAlpha(0.34f * (1f - p));                  // 由暗变亮
            // 当前页读起来像一张被推走的卡片：圆角 + 投影随进度浮现
            content.setOutlineProvider(new ViewOutlineProvider() {
                @Override
                public void getOutline(View view, Outline outline) {
                    outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(),
                            Ui.dp(view.getContext(), 20) * Math.min(1f, view.getTranslationX() / screenW));
                }
            });
            content.setClipToOutline(true);
            content.setElevation(Ui.dp(a, 18) * p);
        }

        private void finishBack() {
            if (Ui.reduce(a)) {
                content.animate().alpha(0f).setDuration(200)
                        .withEndAction(new Runnable() {
                            @Override
                            public void run() {
                                a.finish();
                                a.overridePendingTransition(0, 0);
                            }
                        }).start();
                return;
            }
            anim = ValueAnimator.ofFloat(content.getTranslationX(), screenW * 1.02f);
            anim.setDuration(300);
            anim.setInterpolator(Ui.settle());
            anim.addUpdateListener(new ValueAnimator.AnimatorUpdateListener() {
                @Override
                public void onAnimationUpdate(ValueAnimator an) {
                    float x = (float) an.getAnimatedValue();
                    float p = Math.min(1f, x / screenW);
                    content.setTranslationX(x);
                    under.setTranslationX(-screenW * 0.3f * (1f - p));
                    scrim.setAlpha(0.34f * (1f - p));
                }
            });
            anim.addListener(new android.animation.AnimatorListenerAdapter() {
                @Override
                public void onAnimationEnd(android.animation.Animator an) {
                    a.finish();
                    a.overridePendingTransition(0, 0);
                }
            });
            anim.start();
        }

        private void springBack() {
            anim = ValueAnimator.ofFloat(content.getTranslationX(), 0f);
            anim.setDuration(320);
            anim.setInterpolator(Ui.settle());
            anim.addUpdateListener(new ValueAnimator.AnimatorUpdateListener() {
                @Override
                public void onAnimationUpdate(ValueAnimator an) {
                    float x = (float) an.getAnimatedValue();
                    float p = Math.min(1f, x / screenW);
                    content.setTranslationX(x);
                    under.setTranslationX(-screenW * 0.3f * (1f - p));
                    scrim.setAlpha(0.34f * (1f - p));
                }
            });
            anim.addListener(new android.animation.AnimatorListenerAdapter() {
                @Override
                public void onAnimationEnd(android.animation.Animator an) {
                    resetInstant();
                }
            });
            anim.start();
        }

        private void resetInstant() {
            content.setTranslationX(0f);
            content.setElevation(0f);
            content.setClipToOutline(false);
            content.setOutlineProvider(ViewOutlineProvider.BACKGROUND);
            under.setVisibility(View.GONE);
            scrim.setVisibility(View.GONE);
            scrim.setAlpha(0f);
        }
    }
}