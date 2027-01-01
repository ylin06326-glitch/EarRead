package com.earread.podcast.ui;

import android.util.TypedValue;
import android.widget.TextView;

/**
 * 自动缩放文字：交给 TextView 自带的 autosize 机制，在不超过 maxLines 行的前提下，
 * 尽量用大字号把句子塞进这块固定大小的区域（宽度、高度、行数同时满足）。
 * 英文长句会自动变小，短句则保持大字号；因为用的是 TextView 自己的排版测量，
 * 不会出现「量出来能放下、实际画出来被裁掉」的问题。
 */
public final class AutoFit {
    private AutoFit() {
    }

    public static void fit(TextView tv, CharSequence text, int widthPx, int maxLines, float maxSp, float minSp) {
        if (text == null) text = "";
        int min = Math.max(6, (int) Math.floor(minSp + 0.001f));
        int max = Math.max(min + 1, (int) Math.floor(maxSp + 0.001f));
        tv.setMaxLines(maxLines);
        tv.setEllipsize(null);
        tv.setLineSpacing(0f, 1.12f);
        tv.setAutoSizeTextTypeUniformWithConfiguration(min, max, 1, TypedValue.COMPLEX_UNIT_SP);
        tv.setText(text);
    }
}