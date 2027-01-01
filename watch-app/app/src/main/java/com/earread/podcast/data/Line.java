package com.earread.podcast.data;

/** 一条字幕（一句英文 + 对应的中文翻译），时间单位为毫秒。 */
public final class Line {
    public final int s;
    public final int e;
    public final String en;
    public final String zh;

    public Line(int s, int e, String en, String zh) {
        this.s = s;
        this.e = e;
        this.en = en == null ? "" : en;
        this.zh = zh == null ? "" : zh;
    }
}