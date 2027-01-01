package com.earread.podcast.ui;

import android.app.Activity;
import android.app.ActivityOptions;
import android.animation.ValueAnimator;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.text.TextUtils;
import android.transition.ChangeBounds;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.VelocityTracker;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.earread.podcast.data.Album;
import com.earread.podcast.data.Progress;

import java.util.ArrayList;
import java.util.List;

/**
 * 首页：个人播客库的专辑封面卡片。
 * 左右滑动（或转表冠）切换专辑，点封面进入该专辑的单集列表。
 *
 * 切卡动效（spatial-motion「卡片 3D 翻转」）：
 *  - 拖拽时手指就是时间轴：位移进度直接驱动 rotationY（0→360°），中途露背面牌面；
 *    松手按进度/速度弹簧补齐或回退，不做硬切。
 *  - 表冠触发时自主播放完整 620ms 翻面；动画可被下一次触摸打断。
 *  - 长按顶部「耳读」标题可在 完整3D翻转 / 轻快滑动 之间切（机上降级开关，持久化）。
 * 点封面进专辑走「共享元素转场」：同一张封面连续变换过去，其余内容错峰淡入。
 */
public class MainActivity extends Activity {
    private FrameLayout root;
    private FrameLayout deck;
    private LinearLayout dots;
    private TextView header;
    private TextView hint;
    private LinearLayout emptyView;

    private final List<Album> albums = new ArrayList<>();
    private String lastSig = "";
    private int idx = 0;
    private String lastAlbum = null;

    private View curView, prevView, nextView;
    private View curShadow; // 当前卡的投影：独立兄弟节点，翻转时只位移/淡入淡出，不跟着转
    private ValueAnimator flipAnim;   // 补齐翻面（表冠触发 / 松手补齐）
    private ValueAnimator springAnim; // 拖拽取消后的回弹
    private int screenW, screenH, coverPx, touchSlop;
    private float baseOff;
    private float downX, downY;
    private boolean dragging, animating;
    private VelocityTracker vt;
    private float crownAccum = 0f; // 表冠转动量累计（AXIS_SCROLL 脉冲值），满 0.70 左右才切一张专辑
    private long lastCrownSwitch = 0L; // 上次表冠切卡时间：420ms 冷却，快转不连跳

    // 手势驱动轮播的中间状态
    private float dragP = 0f;      // 当前拖拽进度 0..1
    private int dragDir = 0;       // 本次拖拽方向：+1 下一张 / -1 上一张

    // 返回主页的轻量落定标记（专辑页 plain finish 前置位），避免跨窗口返回转场掉帧
    public static boolean sReturnSettle = false;
    private final java.util.concurrent.ExecutorService io =
            java.util.concurrent.Executors.newSingleThreadExecutor();
    private final android.os.Handler mainH = new android.os.Handler(android.os.Looper.getMainLooper());
    private int reloadSeq = 0;

    private static final float NEIGHBOR_SCALE = 0.84f;
    private static final float NEIGHBOR_ALPHA = 0.35f;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().requestFeature(Window.FEATURE_CONTENT_TRANSITIONS);
        getWindow().setExitTransition(null);
        getWindow().setEnterTransition(null);
        getWindow().setReturnTransition(null);
        getWindow().setReenterTransition(null);

        Ui.immersive(getWindow());
        screenW = getResources().getDisplayMetrics().widthPixels;
        screenH = getResources().getDisplayMetrics().heightPixels;
        coverPx = Math.round(screenW * 0.50f);
        baseOff = screenW * 0.68f;
        touchSlop = ViewConfiguration.get(this).getScaledTouchSlop();
        buildUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        SpatialNav.registerBehind(root);
        reload();
        // 从专辑返回：单窗口轻量落定（缩放+淡入），不走跨窗口返回转场，弱机不掉帧
        if (sReturnSettle) {
            sReturnSettle = false;
            if (deck != null && !Ui.reduce(this)) {
                deck.setScaleX(0.96f);
                deck.setScaleY(0.96f);
                deck.setAlpha(0.6f);
                deck.animate().scaleX(1f).scaleY(1f).alpha(1f)
                        .setDuration(280).setInterpolator(Ui.settle()).start();
            }
        }
    }

    @Override
    protected void onDestroy() {
        if (flipAnim != null) {
            flipAnim.cancel();
            flipAnim = null;
        }
        if (springAnim != null) {
            springAnim.cancel();
            springAnim = null;
        }
        if (vt != null) {
            vt.recycle();
            vt = null;
        }
        super.onDestroy();
    }

    private void buildUi() {
        root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);

        deck = new FrameLayout(this);
        deck.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent e) {
                return onDeckTouch(e);
            }
        });
        root.addView(deck, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        header = Ui.medium(this, "耳读", 10f, Ui.TEXT3);
        header.setGravity(Gravity.CENTER);
        header.setLetterSpacing(0.06f);
        FrameLayout.LayoutParams hl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        hl.topMargin = Ui.dpi(this, 20);
        root.addView(header, hl);
        // 长按标题切换切卡动效：完整 3D 翻转 ↔ 轻快滑动（持久化，真机觉得卡就长按切回）
        header.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                int cur = Progress.flipStyle(MainActivity.this);
                int next = cur == 0 ? 1 : 0;
                Progress.saveFlipStyle(MainActivity.this, next);
                android.widget.Toast.makeText(MainActivity.this,
                        next == 0 ? "切卡动效：完整 3D 翻转" : "切卡动效：轻快滑动（更稳）",
                        android.widget.Toast.LENGTH_SHORT).show();
                Ui.click(MainActivity.this);
                return true;
            }
        });

        // 空状态提示
        emptyView = new LinearLayout(this);
        emptyView.setOrientation(LinearLayout.VERTICAL);
        emptyView.setGravity(Gravity.CENTER);
        emptyView.setVisibility(View.GONE);
        TextView t1 = Ui.medium(this, "还没有播客", 15f, Ui.TEXT);
        t1.setGravity(Gravity.CENTER);
        emptyView.addView(t1);
        TextView t2 = Ui.text(this, "电脑上把链接复制进「耳读」\n连着手表就会自动传过来\n断网也能听", 10f, Ui.TEXT2);
        t2.setGravity(Gravity.CENTER);
        t2.setLineSpacing(0, 1.35f);
        LinearLayout.LayoutParams t2lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        t2lp.topMargin = Ui.dpi(this, 10);
        emptyView.addView(t2, t2lp);
        FrameLayout.LayoutParams el = new FrameLayout.LayoutParams(
                Math.round(screenW * 0.66f), ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER);
        root.addView(emptyView, el);

        // 底部圆点
        dots = new LinearLayout(this);
        dots.setOrientation(LinearLayout.HORIZONTAL);
        dots.setGravity(Gravity.CENTER);
        dots.setVisibility(View.GONE);
        FrameLayout.LayoutParams dl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        dl.bottomMargin = Ui.dpi(this, 28);
        root.addView(dots, dl);

        // 底部小提示
        hint = Ui.text(this, "左右滑动切换专辑 · 点封面进入", 8.5f, Ui.TEXT3);
        hint.setGravity(Gravity.CENTER);
        hint.setVisibility(View.GONE);
        FrameLayout.LayoutParams hintLp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        hintLp.bottomMargin = Ui.dpi(this, 11);
        root.addView(hint, hintLp);

        setContentView(root);
        Ui.enter(root);
    }

    // ------------------------------------------------------------------ 数据

    private void reload() {
        // 扫目录 + 读进度都是磁盘 I/O，放后台线程；转场期间主线程不干活，返回不卡
        final int seq = ++reloadSeq;
        final android.content.Context ctx = this;
        io.execute(new Runnable() {
            @Override
            public void run() {
                final List<Album> fresh = Album.scan(ctx);
                StringBuilder sb = new StringBuilder();
                for (Album a : fresh) sb.append(a.name).append(':').append(a.unfinishedCount(ctx)).append(';');
                final String sig = sb.toString();
                mainH.post(new Runnable() {
                    @Override
                    public void run() {
                        if (seq != reloadSeq) return;
                        applyReload(fresh, sig);
                    }
                });
            }
        });
    }

    private void applyReload(List<Album> fresh, String sig) {
        albums.clear();
        albums.addAll(fresh);
        if (albums.isEmpty()) {
            header.setText("耳读");
            emptyView.setVisibility(View.VISIBLE);
            deck.setVisibility(View.INVISIBLE);
            dots.setVisibility(View.GONE);
            hint.setVisibility(View.GONE);
            lastSig = "";
            return;
        }
        emptyView.setVisibility(View.GONE);
        deck.setVisibility(View.VISIBLE);
        int keep = -1;
        if (lastAlbum != null) {
            for (int i = 0; i < albums.size(); i++) {
                if (albums.get(i).name.equals(lastAlbum)) {
                    keep = i;
                    break;
                }
            }
        }
        idx = keep >= 0 ? keep : Math.max(0, Math.min(idx, albums.size() - 1));
        header.setText("耳读 · " + albums.size() + " 张专辑");
        hint.setVisibility(View.VISIBLE);
        String full = idx + "|" + sig;
        if (!full.equals(lastSig) || deck.getChildCount() == 0) {
            render();
            lastSig = full;
        } else {
            updateDots();
        }
    }

    // ------------------------------------------------------------------ 卡片渲染

    private void render() {
        deck.removeAllViews();
        curView = prevView = nextView = null;
        curShadow = null;
        dragP = 0f;
        dragDir = 0;
        if (albums.isEmpty()) return;

        if (idx > 0) {
            prevView = buildCard(albums.get(idx - 1));
            addCard(prevView, -baseOff, NEIGHBOR_SCALE, NEIGHBOR_ALPHA);
        }
        if (idx < albums.size() - 1) {
            nextView = buildCard(albums.get(idx + 1));
            addCard(nextView, baseOff, NEIGHBOR_SCALE, NEIGHBOR_ALPHA);
        }
        // 投影先铺底（独立节点，翻转时不跟着转），再叠当前卡
        curShadow = buildShadow();
        FrameLayout.LayoutParams slp = new FrameLayout.LayoutParams(coverPx, coverPx, Gravity.CENTER);
        deck.addView(curShadow, slp);
        curView = buildCard(albums.get(idx));
        curView.setCameraDistance(coverPx * 4.0f);
        addCard(curView, 0f, 1f, 1f);
        updateDots();
    }

    /** 卡片投影：封面下方一团柔和黑影，翻转时只淡入淡出 + 轻微位移，不参与 rotateY。 */
    private View buildShadow() {
        View s = new View(this);
        s.setBackground(Ui.round(0x66000000, Ui.dpi(this, 24)));
        s.setTranslationY(-Ui.dp(this, 16));
        s.setScaleX(0.94f);
        s.setScaleY(0.94f);
        s.setAlpha(0.55f);
        return s;
    }

    private void addCard(View v, float tx, float scale, float alpha) {
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER);
        deck.addView(v, lp);
        v.setCameraDistance(coverPx * 4.0f);
        v.setTranslationX(tx);
        v.setScaleX(scale);
        v.setScaleY(scale);
        v.setAlpha(alpha);
    }

    private View buildCard(Album a) {
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setGravity(Gravity.CENTER_HORIZONTAL);

        // 封面
        FrameLayout coverWrap = new FrameLayout(this);
        Bitmap bm = Ui.coverRounded(this, a.coverFile(), coverPx, 22);
        if (bm != null) {
            ImageView iv = new ImageView(this);
            iv.setImageBitmap(bm);
            iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
            coverWrap.addView(iv, new FrameLayout.LayoutParams(coverPx, coverPx));
        } else {
            View ph = new View(this);
            ph.setBackground(Ui.placeholder(Ui.dpi(this, 22)));
            coverWrap.addView(ph, new FrameLayout.LayoutParams(coverPx, coverPx));
            TextView ini = Ui.medium(this, Ui.firstChar(a.name), 46f, 0xE6FFFFFF);
            ini.setGravity(Gravity.CENTER);
            coverWrap.addView(ini, new FrameLayout.LayoutParams(coverPx, coverPx));
        }

        col.addView(coverWrap, new LinearLayout.LayoutParams(coverPx, coverPx));

        // 专辑名
        int titleW = Math.round(screenW * 0.74f);
        TextView title = Ui.medium(this, a.name, 12.5f, Ui.TEXT);
        title.setGravity(Gravity.CENTER);
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        title.setLineSpacing(0, 1.05f);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(titleW, ViewGroup.LayoutParams.WRAP_CONTENT);
        tlp.topMargin = Ui.dpi(this, 8);
        col.addView(title, tlp);

        // 集数 / 进度
        int done = a.size() - a.unfinishedCount(this);
        StringBuilder meta = new StringBuilder();
        meta.append(a.size()).append(" 集");
        if (done > 0 && done < a.size()) meta.append(" · 已听 ").append(done).append(" 集");
        else if (done > 0) meta.append(" · 全部听完");
        TextView mt = Ui.text(this, meta.toString(), 9f, Ui.TEXT2);
        mt.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mlp.topMargin = Ui.dpi(this, 4);
        col.addView(mt, mlp);

        return col;
    }

    private void updateDots() {
        dots.removeAllViews();
        int n = albums.size();
        dots.setVisibility(n > 1 ? View.VISIBLE : View.GONE);
        for (int i = 0; i < n; i++) {
            boolean on = i == idx;
            View d = new View(this);
            d.setBackground(Ui.round(on ? Ui.ACCENT : 0xFF48484A, Ui.dp(this, 3)));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    Ui.dpi(this, on ? 17 : 6), Ui.dpi(this, 6));
            lp.setMargins(Ui.dpi(this, 3), 0, Ui.dpi(this, 3), 0);
            dots.addView(d, lp);
        }
    }

    // ------------------------------------------------------------------ 手势

    private boolean onDeckTouch(MotionEvent e) {
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                // 可打断：翻面/回弹进行中再按下，立即取消并落定，不锁手
                if (flipAnim != null && flipAnim.isRunning()) flipAnim.cancel();
                if (springAnim != null && springAnim.isRunning()) springAnim.cancel();
                downX = e.getX();
                downY = e.getY();
                dragging = false;
                dragP = 0f;
                dragDir = 0;
                if (vt == null) vt = VelocityTracker.obtain();
                else vt.clear();
                vt.addMovement(e);
                return true;

            case MotionEvent.ACTION_MOVE:
                if (vt != null) vt.addMovement(e);
                if (curView == null) return true;
                float dx = e.getX() - downX;
                float dy = e.getY() - downY;
                if (!dragging && Math.abs(dx) > touchSlop && Math.abs(dx) > Math.abs(dy)) {
                    dragging = true;
                }
                if (dragging) applyDrag(dx);
                return true;

            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                boolean up = e.getActionMasked() == MotionEvent.ACTION_UP;
                float dx2 = e.getX() - downX;
                float vx = 0;
                if (vt != null) {
                    vt.addMovement(e);
                    vt.computeCurrentVelocity(1000);
                    vx = vt.getXVelocity();
                    vt.recycle();
                    vt = null;
                }
                if (!dragging) {
                    if (up && curView != null && hitCard(e.getX(), e.getY())) openCurrent();
                    else settleBack();
                    return true;
                }
                dragging = false;
                // 翻转模式：松手按进度/速度补齐或回退（手指就是时间轴）
                if (flipMode() && dragDir != 0) {
                    boolean has = dragDir > 0 ? idx < albums.size() - 1 : idx > 0;
                    boolean velOk = dragDir > 0 ? vx < -650f : vx > 650f;
                    if (up && has && (dragP > 0.32f || velOk)) {
                        startCarousel(dragDir, dragP);
                    } else {
                        springCarouselBack();
                    }
                    dragDir = 0;
                    return true;
                }
                float th = screenW * 0.22f;
                if (up && (dx2 < -th || vx < -650f) && idx < albums.size() - 1) go(1);
                else if (up && (dx2 > th || vx > 650f) && idx > 0) go(-1);
                else settleBack();
                return true;
        }
        return false;
    }

    private boolean flipMode() {
        return Progress.flipStyle(this) == 0 && !Ui.reduce(this);
    }

    private boolean hitCard(float x, float y) {
        if (curView == null) return false;
        float l = curView.getLeft() + curView.getTranslationX();
        float t = curView.getTop() + curView.getTranslationY();
        return x >= l && x <= l + curView.getWidth() && y >= t && y <= t + curView.getHeight();
    }

    private void applyDrag(float dx) {
        if (flipMode()) {
            applyCarouselDrag(dx);
            return;
        }
        // 轻快滑动模式：位移跟手
        if ((dx > 0 && prevView == null) || (dx < 0 && nextView == null)) dx *= 0.28f;
        float off = baseOff;
        curView.setTranslationX(dx);
        float dragT = Math.min(1f, Math.abs(dx) / off);
        curView.setScaleX(1f - 0.08f * dragT);
        curView.setScaleY(1f - 0.08f * dragT);

        if (dx < 0 && nextView != null) {
            float t = Math.min(1f, -dx / off);
            nextView.setTranslationX(off + dx);
            nextView.setScaleX(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * t);
            nextView.setScaleY(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * t);
            nextView.setAlpha(NEIGHBOR_ALPHA + (1f - NEIGHBOR_ALPHA) * t);
        } else if (dx > 0 && prevView != null) {
            float t = Math.min(1f, dx / off);
            prevView.setTranslationX(-off + dx);
            prevView.setScaleX(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * t);
            prevView.setScaleY(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * t);
            prevView.setAlpha(NEIGHBOR_ALPHA + (1f - NEIGHBOR_ALPHA) * t);
        }
    }

    /**
     * 手势驱动轮播：当前卡跟手划走（向左/右移出 + 侧转淡出），
     * 目标卡从另一侧「翻转进场」（rotationY 70°→0 + 位移归中 + 放大提亮）。
     * 两张都是已建好的独立 View，纯 transform，弱机也顺。
     */
    private void applyCarouselDrag(float dx) {
        int dir = dx < 0 ? 1 : -1;
        View in = dir > 0 ? nextView : prevView;
        boolean has = in != null;
        float adx = Math.abs(dx);
        if (!has) adx *= 0.28f; // 到头了给阻尼
        float p = Math.min(1f, adx / baseOff);
        dragP = p;
        dragDir = dir;

        // 当前卡：跟手位移 + 侧转 + 淡出缩小
        curView.setTranslationX(dx);
        curView.setRotationY(-dir * 70f * p);
        curView.setScaleX(1f - 0.10f * p);
        curView.setScaleY(1f - 0.10f * p);
        curView.setAlpha(1f - 0.7f * p);
        if (curShadow != null) {
            curShadow.setTranslationX(dx);
            curShadow.setAlpha(0.55f * (1f - p));
        }
        // 目标卡：从侧边翻转进场
        if (has) {
            in.setTranslationX(dir * baseOff + dx);
            in.setRotationY(dir * 70f * (1f - p));
            in.setScaleX(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * p);
            in.setScaleY(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * p);
            in.setAlpha(NEIGHBOR_ALPHA + (1f - NEIGHBOR_ALPHA) * p);
        }
    }

    /** 按进度 p 摆放双卡（拖拽与补齐/回弹共用同一套映射）。 */
    private void poseCarousel(int dir, float p, float dx) {
        View in = dir > 0 ? nextView : prevView;
        curView.setTranslationX(dx);
        curView.setRotationY(-dir * 70f * p);
        curView.setScaleX(1f - 0.10f * p);
        curView.setScaleY(1f - 0.10f * p);
        curView.setAlpha(1f - 0.7f * p);
        if (curShadow != null) {
            curShadow.setTranslationX(dx);
            curShadow.setAlpha(0.55f * (1f - p));
        }
        if (in != null) {
            in.setTranslationX(dir * baseOff + dx);
            in.setRotationY(dir * 70f * (1f - p));
            in.setScaleX(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * p);
            in.setScaleY(NEIGHBOR_SCALE + (1f - NEIGHBOR_SCALE) * p);
            in.setAlpha(NEIGHBOR_ALPHA + (1f - NEIGHBOR_ALPHA) * p);
        }
    }

    /** 拖拽不够阈值：双卡弹簧回原位（当前卡归中、目标卡退回侧边）。 */
    private void springCarouselBack() {
        if (curView == null) return;
        if (springAnim != null) springAnim.cancel();
        float from = dragP;
        final int dir = dragDir != 0 ? dragDir : 1;
        springAnim = ValueAnimator.ofFloat(from, 0f);
        springAnim.setDuration(320);
        springAnim.setInterpolator(Ui.settle());
        springAnim.addUpdateListener(new ValueAnimator.AnimatorUpdateListener() {
            @Override
            public void onAnimationUpdate(ValueAnimator anim) {
                float p = (float) anim.getAnimatedValue();
                poseCarousel(dir, p, -dir * baseOff * p);
            }
        });
        springAnim.addListener(new android.animation.AnimatorListenerAdapter() {
            @Override
            public void onAnimationEnd(android.animation.Animator animation) {
                render();
            }
        });
        springAnim.start();
    }

    private void settleBack() {
        if (curView != null) {
            curView.animate().translationX(0f).rotationY(0f).rotationX(0f)
                    .scaleX(1f).scaleY(1f).alpha(1f)
                    .setDuration(320).setInterpolator(Ui.settle()).start();
        }
        if (nextView != null) {
            nextView.animate().translationX(baseOff).scaleX(NEIGHBOR_SCALE).scaleY(NEIGHBOR_SCALE)
                    .alpha(NEIGHBOR_ALPHA).setDuration(320).setInterpolator(Ui.settle()).start();
        }
        if (prevView != null) {
            prevView.animate().translationX(-baseOff).scaleX(NEIGHBOR_SCALE).scaleY(NEIGHBOR_SCALE)
                    .alpha(NEIGHBOR_ALPHA).setDuration(320).setInterpolator(Ui.settle()).start();
        }
    }

    /**
     * dir = +1 下一张，-1 上一张。表冠 / 轻快滑动模式的切卡入口。
     * 减弱动态 → 200ms 淡入淡出；机上开关切到轻快滑动 → goSlide；否则完整 3D 翻面。
     */
    private void go(final int dir) {
        if (curView == null) return;
        if (Ui.reduce(this)) {
            goFade(dir);
            return;
        }
        if (Progress.flipStyle(this) == 1) {
            goSlide(dir);
            return;
        }
        startCarousel(dir, 0f);
    }

    /**
     * 双卡轮播切卡：当前卡划走（移出+侧转+淡出），目标卡从另一侧翻转进场（70°→0+归中+放大）。
     * fromP &gt; 0 时从手势当前进度补齐（时长按比例，不跳帧）。单窗口纯 transform，弱机顺。
     */
    private void startCarousel(final int dir, float fromP) {
        if ((dir > 0 && idx >= albums.size() - 1) || (dir < 0 && idx <= 0)) {
            springCarouselBack();
            return;
        }
        View in = dir > 0 ? nextView : prevView;
        if (in == null) {
            springCarouselBack();
            return;
        }
        animating = true;
        Ui.click(this);
        if (flipAnim != null) flipAnim.cancel();
        flipAnim = ValueAnimator.ofFloat(fromP, 1f);
        flipAnim.setDuration(Math.max(240L, (long) (420 * (1f - fromP))));
        flipAnim.setInterpolator(Ui.ease());
        flipAnim.addUpdateListener(new ValueAnimator.AnimatorUpdateListener() {
            @Override
            public void onAnimationUpdate(ValueAnimator anim) {
                float p = (float) anim.getAnimatedValue();
                poseCarousel(dir, p, -dir * baseOff * p);
            }
        });
        flipAnim.addListener(new android.animation.AnimatorListenerAdapter() {
            @Override
            public void onAnimationEnd(android.animation.Animator animation) {
                animating = false;
                idx = Math.max(0, Math.min(albums.size() - 1, idx + dir));
                render();
            }
        });
        flipAnim.start();
    }

    /** 减弱动态降级：200ms 淡出 → 换卡 → 200ms 淡入，不做位移旋转。 */
    private void goFade(final int dir) {
        if ((dir > 0 && idx >= albums.size() - 1) || (dir < 0 && idx <= 0)) return;
        animating = true;
        Ui.click(this);
        idx += dir;
        curView.animate().alpha(0f).setDuration(200).withEndAction(new Runnable() {
            @Override
            public void run() {
                render();
                if (curView != null) {
                    curView.setAlpha(0f);
                    curView.animate().alpha(1f).setDuration(200)
                            .withEndAction(new Runnable() {
                                @Override
                                public void run() {
                                    animating = false;
                                }
                            }).start();
                } else {
                    animating = false;
                }
            }
        }).start();
    }

    /** 克制版切卡（fallback）：离场位移+缩 0.94+淡出 240ms，进场弹簧落位 300ms，分层清楚、最稳。 */
    private void goSlide(final int dir) {
        final View out = curView;
        final View in = dir > 0 ? nextView : prevView;
        if (in == null) {
            settleBack();
            return;
        }
        animating = true;
        Ui.click(this);
        final float target = dir > 0 ? -screenW * 1.02f : screenW * 1.02f;
        out.animate().translationX(target).scaleX(0.94f).scaleY(0.94f).alpha(0f)
                .setDuration(240).setInterpolator(Ui.exit()).start();
        in.animate().translationX(0f).scaleX(1f).scaleY(1f).alpha(1f)
                .setDuration(300).setInterpolator(Ui.ease())
                .withEndAction(new Runnable() {
                    @Override
                    public void run() {
                        animating = false;
                        idx = Math.max(0, Math.min(albums.size() - 1, idx + dir));
                        render();
                    }
                }).start();
    }

    /** 当前卡的封面容器（共享元素转场的起点）。 */
    private View currentCover() {
        if (!(curView instanceof LinearLayout)) return null;
        return ((LinearLayout) curView).getChildAt(0);
    }

    /**
     * 点封面进专辑（spatial-motion「共享元素转场」）：同一张封面作为视觉桥梁连续变换过去，
     * 首页其余内容退后（scale 0.96）；同时留一张整页快照给专辑页的视差返回当底层。
     */
    private void openCurrent() {
        if (albums.isEmpty()) return;
        lastAlbum = albums.get(idx).name;
        Intent i = new Intent(this, AlbumActivity.class);
        i.putExtra(AlbumActivity.EXTRA_ALBUM, lastAlbum);
        SpatialNav.snapshot(this);
        View cover = currentCover();
        if (cover != null && !Ui.reduce(this)) {
            cover.setTransitionName("album_cover");
            ActivityOptions opts = ActivityOptions.makeSceneTransitionAnimation(this, cover, "album_cover");
            startActivity(i, opts.toBundle());
        } else {
            startActivity(i);
            overridePendingTransition(0, 0);
        }
    }

    /**
     * 转表冠也能切专辑：真机往上转（v&lt;0）→ 下一张，和字幕/音量方向统一。
     * 真机 AXIS_SCROLL 是脉冲累计值（每 0.01303 约 1 个脉冲）。
     * v1.2.1 降敏：累计约 0.70（≈54 个脉冲，比原来多一倍）才切一张，
     * 且两次切换之间至少隔 420ms，快转也不会连跳；切成功带「咔」震动。
     */
    @Override
    public boolean onGenericMotionEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_SCROLL) {
            float v = event.getAxisValue(MotionEvent.AXIS_SCROLL);
            if (Math.abs(v) > 0.001f) {
                crownAccum += -v; // 往上转（v<0）→ 正 → 下一张
                final float TH = 0.70f;
                long now = android.os.SystemClock.uptimeMillis();
                if (!animating && now - lastCrownSwitch >= 420) {
                    if (crownAccum >= TH) {
                        crownAccum = 0f;
                        lastCrownSwitch = now;
                        go(1);
                    } else if (crownAccum <= -TH) {
                        crownAccum = 0f;
                        lastCrownSwitch = now;
                        go(-1);
                    }
                } else {
                    // 动画中 / 冷却中：只记一点，别一次转很多后连跳
                    if (crownAccum > TH) crownAccum = TH;
                    else if (crownAccum < -TH) crownAccum = -TH;
                }
                return true;
            }
        }
        return super.onGenericMotionEvent(event);
    }
}