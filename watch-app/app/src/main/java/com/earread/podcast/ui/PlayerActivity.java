package com.earread.podcast.ui;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.GestureDetector;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.earread.podcast.R;
import com.earread.podcast.data.Episode;
import com.earread.podcast.data.EpisodeStore;
import com.earread.podcast.data.Line;
import com.earread.podcast.player.PlayerEngine;

import java.util.List;
import java.util.Locale;

/**
 * 播放页：圆屏中央是「英文原句 + 中文翻译」，外圈是播放进度环。
 *
 * 手势：
 *   轻点空白处 —— 播放 / 暂停
 *   双击      —— 重听当前这句
 *   左滑      —— 下一句
 *   上滑      —— 打开整集逐句字幕表
 *   下滑      —— 打开这一集的 AI 总结
 *   转表冠    —— 无极调节音量（贴屏弧形音量条 + 顶部「音量 xx%」+ 轻震动）
 */
public class PlayerActivity extends Activity implements PlayerEngine.Listener {
    public static final String EXTRA_ID = "id";

    private static final int MAX_EN_LINES = 4;
    private static final int MAX_ZH_LINES = 3;

    private Episode episode;
    private PlayerEngine engine;

    private RingView ring;
    private TextView tvTime;
    private TextView tvSpeed;
    private TextView tvList;
    private TextView tvEn;
    private TextView tvZh;
    private ImageButton btnPrev;
    private ImageButton btnPlay;
    private ImageButton btnNext;
    private GestureDetector detector;
    private FrameLayout root;
    private SpatialNav.Parallax nav;

    private int enW;
    private int zhW;
    private int shownLine = -1;
    private boolean showError = false;
    private float downX, downY;
    private boolean swiped = false;
    private float swipeSlop;

    // 表冠调音量
    private AudioManager audioManager;
    private final Handler hudHandler = new Handler(Looper.getMainLooper());
    private Runnable hideHud;
    private boolean hudVisible = false;
    // 表冠调音量（无极）：真机 AXIS_SCROLL 是脉冲累计值（每 0.01303 约 1 个脉冲）。
    // 不再按系统 5 档跳 20%，而是连续调软件音量（MediaPlayer.setVolume），
    // 每个脉冲约 0.33%，转多少调多少，配弧形音量条 + 轻震动。
    private VolumeArcView volArc;
    private Runnable hideArc;
    private Runnable hideArcForce;
    private long lastPosMs = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Ui.immersive(getWindow());
        String id = getIntent() == null ? null : getIntent().getStringExtra(EXTRA_ID);
        episode = EpisodeStore.find(this, id);
        if (episode == null) {
            finish();
            return;
        }
        engine = PlayerEngine.get(this);
        audioManager = (AudioManager) getSystemService(AUDIO_SERVICE);
        seedSoftwareVolume();
        swipeSlop = Ui.dp(this, 22);
        buildUi();
        setupGestures();
        engine.open(episode, false);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String id = intent == null ? null : intent.getStringExtra(EXTRA_ID);
        if (id != null && (episode == null || !id.equals(episode.id))) {
            Episode ep = EpisodeStore.find(this, id);
            if (ep != null) {
                episode = ep;
                shownLine = -1;
                showError = false;
                engine.open(episode, false);
            }
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (engine != null) engine.setListener(this);
        SpatialNav.registerBehind(root);
        SpatialNav.setBehindDepth(root, 0f); // 总结模态退场后的安全复位
    }

    @Override
    protected void onPause() {
        if (engine != null) engine.setListener(null);
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (hudHandler != null) hudHandler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    // ------------------------------------------------------------------ 界面

    private void buildUi() {
        int w = getResources().getDisplayMetrics().widthPixels;
        int h = getResources().getDisplayMetrics().heightPixels;

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        this.root = root;

        ring = new RingView(this);
        root.addView(ring, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 弧形音量条：贴屏边缘、进度环内侧一圈，调音量时浮现
        volArc = new VolumeArcView(this);
        root.addView(volArc, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 顶部时间
        tvTime = Ui.text(this, "00:00 / 00:00", 9.5f, Ui.TEXT2);
        tvTime.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams tl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        tl.topMargin = Math.round(h * 0.105f);
        root.addView(tvTime, tl);

        // 左上：倍速（点一下换一档 0.75× / 1.0× / 1.25× / 1.5×）
        tvSpeed = makeChip("1.0×");
        FrameLayout.LayoutParams spl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.START);
        spl.leftMargin = Math.round(w * 0.205f);
        spl.topMargin = Math.round(h * 0.092f);
        root.addView(tvSpeed, spl);
        tvSpeed.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                engine.cycleSpeed();
            }
        });

        // 右上：字幕表
        tvList = makeChip("字幕");
        FrameLayout.LayoutParams ll = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.END);
        ll.rightMargin = Math.round(w * 0.205f);
        ll.topMargin = Math.round(h * 0.092f);
        root.addView(tvList, ll);
        tvList.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openTranscript();
            }
        });

        // 英文原句
        enW = Math.round(w * 0.76f);
        tvEn = Ui.medium(this, "", 18f, Ui.TEXT);
        tvEn.setGravity(Gravity.CENTER);
        tvEn.setIncludeFontPadding(false);
        FrameLayout.LayoutParams el = new FrameLayout.LayoutParams(enW, Math.round(h * 0.30f),
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        el.topMargin = Math.round(h * 0.285f);
        root.addView(tvEn, el);

        // 中文翻译
        zhW = Math.round(w * 0.68f);
        tvZh = Ui.text(this, "", 11.5f, Ui.TEXT2);
        tvZh.setGravity(Gravity.CENTER);
        tvZh.setIncludeFontPadding(false);
        FrameLayout.LayoutParams zl = new FrameLayout.LayoutParams(zhW, Math.round(h * 0.14f),
                Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        zl.topMargin = Math.round(h * 0.585f);
        root.addView(tvZh, zl);

        // 底部三个按钮：上一句 / 播放暂停 / 下一句
        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER);

        int side = Ui.dpi(this, 36);
        int mid = Ui.dpi(this, 44);

        btnPrev = iconButton(R.drawable.ic_prev, side, 20, 0x14FFFFFF, 0xE6FFFFFF);
        btnPlay = iconButton(R.drawable.ic_play, mid, 24, Ui.ACCENT, 0xFFFFFFFF);
        btnNext = iconButton(R.drawable.ic_next, side, 20, 0x14FFFFFF, 0xE6FFFFFF);

        LinearLayout.LayoutParams p1 = new LinearLayout.LayoutParams(side, side);
        p1.leftMargin = Ui.dpi(this, 4);
        p1.rightMargin = Ui.dpi(this, 4);
        LinearLayout.LayoutParams p2 = new LinearLayout.LayoutParams(mid, mid);
        LinearLayout.LayoutParams p3 = new LinearLayout.LayoutParams(side, side);
        p3.leftMargin = Ui.dpi(this, 4);
        p3.rightMargin = Ui.dpi(this, 4);
        bar.addView(btnPrev, p1);
        bar.addView(btnPlay, p2);
        bar.addView(btnNext, p3);

        FrameLayout.LayoutParams bl = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        bl.bottomMargin = Math.round(h * 0.105f);
        root.addView(bar, bl);

        btnPrev.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                engine.prevSentence();
            }
        });
        btnNext.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                engine.nextSentence();
            }
        });
        btnPlay.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                engine.toggle();
            }
        });

        nav = new SpatialNav.Parallax(this, root);
        setContentView(nav.shell());
        Ui.enter(root);

        // 空白区域的触摸（按钮 / 胶囊会自己消费掉）交给手势识别：
        // 单击播放暂停、双击重听本句、左滑下一句、上滑打开字幕表（右滑是系统返回）。
        // 点击/双击交给 GestureDetector，滑动自己按位移判定（不依赖 fling 速度，更稳）。
        root.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent event) {
                int act = event.getActionMasked();
                if (act == MotionEvent.ACTION_DOWN) {
                    downX = event.getX();
                    downY = event.getY();
                    swiped = false;
                } else if (act == MotionEvent.ACTION_MOVE) {
                    if (!swiped && (Math.abs(event.getX() - downX) > swipeSlop
                            || Math.abs(event.getY() - downY) > swipeSlop)) {
                        swiped = true;
                    }
                } else if (act == MotionEvent.ACTION_UP) {
                    if (swiped) {
                        float dx = event.getX() - downX;
                        float dy = event.getY() - downY;
                        if (Math.abs(dx) > Math.abs(dy)) {
                            // 左滑 → 下一句；右滑留给系统「返回」手势（本手表右滑全局都是返回）
                            if (dx < 0) engine.nextSentence();
                        } else if (dy < 0) {
                            openTranscript();
                        } else {
                            openSummary();
                        }
                        return true;
                    }
                }
                return detector != null && detector.onTouchEvent(event);
            }
        });
    }

    private TextView makeChip(String s) {
        TextView tv = Ui.medium(this, s, 9.5f, Ui.TEXT2);
        tv.setGravity(Gravity.CENTER);
        tv.setPadding(Ui.dpi(this, 7), Ui.dpi(this, 4), Ui.dpi(this, 7), Ui.dpi(this, 4));
        GradientDrawable bg = Ui.round(Ui.FILL, Ui.dp(this, 20));
        tv.setBackground(Ui.rippleOn(bg, Ui.RIPPLE));
        tv.setClickable(true);
        tv.setFocusable(true);
        return tv;
    }

    private ImageButton iconButton(int iconRes, int sizePx, int iconDp, int bgColor, int tint) {
        ImageButton b = new ImageButton(this);
        b.setImageResource(iconRes);
        b.setScaleType(ImageView.ScaleType.FIT_CENTER);
        b.setBackground(Ui.rippleOn(Ui.circle(bgColor), 0x55FFFFFF));
        b.setImageTintList(ColorStateList.valueOf(tint));
        int iconPx = Math.round(Ui.dp(this, iconDp));
        int pad = Math.max(0, Math.round((sizePx - iconPx) / 2f));
        b.setPadding(pad, pad, pad, pad);
        return b;
    }

    // ------------------------------------------------------------------ 手势

    private void setupGestures() {
        detector = new GestureDetector(this, new GestureDetector.SimpleOnGestureListener() {
            @Override
            public boolean onDown(MotionEvent e) {
                return true;
            }

            @Override
            public boolean onSingleTapConfirmed(MotionEvent e) {
                engine.toggle();
                return true;
            }

            @Override
            public boolean onDoubleTap(MotionEvent e) {
                // 重听当前这句
                engine.seekToSentence(Math.max(0, engine.getLineIndex()));
                if (!engine.isPlaying()) engine.play();
                return true;
            }
        });
    }

    private void openTranscript() {
        Intent i = new Intent(this, TranscriptActivity.class);
        i.putExtra(EXTRA_ID, episode.id);
        SpatialNav.open(this, i);
    }

    private void openSummary() {
        if (episode == null) return;
        if (!episode.hasSummary()) {
            Toast.makeText(this, "这一集还没有 AI 总结", Toast.LENGTH_SHORT).show();
            return;
        }
        Intent i = new Intent(this, SummaryActivity.class);
        i.putExtra(EXTRA_ID, episode.id);
        SpatialNav.openModal(this, i);
    }

    /** 视差侧滑返回先于播放页手势接管（左边缘热区右滑）。 */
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

    // ------------------------------------------------------------------ 播放器回调

    @Override
    public void onStateChanged() {
        if (btnPlay == null) return;
        boolean playing = engine.isPlaying();
        btnPlay.setImageResource(playing ? R.drawable.ic_pause : R.drawable.ic_play);
        ring.setDim(!playing && !engine.isPrepared() ? true : !playing);
        tvSpeed.setText(String.format(Locale.US, "%s×", trimSpeed(engine.getSpeed())));
        if (playing) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
        if (engine.isCompleted() && !playing) {
            if (!hudVisible) tvTime.setText("已播完 · 轻点重播");
            ring.setProgress(1f);
        }
        if (engine.getError() != null && !playing) {
            showError = true;
            AutoFit.fit(tvEn, "播放出错了\n" + engine.getError(), enW, MAX_EN_LINES, 13f, 8f);
            tvZh.setText("");
        }
    }

    @Override
    public void onTick(long posMs, int lineIndex) {
        if (ring == null) return;
        if (showError && engine.getError() != null) return;
        long dur = engine.getDuration();
        long p = Math.max(0L, posMs);
        if (dur > 0 && p > dur) p = dur;
        lastPosMs = p;
        ring.setProgress(dur > 0 ? p / (float) dur : 0f);
        if (!engine.isCompleted() && !hudVisible) {
            tvTime.setText(Ui.fmtTime(p) + " / " + Ui.fmtTime(dur));
        }
        if (lineIndex != shownLine) {
            shownLine = lineIndex;
            showLine(lineIndex);
        }
    }

    @Override
    public void onError(String message) {
        showError = true;
        AutoFit.fit(tvEn, "播放出错了\n" + message, enW, MAX_EN_LINES, 13f, 8f);
        tvZh.setText("");
    }

    private void showLine(int idx) {
        List<Line> lines = engine.getLines();
        if (lines.isEmpty()) {
            tvZh.setText("");
            AutoFit.fit(tvEn, "这一集没有字幕\n只有音频也可以听", enW, 3, 14f, 9f);
            return;
        }
        if (idx < 0) idx = 0;
        if (idx >= lines.size()) idx = lines.size() - 1;
        Line l = lines.get(idx);
        showError = false;
        if (l.en == null || l.en.trim().isEmpty()) {
            // 没有台词的段落（纯音乐等），显示一个小点保持版面稳定
            AutoFit.fit(tvEn, "· · ·", enW, MAX_EN_LINES, 15f, 10f);
        } else {
            AutoFit.fit(tvEn, l.en, enW, MAX_EN_LINES, 18.5f, 10.5f);
        }
        if (l.zh == null || l.zh.trim().isEmpty()) {
            tvZh.setText("");
        } else {
            AutoFit.fit(tvZh, l.zh, zhW, MAX_ZH_LINES, 12f, 8.5f);
        }
    }

    private static String trimSpeed(float s) {
        if (Math.abs(s - Math.round(s)) < 0.01f) return String.valueOf(Math.round(s));
        return String.format(Locale.US, "%.2f", s).replaceAll("0+$", "").replaceAll("\\.$", "");
    }

    // ------------------------------------------------------------------ 表冠调音量

    /** 转表冠：ACTION_SCROLL + AXIS_SCROLL。真机往上转 v&lt;0 → 音量变大（和字幕「往上＝往前」一致）。 */
    @Override
    public boolean onGenericMotionEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_SCROLL) {
            float v = event.getAxisValue(MotionEvent.AXIS_SCROLL);
            if (Math.abs(v) > 0.001f) {
                addVolumeRotation(-v); // 往上转（v<0）→ 正 → 音量变大
                return true;
            }
        }
        return super.onGenericMotionEvent(event);
    }

    /**
     * 第一次用表冠调音量前，把系统音量「抬满」、响度交给软件音量管：
     * 软件音量初始 = 当前系统音量比例，听感不变，但从此 0~100% 连续可调，不再 20% 一跳。
     */
    private void seedSoftwareVolume() {
        try {
            if (audioManager == null || engine == null) return;
            int max = audioManager.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
            int cur = audioManager.getStreamVolume(AudioManager.STREAM_MUSIC);
            if (max <= 0) return;
            if (com.earread.podcast.data.Progress.volume(this) < 0f) {
                engine.setVolume(cur / (float) max);   // 没存过软件音量 → 用系统比例做初始值
            }
            if (cur < max) {
                audioManager.setStreamVolume(AudioManager.STREAM_MUSIC, max, 0);
            }
        } catch (Throwable ignored) {
        }
    }

    /** rot：正 = 往大调。无极：转动量直接映射成音量增量（每单位 ≈ 25%），转多少调多少。 */
    private void addVolumeRotation(float rot) {
        if (engine == null) return;
        try {
            float cur = engine.getVolume();
            float next = Math.max(0f, Math.min(1f, cur + rot * 0.25f));
            if (Math.abs(next - cur) > 0.0004f) {
                engine.setVolume(next);
                Ui.tick(this);   // 轻刻度震（内部节流，不会一直嗡）
            }
            showVolumeHud(next);
        } catch (Throwable ignored) {
        }
    }

    /** 顶部时间那一行临时变成「音量 60%」+ 贴屏弧形音量条浮现，1.2 秒后一起淡出。 */
    private void showVolumeHud(float vol) {
        if (tvTime == null) return;
        hudVisible = true;
        int pct = Math.round(vol * 100f);
        hudHandler.removeCallbacks(hideHud);
        tvTime.setTextColor(Ui.ACCENT);
        tvTime.setText("音量 " + pct + "%");

        // 弧形音量条：立即显示（setAlpha+invalidate，不依赖动画帧，暂停静止画面也必现），
        // 1.2 秒后淡出；另加一道兜底强制隐藏，防止个别设备动画帧不推进导致残影。
        if (volArc != null) {
            volArc.setVolume(vol);
            volArc.animate().cancel();
            volArc.setAlpha(1f);
            volArc.invalidate();
            if (hideArc == null) {
                hideArc = new Runnable() {
                    @Override
                    public void run() {
                        if (volArc != null) {
                            volArc.animate().alpha(0f).setDuration(220)
                                    .setInterpolator(Ui.exit()).start();
                        }
                    }
                };
            }
            if (hideArcForce == null) {
                hideArcForce = new Runnable() {
                    @Override
                    public void run() {
                        if (volArc != null) {
                            volArc.animate().cancel();
                            volArc.setAlpha(0f);
                            volArc.invalidate();
                        }
                    }
                };
            }
            hudHandler.removeCallbacks(hideArc);
            hudHandler.removeCallbacks(hideArcForce);
            hudHandler.postDelayed(hideArc, 1200);
            hudHandler.postDelayed(hideArcForce, 1500);
        }

        if (hideHud == null) {
            hideHud = new Runnable() {
                @Override
                public void run() {
                    hudVisible = false;
                    if (tvTime == null || engine == null) return;
                    tvTime.setTextColor(Ui.TEXT2);
                    if (engine.isCompleted() && !engine.isPlaying()) {
                        tvTime.setText("已播完 · 轻点重播");
                    } else {
                        long dur = engine.getDuration();
                        long p = Math.max(0L, lastPosMs);
                        if (dur > 0 && p > dur) p = dur;
                        tvTime.setText(Ui.fmtTime(p) + " / " + Ui.fmtTime(dur));
                    }
                }
            };
        }
        hudHandler.postDelayed(hideHud, 1200);
    }
}