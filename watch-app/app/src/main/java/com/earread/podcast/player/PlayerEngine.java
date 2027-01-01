package com.earread.podcast.player;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.media.PlaybackParams;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;

import com.earread.podcast.data.Episode;
import com.earread.podcast.data.Line;
import com.earread.podcast.data.Progress;
import com.earread.podcast.data.Subs;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * 全局唯一的播放引擎：MediaPlayer + 逐句字幕索引 + 进度保存。
 * 所有方法都在主线程调用。
 */
public final class PlayerEngine {
    public interface Listener {
        /** 播放 / 暂停 / 加载完成 / 播完 / 出错 时回调 */
        void onStateChanged();

        /** 播放中约每 100ms 回调一次 */
        void onTick(long posMs, int lineIndex);

        void onError(String message);
    }

    public static final float[] SPEEDS = {0.75f, 1.0f, 1.25f, 1.5f};

    private static PlayerEngine sInstance;

    private final Context app;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final AudioManager audioManager;

    private MediaPlayer mp;
    private Episode episode;
    private List<Line> lines = new ArrayList<>();
    private int[] starts = new int[0];

    private boolean prepared;
    private boolean playing;
    private boolean completed;
    private boolean wantPlay;
    private boolean resumeOnFocus;
    private float speed = 1.0f;
    private float volume = 1.0f;   // 软件音量 0..1：表冠无极调节，MediaPlayer.setVolume 生效
    private long pendingSeekMs = -1;
    private long lastSavedMs;
    private int lineIndex = -1;
    private String error;
    private Listener listener;
    private boolean noisyRegistered;

    private AudioFocusRequest focusRequest;

    private final AudioManager.OnAudioFocusChangeListener focusListener =
            new AudioManager.OnAudioFocusChangeListener() {
                @Override
                public void onAudioFocusChange(int change) {
                    if (change == AudioManager.AUDIOFOCUS_LOSS) {
                        resumeOnFocus = false;
                        pause();
                    } else if (change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
                        resumeOnFocus = playing;
                        pause();
                    } else if (change == AudioManager.AUDIOFOCUS_GAIN) {
                        if (resumeOnFocus) {
                            resumeOnFocus = false;
                            play();
                        }
                    }
                }
            };

    private final BroadcastReceiver noisyReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            // 拔掉蓝牙耳机 / 断开外放 → 自动暂停
            if (AudioManager.ACTION_AUDIO_BECOMING_NOISY.equals(intent.getAction())) {
                pause();
            }
        }
    };

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            if (!playing || mp == null || !prepared) return;
            long pos;
            try {
                pos = mp.getCurrentPosition();
            } catch (Exception e) {
                return;
            }
            int idx = indexFor(pos);
            boolean lineChanged = idx != lineIndex;
            lineIndex = idx;
            if (listener != null) listener.onTick(pos, idx);
            if (lineChanged || pos - lastSavedMs > 1500) {
                saveQuietly(pos, idx);
                if (lineChanged) PlaybackService.contentChanged(app);
            }
            handler.postDelayed(this, 100);
        }
    };

    private PlayerEngine(Context c) {
        app = c.getApplicationContext();
        audioManager = (AudioManager) app.getSystemService(Context.AUDIO_SERVICE);
        speed = Progress.speed(app);
        float v = Progress.volume(app);
        volume = v < 0f ? 1.0f : v;
    }

    public static synchronized PlayerEngine get(Context c) {
        if (sInstance == null) sInstance = new PlayerEngine(c);
        return sInstance;
    }

    // ------------------------------------------------------------------ 打开单集

    /**
     * 打开一集并恢复上次进度。如果这一集已经打开（正在播或暂停中），保持现状不动。
     */
    public void open(Episode ep, boolean autoPlay) {
        if (ep == null) return;
        if (episode != null && episode.id.equals(ep.id) && mp != null) {
            if (autoPlay && !playing) play();
            return;
        }
        releasePlayer();
        episode = ep;
        lines = Subs.load(ep.subsFile());
        starts = new int[lines.size()];
        for (int i = 0; i < lines.size(); i++) starts[i] = lines.get(i).s;

        error = null;
        prepared = false;
        playing = false;
        completed = false;
        wantPlay = autoPlay;
        lineIndex = -1;
        speed = Progress.speed(app);
        pendingSeekMs = Progress.position(app, ep.id);

        try {
            mp = new MediaPlayer();
            mp.setAudioAttributes(new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build());
            mp.setWakeMode(app, PowerManager.PARTIAL_WAKE_LOCK);
            mp.setDataSource(ep.audio.getAbsolutePath());
            mp.setOnPreparedListener(new MediaPlayer.OnPreparedListener() {
                @Override
                public void onPrepared(MediaPlayer m) {
                    prepared = true;
                    applyVolume();
                    try {
                        int dur = m.getDuration();
                        if (pendingSeekMs >= dur - 1500 && dur > 3000) {
                            // 上次已经听完 → 停在开头，显示"已播完，轻点重播"
                            completed = true;
                            lineIndex = 0;
                        } else if (pendingSeekMs > 0) {
                            m.seekTo((int) pendingSeekMs);
                            lineIndex = indexFor(pendingSeekMs);
                        } else {
                            lineIndex = 0;
                        }
                    } catch (Exception ignored) {
                    }
                    pendingSeekMs = -1;
                    if (wantPlay) {
                        wantPlay = false;
                        play();
                    } else {
                        notifyState();
                        notifyTick();
                    }
                }
            });
            mp.setOnCompletionListener(new MediaPlayer.OnCompletionListener() {
                @Override
                public void onCompletion(MediaPlayer m) {
                    playing = false;
                    completed = true;
                    handler.removeCallbacks(ticker);
                    lineIndex = Math.max(0, lines.size() - 1);
                    saveQuietly(getDuration(), lineIndex);
                    abandonFocus();
                    notifyState();
                    PlaybackService.sync(app);
                }
            });
            mp.setOnErrorListener(new MediaPlayer.OnErrorListener() {
                @Override
                public boolean onError(MediaPlayer m, int what, int extra) {
                    playing = false;
                    prepared = false;
                    error = "播放器错误 (" + what + ", " + extra + ")";
                    handler.removeCallbacks(ticker);
                    if (listener != null) listener.onError(error);
                    notifyState();
                    PlaybackService.sync(app);
                    return true;
                }
            });
            registerNoisy();
            mp.prepareAsync();
            notifyState();
        } catch (Exception e) {
            error = String.valueOf(e.getMessage());
            if (listener != null) listener.onError(error);
        }
    }

    // ------------------------------------------------------------------ 播放控制

    public void play() {
        if (mp == null) return;
        if (!prepared) {
            wantPlay = true;
            return;
        }
        if (playing) return;
        if (completed) {
            completed = false;
            try { mp.seekTo(0); } catch (Exception ignored) { }
            lineIndex = 0;
        }
        requestFocus();
        try {
            PlaybackParams pp = new PlaybackParams();
            pp.setSpeed(speed);
            mp.setPlaybackParams(pp);
            mp.start();
            playing = true;
            error = null;
            handler.removeCallbacks(ticker);
            handler.postDelayed(ticker, 100);
            notifyState();
            PlaybackService.sync(app);
        } catch (Exception e) {
            error = String.valueOf(e.getMessage());
            if (listener != null) listener.onError(error);
        }
    }

    public void pause() {
        if (mp == null) return;
        if (!prepared) {
            wantPlay = false;
            return;
        }
        if (!playing) return;
        try { mp.pause(); } catch (Exception ignored) { }
        playing = false;
        handler.removeCallbacks(ticker);
        saveQuietly(getPosition(), lineIndex);
        abandonFocus();
        notifyState();
        PlaybackService.sync(app);
    }

    public void toggle() {
        if (playing) pause(); else play();
    }

    public void seekTo(long ms) {
        if (mp == null) return;
        if (ms < 0) ms = 0;
        if (!prepared) {
            pendingSeekMs = ms;
            return;
        }
        int dur = getDuration();
        if (dur > 0 && ms > dur) ms = dur;
        completed = false;
        try { mp.seekTo((int) ms); } catch (Exception ignored) { }
        lineIndex = indexFor(ms);
        saveQuietly(ms, lineIndex);
        notifyTick();
    }

    public void seekToSentence(int i) {
        if (lines.isEmpty()) return;
        if (i < 0) i = 0;
        if (i >= lines.size()) i = lines.size() - 1;
        seekTo(lines.get(i).s);
    }

    public void nextSentence() {
        if (lines.isEmpty()) return;
        int cur = indexFor(getPosition());
        if (cur < 0) cur = lineIndex;
        if (cur < lines.size() - 1) seekToSentence(cur + 1);
    }

    public void prevSentence() {
        if (lines.isEmpty()) return;
        long pos = getPosition();
        int cur = indexFor(pos);
        if (cur < 0) cur = 0;
        // 已经播进当前句 1.5 秒以上 → 先回到本句开头；否则跳到上一句
        if (pos - lines.get(cur).s > 1500 || cur == 0) {
            seekToSentence(cur);
        } else {
            seekToSentence(cur - 1);
        }
    }

    public float cycleSpeed() {
        int next = 1;
        for (int i = 0; i < SPEEDS.length; i++) {
            if (Math.abs(SPEEDS[i] - speed) < 0.01f) {
                next = (i + 1) % SPEEDS.length;
                break;
            }
        }
        speed = SPEEDS[next];
        Progress.saveSpeed(app, speed);
        if (playing && prepared) {
            try {
                PlaybackParams pp = new PlaybackParams();
                pp.setSpeed(speed);
                mp.setPlaybackParams(pp);
            } catch (Exception e) {
                error = String.valueOf(e.getMessage());
            }
        }
        notifyState();
        return speed;
    }

    // ------------------------------------------------------------------ 音量（无极）

    public float getVolume() { return volume; }

    /** 软件音量 0..1，连续可调（不再按系统 5 档跳）。立即生效并持久化。 */
    public void setVolume(float v) {
        volume = Math.max(0f, Math.min(1f, v));
        Progress.saveVolume(app, volume);
        applyVolume();
    }

    private void applyVolume() {
        if (mp != null && prepared) {
            try { mp.setVolume(volume, volume); } catch (Exception ignored) { }
        }
    }

    // ------------------------------------------------------------------ 查询

    public Episode getEpisode() { return episode; }

    public List<Line> getLines() { return lines; }

    public boolean isPlaying() { return playing; }

    public boolean isPrepared() { return prepared; }

    public boolean isCompleted() { return completed; }

    public float getSpeed() { return speed; }

    public String getError() { return error; }

    public int getLineIndex() { return lineIndex; }

    public long getPosition() {
        if (mp != null && prepared) {
            try {
                long p = mp.getCurrentPosition();
                if (p >= 0) return p;
            } catch (Exception ignored) { }
        }
        return pendingSeekMs >= 0 ? pendingSeekMs : 0L;
    }

    public int getDuration() {
        if (mp != null && prepared) {
            try {
                int d = mp.getDuration();
                if (d > 0) return d;
            } catch (Exception ignored) { }
        }
        return episode != null ? (int) episode.durationMs : 0;
    }

    public Line getCurrentLine() {
        if (lines.isEmpty()) return null;
        int i = lineIndex;
        if (i < 0) i = indexFor(getPosition());
        if (i < 0 || i >= lines.size()) return null;
        return lines.get(i);
    }

    public void setListener(Listener l) {
        listener = l;
        if (l != null) {
            l.onStateChanged();
            l.onTick(getPosition(), lineIndex);
        }
    }

    /** 返回 pos 所属句子的下标（starts 中最后一个 <= pos 的位置），找不到返回 -1。 */
    public int indexFor(long pos) {
        int lo = 0, hi = starts.length - 1, ans = -1;
        while (lo <= hi) {
            int mid = (lo + hi) >>> 1;
            if (starts[mid] <= pos) {
                ans = mid;
                lo = mid + 1;
            } else {
                hi = mid - 1;
            }
        }
        return ans;
    }

    // ------------------------------------------------------------------ 内部

    private void saveQuietly(long pos, int idx) {
        if (episode == null) return;
        Progress.save(app, episode.id, pos, idx);
        lastSavedMs = pos;
    }

    private void notifyState() {
        if (listener != null) listener.onStateChanged();
    }

    private void notifyTick() {
        if (listener != null) listener.onTick(getPosition(), lineIndex);
    }

    private void requestFocus() {
        try {
            if (focusRequest == null) {
                focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                        .setAudioAttributes(new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_MEDIA)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                                .build())
                        .setWillPauseWhenDucked(true)
                        .setOnAudioFocusChangeListener(focusListener, handler)
                        .build();
            }
            audioManager.requestAudioFocus(focusRequest);
        } catch (Exception ignored) { }
    }

    private void abandonFocus() {
        try {
            if (focusRequest != null) audioManager.abandonAudioFocusRequest(focusRequest);
        } catch (Exception ignored) { }
    }

    private void registerNoisy() {
        if (noisyRegistered) return;
        try {
            app.registerReceiver(noisyReceiver, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
            noisyRegistered = true;
        } catch (Exception ignored) { }
    }

    private void releasePlayer() {
        handler.removeCallbacks(ticker);
        if (mp != null) {
            try { mp.reset(); } catch (Exception ignored) { }
            try { mp.release(); } catch (Exception ignored) { }
            mp = null;
        }
        prepared = false;
        playing = false;
        completed = false;
        wantPlay = false;
        abandonFocus();
    }
}