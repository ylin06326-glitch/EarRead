package com.earread.podcast.ui;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.text.TextUtils;
import android.transition.ChangeBounds;
import android.transition.TransitionSet;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import com.earread.podcast.data.Album;
import com.earread.podcast.data.Episode;
import com.earread.podcast.data.Progress;

/**
 * 专辑页：一张专辑的封面头图 + 下面列出这个专辑里的全部单集，点单集进播放页。
 * 入场走「共享元素转场」：首页那张封面连续变换成这里的头图，其余内容错峰淡入；
 * 返回按钮反向播放共享元素；左边缘右滑走「视差侧滑返回」。
 */
public class AlbumActivity extends Activity {
    public static final String EXTRA_ALBUM = "album";

    private String albumName;
    private ScrollView scroll;
    private LinearLayout list;
    private FrameLayout root;
    private SpatialNav.Parallax nav;
    private boolean firstLoad = true;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().requestFeature(Window.FEATURE_CONTENT_TRANSITIONS);
        // 共享元素入场：封面位置/尺寸连续插值，460ms 弹簧
        TransitionSet enter = new TransitionSet();
        enter.addTransition(new ChangeBounds());
        enter.setDuration(380);
        enter.setInterpolator(Ui.ease());
        getWindow().setSharedElementEnterTransition(enter);
        getWindow().setEnterTransition(null);
        getWindow().setReturnTransition(null);
        getWindow().setExitTransition(null);
        getWindow().setReenterTransition(null);

        Ui.immersive(getWindow());
        albumName = getIntent() == null ? null : getIntent().getStringExtra(EXTRA_ALBUM);
        buildUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        SpatialNav.registerBehind(root);
        SpatialNav.setBehindDepth(root, 0f); // 模态退场后的安全复位
        reload();
    }

    private void buildUi() {
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.setVerticalScrollBarEnabled(false);
        scroll.setOverScrollMode(View.OVER_SCROLL_NEVER);
        scroll.setPadding(Ui.dpi(this, 18), Ui.dpi(this, 40), Ui.dpi(this, 18), Ui.dpi(this, 46));

        list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(list, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        root.addView(scroll, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        nav = new SpatialNav.Parallax(this, root);
        setContentView(nav.shell());
    }

    /** 视差侧滑返回先于页面手势接管（左边缘热区右滑）。 */
    @Override
    public boolean dispatchTouchEvent(MotionEvent e) {
        if (nav != null && nav.onTouch(e)) {
            if (nav.pullEngaged()) {
                MotionEvent c = MotionEvent.obtain(e);
                c.setAction(MotionEvent.ACTION_CANCEL);
                super.dispatchTouchEvent(c);
                c.recycle();
            }
            return true;
        }
        return super.dispatchTouchEvent(e);
    }

    @Override
    public void onBackPressed() {
        goBack();
    }

    /** 返回主页：不走跨窗口返回转场（弱机掉帧），plain finish + 主页单窗口轻量落定。 */
    private void goBack() {
        MainActivity.sReturnSettle = true;
        finish();
        overridePendingTransition(0, 0);
    }

    private void reload() {
        Album album = Album.find(this, albumName);
        list.removeAllViews();
        if (album == null) {
            finish();
            return;
        }

        // 顶部：返回全部专辑
        TextView back = Ui.medium(this, "‹ 全部专辑", 9f, Ui.TEXT2);
        back.setGravity(Gravity.CENTER);
        back.setPadding(Ui.dpi(this, 10), Ui.dpi(this, 4), Ui.dpi(this, 10), Ui.dpi(this, 4));
        back.setBackground(Ui.rippleOn(Ui.round(Ui.FILL, Ui.dp(this, 20)), Ui.RIPPLE));
        back.setClickable(true);
        back.setFocusable(true);
        back.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                goBack();
            }
        });
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        blp.gravity = Gravity.CENTER_HORIZONTAL;
        blp.bottomMargin = Ui.dpi(this, 12);
        list.addView(back, blp);

        // 专辑头：封面 + 名字 + 集数 / 时长
        LinearLayout head = new LinearLayout(this);
        head.setOrientation(LinearLayout.HORIZONTAL);
        head.setGravity(Gravity.CENTER_VERTICAL);

        int thumb = Ui.dpi(this, 56);
        FrameLayout cover = coverBox(album.coverFile(), thumb, 16, Ui.firstChar(album.name));
        cover.setTransitionName("album_cover"); // 共享元素：和首页封面是同一座桥
        head.addView(cover, new LinearLayout.LayoutParams(thumb, thumb));

        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        clp.leftMargin = Ui.dpi(this, 11);

        TextView title = Ui.medium(this, album.name, 12.5f, Ui.TEXT);
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        title.setLineSpacing(0, 1.08f);
        col.addView(title);

        int done = album.size() - album.unfinishedCount(this);
        StringBuilder meta = new StringBuilder();
        meta.append(album.size()).append(" 集");
        if (done > 0) meta.append(" · 已听 ").append(done).append(" 集");
        if (totalMs(album) > 0) meta.append(" · ").append(totalTime(album));
        TextView mt = Ui.text(this, meta.toString(), 8.5f, Ui.TEXT2);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mlp.topMargin = Ui.dpi(this, 5);
        col.addView(mt, mlp);

        head.addView(col, clp);

        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hlp.bottomMargin = Ui.dpi(this, 12);
        list.addView(head, hlp);

        // 分割提示
        TextView sec = Ui.medium(this, "单集", 9f, Ui.TEXT3);
        sec.setLetterSpacing(0.08f);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        slp.leftMargin = Ui.dpi(this, 4);
        slp.bottomMargin = Ui.dpi(this, 6);
        list.addView(sec, slp);

        final Album fa = album;
        Runnable buildRows = new Runnable() {
            @Override
            public void run() {
                for (int i = 0; i < fa.episodes.size(); i++) {
                    list.addView(buildRow(fa.episodes.get(i), fa));
                }
                // 其余内容错峰淡入 + 上移 12dp（head 是共享元素落点，不参与）
                if (!Ui.reduce(AlbumActivity.this)) {
                    int k = 0;
                    for (int i = 0; i < list.getChildCount(); i++) {
                        if (i == 1) continue;
                        View child = list.getChildAt(i);
                        child.setAlpha(0f);
                        child.setTranslationY(Ui.dp(AlbumActivity.this, 12));
                        child.animate().alpha(1f).translationY(0f)
                                .setStartDelay(k * 50L).setDuration(300)
                                .setInterpolator(Ui.ease()).start();
                        k++;
                    }
                }
            }
        };
        if (firstLoad) {
            firstLoad = false;
            // 首入带共享元素转场：单集列表等转场结束再 inflate，避免转场期间主线程建列表掉帧
            scroll.postDelayed(buildRows, 380);
        } else {
            buildRows.run();
        }

        scroll.post(new Runnable() {
            @Override
            public void run() {
                scroll.scrollTo(0, 0);
            }
        });
    }

    private View buildRow(final Episode ep, Album album) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(Ui.dpi(this, 9), Ui.dpi(this, 8), Ui.dpi(this, 10), Ui.dpi(this, 8));
        row.setBackground(Ui.rippleOn(Ui.round(Ui.CARD, Ui.dp(this, 15)), Ui.RIPPLE));
        row.setClickable(true);
        row.setFocusable(true);

        // 小缩略图：单集封面优先，没有就用专辑封面，再没有用首字占位
        int thumb = Ui.dpi(this, 40);
        java.io.File f = ep.coverFile() != null ? ep.coverFile() : album.coverFile();
        FrameLayout box = coverBox(f, thumb, 11, Ui.firstChar(ep.title));
        row.addView(box, new LinearLayout.LayoutParams(thumb, thumb));

        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        clp.leftMargin = Ui.dpi(this, 9);

        TextView title = Ui.medium(this, ep.title, 11f, Ui.TEXT);
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        title.setLineSpacing(0, 1.08f);
        col.addView(title);

        long pos = Progress.position(this, ep.id);
        long dur = ep.durationMs;
        int pct = dur > 0 ? (int) Math.min(100, pos * 100 / dur) : 0;
        boolean done = dur > 0 && pos >= dur - 1500;

        StringBuilder meta = new StringBuilder();
        if (dur > 0) meta.append(Ui.fmtTime(dur));
        if (ep.lineCount > 0) {
            if (meta.length() > 0) meta.append(" · ");
            meta.append(ep.lineCount).append(" 句");
        }
        if (done) meta.append(" · 已听完");
        else if (pct > 0) meta.append(" · 已听 ").append(pct).append("%");
        else meta.append(" · 未开始");

        TextView mt = Ui.text(this, meta.toString(), 8.5f, Ui.TEXT2);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mlp.topMargin = Ui.dpi(this, 4);
        col.addView(mt, mlp);

        if (pct > 0 && !done) {
            ProgressBar pb = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
            pb.setMax(100);
            pb.setProgress(pct);
            pb.setProgressTintList(ColorStateList.valueOf(Ui.ACCENT));
            pb.setProgressBackgroundTintList(ColorStateList.valueOf(Ui.FILL));
            LinearLayout.LayoutParams plp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, Ui.dpi(this, 3));
            plp.topMargin = Ui.dpi(this, 6);
            col.addView(pb, plp);
        }

        row.addView(col, clp);

        // 这一集有 AI 总结（summary.json）就在最右边放个「AI 总结」小胶囊，点它直接看总结
        if (ep.hasSummary()) {
            TextView sum = Ui.medium(this, "AI 总结", 8.5f, Ui.ACCENT);
            sum.setGravity(Gravity.CENTER);
            sum.setPadding(Ui.dpi(this, 7), Ui.dpi(this, 5), Ui.dpi(this, 7), Ui.dpi(this, 5));
            sum.setBackground(Ui.rippleOn(Ui.round(Ui.HIGHLIGHT, Ui.dp(this, 20)), 0x550A84FF));
            sum.setClickable(true);
            sum.setFocusable(true);
            sum.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    Intent j = new Intent(AlbumActivity.this, SummaryActivity.class);
                    j.putExtra(SummaryActivity.EXTRA_ID, ep.id);
                    SpatialNav.openModal(AlbumActivity.this, j);
                }
            });
            LinearLayout.LayoutParams sumLp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            sumLp.leftMargin = Ui.dpi(this, 6);
            row.addView(sum, sumLp);
        }

        row.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent i = new Intent(AlbumActivity.this, PlayerActivity.class);
                i.putExtra(PlayerActivity.EXTRA_ID, ep.id);
                SpatialNav.open(AlbumActivity.this, i);
            }
        });

        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.bottomMargin = Ui.dpi(this, 7);
        row.setLayoutParams(rlp);
        return row;
    }

    /** 圆角封面（有图用图，没图用渐变 + 首字）。size 为像素见方，radiusDp 圆角。 */
    private FrameLayout coverBox(java.io.File f, int sizePx, float radiusDp, String initial) {
        FrameLayout box = new FrameLayout(this);
        Bitmap bm = Ui.coverRounded(this, f, sizePx, radiusDp);
        if (bm != null) {
            ImageView iv = new ImageView(this);
            iv.setImageBitmap(bm);
            iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
            box.addView(iv, new FrameLayout.LayoutParams(sizePx, sizePx));
        } else {
            View ph = new View(this);
            ph.setBackground(Ui.placeholder(Ui.dpi(this, radiusDp)));
            box.addView(ph, new FrameLayout.LayoutParams(sizePx, sizePx));
            TextView ini = Ui.medium(this, initial == null ? "?" : initial, 17f, 0xE6FFFFFF);
            ini.setGravity(Gravity.CENTER);
            box.addView(ini, new FrameLayout.LayoutParams(sizePx, sizePx));
        }
        return box;
    }

    private static long totalMs(Album a) {
        long t = 0;
        for (Episode ep : a.episodes) t += Math.max(0, ep.durationMs);
        return t;
    }

    private static String totalTime(Album a) {
        long min = Math.max(1, totalMs(a) / 60000);
        if (min >= 60) return (min / 60) + " 小时 " + (min % 60) + " 分";
        return min + " 分钟";
    }
}