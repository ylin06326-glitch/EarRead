package com.earread.podcast.player;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.Icon;
import android.os.IBinder;

import com.earread.podcast.R;
import com.earread.podcast.data.Episode;
import com.earread.podcast.data.Line;
import com.earread.podcast.ui.PlayerActivity;

/**
 * 前台播放服务：播放时显示一条带「上一句 / 播放暂停 / 下一句」按钮的通知，
 * 保证息屏后音频能继续播放；暂停时保留通知方便继续听。
 */
public final class PlaybackService extends Service {
    private static final String CHANNEL = "playback";
    private static final int NOTIF_ID = 1001;

    static final String ACTION_SYNC_FG = "com.earread.podcast.SYNC_FG";
    static final String ACTION_SYNC = "com.earread.podcast.SYNC";
    static final String ACTION_TOGGLE = "com.earread.podcast.TOGGLE";
    static final String ACTION_PREV = "com.earread.podcast.PREV";
    static final String ACTION_NEXT = "com.earread.podcast.NEXT";

    private static PlaybackService sActive;

    private NotificationManager nm;

    /** 播放引擎在状态变化时调用：根据是否正在播，决定进入/退出一条前台服务。 */
    public static void sync(Context ctx) {
        PlayerEngine e = PlayerEngine.get(ctx);
        if (e.getEpisode() == null) return;
        Intent i = new Intent(ctx, PlaybackService.class);
        if (e.isPlaying()) {
            i.setAction(ACTION_SYNC_FG);
            try {
                ctx.startForegroundService(i);
            } catch (Exception ignored) { }
        } else if (sActive != null) {
            i.setAction(ACTION_SYNC);
            try {
                ctx.startService(i);
            } catch (Exception ignored) { }
        }
    }

    /** 字幕翻到下一句时，让通知栏里的英文句子跟着更新。 */
    static void contentChanged(Context ctx) {
        PlaybackService s = sActive;
        if (s == null || s.nm == null) return;
        try {
            s.nm.notify(NOTIF_ID, s.build(PlayerEngine.get(ctx)));
        } catch (Exception ignored) { }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        sActive = this;
        nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        NotificationChannel ch = new NotificationChannel(CHANNEL,
                getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW);
        ch.setDescription(getString(R.string.notif_channel_desc));
        ch.setShowBadge(false);
        ch.setSound(null, null);
        ch.enableVibration(false);
        nm.createNotificationChannel(ch);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        PlayerEngine e = PlayerEngine.get(this);
        String action = intent == null ? null : intent.getAction();
        if (ACTION_TOGGLE.equals(action)) e.toggle();
        else if (ACTION_PREV.equals(action)) e.prevSentence();
        else if (ACTION_NEXT.equals(action)) e.nextSentence();

        if (e.getEpisode() == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        Notification n = build(e);
        if (ACTION_SYNC_FG.equals(action)) {
            // 由 startForegroundService 拉起：必须第一时间 startForeground
            startForeground(NOTIF_ID, n);
            if (!e.isPlaying()) {
                stopForeground(false);
                stopSelf();
            }
        } else if (e.isPlaying()) {
            startForeground(NOTIF_ID, n);
        } else {
            stopForeground(false);
            nm.notify(NOTIF_ID, n);
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        if (sActive == this) sActive = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private Notification build(PlayerEngine e) {
        Episode ep = e.getEpisode();
        Notification.Builder b = new Notification.Builder(this, CHANNEL);
        b.setSmallIcon(R.drawable.ic_stat);
        b.setContentTitle(ep != null ? ep.title : getString(R.string.app_name));
        Line cur = e.getCurrentLine();
        String text;
        if (e.isCompleted() && !e.isPlaying()) {
            text = "已播完 · 轻点重播";
        } else if (cur != null) {
            text = cur.en;
        } else {
            text = e.isPlaying() ? "正在播放" : "已暂停";
        }
        b.setContentText(text);
        b.setOnlyAlertOnce(true);
        b.setOngoing(e.isPlaying());
        b.setShowWhen(false);
        if (ep != null) {
            Intent open = new Intent(this, PlayerActivity.class)
                    .putExtra(PlayerActivity.EXTRA_ID, ep.id)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            b.setContentIntent(PendingIntent.getActivity(this, 10, open,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        }
        b.addAction(new Notification.Action.Builder(
                Icon.createWithResource(this, R.drawable.ic_prev), "上一句",
                svc(ACTION_PREV, 11)).build());
        b.addAction(new Notification.Action.Builder(
                Icon.createWithResource(this, e.isPlaying() ? R.drawable.ic_pause : R.drawable.ic_play),
                e.isPlaying() ? "暂停" : "播放", svc(ACTION_TOGGLE, 12)).build());
        b.addAction(new Notification.Action.Builder(
                Icon.createWithResource(this, R.drawable.ic_next), "下一句",
                svc(ACTION_NEXT, 13)).build());
        return b.build();
    }

    private PendingIntent svc(String action, int req) {
        Intent i = new Intent(this, PlaybackService.class).setAction(action);
        return PendingIntent.getService(this, req, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
}