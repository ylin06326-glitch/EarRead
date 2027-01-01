package com.earread.podcast.data;

import android.content.Context;
import android.content.SharedPreferences;

/** 播放进度与倍速的本地持久化（SharedPreferences）。 */
public final class Progress {
    private static final String PREF = "earread_progress";
    private static final String KEY_POS = "pos_";
    private static final String KEY_LINE = "line_";
    private static final String KEY_SPEED = "speed";
    private static final String KEY_VOL = "vol";
    private static final String KEY_FLIP = "flip_style";

    private static SharedPreferences sp(Context c) {
        return c.getApplicationContext().getSharedPreferences(PREF, Context.MODE_PRIVATE);
    }

    public static long position(Context c, String id) {
        return sp(c).getLong(KEY_POS + id, 0L);
    }

    public static int line(Context c, String id) {
        return sp(c).getInt(KEY_LINE + id, 0);
    }

    public static void save(Context c, String id, long pos, int line) {
        sp(c).edit()
                .putLong(KEY_POS + id, Math.max(0L, pos))
                .putInt(KEY_LINE + id, Math.max(0, line))
                .apply();
    }

    public static float speed(Context c) {
        float v = sp(c).getFloat(KEY_SPEED, 1.0f);
        return v <= 0f ? 1.0f : v;
    }

    public static void saveSpeed(Context c, float v) {
        sp(c).edit().putFloat(KEY_SPEED, v).apply();
    }

    /** 软件音量（0..1，无极调节）。没存过返回 -1，调用方据此用系统音量比例做初始值。 */
    public static float volume(Context c) {
        return sp(c).getFloat(KEY_VOL, -1f);
    }

    public static void saveVolume(Context c, float v) {
        sp(c).edit().putFloat(KEY_VOL, Math.max(0f, Math.min(1f, v))).apply();
    }

    /** 首页切卡动效：0=完整 3D 翻转，1=轻快滑动（克制版）。默认 0。 */
    public static int flipStyle(Context c) {
        return sp(c).getInt(KEY_FLIP, 0);
    }

    public static void saveFlipStyle(Context c, int v) {
        sp(c).edit().putInt(KEY_FLIP, v).apply();
    }
}