package com.earread.podcast.ui;

import android.animation.ValueAnimator;
import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.VelocityTracker;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.earread.podcast.data.Episode;
import com.earread.podcast.data.EpisodeStore;
import com.earread.podcast.data.Summary;

import java.util.Locale;

/**
 * AI 总结页（圆屏）—— spatial-motion「空间景深模态卡」完整落地：
 *  - 透明窗：底下的专辑页 / 播放页透出来，同步缩到 0.92 + 切 28dp 圆角（退后一层）；
 *  - 遮罩只改 opacity 压暗 34%，不动底层 filter；
 *  - 总结卡从下方浮起 80dp + 缩放淡入 380ms 弹簧，上圆角 28dp；
 *  - 下拉 1:1 跟手：位移 &gt; 30% 屏高或速度 &gt; 0.8px/ms 关闭，否则弹簧回位；
 *  - 返回 / 关闭与打开对称，底层同步还原，不瞬间复位。
 *
 * 转表冠或手指滑动都能上下滚（往上转 = 往后看）。
 */
public class SummaryActivity extends Activity {
    public static final String EXTRA_ID = "id";

    private ScrollView scroll;
    private View scrim;
    private View behind;      // 底层页面的内容根（同进程直接拿来缩放）
    private float crownAccum = 0f;

    private int screenH;
    private int slop;
    private float mDownX, mDownY;
    private boolean draggingModal, closing;
    private VelocityTracker mvt;
    private ValueAnimator depthAnim;
    private float curDepth = 0f;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Ui.immersive(getWindow());
        String id = getIntent() == null ? null : getIntent().getStringExtra(EXTRA_ID);
        Episode ep = EpisodeStore.find(this, id);
        Summary sm = ep == null ? null : Summary.load(ep.dir);
        if (ep == null || sm == null) {
            finish();
            return;
        }
        screenH = getResources().getDisplayMetrics().heightPixels;
        slop = ViewConfiguration.get(this).getScaledTouchSlop();
        behind = SpatialNav.behindRoot();
        buildUi(ep, sm);
    }

    private void buildUi(Episode ep, Summary sm) {
        FrameLayout root = new FrameLayout(this);
        // 透明窗：底层透出来做景深；万一拿不到底层（异常入口）退回不透明黑底
        root.setBackgroundColor(behind != null ? Color.TRANSPARENT : Color.BLACK);

        // 压暗遮罩：只动 opacity（34%），不用 filter，性能稳
        scrim = new View(this);
        scrim.setBackgroundColor(Color.BLACK);
        scrim.setAlpha(0f);
        root.addView(scrim, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.setVerticalScrollBarEnabled(false);
        scroll.setOverScrollMode(View.OVER_SCROLL_NEVER);
        scroll.setPadding(Ui.dpi(this, 22), Ui.dpi(this, 44), Ui.dpi(this, 22), Ui.dpi(this, 48));

        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(col, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 来源徽章：在线 AI 总结写模型名；本地离线摘录用暖色区分
        String badge;
        int badgeColor;
        if (sm.isApi()) {
            badge = sm.model.isEmpty() ? "AI 总结" : "AI 总结 · " + sm.model;
            badgeColor = Ui.ACCENT;
        } else {
            badge = "AI 摘录 · 离线";
            badgeColor = Ui.ORANGE;
        }
        TextView tag = Ui.medium(this, badge, 8.5f, badgeColor);
        tag.setGravity(Gravity.CENTER);
        tag.setPadding(Ui.dpi(this, 9), Ui.dpi(this, 4), Ui.dpi(this, 9), Ui.dpi(this, 4));
        tag.setBackground(Ui.round(Ui.FILL, Ui.dp(this, 20)));
        tag.setMaxLines(1);
        tag.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tlp.gravity = Gravity.CENTER_HORIZONTAL;
        col.addView(tag, tlp);

        // 这一集叫什么（小灰字，一行）
        TextView title = Ui.text(this, ep.title == null ? "" : ep.title, 8.5f, Ui.TEXT3);
        title.setGravity(Gravity.CENTER);
        title.setMaxLines(1);
        title.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams ttl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        ttl.topMargin = Ui.dpi(this, 6);
        col.addView(title, ttl);

        // 一句话总览
        if (!sm.tldr.trim().isEmpty()) {
            TextView tldr = Ui.medium(this, sm.tldr, 12f, Ui.TEXT);
            tldr.setLineSpacing(0, 1.16f);
            tldr.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.topMargin = Ui.dpi(this, 12);
            col.addView(tldr, lp);
        }

        // 要点列表
        if (!sm.points.isEmpty()) {
            View divider = new View(this);
            divider.setBackgroundColor(Ui.SEPARATOR);
            LinearLayout.LayoutParams dl = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, Ui.dpi(this, 0.5f)));
            dl.topMargin = Ui.dpi(this, 14);
            dl.bottomMargin = Ui.dpi(this, 3);
            col.addView(divider, dl);
            for (int i = 0; i < sm.points.size(); i++) {
                col.addView(buildPoint(i + 1, sm.points.get(i)));
            }
        }

        // 总结内容坐在一张「上圆角深灰卡片」里，从屏幕下方浮上来
        scroll.setBackground(Ui.roundTop(Ui.CARD, Ui.dpi(this, 28)));
        FrameLayout.LayoutParams sheetLp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        sheetLp.topMargin = Ui.dpi(this, 10);
        root.addView(scroll, sheetLp);
        setContentView(root);

        // 打开：卡浮起 + 遮罩压暗 + 底层退后，三者同步 380ms
        Ui.enterModal(scroll);
        scrim.animate().alpha(0.34f).setDuration(Ui.reduce(this) ? 200 : 380)
                .setInterpolator(Ui.ease()).start();
        animateDepth(1f, Ui.reduce(this) ? 200 : 380);

        scroll.post(new Runnable() {
            @Override
            public void run() {
                scroll.scrollTo(0, 0);
            }
        });
    }

    /** 一条要点：「01」青色小号 + 正文。 */
    private View buildPoint(int n, String text) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(Ui.dpi(this, 4), Ui.dpi(this, 7), Ui.dpi(this, 4), Ui.dpi(this, 7));

        TextView num = Ui.medium(this, String.format(Locale.US, "%02d", n), 9.5f, Ui.ACCENT);
        row.addView(num, new LinearLayout.LayoutParams(
                Ui.dpi(this, 22), ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView body = Ui.text(this, text, 10.5f, 0xFFD1D1D6);
        body.setLineSpacing(0, 1.16f);
        row.addView(body, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        return row;
    }

    // ------------------------------------------------------------------ 景深与手势

    /** 底层退后程度 0..1（scale 1→0.92 + 圆角 0→28dp），动画插值。 */
    private void animateDepth(float target, long dur) {
        if (behind == null) return;
        if (depthAnim != null) depthAnim.cancel();
        depthAnim = ValueAnimator.ofFloat(curDepth, target);
        depthAnim.setDuration(dur);
        depthAnim.setInterpolator(Ui.ease());
        depthAnim.addUpdateListener(new ValueAnimator.AnimatorUpdateListener() {
            @Override
            public void onAnimationUpdate(ValueAnimator anim) {
                curDepth = (float) anim.getAnimatedValue();
                SpatialNav.setBehindDepth(behind, curDepth);
            }
        });
        depthAnim.start();
    }

    private void setDepthInstant(float p) {
        if (depthAnim != null) depthAnim.cancel();
        curDepth = p;
        SpatialNav.setBehindDepth(behind, p);
    }

    /**
     * 下拉 1:1 跟手关闭：滚动到顶后继续下拉即拖动整张模态卡，
     * 底层随进度回弹变亮（scale 0.92→1、遮罩 34%→0）。
     */
    @Override
    public boolean dispatchTouchEvent(MotionEvent e) {
        if (closing) return true;
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                mDownX = e.getX();
                mDownY = e.getY();
                draggingModal = false;
                if (mvt == null) mvt = VelocityTracker.obtain();
                else mvt.clear();
                mvt.addMovement(e);
                break;

            case MotionEvent.ACTION_MOVE:
                if (mvt != null) mvt.addMovement(e);
                if (!draggingModal && scroll != null && scroll.getScrollY() == 0) {
                    float dy = e.getY() - mDownY;
                    float dx = e.getX() - mDownX;
                    if (dy > slop && dy > Math.abs(dx)) draggingModal = true;
                }
                if (draggingModal) {
                    float dy = Math.max(0f, e.getY() - mDownY);
                    float p = Math.min(1f, dy / screenH);
                    scroll.setTranslationY(dy);          // 1:1 跟手
                    scrim.setAlpha(0.34f * (1f - p));    // 越拉越亮
                    setDepthInstant(1f - p);             // 底层越拉越回弹
                    return true;
                }
                break;

            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (draggingModal) {
                    draggingModal = false;
                    float dy = Math.max(0f, e.getY() - mDownY);
                    float vy = 0f;
                    if (mvt != null) {
                        mvt.addMovement(e);
                        mvt.computeCurrentVelocity(1000);
                        vy = mvt.getYVelocity() / 1000f; // px/ms
                    }
                    boolean up = e.getActionMasked() == MotionEvent.ACTION_UP;
                    if (up && (dy > screenH * 0.3f || vy > 0.8f)) {
                        closeByGesture();
                    } else {
                        // 不够阈值：弹簧回位，底层同步压回去
                        scroll.animate().translationY(0f).setDuration(320)
                                .setInterpolator(Ui.settle()).start();
                        scrim.animate().alpha(0.34f).setDuration(320)
                                .setInterpolator(Ui.settle()).start();
                        animateDepth(1f, 320);
                    }
                    return true;
                }
                break;
        }
        return super.dispatchTouchEvent(e);
    }

    /** 下拉达标：顺着手指方向补出屏幕，底层同步还原，然后无转场 finish。 */
    private void closeByGesture() {
        closing = true;
        long dur = Ui.reduce(this) ? 200 : 260;
        scroll.animate().translationY(screenH * 1.05f).setDuration(dur)
                .setInterpolator(Ui.exit()).start();
        scrim.animate().alpha(0f).setDuration(dur).setInterpolator(Ui.exit()).start();
        animateDepth(0f, dur);
        scroll.postDelayed(new Runnable() {
            @Override
            public void run() {
                finish();
                overridePendingTransition(0, 0);
            }
        }, dur);
    }

    /** 返回键：与打开对称收起（下沉 80dp + 淡出 + 缩 0.96），底层同步还原。 */
    @Override
    public void onBackPressed() {
        if (closing) return;
        closing = true;
        long dur = Ui.reduce(this) ? 200 : 260;
        scroll.animate().translationY(Ui.dp(this, 80)).alpha(0f)
                .scaleX(0.96f).scaleY(0.96f).setDuration(dur)
                .setInterpolator(Ui.exit()).start();
        scrim.animate().alpha(0f).setDuration(dur).setInterpolator(Ui.exit()).start();
        animateDepth(0f, dur);
        scroll.postDelayed(new Runnable() {
            @Override
            public void run() {
                finish();
                overridePendingTransition(0, 0);
            }
        }, dur);
    }

    @Override
    protected void onDestroy() {
        if (depthAnim != null) depthAnim.cancel();
        if (mvt != null) {
            mvt.recycle();
            mvt = null;
        }
        // 安全兜底：无论怎么退出，底层一定恢复原样
        SpatialNav.setBehindDepth(behind, 0f);
        super.onDestroy();
    }

    /**
     * 转表冠滚动：和字幕表同一套脉冲量纲与方向（往上转 v&lt;0 → 内容往下翻＝往后看）。
     * 拦 dispatch 而不是 onGenericMotionEvent，保证表冠事件一定落到总结页手里。
     */
    @Override
    public boolean dispatchGenericMotionEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_SCROLL && scroll != null && !closing) {
            float v = event.getAxisValue(MotionEvent.AXIS_SCROLL);
            if (Math.abs(v) > 0.001f) {
                crownAccum += Ui.dp(this, -v * 140f);
                if (Math.abs(crownAccum) >= 4f) {
                    int d = (int) crownAccum;
                    crownAccum -= d;
                    scroll.smoothScrollBy(0, d);
                    Ui.tick(this); // 滚动轻刻度震（内部节流）
                }
                return true;
            }
        }
        return super.dispatchGenericMotionEvent(event);
    }
}