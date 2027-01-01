#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
耳读 EarRead · 电脑端个人知识库
================================
三个主页面（QStackedWidget）：
  1) 曲库：全部专辑的封面卡片网格（封面 / 专辑名 / 集数 / 最新一集）
  2) 专辑页：大封面 + 单集列表（时长 / 句数 / AI 总结徽章）
  3) 单集详情：AI 总结卡片 + 虚拟列表逐句字幕（QListView + Model + Delegate）

入库能力全部保留（在左侧「导入」页，任何页面都能收到剪贴板链接）：
  拖拽文件 / 链接、链接输入框、复制链接自动下载、翻译 / 听写选项、任务列表、
  API 设置、手表状态 chip、立即同步、打开曲库文件夹、安装 App。
后台线程：PrepWorker / LinkWorker / SyncWorker / WatchMonitor / ApiTestWorker。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from html import escape as html_escape
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import earread_core as core  # noqa: E402

from PySide6.QtCore import (  # noqa: E402
    QAbstractListModel, QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect,
    QRectF, QSize, Qt, QThread, QTimer, Signal,
)
from PySide6.QtGui import (  # noqa: E402
    QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter,
    QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
    QDialog, QFileDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout,
    QInputDialog, QLabel, QLayout, QLineEdit, QListView, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QStyle, QStyleOptionViewItem, QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

MEDIA_EXT = core.AUDIO_EXT | core.VIDEO_EXT
ANY_EXT = MEDIA_EXT | core.SUB_EXT

# 兼容旧引用：预设已迁移到 core.API_PRESETS（10 家厂商 + 自定义）
API_PRESETS = core.API_PRESETS

# 复制这些站点的链接时自动下载（其它链接要手动粘贴到输入框回车，或拖进窗口）
AUTO_CLIP_HOSTS = (
    "youtube.com", "youtu.be", "bilibili.com", "b23.tv", "bili2233.cn",
    "xiaoyuzhoufm.com", "ximalaya.com", "soundcloud.com", "vimeo.com",
    "podcasts.apple.com", "podbean.com", "ted.com", "npr.org", "bbc.co.uk",
    "douyin.com", "iesdouyin.com", "weibo.com", "kuaishou.com",
)

CARD_W = 216          # 首页专辑卡片宽
COVER_R = 14          # 封面圆角
SIDEBAR_W = 200

QSS = """
/* iOS 深色模式：#000 底、#1C1C1E 分组卡片、#2C2C2E 提升层、系统蓝 #0A84FF；
   层级靠字号字重，不画生硬边框，用分组和间距区隔。 */
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 13px; color: #FFFFFF; }
QMainWindow, QDialog { background: #000000; }
QWidget#root { background: #000000; }
/* QScrollArea 的 viewport / 内容容器显式透明，避免露出系统浅色底 */
QScrollArea { border: none; background: transparent; }
QScrollArea#plain { background: transparent; }
QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; }
QFrame#card { background-color: #1C1C1E; border: none; border-radius: 16px; }

/* ---------- 侧边导航 ---------- */
QFrame#side { background: #1C1C1E; border: none; }
QLabel#brand { font-size: 20px; font-weight: 700; color: #FFFFFF; }
QLabel#brandSub { color: #6C6C70; font-size: 11px; }
QPushButton#nav {
    text-align: left; padding: 10px 14px; border-radius: 10px;
    background: transparent; border: none;
    color: #98989F; font-size: 14px; font-weight: 600;
}
QPushButton#nav:hover { background: #2C2C2E; color: #FFFFFF; }
QPushButton#nav:checked { background: rgba(10,132,255,46); border: none; color: #0A84FF; }
QFrame#sideSep { background: #2C2C2E; max-height: 1px; }

/* ---------- 标题层级 ---------- */
QLabel#pageTitle { font-size: 28px; font-weight: 800; color: #FFFFFF; }
QLabel#pageSub { color: #98989F; font-size: 13px; }
QLabel#h1 { font-size: 24px; font-weight: 700; color: #FFFFFF; }
QLabel#sub { color: #98989F; font-size: 12px; }
QLabel#sectionTitle { font-size: 15px; font-weight: 700; color: #FFFFFF; }
QLabel#field { color: #98989F; font-size: 12px; }
QLabel#foot { color: #6C6C70; font-size: 12px; }
QLabel#msg { color: #0A84FF; font-size: 12px; }
QLabel#hint { color: #FF9F0A; font-size: 12px; }

/* ---------- 手表 chip ---------- */
QLabel#watchChip {
    border-radius: 13px; padding: 7px 12px; background: #2C2C2E;
    color: #98989F; font-size: 12px;
}
QLabel#watchChip[ok="true"] { background: rgba(10,132,255,46); color: #0A84FF; }
QLabel#watchChip[ok="false"]:hover { background: #3A3A3C; }

/* ---------- 拖拽区 ---------- */
QFrame#drop { border: 2px dashed #38383A; border-radius: 18px; background: rgba(255,255,255,6); }
QFrame#drop[hover="true"] { border: 2px solid #0A84FF; background: rgba(10,132,255,26); }
QLabel#dzIcon { font-size: 30px; color: #0A84FF; font-weight: 300; }
QLabel#dzTitle { font-size: 19px; font-weight: 600; color: #FFFFFF; }
QLabel#dzSub { color: #98989F; font-size: 12px; }

/* ---------- 通用控件 ---------- */
QComboBox {
    background: #1C1C1E; border: none; border-radius: 10px;
    padding: 6px 10px; min-width: 150px;
}
QComboBox:hover { background: #2C2C2E; }
QComboBox:focus { background: #2C2C2E; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #2C2C2E; border: 1px solid #38383A; border-radius: 8px;
    selection-background-color: #0A84FF; selection-color: #FFFFFF; outline: none;
}
QPushButton {
    background: #2C2C2E; border: none; border-radius: 10px;
    padding: 7px 15px; color: #FFFFFF;
}
QPushButton:hover { background: #3A3A3C; }
QPushButton:pressed { background: #48484A; }
QPushButton:disabled { color: #6C6C70; background: #1C1C1E; }
QPushButton#primary { background: #0A84FF; border: none; color: #FFFFFF; font-weight: 600; }
QPushButton#primary:hover { background: #3395FF; }
QPushButton#primary:pressed { background: #0060DF; }
QPushButton#primary:disabled { background: #1C1C1E; color: #6C6C70; }
QPushButton#ghost { background: transparent; border: none; color: #0A84FF; }
QPushButton#ghost:hover { background: rgba(10,132,255,30); color: #3395FF; }
QPushButton#danger { background: transparent; border: none; color: #FF453A; }
QPushButton#danger:hover { background: rgba(255,69,58,30); color: #FF6961; }
QPushButton#chipBtn { background: #2C2C2E; border: none; border-radius: 13px; padding: 4px 13px; color: #98989F; font-size: 12px; }
QPushButton#chipBtn:hover { background: #3A3A3C; color: #FFFFFF; }
QLineEdit { background: #1C1C1E; border: none; border-radius: 10px; padding: 7px 10px; }
QLineEdit:focus { background: #2C2C2E; }
QLineEdit#linkEdit { background: #1C1C1E; border: none; border-radius: 12px; padding: 9px 12px; }
QLineEdit#linkEdit:focus { background: #2C2C2E; }
QLabel#linkIcon { font-size: 15px; color: #0A84FF; }
QCheckBox { color: #98989F; font-size: 12px; spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #48484A; background: transparent; }
QCheckBox::indicator:checked { background: #0A84FF; border-color: #0A84FF; }
QCheckBox::indicator:hover { border-color: #0A84FF; }

/* ---------- 滚动区 / 滚动条 ---------- */
QScrollArea { border: none; background: transparent; }
QScrollArea#plain { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 3px 2px; }
QScrollBar::handle:vertical { background: #48484A; border-radius: 4px; min-height: 34px; }
QScrollBar::handle:vertical:hover { background: #636366; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px 3px; }
QScrollBar::handle:horizontal { background: #48484A; border-radius: 4px; min-width: 34px; }
QScrollBar::handle:horizontal:hover { background: #636366; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- 专辑卡片 ---------- */
QFrame#albumCard { background: #1C1C1E; border: none; border-radius: 16px; }
QFrame#albumCard:hover { background: #2C2C2E; }
QLabel#albumName { font-size: 15px; font-weight: 700; color: #FFFFFF; }
QLabel#cardMeta { color: #98989F; font-size: 12px; }
QLabel#cardLatest { color: #6C6C70; font-size: 11px; }

/* ---------- 专辑页单集行 ---------- */
QFrame#epRow { background: #1C1C1E; border: none; border-radius: 14px; }
QFrame#epRow:hover { background: #2C2C2E; }
QLabel#epTitle { font-size: 14px; font-weight: 600; color: #FFFFFF; }
QLabel#epMeta { color: #98989F; font-size: 12px; }
QLabel#chev { color: #6C6C70; font-size: 20px; font-weight: 300; }

/* ---------- 徽章 ---------- */
QLabel#badgeApi {
    color: #0A84FF; background: rgba(10,132,255,40);
    border: none; border-radius: 9px;
    padding: 2px 9px; font-size: 11px; font-weight: 600;
}
QLabel#badgeOff {
    color: #FF9F0A; background: rgba(255,159,10,36);
    border: none; border-radius: 9px;
    padding: 2px 9px; font-size: 11px; font-weight: 600;
}
QLabel#badgeNone {
    color: #98989F; background: #2C2C2E;
    border: none; border-radius: 9px;
    padding: 2px 9px; font-size: 11px;
}

/* ---------- AI 总结卡片 ---------- */
QFrame#summaryCard { background: #1C1C1E; border: none; border-radius: 16px; }
QLabel#sumTitle { font-size: 15px; font-weight: 700; color: #FFFFFF; }
QLabel#tldr { font-size: 14px; color: #FFFFFF; }
QLabel#point { font-size: 13px; color: #D1D1D6; }

/* ---------- 字幕列表 ---------- */
QListView#subList {
    background: #1C1C1E; border: none; border-radius: 16px;
    outline: none;
}
QListView#subList::item { border: none; }

/* ---------- 任务行 ---------- */
QWidget#jobsInner { background: transparent; }
QLabel#jobsHint { color: #6C6C70; font-size: 12px; padding: 18px 4px; }
QFrame#job { background: #1C1C1E; border-radius: 12px; border: none; }
QLabel#jobName { color: #FFFFFF; font-weight: 600; }
QLabel#jobStatus { color: #98989F; font-size: 12px; }
QLabel#jobStatus[kind="ok"] { color: #30D158; }
QLabel#jobStatus[kind="wait"] { color: #FF9F0A; }
QLabel#jobStatus[kind="err"] { color: #FF453A; }
QProgressBar#jobBar { background: #2C2C2E; border: none; border-radius: 3px; }
QProgressBar#jobBar::chunk { background: #0A84FF; border-radius: 3px; }

QToolTip { background: #2C2C2E; color: #FFFFFF; border: 1px solid #38383A; border-radius: 6px; padding: 4px 8px; }
"""


# ============================================================================
# 通用小工具
# ============================================================================

def fmt_clock(ms) -> str:
    """毫秒 → mm:ss（超过 1 小时用 h:mm:ss）。"""
    try:
        s = max(0, int(float(ms or 0) // 1000))
    except (TypeError, ValueError):
        s = 0
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def fmt_date(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms or 0) / 1000).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


class ArrowComboBox(QComboBox):
    """QSS 美化后部分 Qt 版本不画默认下拉箭头，这里在 drop-down 区域自绘 chevron。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#98989F"), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        r = self.rect()
        cx = r.right() - 15
        cy = r.center().y() + 1
        p.drawLine(cx - 4, cy - 2, cx, cy + 2)
        p.drawLine(cx, cy + 2, cx + 4, cy - 2)
        p.end()


def _drag_supported(mime) -> bool:
    if not mime.hasUrls():
        return False
    for u in mime.urls():
        scheme = (u.scheme() or "").lower()
        if scheme in ("http", "https"):
            return True
        p = Path(u.toLocalFile())
        if p.is_dir() or p.suffix.lower() in ANY_EXT:
            return True
    return False


def _extract_drops(mime):
    paths: list[str] = []
    links: list[str] = []
    for u in mime.urls():
        scheme = (u.scheme() or "").lower()
        if scheme in ("http", "https"):
            links.append(u.toString())
            continue
        p = Path(u.toLocalFile())
        if p.is_dir():
            paths += [str(c) for c in sorted(p.iterdir())
                      if c.is_file() and c.suffix.lower() in ANY_EXT]
        elif p.is_file():
            paths.append(str(p))
    return paths, links


_COVER_CACHE: dict[tuple, QPixmap] = {}


def _cover_source_key(src: str) -> tuple:
    try:
        st = Path(src).stat()
        return (src, st.st_mtime_ns, st.st_size)
    except OSError:
        return (src, 0, 0)


def rounded_cover(src: str, w: int, h: int, radius: int = COVER_R,
                 label: str = "") -> QPixmap:
    """加载封面并居中裁剪成 w×h 圆角图；无封面时画深蓝渐变占位图。"""
    w, h = max(8, int(w)), max(8, int(h))
    cache_key = (_cover_source_key(src) if src else ("__placeholder__", label),
                 w, h, radius)
    cached = _COVER_CACHE.get(cache_key)
    if cached is not None:
        return cached

    pm: QPixmap | None = None
    if src and Path(src).is_file():
        img = QImage(src)
        if img.isNull():
            img = QImage(str(src))
        if not img.isNull():
            pm = QPixmap.fromImage(img)
            pm = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
            x = max(0, (pm.width() - w) // 2)
            y = max(0, (pm.height() - h) // 2)
            pm = pm.copy(x, y, w, h)

    if pm is None or pm.isNull():
        pm = _placeholder_pixmap(w, h, label, radius)
    else:
        out = QPixmap(w, h)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
        p.setClipPath(path)
        p.drawPixmap(0, 0, pm)
        p.setClipping(False)
        pen = QPen(QColor(255, 255, 255, 30), 1)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), radius, radius)
        p.end()
        pm = out

    if len(_COVER_CACHE) > 400:
        _COVER_CACHE.clear()
    _COVER_CACHE[cache_key] = pm
    return pm


def _placeholder_pixmap(w: int, h: int, label: str, radius: int) -> QPixmap:
    """iOS 深灰渐变 + 白色声波 + 首字母的克制占位封面（不用彩色装饰）。"""
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(path)

    grad = QLinearGradient(0, 0, w * 0.9, h)
    grad.setColorAt(0.0, QColor("#3A3A3C"))
    grad.setColorAt(0.55, QColor("#2C2C2E"))
    grad.setColorAt(1.0, QColor("#1C1C1E"))
    p.fillRect(QRectF(0, 0, w, h), grad)

    # 右上柔光圆（白色低透明度，只做层次不做装饰）
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 10))
    p.drawEllipse(QRectF(w * 0.55, -h * 0.28, w * 0.75, w * 0.75))

    # 底部声波柱
    bars = [0.28, 0.5, 0.38, 0.66, 0.44, 0.78, 0.52, 0.34, 0.6, 0.42, 0.26]
    bw = max(2.0, w * 0.022)
    gap = w * 0.022
    total = len(bars) * bw + (len(bars) - 1) * gap
    bx = (w - total) / 2
    base_y = h * 0.86
    for i, v in enumerate(bars):
        bh = h * 0.10 * v
        p.setBrush(QColor(255, 255, 255, 46 if i % 2 else 76))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bx, base_y - bh, bw, bh), bw / 2, bw / 2)
        bx += bw + gap

    # 首字母
    ch = (label or "E").strip()[:1].upper() or "E"
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(int(w * 0.34))
    f.setWeight(QFont.Weight.DemiBold)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 225))
    p.drawText(QRectF(0, h * 0.16, w, h * 0.42),
               Qt.AlignmentFlag.AlignCenter, ch)

    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 18), 1))
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), radius, radius)
    p.end()
    return pm


# ============================================================================
# FlowLayout：专辑卡片自动换行（每行约 4 个）
# ============================================================================

class FlowLayout(QLayout):
    def __init__(self, parent=None, hspacing: int = 14, vspacing: int = 14):
        super().__init__(parent)
        self._h = hspacing
        self._v = vspacing
        self._items: list[QLayout] = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        if 0 <= i < len(self._items):
            return self._items.pop(i)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y = eff.x(), eff.y()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            w, h = hint.width(), hint.height()
            next_x = x + w + self._h
            if next_x - self._h > eff.right() and line_h > 0:
                x = eff.x()
                y += line_h + self._v
                next_x = x + w + self._h
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), QSize(w, h)))
            x = next_x
            line_h = max(line_h, h)
        return y + line_h - rect.y() + m.bottom()


# ============================================================================
# 后台线程（与旧版一致，未改业务逻辑）
# ============================================================================

class PrepWorker(QThread):
    """处理一个文件：听写 → 翻译 → 打包。"""
    progress = Signal(int, str, float)   # job idx, stage/log, frac（<0 表示日志文字）
    done = Signal(int, dict)
    failed = Signal(int, str)

    def __init__(self, idx: int, src: Path, subs: Path | None, cfg: dict, engine: str,
                 whisper_model: str, title: str | None = None, podcast: str = "",
                 cover: Path | None = None):
        super().__init__()
        self.idx = idx
        self.src = src
        self.subs = subs
        self.cfg = cfg
        self.engine = engine
        self.whisper_model = whisper_model
        self.title = title
        self.podcast = podcast
        self.cover = cover

    def run(self):
        try:
            info = core.prepare_episode(
                self.src, self.cfg,
                subs_path=str(self.subs) if self.subs else None,
                title=self.title,
                podcast=self.podcast or "",
                engine=self.engine,
                whisper_model=self.whisper_model,
                cover=str(self.cover) if self.cover else None,
                progress=lambda stage, frac: self.progress.emit(self.idx, stage, frac),
                log=lambda m: self.progress.emit(self.idx, m.strip().lstrip("·").strip(), -1.0),
            )
            self.done.emit(self.idx, info)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(self.idx, str(e))


class LinkWorker(QThread):
    """把视频 / 播客链接用 yt-dlp 下到本地（只下音频流 + 英文字幕 + 元数据）。"""
    progress = Signal(int, float)
    done = Signal(int, dict)
    failed = Signal(int, str)

    def __init__(self, idx: int, url: str, cfg: dict):
        super().__init__()
        self.idx = idx
        self.url = url
        self.cfg = dict(cfg)

    def run(self):
        try:
            res = core.download_link(
                self.url, cfg=self.cfg,
                progress=lambda f: self.progress.emit(self.idx, f),
                log=lambda m: None)
            self.done.emit(self.idx, res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(self.idx, str(e))


class SyncWorker(QThread):
    """双向同步：待传单集推到手表 + 手表独有单集拉回电脑 + 补删已删副本，最后写回对齐的曲库版本号。"""
    ep_start = Signal(str)
    ep_done = Signal(str, bool, str)
    watch_deleted = Signal(int)
    pulled = Signal(int)
    all_done = Signal(int, int)

    def __init__(self, serial: str, eps: list[Path], pull_eids: list[str] | None = None):
        super().__init__()
        self.serial = serial
        self.eps = eps
        self.pull_eids = pull_eids or []

    def run(self):
        ok_n = fail_n = 0
        try:
            adb = core.Adb()
        except Exception as e:  # noqa: BLE001
            for ep in self.eps:
                self.ep_done.emit(ep.name, False, str(e))
            self.all_done.emit(0, len(self.eps))
            return
        try:
            before = len(core.load_pending_deletes())
            left = core.flush_pending_deletes(adb, self.serial)
            if before > len(left):
                self.watch_deleted.emit(before - len(left))
        except Exception:  # noqa: BLE001
            pass
        for ep in self.eps:
            try:
                info = json.loads((ep / "info.json").read_text(encoding="utf-8"))
                eid = info.get("id", ep.name)
            except Exception:
                eid = ep.name
            self.ep_start.emit(eid)
            try:
                core.push_episode(adb, self.serial, ep, log=lambda m: None)
                ok_n += 1
                self.ep_done.emit(eid, True, "")
            except Exception as e:  # noqa: BLE001
                fail_n += 1
                self.ep_done.emit(eid, False, str(e))
        pulled_n = 0
        for eid in self.pull_eids:
            try:
                core.pull_episode(adb, self.serial, eid)
                pulled_n += 1
            except Exception:  # noqa: BLE001
                pass
        if pulled_n:
            self.pulled.emit(pulled_n)
        # 同步完把「电脑曲库版本号」写回手表：下次比对版本就知道谁新谁旧，不会错位
        try:
            lib = core.load_lib_state()
            aligned = {"lib_rev": int(lib.get("lib_rev") or 0), "episodes": {}}
            for e in core.list_episodes():
                eid = str(e.get("id") or Path(e["_dir"]).name)
                rec = (lib.get("episodes") or {}).get(eid) or {}
                aligned["episodes"][eid] = {"rev": int(rec.get("rev") or 0)}
            core.write_watch_lib_state(adb, self.serial, aligned)
        except Exception:  # noqa: BLE001
            pass
        self.all_done.emit(ok_n, fail_n)


class WatchMonitor(QThread):
    """每 2.5 秒检查一次手表是否在线；不在线时每 12 秒尝试重连上次的地址。"""
    status = Signal(dict)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self._stop = False
        self._last_try = 0.0
        self._last_lib = 0.0
        self._last_serial: str | None = None
        self._watch_files: dict | None = None
        self._watch_state: dict | None = None

    def run(self):
        adb = None
        err = ""
        try:
            adb = core.Adb()
        except Exception as e:  # noqa: BLE001
            err = str(e)
        last_key = None
        while not self._stop:
            st = {"ok": False, "serial": "", "model": "", "android": "", "app": False,
                  "app_vc": 0, "app_ver": "", "error": err}
            if adb is not None:
                try:
                    serial = core.pick_watch(adb, self.cfg)
                    if not serial:
                        addr = (self.cfg.get("watch_addr") or "").strip()
                        if addr and time.time() - self._last_try > 12:
                            self._last_try = time.time()
                            try:
                                adb.connect(addr)
                            except Exception:
                                pass
                            serial = core.pick_watch(adb, self.cfg)
                    if serial:
                        info = core.watch_info(adb, serial)
                        installed = core.app_installed(adb, serial)
                        # 每 15 秒（或换设备时）读一次手表曲库清单 + 版本号，供双向同步比对
                        if serial != self._last_serial or time.time() - self._last_lib > 15:
                            self._last_serial = serial
                            self._last_lib = time.time()
                            try:
                                self._watch_files = core.watch_library(adb, serial)
                                self._watch_state = core.watch_lib_state(adb, serial)
                            except Exception:  # noqa: BLE001
                                self._watch_files = None
                                self._watch_state = None
                        st.update(ok=True, serial=serial, model=info.get("model", ""),
                                  android=info.get("android", ""),
                                  emu=serial.startswith("emulator-"),
                                  watch_files=self._watch_files, watch_state=self._watch_state,
                                  app=installed,
                                  app_vc=core.installed_version_code(adb, serial) if installed else 0,
                                  app_ver=core.installed_version_name(adb, serial) if installed else "")
                except Exception as e:  # noqa: BLE001
                    st["error"] = str(e)
            key = json.dumps(st, sort_keys=True)
            if key != last_key:
                last_key = key
                self.status.emit(st)
            for _ in range(25):
                if self._stop:
                    return
                self.msleep(100)

    def stop(self):
        self._stop = True


class ApiTestWorker(QThread):
    ok = Signal(bool, str)

    def __init__(self, api_cfg: dict):
        super().__init__()
        self.api_cfg = api_cfg

    def run(self):
        try:
            cfg = core.load_config()
            cfg["api"] = self.api_cfg
            res = core.test_api(cfg)
            self.ok.emit(True, res)
        except Exception as e:  # noqa: BLE001
            self.ok.emit(False, str(e))


class RetranslateWorker(QThread):
    """后台把一集的中文字幕用指定模型重新翻一遍（英文和时间轴不动）。"""
    progress = Signal(float)
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, ep_dir: str, cfg: dict, engine: str, api: dict | None):
        super().__init__()
        self.ep_dir = ep_dir
        self.cfg = cfg
        self.engine = engine
        self.api = api

    def run(self):
        try:
            res = core.retranslate_episode(
                self.ep_dir, self.cfg, engine=self.engine, api=self.api,
                progress=lambda f: self.progress.emit(float(f)),
                log=lambda m: None)
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class ResummaryWorker(QThread):
    """后台用指定模型重新生成一集的 AI 总结（summary.json）。"""
    done = Signal(dict, str)   # (summary, 在线失败改走离线的提示；正常为空)
    failed = Signal(str)

    def __init__(self, ep_dir: str, cfg: dict, engine: str, api: dict | None):
        super().__init__()
        self.ep_dir = ep_dir
        self.cfg = cfg
        self.engine = engine
        self.api = api

    def run(self):
        logs: list[str] = []
        try:
            cfg = dict(self.cfg)
            cfg["api"] = dict(cfg.get("api") or {})
            if self.engine == "api" and self.api:
                cfg["api"].update(self.api)
            sm = core.generate_summary(self.ep_dir, cfg, force=True,
                                       use_api=(self.engine == "api"),
                                       log=lambda m: logs.append(str(m)))
            if not sm:
                raise RuntimeError("这一集没有英文字幕，生成不了总结")
            warn = ""
            if self.engine == "api" and sm.get("source") != "api":
                warn = logs[-1].lstrip("· ") if logs else "在线总结失败，已改用离线摘录"
            self.done.emit(sm, warn)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


# ============================================================================
# 拖拽区
# ============================================================================

class DropZone(QFrame):
    filesDropped = Signal(list)
    linksDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(126)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(3)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon = QLabel("⇣")
        icon.setObjectName("dzIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t1 = QLabel("把英文播客 / 视频拖到这里")
        t1.setObjectName("dzTitle")
        t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t2 = QLabel("音频 mp3 / m4a / wav ｜ 视频 mp4 / mkv / mov ｜ 字幕 srt / vtt（可选，同名自动配对）\n"
                    "视频只取声音＋字幕；没有英文字幕会自动听写。也可以点这里选文件，或把网页链接拖进来。")
        t2.setObjectName("dzSub")
        t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(icon)
        lay.addWidget(t1)
        lay.addWidget(t2)

    def _set_hover(self, on: bool):
        self.setProperty("hover", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if _drag_supported(e.mimeData()):
            e.acceptProposedAction()
            self._set_hover(True)

    def dragLeaveEvent(self, e):
        self._set_hover(False)

    def dropEvent(self, e):
        self._set_hover(False)
        paths, links = _extract_drops(e.mimeData())
        if paths:
            self.filesDropped.emit(paths)
        if links:
            self.linksDropped.emit(links)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            files, _ = QFileDialog.getOpenFileNames(
                self, "选择音频 / 视频 / 字幕", str(Path.home()),
                "媒体与字幕 (*.mp3 *.m4a *.wav *.flac *.ogg *.opus *.aac *.mp4 *.mkv *.mov *.webm *.m4v *.srt *.vtt);;所有文件 (*.*)")
            if files:
                self.filesDropped.emit(files)


# ============================================================================
# 任务行
# ============================================================================

class JobRow(QFrame):
    def __init__(self, name: str):
        super().__init__()
        self.setObjectName("job")
        self.setToolTip(name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 9, 15, 11)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.name = QLabel(name)
        self.name.setObjectName("jobName")
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = QLabel("排队中…")
        self.status.setObjectName("jobStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status.setProperty("kind", "wait")
        top.addWidget(self.name, 1)
        top.addWidget(self.status, 0)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setObjectName("jobBar")
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)

    def set_state(self, text: str, frac: float | None = None, kind: str = "run"):
        self.status.setText(text)
        if self.status.property("kind") != kind:
            self.status.setProperty("kind", kind)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        if frac is not None:
            self.bar.setValue(int(max(0.0, min(1.0, frac)) * 1000))


STAGE_TEXT = {"准备": "准备中…", "听写": "听写中", "翻译": "翻译中",
              "打包": "打包中（压缩音频）", "总结": "生成 AI 总结…"}


# ============================================================================
# 专辑卡片 / 单集行
# ============================================================================

class AlbumCard(QFrame):
    clicked = Signal(object)

    def __init__(self, album: dict):
        super().__init__()
        self.album = album
        self.setObjectName("albumCard")
        self.setFixedWidth(CARD_W)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(album.get("name", ""))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 12)
        lay.setSpacing(7)

        cover = QLabel()
        cover.setFixedSize(CARD_W - 20, CARD_W - 20)
        cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cover.setPixmap(rounded_cover(
            album.get("cover", ""), CARD_W - 20, CARD_W - 20, COVER_R,
            album.get("name", "")))
        lay.addWidget(cover)

        name = QLabel(album.get("name", "未命名专辑"))
        name.setObjectName("albumName")
        name.setWordWrap(True)
        name.setFixedHeight(42)
        lay.addWidget(name)

        meta = QLabel(f"{album.get('count', 0)} 集")
        meta.setObjectName("cardMeta")
        lay.addWidget(meta)

        eps = album.get("episodes") or []
        latest = eps[0] if eps else {}
        latest_title = latest.get("title") or "暂无单集"
        latest_date = fmt_date(latest.get("addedAt"))
        latest_lbl = QLabel((latest_title + (" · " + latest_date if latest_date else "")))
        latest_lbl.setObjectName("cardLatest")
        latest_lbl.setWordWrap(False)
        fm = latest_lbl.fontMetrics()
        latest_lbl.setText(fm.elidedText(latest_lbl.text(), Qt.TextElideMode.ElideRight,
                                         CARD_W - 20))
        lay.addWidget(latest_lbl)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.album)
        super().mouseReleaseEvent(e)


def summary_badge(summary: dict | None, compact: bool = True) -> QLabel:
    if summary and summary.get("source") == "api":
        model = (summary.get("model") or "").strip()
        txt = "AI 总结" if compact else ("AI 总结 · " + (model or "在线 API"))
        obj = "badgeApi"
    elif summary:
        txt = "离线摘录" if compact else "离线摘录 · 本机生成"
        obj = "badgeOff"
    else:
        txt = "暂无总结"
        obj = "badgeNone"
    b = QLabel(txt)
    b.setObjectName(obj)
    b.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return b


class EpisodeRow(QFrame):
    clicked = Signal(object)

    def __init__(self, ep: dict):
        super().__init__()
        self.ep = ep
        self.setObjectName("epRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(78)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 14, 10)
        lay.setSpacing(13)

        thumb = QLabel()
        thumb.setFixedSize(56, 56)
        thumb.setPixmap(rounded_cover(ep.get("_cover", ""), 56, 56, 11,
                                       ep.get("title", "")))
        lay.addWidget(thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        mid = QVBoxLayout()
        mid.setSpacing(5)
        title = QLabel(ep.get("title", "未命名单集"))
        title.setObjectName("epTitle")
        title.setWordWrap(False)
        title_fm = title.fontMetrics()
        title.setText(title_fm.elidedText(title.text(), Qt.TextElideMode.ElideRight, 520))
        mid.addWidget(title)

        parts = [fmt_clock(ep.get("durationMs")),
                 f"{ep.get('lineCount', 0)} 句",
                 fmt_date(ep.get("addedAt"))]
        meta = QLabel("　·　".join(p for p in parts if p))
        meta.setObjectName("epMeta")
        mid.addWidget(meta)
        lay.addLayout(mid, 1)

        lay.addWidget(summary_badge(ep.get("_summary")), 0, Qt.AlignmentFlag.AlignVCenter)
        chev = QLabel("›")
        chev.setObjectName("chev")
        lay.addWidget(chev, 0, Qt.AlignmentFlag.AlignVCenter)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.ep)
        super().mouseReleaseEvent(e)


# ============================================================================
# 字幕虚拟列表：Model + Delegate（682 句也不建 QWidget）
# ============================================================================

class SubtitleModel(QAbstractListModel):
    def __init__(self, subs: list[dict] | None = None):
        super().__init__()
        self.subs = subs or []

    def rowCount(self, parent=None):
        if parent is not None and parent.isValid():
            return 0
        return len(self.subs)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.subs)):
            return None
        item = self.subs[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.get("en", "")
        if role == Qt.ItemDataRole.UserRole:
            return item
        return None


class SubtitleDelegate(QStyledItemDelegate):
    """英文在上、中文在下；行高按宽度缓存，避免 682 次重复排版。"""

    TIME_W = 46
    PAD_X = 16
    GAP = 12
    TOP = 12
    BOTTOM = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self._width = 800
        self._hcache: dict[tuple[int, int], int] = {}
        self._font_en = QFont("Microsoft YaHei UI")
        self._font_en.setPixelSize(13)
        self._font_zh = QFont("Microsoft YaHei UI")
        self._font_zh.setPixelSize(12)

    def set_width(self, w: int):
        w = max(200, int(w))
        if w != self._width:
            self._width = w
            self._hcache.clear()

    def _text_width(self) -> int:
        return max(120, self._width - self.PAD_X - self.TIME_W - self.GAP - self.PAD_X)

    def _row_height(self, row: int) -> int:
        key = (row, self._width)
        cached = self._hcache.get(key)
        if cached is not None:
            return cached
        item = self._subs[row]
        tw = self._text_width()
        fm_en = QFontMetrics(self._font_en)
        fm_zh = QFontMetrics(self._font_zh)
        en_rect = fm_en.boundingRect(QRect(0, 0, tw, 100000),
                                     Qt.TextFlag.TextWordWrap, item.get("en", ""))
        zh_rect = fm_zh.boundingRect(QRect(0, 0, tw, 100000),
                                     Qt.TextFlag.TextWordWrap, item.get("zh", ""))
        h = self.TOP + en_rect.height() + 5 + zh_rect.height() + self.BOTTOM
        h = max(58, h)
        self._hcache[key] = h
        return h

    def attach(self, subs: list[dict]):
        self._subs = subs or []
        self._hcache.clear()

    def sizeHint(self, option: QStyleOptionViewItem, index):
        if not index.isValid() or not getattr(self, "_subs", None):
            return QSize(0, 0)
        w = option.rect.width() if option.rect.width() > 100 else self._width
        if w != self._width:
            self.set_width(w)
        return QSize(w, self._row_height(index.row()))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        if not index.isValid() or not getattr(self, "_subs", None):
            return
        item = self._subs[index.row()]
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if hover:
            painter.fillRect(rect, QColor(255, 255, 255, 10))
        # 底部分隔线
        pen = QPen(QColor(255, 255, 255, 12), 1)
        painter.setPen(pen)
        painter.drawLine(rect.left() + self.PAD_X, rect.bottom() - 1,
                         rect.right() - self.PAD_X, rect.bottom() - 1)

        # 时间
        t = fmt_clock(item.get("s", 0))
        painter.setFont(self._font_zh)
        painter.setPen(QColor("#6C6C70"))
        painter.drawText(QRect(rect.left() + self.PAD_X, rect.top() + self.TOP,
                               self.TIME_W, 20),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, t)

        tx = rect.left() + self.PAD_X + self.TIME_W + self.GAP
        tw = rect.width() - (tx - rect.left()) - self.PAD_X

        # 英文
        painter.setFont(self._font_en)
        painter.setPen(QColor("#FFFFFF"))
        en_rect = QRect(tx, rect.top() + self.TOP - 1, tw, 100000)
        painter.drawText(en_rect, Qt.TextFlag.TextWordWrap, item.get("en", ""))
        en_h = QFontMetrics(self._font_en).boundingRect(
            QRect(0, 0, tw, 100000), Qt.TextFlag.TextWordWrap, item.get("en", "")).height()

        # 中文
        painter.setFont(self._font_zh)
        painter.setPen(QColor("#98989F"))
        zh_top = rect.top() + self.TOP + en_h + 5
        zh_rect = QRect(tx, zh_top, tw, 100000)
        painter.drawText(zh_rect, Qt.TextFlag.TextWordWrap, item.get("zh", ""))
        painter.restore()


# ============================================================================
# API 设置对话框（厂商预设 + 可编辑模型 + Key 显隐 + 测试连接）
# ============================================================================

class ApiSettingsDialog(QDialog):
    def __init__(self, parent, cfg: dict):
        super().__init__(parent)
        self.setWindowTitle("API 设置 · 翻译与 AI 总结")
        self.setModal(True)
        self.resize(600, 356)
        self.cfg = cfg
        self._test_worker: ApiTestWorker | None = None
        self._loading = True

        api = cfg.get("api", {}) or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(11)

        t = QLabel("API 设置 · 翻译与 AI 总结")
        t.setObjectName("h1")
        lay.addWidget(t)
        d = QLabel("选择国内厂商预设，只需填 API Key；Key 只保存在这台电脑的 "
                   "pc-tools/config.json 里，仅用于在线翻译和 AI 总结，手表端始终离线。")
        d.setObjectName("sub")
        d.setWordWrap(True)
        lay.addWidget(d)

        # 厂商
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel("厂商")
        lbl.setObjectName("field")
        lbl.setFixedWidth(72)
        row.addWidget(lbl)
        self.preset = ArrowComboBox()
        for p in core.API_PRESETS:
            self.preset.addItem(p["name"], p["key"])
        row.addWidget(self.preset, 1)
        lay.addLayout(row)

        # Base URL（仅自定义显示）
        self.urlRowWidget = QWidget()
        url_row = QHBoxLayout(self.urlRowWidget)
        url_row.setContentsMargins(0, 0, 0, 0)
        url_row.setSpacing(10)
        url_lbl = QLabel("Base URL")
        url_lbl.setObjectName("field")
        url_lbl.setFixedWidth(72)
        self.edUrl = QLineEdit(api.get("base_url", ""))
        self.edUrl.setPlaceholderText("https://api.example.com/v1")
        url_row.addWidget(url_lbl)
        url_row.addWidget(self.edUrl, 1)
        lay.addWidget(self.urlRowWidget)

        # 模型（可编辑下拉，候选 alt_models）
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        m_lbl = QLabel("模型")
        m_lbl.setObjectName("field")
        m_lbl.setFixedWidth(72)
        self.cbModel = ArrowComboBox()
        self.cbModel.setEditable(True)
        self.cbModel.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cbModel.lineEdit().setPlaceholderText("选择或直接输入模型名")
        mrow.addWidget(m_lbl)
        mrow.addWidget(self.cbModel, 1)
        lay.addLayout(mrow)

        # Key + 显示/隐藏
        krow = QHBoxLayout()
        krow.setSpacing(10)
        k_lbl = QLabel("API Key")
        k_lbl.setObjectName("field")
        k_lbl.setFixedWidth(72)
        self.edKey = QLineEdit(api.get("api_key", ""))
        self.edKey.setEchoMode(QLineEdit.EchoMode.Password)
        self.edKey.setPlaceholderText("sk-…（只存本机）")
        self.btnShowKey = QPushButton("显示")
        self.btnShowKey.setObjectName("ghost")
        self.btnShowKey.setCheckable(True)
        self.btnShowKey.setFixedWidth(64)
        krow.addWidget(k_lbl)
        krow.addWidget(self.edKey, 1)
        krow.addWidget(self.btnShowKey)
        lay.addLayout(krow)

        # 厂商说明
        self.note = QLabel("")
        self.note.setObjectName("sub")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(
            "background:#1C1C1E; border:none; border-radius:10px; "
            "padding:9px 12px; color:#98989F;")
        lay.addWidget(self.note)

        # 测试结果
        self.testResult = QLabel("")
        self.testResult.setObjectName("msg")
        self.testResult.setWordWrap(True)
        self.testResult.setVisible(False)
        lay.addWidget(self.testResult)

        lay.addStretch(1)

        btns = QHBoxLayout()
        self.btnTest = QPushButton("测试连接")
        btns.addWidget(self.btnTest)
        btns.addStretch(1)
        self.btnCancel = QPushButton("取消")
        self.btnSave = QPushButton("保存")
        self.btnSave.setObjectName("primary")
        btns.addWidget(self.btnCancel)
        btns.addWidget(self.btnSave)
        lay.addLayout(btns)

        # 回显：provider 优先，其次按 base_url 反查，最后自定义
        provider = (api.get("provider") or "").strip()
        preset = core.preset_by_key(provider) if provider else None
        if preset is None:
            preset = core.preset_by_base_url(api.get("base_url", ""))
        if preset is None:
            preset = core.preset_by_key("custom")
        idx = self.preset.findData(preset["key"])
        self.preset.setCurrentIndex(max(0, idx))
        self._populate_models(preset, api.get("model", ""))
        self.edUrl.setText(api.get("base_url", "") or preset.get("base_url", ""))
        self._apply_vendor_visibility(preset)
        self.note.setText(preset.get("note", ""))

        self.preset.currentIndexChanged.connect(self._on_vendor_changed)
        self.btnShowKey.toggled.connect(self._toggle_key_visible)
        self.btnTest.clicked.connect(self._test)
        self.btnSave.clicked.connect(self._save)
        self.btnCancel.clicked.connect(self.reject)
        self._loading = False

    # ------------------------------------------------------------------
    def _current_preset(self) -> dict:
        key = self.preset.currentData()
        return core.preset_by_key(key) or core.API_PRESETS[-1]

    def _populate_models(self, preset: dict, current: str = ""):
        self.cbModel.blockSignals(True)
        self.cbModel.clear()
        for m in preset.get("alt_models", []):
            self.cbModel.addItem(m)
        if current and self.cbModel.findText(current) < 0:
            self.cbModel.addItem(current)
        self.cbModel.setEditText(current or preset.get("model", ""))
        self.cbModel.blockSignals(False)

    def _apply_vendor_visibility(self, preset: dict):
        is_custom = preset["key"] == "custom"
        self.urlRowWidget.setVisible(is_custom)
        # 非自定义厂商：Base URL 由预设决定（输入框隐藏，但仍保留值用于保存）
        if not is_custom and preset.get("base_url"):
            self.edUrl.setText(preset["base_url"])

    def _on_vendor_changed(self, _i: int):
        if self._loading:
            return
        preset = self._current_preset()
        self.note.setText(preset.get("note", ""))
        self._apply_vendor_visibility(preset)
        self._populate_models(preset, preset.get("model", ""))
        if preset["key"] != "custom" and preset.get("base_url"):
            self.edUrl.setText(preset["base_url"])

    def _toggle_key_visible(self, on: bool):
        self.edKey.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self.btnShowKey.setText("隐藏" if on else "显示")

    def _current_api(self) -> dict:
        preset = self._current_preset()
        if preset["key"] == "custom":
            base_url = self.edUrl.text().strip()
        else:
            base_url = preset.get("base_url", "") or self.edUrl.text().strip()
        return {
            "provider": preset["key"],
            "base_url": base_url,
            "model": self.cbModel.currentText().strip(),
            "api_key": self.edKey.text().strip(),
            "timeout": 180,
        }

    def _test(self):
        api = self._current_api()
        if not (api["base_url"] and api["model"] and api["api_key"]):
            QMessageBox.warning(self, "API 设置", "Base URL、模型名和 API Key 都要填上。")
            return
        self.btnTest.setEnabled(False)
        self.btnTest.setText("测试中…")
        self.testResult.setVisible(True)
        self.testResult.setStyleSheet("color:#FF9F0A;")
        self.testResult.setText("正在请求接口，请稍候…")
        self._test_worker = ApiTestWorker(api)
        self._test_worker.ok.connect(self._on_test_done)
        self._test_worker.start()

    def _on_test_done(self, ok: bool, msg: str):
        self.btnTest.setEnabled(True)
        self.btnTest.setText("测试连接")
        self.testResult.setVisible(True)
        if ok:
            self.testResult.setStyleSheet("color:#0A84FF;")
            self.testResult.setText("✓ 连接正常，试译结果：" + str(msg))
        else:
            self.testResult.setStyleSheet("color:#FF453A;")
            self.testResult.setText("✗ 测试失败：" + str(msg)[:400])

    def _save(self):
        api = self._current_api()
        if not api["base_url"] or not api["model"]:
            QMessageBox.warning(self, "API 设置",
                                "自定义厂商需要填写 Base URL；模型名也不能为空。")
            return
        # 合并保存：保留 translate_model / workers 这类不在对话框里的附加字段
        self.cfg["api"] = {**(self.cfg.get("api") or {}), **api}
        core.save_config(self.cfg)
        self.accept()


class AlbumPickDialog(QDialog):
    """改所属专辑：下拉选已有专辑，也可以直接输入新专辑名（留空 = 未分类）。"""

    def __init__(self, parent, current: str, albums: list[str]):
        super().__init__(parent)
        self.setWindowTitle("改所属专辑")
        self.setModal(True)
        self.resize(480, 236)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(11)

        t = QLabel("改所属专辑")
        t.setObjectName("h1")
        lay.addWidget(t)
        d = QLabel("同系列的节目放进同一个专辑，曲库里就会合并成一张专辑卡片。"
                   "可以直接输入新的专辑名；留空 = 未分类。")
        d.setObjectName("sub")
        d.setWordWrap(True)
        lay.addWidget(d)

        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel("专辑名")
        lbl.setObjectName("field")
        lbl.setFixedWidth(64)
        row.addWidget(lbl)
        self.cb = ArrowComboBox()
        self.cb.setEditable(True)
        self.cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for a in albums:
            self.cb.addItem(a)
        self.cb.setEditText(current)
        self.cb.lineEdit().setPlaceholderText("留空 = 未分类")
        row.addWidget(self.cb, 1)
        lay.addLayout(row)
        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btnCancel = QPushButton("取消")
        self.btnOk = QPushButton("移动")
        self.btnOk.setObjectName("primary")
        btns.addWidget(self.btnCancel)
        btns.addWidget(self.btnOk)
        lay.addLayout(btns)
        self.btnCancel.clicked.connect(self.reject)
        self.btnOk.clicked.connect(self.accept)
        self.cb.lineEdit().returnPressed.connect(self.accept)

    def value(self) -> str:
        return self.cb.currentText().strip()


class ModelPickDialog(QDialog):
    """重新翻译 / 重新总结 共用的「选模型」对话框（版式和「API 设置」一致）。
    用法：
        dlg = ModelPickDialog(self, cfg, kind="translate", ep_title=title, line_count=n)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            res = dlg.result_data()   # {"engine": "api"|"offline", "api": {...}|None, "save_default": bool}
    """
    OFFLINE_KEY = "__offline__"

    def __init__(self, parent, cfg: dict, *, kind: str, ep_title: str, line_count: int = 0):
        super().__init__(parent)
        self.kind = kind
        self._loading = True
        self._test_worker: ApiTestWorker | None = None
        self._api: dict | None = None
        self._save_default = False

        is_tr = kind == "translate"
        title_txt = "重新翻译字幕" if is_tr else "重新生成 AI 总结"
        self.setWindowTitle(title_txt)
        self.setModal(True)
        self.resize(600, 430)

        api = cfg.get("api", {}) or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)

        t = QLabel(title_txt)
        t.setObjectName("h1")
        lay.addWidget(t)
        if is_tr:
            desc = (f"用所选模型把《{ep_title}》的 {line_count} 句英文重新翻成中文。"
                    "英文原句和时间轴不动，旧译文会被覆盖；只换模型也行，不用改「API 设置」。")
        else:
            desc = (f"用所选模型给《{ep_title}》重新生成 AI 总结（一句话总览 + 要点）。"
                    "旧总结会被覆盖；只换模型也行，不用改「API 设置」。")
        d = QLabel(desc)
        d.setObjectName("sub")
        d.setWordWrap(True)
        lay.addWidget(d)

        # 模型来源：在线厂商 + 本机离线
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel("模型来源")
        lbl.setObjectName("field")
        lbl.setFixedWidth(72)
        row.addWidget(lbl)
        self.preset = ArrowComboBox()
        for p in core.API_PRESETS:
            self.preset.addItem(p["name"], p["key"])
        self.preset.addItem("本机离线翻译（不耗 API）" if is_tr else "本机离线摘录（不耗 API）",
                            self.OFFLINE_KEY)
        row.addWidget(self.preset, 1)
        lay.addLayout(row)

        # 下面这组只有选在线 API 时才显示
        self.apiBox = QWidget()
        api_lay = QVBoxLayout(self.apiBox)
        api_lay.setContentsMargins(0, 0, 0, 0)
        api_lay.setSpacing(10)

        self.urlRowWidget = QWidget()
        url_row = QHBoxLayout(self.urlRowWidget)
        url_row.setContentsMargins(0, 0, 0, 0)
        url_row.setSpacing(10)
        url_lbl = QLabel("Base URL")
        url_lbl.setObjectName("field")
        url_lbl.setFixedWidth(72)
        self.edUrl = QLineEdit(api.get("base_url", ""))
        self.edUrl.setPlaceholderText("https://api.example.com/v1")
        url_row.addWidget(url_lbl)
        url_row.addWidget(self.edUrl, 1)
        api_lay.addWidget(self.urlRowWidget)

        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        m_lbl = QLabel("模型")
        m_lbl.setObjectName("field")
        m_lbl.setFixedWidth(72)
        self.cbModel = ArrowComboBox()
        self.cbModel.setEditable(True)
        self.cbModel.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cbModel.lineEdit().setPlaceholderText("选择或直接输入模型名")
        mrow.addWidget(m_lbl)
        mrow.addWidget(self.cbModel, 1)
        api_lay.addLayout(mrow)

        krow = QHBoxLayout()
        krow.setSpacing(10)
        k_lbl = QLabel("API Key")
        k_lbl.setObjectName("field")
        k_lbl.setFixedWidth(72)
        self.edKey = QLineEdit(api.get("api_key", ""))
        self.edKey.setEchoMode(QLineEdit.EchoMode.Password)
        self.edKey.setPlaceholderText("sk-…（只存本机）")
        self.btnShowKey = QPushButton("显示")
        self.btnShowKey.setObjectName("ghost")
        self.btnShowKey.setCheckable(True)
        self.btnShowKey.setFixedWidth(64)
        krow.addWidget(k_lbl)
        krow.addWidget(self.edKey, 1)
        krow.addWidget(self.btnShowKey)
        api_lay.addLayout(krow)
        lay.addWidget(self.apiBox)

        self.note = QLabel("")
        self.note.setObjectName("sub")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(
            "background:#1C1C1E; border:none; border-radius:10px; "
            "padding:9px 12px; color:#98989F;")
        lay.addWidget(self.note)

        self.offNote = QLabel(
            "用这台电脑上已缓存的离线模型重新翻译，不联网、不花 API 额度，速度慢一些。"
            if is_tr else
            "按关键词和句子从字幕里拼一份本地摘要，不联网、不花 API 额度；质量不如在线 AI 总结。")
        self.offNote.setObjectName("sub")
        self.offNote.setWordWrap(True)
        self.offNote.setStyleSheet(
            "background:#1C1C1E; border:none; border-radius:10px; "
            "padding:9px 12px; color:#98989F;")
        self.offNote.setVisible(False)
        lay.addWidget(self.offNote)

        self.chkDefault = QCheckBox("同时把这组 API 设置（厂商 / 模型 / Key）存为默认，以后导入新单集也用它")
        self.chkDefault.setVisible(False)
        lay.addWidget(self.chkDefault)

        self.testResult = QLabel("")
        self.testResult.setObjectName("msg")
        self.testResult.setWordWrap(True)
        self.testResult.setVisible(False)
        lay.addWidget(self.testResult)

        lay.addStretch(1)

        btns = QHBoxLayout()
        self.btnTest = QPushButton("测试连接")
        btns.addWidget(self.btnTest)
        btns.addStretch(1)
        self.btnCancel = QPushButton("取消")
        self.btnStart = QPushButton("开始重新翻译" if is_tr else "开始生成")
        self.btnStart.setObjectName("primary")
        btns.addWidget(self.btnCancel)
        btns.addWidget(self.btnStart)
        lay.addLayout(btns)

        # 回显当前设置（provider 优先，其次 base_url 反查，最后自定义）
        provider = (api.get("provider") or "").strip()
        preset = core.preset_by_key(provider) if provider else None
        if preset is None:
            preset = core.preset_by_base_url(api.get("base_url", ""))
        if preset is None:
            preset = core.preset_by_key("custom")
        idx = self.preset.findData(preset["key"])
        self.preset.setCurrentIndex(max(0, idx))
        self._populate_models(preset, api.get("model", ""))
        self.edUrl.setText(api.get("base_url", "") or preset.get("base_url", ""))
        self._apply_visibility(preset)

        self.preset.currentIndexChanged.connect(self._on_source_changed)
        self.btnShowKey.toggled.connect(self._toggle_key_visible)
        self.btnTest.clicked.connect(self._test)
        self.btnCancel.clicked.connect(self.reject)
        self.btnStart.clicked.connect(self._start)
        self._loading = False

    # ------------------------------------------------------------------
    def _is_offline(self) -> bool:
        return self.preset.currentData() == self.OFFLINE_KEY

    def _current_preset(self) -> dict:
        return core.preset_by_key(self.preset.currentData()) or core.API_PRESETS[-1]

    def _populate_models(self, preset: dict, current: str = ""):
        self.cbModel.blockSignals(True)
        self.cbModel.clear()
        for m in preset.get("alt_models", []):
            self.cbModel.addItem(m)
        if current and self.cbModel.findText(current) < 0:
            self.cbModel.addItem(current)
        self.cbModel.setEditText(current or preset.get("model", ""))
        self.cbModel.blockSignals(False)

    def _apply_visibility(self, preset: dict | None):
        if self._is_offline():
            self.apiBox.setVisible(False)
            self.note.setVisible(False)
            self.offNote.setVisible(True)
            self.chkDefault.setVisible(False)
            self.btnTest.setVisible(False)
            return
        preset = preset or self._current_preset()
        self.apiBox.setVisible(True)
        self.note.setVisible(True)
        self.offNote.setVisible(False)
        self.chkDefault.setVisible(True)
        self.btnTest.setVisible(True)
        is_custom = preset["key"] == "custom"
        self.urlRowWidget.setVisible(is_custom)
        if not is_custom and preset.get("base_url"):
            self.edUrl.setText(preset["base_url"])
        self.note.setText(preset.get("note", ""))

    def _on_source_changed(self, _i: int):
        if self._loading:
            return
        self.testResult.setVisible(False)
        if self._is_offline():
            self._apply_visibility(None)
            return
        preset = self._current_preset()
        self._apply_visibility(preset)
        self._populate_models(preset, preset.get("model", ""))
        if preset["key"] != "custom" and preset.get("base_url"):
            self.edUrl.setText(preset["base_url"])

    def _toggle_key_visible(self, on: bool):
        self.edKey.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self.btnShowKey.setText("隐藏" if on else "显示")

    def _current_api(self) -> dict:
        preset = self._current_preset()
        if preset["key"] == "custom":
            base_url = self.edUrl.text().strip()
        else:
            base_url = preset.get("base_url", "") or self.edUrl.text().strip()
        return {
            "provider": preset["key"],
            "base_url": base_url,
            "model": self.cbModel.currentText().strip(),
            "api_key": self.edKey.text().strip(),
            "timeout": 180,
        }

    def _test(self):
        api = self._current_api()
        if not (api["base_url"] and api["model"] and api["api_key"]):
            QMessageBox.warning(self, "选模型", "Base URL、模型名和 API Key 都要填上。")
            return
        self.btnTest.setEnabled(False)
        self.btnTest.setText("测试中…")
        self.testResult.setVisible(True)
        self.testResult.setStyleSheet("color:#FF9F0A;")
        self.testResult.setText("正在请求接口，请稍候…")
        self._test_worker = ApiTestWorker(api)
        self._test_worker.ok.connect(self._on_test_done)
        self._test_worker.start()

    def _on_test_done(self, ok: bool, msg: str):
        self.btnTest.setEnabled(True)
        self.btnTest.setText("测试连接")
        self.testResult.setVisible(True)
        if ok:
            self.testResult.setStyleSheet("color:#0A84FF;")
            self.testResult.setText("✓ 连接正常，试译结果：" + str(msg))
        else:
            self.testResult.setStyleSheet("color:#FF453A;")
            self.testResult.setText("✗ 测试失败：" + str(msg)[:400])

    def _start(self):
        if self._is_offline():
            self._api = None
            self._save_default = False
            self.accept()
            return
        api = self._current_api()
        if not api["base_url"] or not api["model"]:
            QMessageBox.warning(self, "选模型", "所选厂商需要填写 Base URL；模型名也不能为空。")
            return
        if not api["api_key"]:
            QMessageBox.warning(self, "选模型", "还没填 API Key —— 没有 Key 没法调在线模型。\n"
                                "想先不填 Key 的话，把「模型来源」改成「本机离线…」。")
            return
        self._api = api
        self._save_default = self.chkDefault.isChecked()
        self.accept()

    def result_data(self) -> dict:
        if self._is_offline():
            return {"engine": "offline", "api": None, "save_default": False}
        return {"engine": "api", "api": self._api, "save_default": self._save_default}


# ============================================================================
# 主窗口
# ============================================================================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("耳读 EarRead · 个人知识库")
        self.resize(1160, 760)
        self.setMinimumSize(1060, 680)
        self.cfg = core.load_config()
        self.jobs: list[dict] = []
        self.queue: list[int] = []
        self.prep_worker: PrepWorker | None = None
        self.dl_worker: LinkWorker | None = None
        self.sync_worker: SyncWorker | None = None
        self.ep_worker: QThread | None = None   # 重新翻译 / 重新总结 的后台任务
        self.monitor: WatchMonitor | None = None
        self.watch: dict = {"ok": False}
        self.watch_files: dict | None = None   # 手表曲库文件清单 {eid: {文件名: 字节}}
        self.watch_state: dict | None = None   # 手表上记的曲库版本号
        self.rows_by_eid: dict[str, JobRow] = {}
        self._last_clip_url = ""
        self.episodes: list[dict] = []
        self.albums: list[dict] = []
        self._cur_album_name = ""
        self._cur_ep: dict | None = None
        self.setAcceptDrops(True)  # 窗口任意位置接收文件 / 链接拖放
        self._apply_dark_palette()
        self._build_ui()
        core.EPISODES_DIR.mkdir(parents=True, exist_ok=True)
        self._refresh_counts()
        self._update_api_hint()
        self.monitor = WatchMonitor(self.cfg)
        self.monitor.status.connect(self._on_watch_status)
        self.monitor.start()
        # 剪贴板里已经有的旧链接不算新复制的，从窗口打开之后才开始自动接住
        try:
            olds = core.find_urls(QApplication.clipboard().text() or "")
            self._last_clip_url = olds[0] if olds else ""
        except Exception:  # noqa: BLE001
            pass
        self.clipTimer = QTimer(self)
        self.clipTimer.timeout.connect(self._poll_clipboard)
        self.clipTimer.start(700)

    # ------------------------------------------------------------------ UI
    @staticmethod
    def _apply_dark_palette():
        """QSS 之外再兜底一层深色调色板，防止任何漏网容器露出系统浅灰底。"""
        app = QApplication.instance()
        if app is None:
            return
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#000000"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#1C1C1E"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#2C2C2E"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#2C2C2E"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#0A84FF"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2C2C2E"))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#FFFFFF"))
        app.setPalette(pal)

    @staticmethod
    def _transparent_viewport(area: QScrollArea):
        vp = area.viewport()
        if vp is not None:
            # 关闭默认 palette 填充，背景交给 QSS（透明 / 卡片色）
            vp.setAutoFillBackground(False)

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        root_lay = QHBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        root_lay.addWidget(self._build_sidebar())

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(22, 18, 22, 12)
        right_lay.setSpacing(10)
        root_lay.addWidget(right, 1)

        self.stack = QStackedWidget()
        right_lay.addWidget(self.stack, 1)

        self.pageLibrary = self._build_library_page()
        self.pageAlbum = self._build_album_page()
        self.pageEpisode = self._build_episode_page()
        self.pageImport = self._build_import_page()
        for p in (self.pageLibrary, self.pageAlbum, self.pageEpisode, self.pageImport):
            self.stack.addWidget(p)
        self.stack.setCurrentWidget(self.pageLibrary)

        # 底部 toast 条（所有页面可见）
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.lblMsg = QLabel("")
        self.lblMsg.setObjectName("msg")
        foot.addWidget(self.lblMsg, 1)
        right_lay.addLayout(foot)

        self.setStyleSheet(QSS)

    # ---- 侧边栏 ----
    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(SIDEBAR_W)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 20, 16, 16)
        lay.setSpacing(9)

        brand = QLabel("耳读 EarRead")
        brand.setObjectName("brand")
        lay.addWidget(brand)
        brand_sub = QLabel("个人知识库 · 离线听")
        brand_sub.setObjectName("brandSub")
        lay.addWidget(brand_sub)
        lay.addSpacing(14)

        self.navGroup = QButtonGroup(self)
        self.navGroup.setExclusive(True)
        self.btnNavLib = QPushButton("▦　曲库")
        self.btnNavLib.setObjectName("nav")
        self.btnNavLib.setCheckable(True)
        self.btnNavLib.setChecked(True)
        self.btnNavLib.clicked.connect(self._goto_library)
        self.btnNavImport = QPushButton("＋　导入")
        self.btnNavImport.setObjectName("nav")
        self.btnNavImport.setCheckable(True)
        self.btnNavImport.clicked.connect(self._goto_import)
        self.navGroup.addButton(self.btnNavLib)
        self.navGroup.addButton(self.btnNavImport)
        lay.addWidget(self.btnNavLib)
        lay.addWidget(self.btnNavImport)

        lay.addStretch(1)

        self.chip = QLabel("○ 手表未连接 · 点此填地址")
        self.chip.setObjectName("watchChip")
        self.chip.setProperty("ok", False)
        self.chip.setWordWrap(True)
        self.chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chip.setToolTip("点一下填写手表的「通过 WLAN 调试」地址，比如 192.168.1.100:5555")
        self.chip.mouseReleaseEvent = self._edit_watch_addr  # type: ignore[method-assign]
        lay.addWidget(self.chip)

        self.btnApi = QPushButton("API 设置")
        self.btnApi.clicked.connect(self._open_api_settings)
        lay.addWidget(self.btnApi)
        self.btnSync = QPushButton("立即同步到手表")
        self.btnSync.setObjectName("primary")
        self.btnSync.clicked.connect(self._sync_now)
        lay.addWidget(self.btnSync)
        self.btnOpen = QPushButton("打开曲库文件夹")
        self.btnOpen.setObjectName("ghost")
        self.btnOpen.clicked.connect(self._open_lib)
        lay.addWidget(self.btnOpen)
        self.btnInstall = QPushButton("给手表安装耳读 App")
        self.btnInstall.setObjectName("primary")
        self.btnInstall.setVisible(False)
        self.btnInstall.clicked.connect(self._install_app)
        lay.addWidget(self.btnInstall)

        sep = QFrame()
        sep.setObjectName("sideSep")
        lay.addWidget(sep)
        self.lblLib = QLabel("曲库 0 集")
        self.lblLib.setObjectName("foot")
        self.lblLib.setWordWrap(True)
        lay.addWidget(self.lblLib)
        return side

    # ---- 首页：曲库网格 ----
    def _build_library_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        head = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(3)
        title = QLabel("曲库")
        title.setObjectName("pageTitle")
        sub = QLabel("全部英文播客专辑 · 封面、AI 总结与逐句字幕都在这里")
        sub.setObjectName("pageSub")
        tl.addWidget(title)
        tl.addWidget(sub)
        head.addLayout(tl)
        head.addStretch(1)
        self.btnRefreshLib = QPushButton("刷新")
        self.btnRefreshLib.setObjectName("ghost")
        self.btnRefreshLib.clicked.connect(self._refresh_counts)
        head.addWidget(self.btnRefreshLib)
        self.btnImportTop = QPushButton("＋ 导入新单集")
        self.btnImportTop.setObjectName("primary")
        self.btnImportTop.clicked.connect(self._goto_import)
        head.addWidget(self.btnImportTop)
        lay.addLayout(head)

        self.libScroll = QScrollArea()
        self.libScroll.setObjectName("plain")
        self._transparent_viewport(self.libScroll)
        self.libScroll.setWidgetResizable(True)
        self.libScroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.libInner = QWidget()
        self.libInner.setObjectName("jobsInner")
        self.libLayout = FlowLayout(self.libInner, hspacing=14, vspacing=18)
        self.libLayout.setContentsMargins(2, 4, 2, 4)
        self.libEmpty = QLabel("还没有单集：点右上角「＋ 导入新单集」，\n拖入音频 / 视频或粘贴播客链接即可。")
        self.libEmpty.setObjectName("jobsHint")
        self.libEmpty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.libLayout.addWidget(self.libEmpty)
        self.libScroll.setWidget(self.libInner)
        lay.addWidget(self.libScroll, 1)
        return page

    # ---- 专辑页 ----
    def _build_album_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        self.btnAlbumBack = QPushButton("‹ 返回曲库")
        self.btnAlbumBack.setObjectName("ghost")
        self.btnAlbumBack.setFixedWidth(116)
        self.btnAlbumBack.clicked.connect(self._goto_library)
        outer.addWidget(self.btnAlbumBack, 0, Qt.AlignmentFlag.AlignLeft)

        scroll = QScrollArea()
        scroll.setObjectName("plain")
        self._transparent_viewport(scroll)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("albumInner")
        self.albumLayout = QVBoxLayout(inner)
        self.albumLayout.setContentsMargins(2, 2, 2, 2)
        self.albumLayout.setSpacing(12)

        hero_card = QFrame()
        hero_card.setObjectName("card")
        hero = QHBoxLayout(hero_card)
        hero.setContentsMargins(20, 20, 22, 20)
        hero.setSpacing(22)
        self.albumCover = QLabel()
        self.albumCover.setFixedSize(196, 196)
        hero.addWidget(self.albumCover, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(10)
        self.albumName = QLabel("")
        self.albumName.setObjectName("pageTitle")
        self.albumName.setWordWrap(True)
        info.addWidget(self.albumName)
        self.albumMeta = QLabel("")
        self.albumMeta.setObjectName("pageSub")
        info.addWidget(self.albumMeta)
        self.albumLatest = QLabel("")
        self.albumLatest.setObjectName("cardMeta")
        self.albumLatest.setWordWrap(True)
        info.addWidget(self.albumLatest)
        info.addStretch(1)
        hero.addLayout(info, 1)
        self.albumLayout.addWidget(hero_card)

        self.epListBox = QVBoxLayout()
        self.epListBox.setSpacing(10)
        self.albumLayout.addLayout(self.epListBox)
        self.albumLayout.addStretch(1)

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return page

    # ---- 单集详情页 ----
    def _build_episode_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(11)

        head = QHBoxLayout()
        head.setSpacing(14)
        self.btnEpBack = QPushButton("‹ 返回专辑")
        self.btnEpBack.setObjectName("ghost")
        self.btnEpBack.setFixedWidth(116)
        self.btnEpBack.clicked.connect(self._back_from_episode)
        head.addWidget(self.btnEpBack, 0, Qt.AlignmentFlag.AlignTop)
        tl = QVBoxLayout()
        tl.setSpacing(4)
        self.epTitle = QLabel("")
        self.epTitle.setObjectName("pageTitle")
        self.epTitle.setWordWrap(True)
        tl.addWidget(self.epTitle)
        self.epMeta = QLabel("")
        self.epMeta.setObjectName("pageSub")
        tl.addWidget(self.epMeta)
        self.epZhMeta = QLabel("")
        self.epZhMeta.setObjectName("field")
        tl.addWidget(self.epZhMeta)
        head.addLayout(tl, 1)
        lay.addLayout(head)

        # 单集二次编辑工具条：改专辑 / 重新翻译 / 重新总结 / 删除
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.btnEpAlbum = QPushButton("改所属专辑…")
        self.btnEpRetrans = QPushButton("重新翻译…")
        self.btnEpResum = QPushButton("重新总结")
        for b in (self.btnEpAlbum, self.btnEpRetrans, self.btnEpResum):
            b.setObjectName("chipBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnEpDelete = QPushButton("删除单集")
        self.btnEpDelete.setObjectName("danger")
        self.btnEpDelete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnEpAlbum.setToolTip("把这一集放进别的专辑（同系列的节目会合并到一张专辑卡片里）")
        self.btnEpRetrans.setToolTip("用 AI 重新翻译这一集的中文字幕，可以换厂商 / 换模型")
        self.btnEpResum.setToolTip("用 AI 重新生成这一集的总结（一句话总览 + 要点）")
        self.btnEpDelete.setToolTip("从曲库里删掉这一集（电脑上的文件 + 手表上的副本）")
        tools.addWidget(self.btnEpAlbum)
        tools.addWidget(self.btnEpRetrans)
        tools.addWidget(self.btnEpResum)
        tools.addStretch(1)
        tools.addWidget(self.btnEpDelete)
        lay.addLayout(tools)
        self.btnEpAlbum.clicked.connect(self._edit_album)
        self.btnEpRetrans.clicked.connect(self._retranslate)
        self.btnEpResum.clicked.connect(self._resummarize)
        self.btnEpDelete.clicked.connect(self._delete_episode)

        # AI 总结卡片（内容多时内部滚动，不挤压字幕列表）
        self.sumCard = QFrame()
        self.sumCard.setObjectName("summaryCard")
        sum_outer = QVBoxLayout(self.sumCard)
        sum_outer.setContentsMargins(18, 14, 18, 14)
        sum_outer.setSpacing(8)
        sum_head = QHBoxLayout()
        sum_title = QLabel("AI 总结")
        sum_title.setObjectName("sumTitle")
        sum_head.addWidget(sum_title)
        sum_head.addStretch(1)
        self.sumBadge = QLabel("")
        self.sumBadge.setObjectName("badgeNone")
        sum_head.addWidget(self.sumBadge)
        sum_outer.addLayout(sum_head)

        # 总结内容自适应高度（当前数据最多 7 条要点），不嵌套滚动区，避免白底/原生滚动条
        self.sumBody = QWidget()
        self.sumBody.setObjectName("sumBody")
        self.sumBodyLayout = QVBoxLayout(self.sumBody)
        self.sumBodyLayout.setContentsMargins(0, 0, 0, 0)
        self.sumBodyLayout.setSpacing(6)
        self.sumBodyLayout.addStretch(1)
        sum_outer.addWidget(self.sumBody)
        lay.addWidget(self.sumCard)

        sub_head = QHBoxLayout()
        sub_title = QLabel("逐句字幕")
        sub_title.setObjectName("sectionTitle")
        sub_head.addWidget(sub_title)
        self.subCount = QLabel("")
        self.subCount.setObjectName("field")
        sub_head.addWidget(self.subCount)
        sub_head.addStretch(1)
        sub_hint = QLabel("英文原句在上 · 中文翻译在下")
        sub_hint.setObjectName("field")
        sub_head.addWidget(sub_hint)
        lay.addLayout(sub_head)

        self.subModel = SubtitleModel([])
        self.subDelegate = SubtitleDelegate(self)
        self.subView = QListView()
        self.subView.setObjectName("subList")
        self.subView.setModel(self.subModel)
        self.subView.setItemDelegate(self.subDelegate)
        self.subView.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.subView.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.subView.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.subView.setMouseTracking(True)
        self.subView.viewport().installEventFilter(self)
        lay.addWidget(self.subView, 1)
        return page

    # ---- 导入页（原拖拽 + 链接 + 选项 + 任务） ----
    def _build_import_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("plain")
        self._transparent_viewport(scroll)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        head = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(3)
        t = QLabel("导入新单集")
        t.setObjectName("pageTitle")
        s = QLabel("拖入文件、粘贴链接，或复制链接让它自动下载；处理进度会一直保留在这里")
        s.setObjectName("pageSub")
        tl.addWidget(t)
        tl.addWidget(s)
        head.addLayout(tl)
        head.addStretch(1)
        btnCollapse = QPushButton("收起 · 返回曲库")
        btnCollapse.setObjectName("ghost")
        btnCollapse.clicked.connect(self._goto_library)
        head.addWidget(btnCollapse)
        lay.addLayout(head)

        self.drop = DropZone()
        self.drop.filesDropped.connect(self._on_files)
        self.drop.linksDropped.connect(self._on_links)
        lay.addWidget(self.drop)

        linkRow = QHBoxLayout()
        linkRow.setSpacing(8)
        ico = QLabel("🔗")
        ico.setObjectName("linkIcon")
        linkRow.addWidget(ico)
        self.edLink = QLineEdit()
        self.edLink.setObjectName("linkEdit")
        self.edLink.setClearButtonEnabled(True)
        self.edLink.setPlaceholderText("复制 B 站 / YouTube / 小宇宙 等视频、播客链接会自动出现在这里并下载；也可以粘贴后回车")
        self.edLink.returnPressed.connect(self._submit_link_input)
        linkRow.addWidget(self.edLink, 1)
        self.btnLink = QPushButton("下载并入库")
        self.btnLink.setObjectName("primary")
        self.btnLink.clicked.connect(self._submit_link_input)
        linkRow.addWidget(self.btnLink)
        self.chkClip = QCheckBox("复制链接自动下载")
        self.chkClip.setToolTip("打开时：只要复制了 B 站 / YouTube / 小宇宙 等站点的链接，就会自动开始下载并处理")
        self.chkClip.setChecked(bool(self.cfg.get("auto_clipboard", True)))
        self.chkClip.toggled.connect(self._on_clip_toggle)
        linkRow.addWidget(self.chkClip)
        lay.addLayout(linkRow)

        row = QHBoxLayout()
        row.setSpacing(8)
        l1 = QLabel("翻译")
        l1.setObjectName("field")
        row.addWidget(l1)
        self.comboTrans = ArrowComboBox()
        self.comboTrans.addItem("在线 API（质量最好）", "api")
        self.comboTrans.addItem("本机离线模型（免费）", "offline")
        self.comboTrans.addItem("不翻译", "none")
        i = self.comboTrans.findData(self.cfg.get("translator", "api"))
        self.comboTrans.setCurrentIndex(i if i >= 0 else 0)
        row.addWidget(self.comboTrans)
        l2 = QLabel("听写")
        l2.setObjectName("field")
        row.addWidget(l2)
        self.comboAsr = ArrowComboBox()
        self.comboAsr.addItem("云端 Qwen-ASR · 快（按量计费）", "cloud")
        self.comboAsr.addItem("本机 Whisper · 免费", "local")
        self.comboAsr.setToolTip("云端：音频切片上传通义千问听写，1 小时音频约 0.08 元、几十秒出结果；\n断网或没额度会自动改用本机 Whisper")
        i = self.comboAsr.findData(self.cfg.get("asr_engine", "cloud"))
        self.comboAsr.setCurrentIndex(i if i >= 0 else 0)
        row.addWidget(self.comboAsr)
        self.comboModel = ArrowComboBox()
        self.comboModel.addItem("small.en · 推荐（约 0.5GB）", "small.en")
        self.comboModel.addItem("base.en · 最快（约 150MB）", "base.en")
        self.comboModel.addItem("medium.en · 最准（约 1.5GB）", "medium.en")
        self.comboModel.setToolTip("本机 Whisper 模型：只在听写选「本机 Whisper」或云听写失败时用到")
        i = self.comboModel.findData(self.cfg.get("whisper_model", "small.en"))
        self.comboModel.setCurrentIndex(i if i >= 0 else 0)
        row.addWidget(self.comboModel)
        row.addStretch(1)
        self.btnApiImport = QPushButton("API 设置")
        self.btnApiImport.clicked.connect(self._open_api_settings)
        row.addWidget(self.btnApiImport)
        lay.addLayout(row)
        self.hint = QLabel("⚠ 还没填 API Key：点「API 设置」填好才能用在线翻译；也可以把翻译切成「本机离线模型」。")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.hint.setVisible(False)
        lay.addWidget(self.hint)

        jobs_card = QFrame()
        jobs_card.setObjectName("card")
        jl = QVBoxLayout(jobs_card)
        jl.setContentsMargins(14, 12, 14, 12)
        jl.setSpacing(8)
        jh = QHBoxLayout()
        jt = QLabel("任务列表")
        jt.setObjectName("sectionTitle")
        jh.addWidget(jt)
        jh.addStretch(1)
        jhint = QLabel("处理好的单集会自动出现在曲库")
        jhint.setObjectName("field")
        jh.addWidget(jhint)
        jl.addLayout(jh)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self._transparent_viewport(self.scroll)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(240)
        inner = QWidget()
        inner.setObjectName("jobsInner")
        self.jobsLayout = QVBoxLayout(inner)
        self.jobsLayout.setContentsMargins(0, 0, 0, 0)
        self.jobsLayout.setSpacing(8)
        self.jobsHint = QLabel("还没有任务：把音频 / 视频拖进上面的框，或复制一个视频链接，处理好的单集会出现在这里。")
        self.jobsHint.setObjectName("jobsHint")
        self.jobsHint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.jobsLayout.addWidget(self.jobsHint)
        self.jobsLayout.addStretch(1)
        self.scroll.setWidget(inner)
        jl.addWidget(self.scroll, 1)
        lay.addWidget(jobs_card, 1)

        self.comboTrans.currentIndexChanged.connect(self._on_trans_changed)
        self.comboAsr.currentIndexChanged.connect(self._on_asr_changed)
        self.comboModel.currentIndexChanged.connect(self._on_model_changed)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------ 导航
    def _sync_nav(self):
        cur = self.stack.currentWidget()
        is_import = cur is self.pageImport
        self.btnNavImport.setChecked(is_import)
        self.btnNavLib.setChecked(not is_import)

    def _goto_library(self):
        self._refresh_counts()
        self._switch_page(self.pageLibrary)
        self._sync_nav()

    def _goto_import(self):
        self._switch_page(self.pageImport)
        self._sync_nav()

    def _switch_page(self, page: QWidget):
        """切页 + 克制动效：新页面 220ms 淡入（可打断，结束后移除 effect，静止零开销）。"""
        if self.stack.currentWidget() is page:
            return
        self.stack.setCurrentWidget(page)
        anim = getattr(self, "_page_anim", None)
        if anim is not None:
            anim.stop()
            old = getattr(self, "_page_fx_widget", None)
            if old is not None:
                old.setGraphicsEffect(None)
        fx = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(fx)
        anim = QPropertyAnimation(fx, b"opacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        self._page_anim = anim
        self._page_fx_widget = page
        anim.start()

    def _open_album(self, album: dict):
        self._cur_album_name = album.get("name", "")
        self.albumName.setText(album.get("name", ""))
        self.albumCover.setPixmap(rounded_cover(
            album.get("cover", ""), 196, 196, 18, album.get("name", "")))
        eps = album.get("episodes") or []
        self.albumMeta.setText(f"{album.get('count', 0)} 集"
                               + (f"　·　最新 {fmt_date(album.get('addedAt'))}"
                                  if album.get("addedAt") else ""))
        latest = eps[0] if eps else {}
        self.albumLatest.setText(
            "最新一集：" + (latest.get("title") or "暂无")
            + (f"（{fmt_clock(latest.get('durationMs'))}）" if latest.get("durationMs") else ""))

        # 清空旧单集行
        while self.epListBox.count():
            item = self.epListBox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for ep in eps:
            row = EpisodeRow(ep)
            row.clicked.connect(self._open_episode)
            self.epListBox.addWidget(row)
        self.epListBox.addStretch(1)

        self._switch_page(self.pageAlbum)
        self._sync_nav()

    def _back_from_episode(self):
        if self._cur_album_name:
            album = next((a for a in self.albums if a.get("name") == self._cur_album_name), None)
            if album is not None:
                self._open_album(album)
                return
        self._goto_library()

    @staticmethod
    def _zh_meta_text(ep: dict) -> str:
        """单集页标题下的小字：这一集中文译文是怎么来的（导入时 / 离线 / 哪个模型重译）。"""
        eng = (ep.get("zhEngine") or "").strip()
        if eng == "api":
            txt = "中文译文：AI 重译 · " + ((ep.get("zhModel") or "").strip() or "在线 API")
        elif eng == "offline":
            txt = "中文译文：本机离线模型重译"
        else:
            return ""
        if ep.get("zhUpdatedAt"):
            txt += " · " + fmt_date(ep.get("zhUpdatedAt"))
        return txt

    def _open_episode(self, ep: dict):
        self._cur_ep = ep
        self.epTitle.setText(ep.get("title", "未命名单集"))
        meta_parts = [
            ep.get("podcast") or "未分类",
            fmt_clock(ep.get("durationMs")),
            f"{ep.get('lineCount', 0)} 句",
            fmt_date(ep.get("addedAt")),
        ]
        self.epMeta.setText("　·　".join(p for p in meta_parts if p))
        zh_txt = self._zh_meta_text(ep)
        self.epZhMeta.setText(zh_txt)
        self.epZhMeta.setVisible(bool(zh_txt))

        # 总结卡片
        summary = ep.get("_summary")
        if summary and summary.get("source") == "api":
            model = (summary.get("model") or "").strip()
            self.sumBadge.setText("AI 总结 · " + (model or "在线 API"))
            self.sumBadge.setObjectName("badgeApi")
        elif summary:
            self.sumBadge.setText("离线摘录")
            self.sumBadge.setObjectName("badgeOff")
        else:
            self.sumBadge.setText("暂无总结")
            self.sumBadge.setObjectName("badgeNone")
        self.sumBadge.style().unpolish(self.sumBadge)
        self.sumBadge.style().polish(self.sumBadge)
        self._rebuild_summary_body(summary)

        # 字幕
        subs: list[dict] = []
        try:
            subs = json.loads((Path(ep["_dir"]) / "subs.json").read_text(encoding="utf-8"))
            if not isinstance(subs, list):
                subs = []
        except Exception:  # noqa: BLE001
            subs = []
        self.subModel.beginResetModel()
        self.subModel.subs = subs
        self.subModel.endResetModel()
        self.subDelegate.attach(subs)
        self.subDelegate.set_width(self.subView.viewport().width() or 900)
        self.subCount.setText(f"共 {len(subs)} 句")
        self.subView.scrollToTop()

        self._switch_page(self.pageEpisode)
        self._sync_nav()

    def _rebuild_summary_body(self, summary: dict | None):
        while self.sumBodyLayout.count() > 1:  # 保留末尾 stretch
            item = self.sumBodyLayout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not summary:
            lab = QLabel("这一集还没有 AI 总结。可在导入新单集后由流水线自动生成，或在 API 设置中配置在线 Key。")
            lab.setObjectName("cardMeta")
            lab.setWordWrap(True)
            self.sumBodyLayout.insertWidget(0, lab)
            return
        if summary.get("tldr"):
            tldr = QLabel(summary["tldr"])
            tldr.setObjectName("tldr")
            tldr.setWordWrap(True)
            self.sumBodyLayout.insertWidget(self.sumBodyLayout.count() - 1, tldr)
        for i, pt in enumerate(summary.get("points") or [], 1):
            row = QLabel(
                f"<span style='color:#0A84FF; font-weight:700;'>{i:02d}</span>"
                f"&nbsp;&nbsp;{html_escape(pt)}")
            row.setObjectName("point")
            row.setWordWrap(True)
            self.sumBodyLayout.insertWidget(self.sumBodyLayout.count() - 1, row)

    # ------------------------------------------------------------------ 单集二次编辑
    def _set_ep_tools_enabled(self, on: bool):
        for b in (self.btnEpAlbum, self.btnEpRetrans, self.btnEpResum, self.btnEpDelete):
            b.setEnabled(on)

    def _reload_episode_by_id(self, eid: str):
        """重新读盘后刷新当前单集页（eid 不在曲库里就什么都不做）。"""
        self.episodes = core.list_episodes()
        ep = next((e for e in self.episodes if e.get("id") == eid), None)
        if ep is not None and self.stack.currentWidget() is self.pageEpisode:
            self._open_episode(ep)

    def _after_ep_edited(self, eid: str, msg: str):
        """单集改完（重译 / 重总结 / 换专辑）后：刷新界面 + 标成待同步 + 手表在线就立刻补推小文件。"""
        self._reload_episode_by_id(eid)
        self._refresh_counts()
        if self.watch.get("ok"):
            self._maybe_sync()
            self._toast(msg + " · 正在同步到手表…")
        else:
            self._toast(msg + " · 手表没连，连上后自动同步")

    def _edit_album(self):
        ep = self._cur_ep
        if not ep or self.ep_worker is not None:
            return
        cur_name = (ep.get("podcast") or "").strip()
        names: list[str] = []
        for a in core.list_albums(self.episodes or None):
            p = (a.get("podcast") or "").strip()
            if p and p not in names:
                names.append(p)
        dlg = AlbumPickDialog(self, cur_name, names)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_name = dlg.value()
        if new_name == cur_name:
            return
        try:
            core.set_episode_podcast(ep["_dir"], new_name)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "改专辑失败", str(e))
            return
        core.mark_need_sync(ep["_dir"])
        label = new_name or "未分类"
        self._cur_album_name = label   # 「‹ 返回专辑」跟着去新专辑
        self._after_ep_edited(ep["id"], f"已把这一集移到专辑「{label}」")

    def _retranslate(self):
        ep = self._cur_ep
        if not ep or self.ep_worker is not None:
            return
        dlg = ModelPickDialog(self, self.cfg, kind="translate",
                              ep_title=ep.get("title", ""),
                              line_count=int(ep.get("lineCount") or 0))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        res = dlg.result_data()
        if res.get("save_default") and res.get("api"):
            self.cfg["api"] = dict(res["api"])
            core.save_config(self.cfg)
            self._update_api_hint()
        w = RetranslateWorker(ep["_dir"], self.cfg, res["engine"], res.get("api"))
        w.progress.connect(self._on_retrans_progress)
        w.done.connect(self._on_retrans_done)
        w.failed.connect(self._on_retrans_failed)
        w.finished.connect(w.deleteLater)
        self.ep_worker = w
        self._set_ep_tools_enabled(False)
        self.epZhMeta.setText("正在重新翻译… 0%")
        self.epZhMeta.setVisible(True)
        w.start()

    def _on_retrans_progress(self, frac: float):
        self.epZhMeta.setText(f"正在重新翻译… {int(max(0.0, min(1.0, float(frac))) * 100)}%")

    def _on_retrans_done(self, res: dict):
        self.ep_worker = None
        self._set_ep_tools_enabled(True)
        ep = self._cur_ep
        if not ep:
            return
        try:
            core.mark_need_sync(ep["_dir"])
        except Exception:  # noqa: BLE001
            pass
        who = (res.get("model") or "在线 API") if res.get("engine") == "api" else "本机离线模型"
        self._after_ep_edited(ep["id"], f"✓ 已用「{who}」重新翻译 {res.get('count', 0)} 句")

    def _on_retrans_failed(self, msg: str):
        self.ep_worker = None
        self._set_ep_tools_enabled(True)
        ep = self._cur_ep
        if ep is not None:
            txt = self._zh_meta_text(ep)
            self.epZhMeta.setText(txt)
            self.epZhMeta.setVisible(bool(txt))
        QMessageBox.warning(self, "重新翻译失败", str(msg)[:800])

    def _resummarize(self):
        ep = self._cur_ep
        if not ep or self.ep_worker is not None:
            return
        dlg = ModelPickDialog(self, self.cfg, kind="summary", ep_title=ep.get("title", ""))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        res = dlg.result_data()
        if res.get("save_default") and res.get("api"):
            self.cfg["api"] = dict(res["api"])
            core.save_config(self.cfg)
            self._update_api_hint()
        w = ResummaryWorker(ep["_dir"], self.cfg, res["engine"], res.get("api"))
        w.done.connect(self._on_resum_done)
        w.failed.connect(self._on_resum_failed)
        w.finished.connect(w.deleteLater)
        self.ep_worker = w
        self._set_ep_tools_enabled(False)
        self.epZhMeta.setText("正在用 AI 重新生成总结…（在线模型通常 5～30 秒）")
        self.epZhMeta.setVisible(True)
        w.start()

    def _on_resum_done(self, sm: dict, warn: str):
        self.ep_worker = None
        self._set_ep_tools_enabled(True)
        ep = self._cur_ep
        if not ep:
            return
        try:
            core.mark_need_sync(ep["_dir"])
        except Exception:  # noqa: BLE001
            pass
        if sm.get("source") == "api":
            who = sm.get("model") or "在线 API"
            self._after_ep_edited(ep["id"], f"✓ 已用「{who}」重新生成 AI 总结")
        else:
            self._after_ep_edited(ep["id"], "已重新生成离线摘录")
            if warn:
                QMessageBox.information(self, "重新总结", str(warn)[:500])

    def _on_resum_failed(self, msg: str):
        self.ep_worker = None
        self._set_ep_tools_enabled(True)
        ep = self._cur_ep
        if ep is not None:
            txt = self._zh_meta_text(ep)
            self.epZhMeta.setText(txt)
            self.epZhMeta.setVisible(bool(txt))
        QMessageBox.warning(self, "重新总结失败", str(msg)[:800])

    def _delete_episode(self):
        ep = self._cur_ep
        if not ep or self.ep_worker is not None:
            return
        title = ep.get("title", "未命名单集")
        watch_ok = bool(self.watch.get("ok"))
        box = QMessageBox(self)
        box.setWindowTitle("删除单集")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"要删除《{title}》吗？")
        info = "会删掉电脑上的整集文件夹（音频、字幕、AI 总结、封面）"
        if watch_ok:
            info += "，并同时删掉手表上的副本"
        else:
            info += "；手表没连，连上后会自动把手表上的副本也删掉"
        info += "。删了找不回来。"
        box.setInformativeText(info)
        btn_del = box.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.exec()
        if box.clickedButton() is not btn_del:
            return

        adb = serial = None
        if watch_ok:
            try:
                adb = core.Adb()
                serial = self.watch.get("serial")
            except Exception:  # noqa: BLE001
                adb = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = core.delete_episode(ep["_dir"], adb=adb, serial=serial)
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "删除失败", str(e))
            return
        QApplication.restoreOverrideCursor()

        self._cur_ep = None
        target_album = self._cur_album_name
        self._refresh_counts()
        album = (next((a for a in self.albums if a.get("name") == target_album), None)
                 if target_album else None)
        if album is not None:
            self._open_album(album)
        else:
            self._goto_library()

        msg = f"已删除《{title}》"
        if res.get("watch") == "removed":
            msg += " · 手表上的副本也删了"
        elif res.get("watch") == "failed":
            msg += " · 手表上的副本没删掉，连上后再点同步试试"
        elif res.get("watch") == "skipped":
            msg += " · 手表没连，连上后自动删掉手表上的副本"
        self._toast(msg)

    # ------------------------------------------------------------------ 事件过滤（字幕宽度变化）
    def eventFilter(self, obj, event):
        if obj is self.subView.viewport() and event.type() == QEvent.Type.Resize:
            w = self.subView.viewport().width()
            self.subDelegate.set_width(w)
            self.subView.scheduleDelayedItemsLayout()
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ 窗口级拖放
    def dragEnterEvent(self, e):
        if _drag_supported(e.mimeData()):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if _drag_supported(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths, links = _extract_drops(e.mimeData())
        if paths:
            self._on_files(paths)
        if links:
            self._on_links(links)

    # ------------------------------------------------------------------ 设置
    def _on_trans_changed(self):
        self.cfg["translator"] = self.comboTrans.currentData()
        core.save_config(self.cfg)
        self._update_api_hint()
        self._retry_waiting()

    def _on_asr_changed(self):
        self.cfg["asr_engine"] = self.comboAsr.currentData()
        core.save_config(self.cfg)

    def _on_model_changed(self):
        self.cfg["whisper_model"] = self.comboModel.currentData()
        core.save_config(self.cfg)

    def _update_api_hint(self):
        need = self.cfg.get("translator") == "api" and not (self.cfg.get("api", {}).get("api_key") or "").strip()
        self.hint.setVisible(need)

    def _open_api_settings(self):
        dlg = ApiSettingsDialog(self, self.cfg)
        dlg.exec()
        self._update_api_hint()
        self._retry_waiting()

    def _edit_watch_addr(self, e=None):
        cur = self.cfg.get("watch_addr", "") or ""
        text, ok = QInputDialog.getText(
            self, "手表地址",
            "把手表「设置 → 开发人员选项 → 通过 WLAN 调试」下面的\nIP 和端口填在这里（例如 192.168.1.100:5555）：",
            QLineEdit.EchoMode.Normal, cur)
        if ok:
            addr = text.strip()
            if addr and ":" not in addr:
                addr += ":5555"
            self.cfg["watch_addr"] = addr
            core.save_config(self.cfg)
            self.chip.setText("… 正在连接 " + addr)
            if self.monitor is not None:
                self.monitor._last_try = 0.0

    # ------------------------------------------------------------------ 拖入文件
    def _on_files(self, paths: list):
        media: list[Path] = []
        subs: dict[str, Path] = {}
        for p in paths:
            pp = Path(p)
            if not pp.is_file():
                continue
            ext = pp.suffix.lower()
            if ext in MEDIA_EXT:
                media.append(pp)
            elif ext in core.SUB_EXT:
                subs[pp.stem.lower()] = pp
        if not media:
            if subs:
                self._toast("字幕要跟同名音频/视频一起拖进来才会用到")
            return
        for mp in media:
            sub = subs.get(mp.stem.lower())
            self._add_job(mp, sub)

    def _add_job(self, src: Path, sub: Path | None):
        idx = len(self.jobs)
        row = JobRow(src.name + ("　＋ " + sub.name if sub else ""))
        self.jobsLayout.insertWidget(self.jobsLayout.count() - 1, row)
        self.jobsHint.setVisible(False)
        self.jobs.append({"idx": idx, "path": src, "subs": sub, "cover": None, "row": row, "info": None,
                         "url": None, "title": None, "podcast": ""})
        self.queue.append(idx)
        self._kick_queue()

    # ------------------------------------------------------------------ 链接 → 下载 → 入库
    @staticmethod
    def _short_url(url: str) -> str:
        s = url.split("://", 1)[-1].replace("www.", "")
        return ("链接：" + (s[:58] + "…" if len(s) > 58 else s))

    def _on_clip_toggle(self, on: bool):
        self.cfg["auto_clipboard"] = bool(on)
        core.save_config(self.cfg)

    @staticmethod
    def _auto_clip_ok(url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return False
        clean = host[4:] if host.startswith("www.") else host
        return any(clean == h or clean.endswith("." + h) for h in AUTO_CLIP_HOSTS)

    def _poll_clipboard(self):
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:  # noqa: BLE001
            return
        urls = core.find_urls(text)
        if not urls:
            return
        url = urls[0]
        if url == self._last_clip_url:
            return
        self._last_clip_url = url
        if not self.chkClip.isChecked():
            return
        if not self._auto_clip_ok(url):
            return
        self._add_link(url, why="检测到你复制了链接")

    def _on_links(self, urls: list):
        for u in urls:
            self._add_link(u)

    def _submit_link_input(self):
        text = self.edLink.text().strip()
        urls = core.find_urls(text)
        if not urls:
            if text:
                self._toast("没认出链接：要以 http:// 或 https:// 开头")
            else:
                self._toast("先把视频 / 播客页面地址粘贴到这里")
            return
        self.edLink.clear()
        for u in urls:
            self._add_link(u)

    def _add_link(self, url: str, why: str = ""):
        url = url.strip().rstrip(".,;，。；)）]】>》\"'")
        for j in self.jobs:
            if j.get("url") == url and j["info"] is None:
                return
            if j.get("info") and j["info"].get("source_url") == url:
                self._toast("这一集已经在曲库里了")
                return
        idx = len(self.jobs)
        row = JobRow(self._short_url(url))
        row.setToolTip("链接：" + url)
        self.jobsLayout.insertWidget(self.jobsLayout.count() - 1, row)
        self.jobsHint.setVisible(False)
        self.jobs.append({"idx": idx, "path": None, "subs": None, "cover": None, "row": row, "info": None,
                          "url": url, "title": None, "podcast": ""})
        self.queue.append(idx)
        if why:
            self.lblMsg.setText(f"{why}，已加入下载")
        self._kick_queue()

    def _kick_queue(self):
        if self.prep_worker is not None or self.dl_worker is not None or not self.queue:
            return
        idx = self.queue.pop(0)
        job = self.jobs[idx]
        if job.get("url") and not job.get("path"):
            job["row"].set_state("正在解析链接…", 0.02, "run")
            w = LinkWorker(idx, job["url"], self.cfg)
            w.progress.connect(self._on_link_progress)
            w.done.connect(self._on_link_done)
            w.failed.connect(self._on_link_failed)
            w.finished.connect(w.deleteLater)
            self.dl_worker = w
            w.start()
            return
        self._start_prep(job)

    def _start_prep(self, job: dict):
        idx = job["idx"]
        engine = self.cfg.get("translator", "api")
        if engine == "api" and not (self.cfg.get("api", {}).get("api_key") or "").strip():
            job["row"].set_state("等待中：还没填 API Key（点右上「API 设置」，或把翻译切到本机离线）", 0.0, "wait")
            return
        job["row"].set_state("准备中…", 0.02, "run")
        w = PrepWorker(idx, job["path"], job["subs"], self.cfg, engine,
                       self.cfg.get("whisper_model", "small.en"),
                       title=job.get("title"), podcast=job.get("podcast") or "",
                       cover=job.get("cover"))
        w.progress.connect(self._on_job_progress)
        w.done.connect(self._on_job_done)
        w.failed.connect(self._on_job_failed)
        w.finished.connect(w.deleteLater)
        self.prep_worker = w
        w.start()

    def _on_link_progress(self, idx: int, frac: float):
        row = self.jobs[idx]["row"]
        if frac <= 0.001:
            row.set_state("正在解析链接…", 0.03, "run")
        else:
            row.set_state(f"下载中 {int(frac * 100)}%", max(0.03, frac), "run")

    def _on_link_done(self, idx: int, res: dict):
        self.dl_worker = None
        job = self.jobs[idx]
        job["path"] = Path(res["audio"])
        job["subs"] = Path(res["subs"]) if res.get("subs") else None
        job["cover"] = Path(res["cover"]) if res.get("cover") else None
        job["title"] = res.get("title") or None
        job["podcast"] = res.get("uploader") or ""
        name = res.get("title") or job["row"].name.text()
        if job["subs"]:
            name += "　＋ 英文字幕"
        job["row"].name.setText(name)
        job["row"].setToolTip(name + "\n" + (job.get("url") or ""))
        job["row"].set_state("下载完成，开始处理…", 0.02, "run")
        self._start_prep(job)

    def _on_link_failed(self, idx: int, msg: str):
        self.dl_worker = None
        job = self.jobs[idx]
        job["row"].set_state("下载失败：" + (msg or "未知错误")[:110], 1.0, "err")
        self._kick_queue()
        if "YouTube 要验证登录" in (msg or ""):
            self._prompt_youtube_login()

    def _prompt_youtube_login(self):
        box = QMessageBox(self)
        box.setWindowTitle("YouTube 要登录一次")
        box.setIcon(QMessageBox.Information)
        box.setText("YouTube 现在要验证登录才让下载。")
        box.setInformativeText(
            "点「打开登录窗口」，在弹出的 Chrome 里用你平时看 YouTube 的 Google 账号登录一次；"
            "登录好后关掉那个 Chrome 窗口，再把链接粘一次就行。\n\n"
            "耳读会单独记住这份登录（约 24 小时有效，失效会自动重新读取），"
            "之后下载不用再登，也不影响你日常用的 Chrome。")
        b_open = box.addButton("打开登录窗口", QMessageBox.AcceptRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_open:
            try:
                core.open_youtube_login(self.cfg)
                self._toast("已打开登录窗口：登录成功后关掉它，再粘一次链接下载")
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "打不开 Chrome", str(e))

    def _retry_waiting(self):
        for j in self.jobs:
            if j["info"] is None and j["idx"] not in self.queue and j["row"].status.text().startswith("等待中"):
                self.queue.append(j["idx"])
        self._kick_queue()

    # ------------------------------------------------------------------ 任务回调
    def _on_job_progress(self, idx: int, stage: str, frac: float):
        job = self.jobs[idx]
        row = job["row"]
        if frac < 0:
            if "云听写没成功" in stage:
                job["asr_fallback"] = True      # 记下来：后面本机听写的进度里一直标着「云听写失败」
            row.set_state(stage, None, "run")
            return
        base = STAGE_TEXT.get(stage, stage)
        if stage == "听写" and frac < 0.02:
            if job.get("asr_fallback"):
                row.set_state("云听写失败 → 改用本机 Whisper 听写…（比较慢）", max(frac, 0.01), "run")
            elif str(self.cfg.get("asr_engine", "cloud")).lower() == "local":
                row.set_state("听写中…（首次会先下载听写模型）", max(frac, 0.01), "run")
            else:
                row.set_state("听写中…（云端 Qwen-ASR）", max(frac, 0.01), "run")
        elif stage == "听写":
            if job.get("asr_fallback"):
                row.set_state(f"云听写失败 → 本机 Whisper {int(frac * 100)}%（慢，请稍等）", frac, "run")
            else:
                row.set_state(f"{base} {int(frac * 100)}%", frac, "run")
        elif stage == "翻译":
            row.set_state(f"{base} {int(frac * 100)}%", frac, "run")
        else:
            row.set_state(base, frac, "run")

    def _on_job_done(self, idx: int, info: dict):
        job = self.jobs[idx]
        if job.get("url"):
            info = dict(info)
            info["source_url"] = job["url"]
        job["info"] = info
        self.rows_by_eid[info["id"]] = job["row"]
        self.prep_worker = None
        if self.watch.get("ok"):
            job["row"].set_state("已入库 ✓ 正在传到手表…", 1.0, "run")
        else:
            job["row"].set_state(
                f"已入库 ✓ {info['lineCount']} 句 · {info['_sizeMB']} MB · 连上手表就自动传", 1.0, "ok")
        self._refresh_counts()
        self._maybe_sync()
        self._kick_queue()

    def _on_job_failed(self, idx: int, msg: str):
        self.jobs[idx]["row"].set_state("失败：" + msg.replace("\n", " ")[:110], 1.0, "err")
        self.prep_worker = None
        self._kick_queue()

    # ------------------------------------------------------------------ 手表状态 / 同步
    def _on_watch_status(self, st: dict):
        self.watch = st
        self.watch_files = st.get("watch_files")
        self.watch_state = st.get("watch_state")
        ok = bool(st.get("ok"))
        self.chip.setProperty("ok", ok)
        if ok:
            name = st.get("model") or st.get("serial")
            if st.get("emu"):
                self.chip.setText(f"● 连的是模拟器 · {name}（不是手表）")
            else:
                n = len(self.watch_files) if self.watch_files is not None else 0
                self.chip.setText(f"● 手表已连接 · {name} · 手表 {n} 集")
            serial = st.get("serial", "")
            if ":" in serial and self.cfg.get("watch_addr") != serial:
                self.cfg["watch_addr"] = serial
                core.save_config(self.cfg)
        else:
            self.chip.setText("○ 手表未连接 · 点此填地址")
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)
        # 没装 → 显示安装；装了旧版（versionCode 小于 dist 里的新版）→ 显示更新
        installed = bool(st.get("app", False))
        vc = int(st.get("app_vc") or 0)
        want_vc = int(getattr(core, "APP_VERSION_CODE", 0) or 0)
        need_install = ok and (not installed or (installed and 0 < vc < want_vc))
        self.btnInstall.setVisible(bool(need_install))
        self.btnInstall.setText("更新手表 App（新版）" if installed else "给手表安装耳读 App")
        if ok:
            self._maybe_sync()

    def _maybe_sync(self):
        if not self.watch.get("ok") or self.sync_worker is not None or self.prep_worker is not None:
            return
        state = core.load_push_state()
        eps = core.list_episodes()
        wf = self.watch_files
        if wf is None:
            # 手表清单还没读回来：先按「推过没有」兜底，不做拉回
            pending = [Path(e["_dir"]) for e in eps if not core.is_pushed(Path(e["_dir"]), state)]
            pull_eids: list[str] = []
        else:
            pending = [Path(e["_dir"]) for e in eps
                       if core.ep_needs_push(Path(e["_dir"]), wf, self.watch_state, state)]
            pc_ids = {str(e.get("id") or Path(e["_dir"]).name) for e in eps}
            pull_eids = [eid for eid in wf if eid not in pc_ids]
        pending_del = core.load_pending_deletes()
        if not pending and not pull_eids and not pending_del:
            return
        w = SyncWorker(self.watch["serial"], pending, pull_eids)
        w.ep_start.connect(self._on_sync_start)
        w.ep_done.connect(self._on_sync_done)
        w.watch_deleted.connect(self._on_watch_deleted)
        w.pulled.connect(self._on_watch_pulled)
        w.all_done.connect(self._on_sync_all_done)
        w.finished.connect(w.deleteLater)
        self.sync_worker = w
        msg = []
        if pending:
            msg.append(f"{len(pending)} 集传到手表")
        if pull_eids:
            msg.append(f"从手表拉回 {len(pull_eids)} 集")
        if pending_del and not msg:
            msg.append("清理手表上已删除的单集")
        self._toast("正在同步曲库：" + "、".join(msg) + "…")
        w.start()

    def _on_watch_pulled(self, n: int):
        self._refresh_counts()
        self._toast(f"⌚→💻 已从手表拉回 {n} 集到电脑曲库")

    def _on_watch_deleted(self, n: int):
        if n > 0:
            self._toast(f"已把手表上 {n} 个已删除单集的残留清掉")

    def _on_sync_start(self, eid: str):
        row = self.rows_by_eid.get(eid)
        if row is not None:
            row.set_state("正在传到手表…", 1.0, "run")

    def _on_sync_done(self, eid: str, ok: bool, msg: str):
        row = self.rows_by_eid.get(eid)
        if row is not None:
            if ok:
                row.set_state("已传到手表 ✓ 去手表上打开「耳读」就能听", 1.0, "ok")
            else:
                row.set_state("传手表失败：" + msg[:90], 1.0, "err")
        self._refresh_counts()

    def _on_sync_all_done(self, ok_n: int, fail_n: int):
        self.sync_worker = None
        if ok_n:
            self._toast(f"✓ 已传 {ok_n} 集到手表" + (f"（{fail_n} 集失败）" if fail_n else ""))
        elif fail_n:
            self._toast(f"有 {fail_n} 集传输失败，检查手表是否还连着 Wi-Fi")
        self._refresh_counts()
        self._maybe_sync()

    def _sync_now(self):
        if not self.watch.get("ok"):
            self._toast("手表还没连上：先在手表打开「通过 WLAN 调试」，再点左下手表状态填地址")
            return
        eps = core.list_episodes()
        state = core.load_push_state()
        wf = self.watch_files
        if wf is None:
            pending = [Path(e["_dir"]) for e in eps if not core.is_pushed(Path(e["_dir"]), state)]
            n_pull = 0
        else:
            pending = [Path(e["_dir"]) for e in eps
                       if core.ep_needs_push(Path(e["_dir"]), wf, self.watch_state, state)]
            pc_ids = {str(e.get("id") or Path(e["_dir"]).name) for e in eps}
            n_pull = sum(1 for eid in wf if eid not in pc_ids)
        if not pending and not n_pull and not core.load_pending_deletes():
            rev = int(core.load_lib_state().get("lib_rev") or 0)
            self._toast(f"电脑和手表曲库已对齐 ✓（曲库 v{rev}）")
            return
        self._maybe_sync()

    def _install_app(self):
        if not self.watch.get("ok"):
            return
        serial = self.watch["serial"]
        try:
            adb = core.Adb()
            core.install_apk(adb, serial, log=lambda m: None)
            core.launch_app(adb, serial)
            self._toast(f"已给手表装好「耳读」v{getattr(core, 'APP_VERSION_NAME', '')} 并启动 ✓")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "安装失败", str(e))

    # ------------------------------------------------------------------ 曲库刷新
    def _refresh_counts(self):
        """重新读盘 → 更新底部计数 + 重建专辑网格；专辑页打开时同步刷新。"""
        self.episodes = core.list_episodes()
        self.albums = core.list_albums(self.episodes)
        state = core.load_push_state()
        pushed = sum(1 for e in self.episodes if core.is_pushed(Path(e["_dir"]), state))
        pending = len(self.episodes) - pushed
        txt = f"曲库 {len(self.episodes)} 集 · 已传 {pushed} 集"
        if pending:
            txt += f" · 待传 {pending} 集"
        self.lblLib.setText(txt)
        self.btnSync.setEnabled(pending > 0)
        self._rebuild_library_grid()
        if self.stack.currentWidget() is self.pageAlbum and self._cur_album_name:
            album = next((a for a in self.albums if a.get("name") == self._cur_album_name), None)
            if album is not None:
                self._open_album(album)

    def _rebuild_library_grid(self):
        while self.libLayout.count():
            item = self.libLayout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not self.albums:
            self.libEmpty = QLabel("还没有单集：点右上角「＋ 导入新单集」，\n拖入音频 / 视频或粘贴播客链接即可。")
            self.libEmpty.setObjectName("jobsHint")
            self.libEmpty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.libLayout.addWidget(self.libEmpty)
            return
        for album in self.albums:
            card = AlbumCard(album)
            card.clicked.connect(self._open_album)
            self.libLayout.addWidget(card)

    def _toast(self, msg: str):
        self.lblMsg.setText(msg)
        QTimer.singleShot(9000, lambda: self.lblMsg.setText("") if self.lblMsg.text() == msg else None)

    def _open_lib(self):
        core.EPISODES_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(core.EPISODES_DIR))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass

    def closeEvent(self, e):
        busy = (self.prep_worker is not None or self.dl_worker is not None
                or self.sync_worker is not None or self.ep_worker is not None)
        if busy:
            ret = QMessageBox.question(self, "耳读", "后台还有任务在跑，退出会中断它。确定退出吗？",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                       QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            for w in (self.prep_worker, self.dl_worker, self.sync_worker, self.ep_worker):
                if w is not None:
                    try:
                        w.terminate()
                        w.wait(800)
                    except Exception:
                        pass
        if self.monitor is not None:
            self.monitor.stop()
            self.monitor.wait(1500)
        e.accept()


def _dark_titlebar(win: QMainWindow):
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = int(win.winId())
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("耳读")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    ico = HERE.parent / "assets" / "earread.ico"
    if ico.is_file():
        app.setWindowIcon(QIcon(str(ico)))
    win = MainWindow()
    win.show()
    _dark_titlebar(win)
    rc = app.exec()
    mon = getattr(win, "monitor", None)
    if mon is not None and mon.isRunning():
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
