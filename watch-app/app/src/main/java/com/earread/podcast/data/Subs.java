package com.earread.podcast.data;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/** 读取 subs.json：[{"s":0,"e":3200,"en":"...","zh":"..."}, ...] */
public final class Subs {
    public static List<Line> load(File f) {
        List<Line> out = new ArrayList<>();
        if (f == null || !f.isFile()) return out;
        try {
            JSONArray arr = new JSONArray(EpisodeStore.readText(f));
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                int s = o.optInt("s", 0);
                int e = o.optInt("e", s);
                if (e < s) e = s;
                out.add(new Line(s, e, o.optString("en", ""), o.optString("zh", "")));
            }
        } catch (Exception ignored) {
            // 文件损坏时当作没有字幕，不影响音频播放
        }
        return out;
    }
}