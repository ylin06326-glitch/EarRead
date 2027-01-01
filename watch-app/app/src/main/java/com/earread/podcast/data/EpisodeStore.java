package com.earread.podcast.data;

import android.content.Context;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/**
 * 扫描已导入的单集。
 * 存放位置（电脑用 adb push 到这里，App 不需要任何存储权限）：
 *   /sdcard/Android/data/com.earread.podcast/files/podcasts/<单集id>/
 *     ├─ info.json   {"title":"...","podcast":"...","audio":"audio.m4a","durationMs":123,"addedAt":1766...,"lineCount":86}
 *     ├─ subs.json   [{"s":0,"e":3200,"en":"...","zh":"..."}, ...]
 *     └─ audio.m4a
 */
public final class EpisodeStore {
    public static final String DIR = "podcasts";

    private EpisodeStore() {
    }

    public static List<File> roots(Context c) {
        List<File> roots = new ArrayList<>();
        File ext = c.getExternalFilesDir(null);
        if (ext != null) roots.add(new File(ext, DIR));
        roots.add(new File(c.getFilesDir(), DIR));
        return roots;
    }

    public static List<Episode> scan(Context c) {
        List<Episode> out = new ArrayList<>();
        for (File root : roots(c)) {
            File[] dirs = root.listFiles();
            if (dirs == null) continue;
            for (File d : dirs) {
                if (!d.isDirectory()) continue;
                Episode ep = read(d);
                if (ep != null) out.add(ep);
            }
        }
        Collections.sort(out, new Comparator<Episode>() {
            @Override
            public int compare(Episode a, Episode b) {
                return Long.compare(b.addedAt, a.addedAt);
            }
        });
        return out;
    }

    public static Episode find(Context c, String id) {
        if (id == null) return null;
        for (Episode ep : scan(c)) {
            if (ep.id.equals(id)) return ep;
        }
        return null;
    }

    private static Episode read(File dir) {
        try {
            File infoF = new File(dir, "info.json");
            if (!infoF.isFile()) return null;
            JSONObject o = new JSONObject(readText(infoF));
            String audioName = o.optString("audio", "audio.m4a");
            File audio = new File(dir, audioName);
            if (!audio.isFile()) return null;
            String id = dir.getName();
            String title = o.optString("title", id);
            String podcast = o.optString("podcast", "");
            long duration = o.optLong("durationMs", 0L);
            long added = o.optLong("addedAt", 0L);
            int count = o.optInt("lineCount", -1);
            if (count < 0) count = Subs.load(new File(dir, "subs.json")).size();
            return new Episode(id, title, podcast, dir, audio, duration, added, count);
        } catch (Exception e) {
            return null;
        }
    }

    public static String readText(File f) throws IOException {
        FileInputStream in = new FileInputStream(f);
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
            return new String(bos.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            try { in.close(); } catch (IOException ignored) { }
        }
    }
}