package com.earread.podcast.data;

import android.content.Context;

import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 一个播客专辑：同一个 podcast（节目名 / 主播名）下面的所有单集。
 * 专辑按「最新一集的时间」倒序排列；专辑封面用最新一集里带 cover.jpg 的封面。
 */
public final class Album {
    public final String name;
    public final List<Episode> episodes = new ArrayList<>();

    public Album(String name) {
        this.name = name;
    }

    public int size() {
        return episodes.size();
    }

    /** 封面所在单集：最新的、带 cover.jpg 的那一集；都没有返回 null。 */
    public Episode coverEpisode() {
        for (Episode ep : episodes) {
            if (ep.coverFile() != null) return ep;
        }
        return null;
    }

    public File coverFile() {
        Episode ep = coverEpisode();
        return ep == null ? null : ep.coverFile();
    }

    /** 这个专辑里还有几集没听过（按进度判断，用来在卡片上显示）。 */
    public int unfinishedCount(Context c) {
        int n = 0;
        for (Episode ep : episodes) {
            long pos = Progress.position(c, ep.id);
            boolean done = ep.durationMs > 0 && pos >= ep.durationMs - 1500;
            if (!done) n++;
        }
        return n;
    }

    /** 把全部单集按 podcast 字段分组；空 podcast 归到「未分类」。 */
    public static List<Album> scan(Context c) {
        List<Episode> eps = EpisodeStore.scan(c); // 已按 addedAt 倒序
        Map<String, Album> map = new LinkedHashMap<>();
        for (Episode ep : eps) {
            String name = ep.podcast == null ? "" : ep.podcast.trim();
            if (name.isEmpty()) name = "未分类";
            Album a = map.get(name);
            if (a == null) {
                a = new Album(name);
                map.put(name, a);
            }
            a.episodes.add(ep);
        }
        return new ArrayList<>(map.values());
    }

    public static Album find(Context c, String name) {
        if (name == null) return null;
        for (Album a : scan(c)) {
            if (a.name.equals(name)) return a;
        }
        return null;
    }
}