package com.earread.podcast.data;

import java.io.File;

/** 一个播客单集：音频 + 字幕都放在同一个文件夹里。 */
public final class Episode {
    public final String id;
    public final String title;
    public final String podcast;
    public final File dir;
    public final File audio;
    public final long durationMs;
    public final long addedAt;
    public final int lineCount;

    public Episode(String id, String title, String podcast, File dir, File audio,
                   long durationMs, long addedAt, int lineCount) {
        this.id = id;
        this.title = title;
        this.podcast = podcast;
        this.dir = dir;
        this.audio = audio;
        this.durationMs = durationMs;
        this.addedAt = addedAt;
        this.lineCount = lineCount;
    }

    public File subsFile() {
        return new File(dir, "subs.json");
    }

    /** 单集封面 cover.jpg（可能没有，返回 null）。 */
    public File coverFile() {
        File f = new File(dir, "cover.jpg");
        return f.isFile() ? f : null;
    }

    /** AI 总结 summary.json（可能没有，返回 null）。 */
    public File summaryFile() {
        File f = new File(dir, "summary.json");
        return f.isFile() && f.length() > 1 ? f : null;
    }

    public boolean hasSummary() {
        return summaryFile() != null;
    }
}