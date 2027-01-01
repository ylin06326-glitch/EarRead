package com.earread.podcast.ui;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.AbsListView;
import android.widget.BaseAdapter;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import com.earread.podcast.data.Line;
import com.earread.podcast.player.PlayerEngine;

import java.util.ArrayList;
import java.util.List;

/**
 * 整集逐句字幕表：每句「英文 + 中文」上下排列，正在播的那句高亮。
 * 点任意一句 → 从这句开始播并回到播放页。
 * 转表冠 → 上下滚动字幕（滚走后底部出现「回到当前」，点它恢复自动跟随）。
 *
 * v1.1.2：从 ScrollView 一次性建 682 行（真机上打开要 2 秒多）改成 ListView 按需复用，
 * 只建屏幕上看得见的 4~5 行，大集数打开也是秒开。
 */
public class TranscriptActivity extends Activity implements PlayerEngine.Listener {
    private PlayerEngine engine;
    private List<Line> lines = new ArrayList<>();
    private ListView lv;
    private TranscriptAdapter adapter;
    private TextView followChip;
    private int highlighted = -1;
    private boolean userScrolled = false;
    private float crownAccum = 0f;
    private FrameLayout root;
    private SpatialNav.Parallax nav;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Ui.immersive(getWindow());
        engine = PlayerEngine.get(this);
        lines = engine.getLines();
        if (lines.isEmpty()) {
            finish();
            return;
        }
        buildUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        engine.setListener(this);
        SpatialNav.registerBehind(root);
        SpatialNav.setBehindDepth(root, 0f);
    }

    @Override
    protected void onPause() {
        engine.setListener(null);
        super.onPause();
    }

    private void buildUi() {
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        lv = new ListView(this);
        lv.setDivider(null);
        lv.setDividerHeight(0);
        lv.setSelector(new ColorDrawable(0));
        lv.setCacheColorHint(Color.TRANSPARENT);
        lv.setVerticalScrollBarEnabled(false);
        lv.setVerticalFadingEdgeEnabled(false);
        lv.setOverScrollMode(View.OVER_SCROLL_NEVER);
        lv.setClipToPadding(false);
        int padV = Ui.dpi(this, 46);
        lv.setPadding(Ui.dpi(this, 22), padV, Ui.dpi(this, 22), padV);

        adapter = new TranscriptAdapter();
        lv.setAdapter(adapter);

        lv.setOnItemClickListener(new android.widget.AdapterView.OnItemClickListener() {
            @Override
            public void onItemClick(android.widget.AdapterView<?> parent, View view, int position, long id) {
                engine.seekToSentence(position);
                if (!engine.isPlaying()) engine.play();
                finish();
            }
        });
        lv.setOnScrollListener(new AbsListView.OnScrollListener() {
            @Override
            public void onScrollStateChanged(AbsListView view, int scrollState) {
                if (scrollState == SCROLL_STATE_TOUCH_SCROLL) markUserScrolled();
            }

            @Override
            public void onScroll(AbsListView view, int firstVisibleItem, int visibleItemCount, int totalItemCount) {
            }
        });

        root.addView(lv, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 「回到当前」小胶囊：用户手动滑走后出现，点一下回到正在播的那句并恢复自动跟随
        followChip = Ui.medium(this, "回到当前", 9.5f, Ui.ACCENT);
        followChip.setGravity(Gravity.CENTER);
        followChip.setPadding(Ui.dpi(this, 11), Ui.dpi(this, 5), Ui.dpi(this, 11), Ui.dpi(this, 5));
        followChip.setBackground(Ui.rippleOn(Ui.round(0xF22C2C2E, Ui.dp(this, 20)), Ui.RIPPLE));
        followChip.setVisibility(View.GONE);
        followChip.setClickable(true);
        followChip.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                userScrolled = false;
                followChip.setVisibility(View.GONE);
                int idx = engine.getLineIndex();
                if (idx < 0) idx = Math.max(0, highlighted);
                scrollToRow(idx, true);
            }
        });
        FrameLayout.LayoutParams fl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        fl.bottomMargin = Ui.dpi(this, 18);
        root.addView(followChip, fl);

        nav = new SpatialNav.Parallax(this, root);
        setContentView(nav.shell());
        Ui.enter(root);

        // 进来先定位到正在播的那句（不带动画）
        int cur = engine.getLineIndex();
        if (cur < 0) cur = 0;
        highlighted = engine.getLineIndex();
        final int curIdx = cur;
        lv.post(new Runnable() {
            @Override
            public void run() {
                scrollToRow(curIdx, false);
            }
        });
    }

    private void markUserScrolled() {
        if (!userScrolled) {
            userScrolled = true;
            if (followChip != null) followChip.setVisibility(View.VISIBLE);
        }
    }

    /** 视差侧滑返回先于列表滚动接管（左边缘热区右滑；竖滚不受影响）。 */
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

    /**
     * 转表冠滚字幕：真机 AXIS_SCROLL 数值是脉冲累计值（每 0.01303 约 1 个脉冲，转快时一次事件含好几个脉冲）。
     * 真机往上转 v&lt;0 → 字幕往上走＝往后看（和手指上滑同方向）。
     * 每单位 |v| ≈ 140dp（约 0.5 秒的转角滚一屏左右），按脉冲量连续滚，不再「一格一事件」。
     */
    @Override
    public boolean onGenericMotionEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_SCROLL && lv != null) {
            float v = event.getAxisValue(MotionEvent.AXIS_SCROLL);
            if (Math.abs(v) > 0.001f) {
                crownAccum += Ui.dp(this, -v * 140f);
                if (Math.abs(crownAccum) >= 4f) {
                    int d = (int) crownAccum;
                    crownAccum -= d;
                    markUserScrolled();
                    lv.smoothScrollBy(d, 40);
                    Ui.tick(this); // 滚动轻刻度震（内部节流）
                }
                return true;
            }
        }
        return super.onGenericMotionEvent(event);
    }

    @Override
    public void onStateChanged() {
        // 字幕表不关心播放/暂停按钮状态
    }

    @Override
    public void onTick(long posMs, int lineIndex) {
        if (lineIndex < 0 || lineIndex >= lines.size() || lineIndex == highlighted) return;
        highlighted = lineIndex;
        if (adapter != null) adapter.notifyDataSetChanged();
        if (!userScrolled) {
            scrollToRow(highlighted, true);
        }
    }

    @Override
    public void onError(String message) {
    }

    /** 把第 idx 句滚到列表中间。smooth=true 带动画（跟随当前句），false 直接定位（刚进页面）。 */
    private void scrollToRow(final int idx, final boolean smooth) {
        if (idx < 0 || idx >= lines.size() || lv == null) return;
        lv.post(new Runnable() {
            @Override
            public void run() {
                if (lv == null || lv.getHeight() == 0) return;
                int contentH = lv.getHeight() - lv.getPaddingTop() - lv.getPaddingBottom();
                int rowH = measureRowHeight(idx);
                int y = Math.max(0, (contentH - rowH) / 2);
                if (smooth) {
                    lv.smoothScrollToPositionFromTop(idx, y, 180);
                } else {
                    lv.setSelectionFromTop(idx, y);
                }
            }
        });
    }

    /** 量一下某一行字幕的实际高度（用来把它摆在屏幕正中）。 */
    private int measureRowHeight(int idx) {
        View v = adapter.getView(idx, null, lv);
        int w = lv.getWidth() - lv.getPaddingLeft() - lv.getPaddingRight();
        if (w <= 0) w = getResources().getDisplayMetrics().widthPixels - Ui.dpi(this, 44);
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED));
        return v.getMeasuredHeight();
    }

    // ------------------------------------------------------------------ 列表适配器（按需复用行）

    private static final class Holder {
        final TextView en;
        final TextView zh;

        Holder(TextView en, TextView zh) {
            this.en = en;
            this.zh = zh;
        }
    }

    private class TranscriptAdapter extends BaseAdapter {
        @Override
        public int getCount() {
            return lines.size();
        }

        @Override
        public Object getItem(int position) {
            return lines.get(position);
        }

        @Override
        public long getItemId(int position) {
            return position;
        }

        @Override
        public View getView(int position, View convertView, ViewGroup parent) {
            Holder h;
            if (convertView == null) {
                LinearLayout row = new LinearLayout(TranscriptActivity.this);
                row.setOrientation(LinearLayout.VERTICAL);
                row.setPadding(Ui.dpi(TranscriptActivity.this, 11), Ui.dpi(TranscriptActivity.this, 8),
                        Ui.dpi(TranscriptActivity.this, 11), Ui.dpi(TranscriptActivity.this, 11));

                TextView en = Ui.text(TranscriptActivity.this, "", 12.5f, Ui.TEXT);
                en.setLineSpacing(0, 1.15f);
                row.addView(en);

                TextView zh = Ui.text(TranscriptActivity.this, "", 10.5f, Ui.TEXT2);
                zh.setLineSpacing(0, 1.15f);
                LinearLayout.LayoutParams zlp = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                zlp.topMargin = Ui.dpi(TranscriptActivity.this, 3);
                row.addView(zh, zlp);

                h = new Holder(en, zh);
                row.setTag(h);
                convertView = row;
            } else {
                h = (Holder) convertView.getTag();
            }

            Line l = lines.get(position);
            h.en.setText(l.en);
            if (l.zh != null && !l.zh.trim().isEmpty()) {
                h.zh.setVisibility(View.VISIBLE);
                h.zh.setText(l.zh);
            } else {
                h.zh.setVisibility(View.GONE);
            }
            if (position == highlighted) {
                convertView.setBackground(Ui.round(Ui.HIGHLIGHT, Ui.dp(TranscriptActivity.this, 12)));
            } else {
                convertView.setBackground(null);
            }
            return convertView;
        }
    }
}