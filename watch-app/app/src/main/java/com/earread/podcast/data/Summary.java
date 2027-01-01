package com.earread.podcast.data;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * 单集的 AI 总结，存在单集文件夹里的 summary.json：
 *   {"tldr":"一句话总结","points":["要点 1","要点 2"],"source":"api|offline","model":"deepseek-flash","generatedAt":1766...}
 * 老版本写的 summary.json 没有 model 字段，照样能读。
 */
public final class Summary {
    public final String tldr;
    public final List<String> points;
    public final String source;
    public final String model;

    private Summary(String tldr, List<String> points, String source, String model) {
        this.tldr = tldr == null ? "" : tldr;
        this.points = Collections.unmodifiableList(points == null ? new ArrayList<String>() : points);
        this.source = source == null ? "" : source;
        this.model = model == null ? "" : model;
    }

    /** 是不是在线 AI 生成的总结（false = 电脑端本地拼的离线摘录）。 */
    public boolean isApi() {
        return "api".equals(source);
    }

    public boolean isEmpty() {
        return tldr.trim().isEmpty() && points.isEmpty();
    }

    /** 读单集文件夹里的 summary.json；没有、损坏或空的返回 null。 */
    public static Summary load(File epDir) {
        if (epDir == null) return null;
        try {
            File f = new File(epDir, "summary.json");
            if (!f.isFile() || f.length() < 2) return null;
            JSONObject o = new JSONObject(EpisodeStore.readText(f));
            String tldr = o.optString("tldr", "").trim();
            List<String> pts = new ArrayList<>();
            JSONArray arr = o.optJSONArray("points");
            if (arr != null) {
                for (int i = 0; i < arr.length(); i++) {
                    String s = arr.optString(i, "").trim();
                    if (!s.isEmpty()) pts.add(s);
                }
            }
            Summary s = new Summary(tldr, pts, o.optString("source", ""), o.optString("model", ""));
            return s.isEmpty() ? null : s;
        } catch (Throwable t) {
            return null;
        }
    }
}