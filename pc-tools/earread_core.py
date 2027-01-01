#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
耳读 EarRead · 核心流水线
=========================
把一个音频 / 视频文件变成手表能直接播的「单集」：
  1. 找字幕：外部 SRT/VTT → 视频内嵌字幕 → 自动听写（默认云端 Qwen-ASR，不可用时回退本机 Whisper；都带逐词时间戳）
  2. 按句切分，生成 英文原句 + 时间轴
  3. 翻译成中文（在线 API / 本机离线模型 / 不翻译）
  4. ffmpeg 转成 24kHz 单声道 m4a（体积小、手表 MediaPlayer 直接能放）
  5. 写出 <单集>/info.json + subs.json + audio.m4a
  6. 通过 adb 推到手表：/sdcard/Android/data/com.earread.podcast/files/podcasts/<单集>/
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EPISODES_DIR = ROOT / "episodes"
CACHE_DIR = HERE / ".cache"
CONFIG_PATH = HERE / "config.json"
PUSH_STATE_PATH = HERE / "pushed.json"
PENDING_DELETE_PATH = HERE / "pending_deletes.json"   # 电脑上删了但手表还没删掉的单集 id

PKG = "com.earread.podcast"
REMOTE_ROOT = f"/sdcard/Android/data/{PKG}/files/podcasts"
APK_CANDIDATES = [ROOT / "dist" / "EarRead-watch3-debug.apk", ROOT / "dist" / "EarRead.apk"]

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma", ".amr"}
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi", ".ts", ".flv", ".wmv", ".3gp"}
SUB_EXT = {".srt", ".vtt"}
TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}

DEFAULT_CONFIG = {
    "translator": "api",              # api | offline | none
    "api": {
        "provider": "deepseek",       # 预设厂商（见 API_PRESETS），只用于界面回显
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-flash",
        "timeout": 180,
    },
    "whisper_model": "small.en",
    "asr_engine": "cloud",            # 听写引擎：cloud = 云端 Qwen-ASR（快，约 0.08 元/小时）| local = 本机 Whisper（免费）
    "cloud_asr_model": "qwen-audio-3.1-asr-flash",   # 云端听写模型（走「API 设置」里通义千问百炼的 Key）
    "offline_mt_model": "Helsinki-NLP/opus-mt-en-zh",
    "bitrate": "40k",
    "serial": "",                     # 留空 = 自动选择已连接的手表
    "watch_addr": "",                 # 上次成功连接的手表地址（IP:端口），窗口会自动重连
    "proxy": "",                      # 可选：下载 YouTube 等需要的代理，如 http://127.0.0.1:7890
    "cookies_browser": "",            # 可选：chrome / edge / firefox，用浏览器里已登录的 Cookie 下高清晰/会员内容
    "cookies_file": "",               # 可选：已导出的 cookie 文件路径（优先于 cookies_browser，不受浏览器占用影响）
    "genyoutube_fallback": True,      # 旧版 genyoutube.online 回退开关（站点已改版+Turnstile，现在 YouTube 走下面的 yt_threads 快速通道）
    "yt_threads": 16,                 # YouTube 直链 Range 分块并发数（单连接走代理 ~0.2MB/s，16 路能到 ~1.5MB/s）
}

# 国内主流大厂的 OpenAI 兼容接口预设（2026-12-26 按各家官方文档核实）：
# 选厂商 → 自动带出 base_url 和默认模型，用户只填 API Key。
# alt_models 给界面做模型下拉的备选；note 是给用户看的一句话说明。
API_PRESETS = [
    {"key": "deepseek", "name": "DeepSeek 深度求索",
     "base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash",
     "alt_models": ["deepseek-flash", "deepseek-v4-pro", "deepseek-v4-flash"],
     "note": "性价比高；默认 deepseek-flash（DeepSeek-V4.1-Flash），旧名 deepseek-chat 已弃用。"},
    {"key": "kimi", "name": "Kimi 月之暗面（Moonshot）",
     "base_url": "https://api.moonshot.cn/v1", "model": "kimi-k3.1-pro",
     "alt_models": ["kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "kimi-k3"],
     "note": "Kimi 开放平台；新 Key 默认用 kimi-k3.1-pro（k2.6 已停止对新用户开放）。"},
    {"key": "qwen", "name": "通义千问（阿里云百炼 DashScope）",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus",
     "alt_models": ["qwen-plus", "qwen3.7-plus", "qwen3.8-flash", "qwen4-max"],
     "note": "百炼「OpenAI 兼容模式」地址；qwen-plus 是稳定别名，想更省可换 qwen3.8-flash。"},
    {"key": "zhipu", "name": "智谱 GLM（BigModel）",
     "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.3-flash",
     "alt_models": ["glm-5.3-flash", "glm-5.3", "glm-5.4", "glm-5.3-flashx"],
     "note": "按量 API 用 /api/paas/v4；GLM Coding Plan 的 Key 和端点不要混用。"},
    {"key": "doubao", "name": "豆包（火山方舟 Ark）",
     "base_url": "https://ark.cn-beijing.volces.com/api/v3", "model": "doubao-seed-2-2-turbo-261215",
     "alt_models": ["doubao-seed-2-2-turbo-261215", "doubao-seed-2-1-turbo-260628",
                    "doubao-seed-2-1-pro-260915", "doubao-seed-2-1-lite-260915"],
     "note": "⚠ 方舟的「模型名」要填控制台里的 Model ID（带日期）或推理接入点 ID（ep- 开头），并先在控制台开通该模型。"},
    {"key": "qianfan", "name": "百度文心（千帆 V2）",
     "base_url": "https://qianfan.baidubce.com/v2", "model": "ernie-4.5-turbo-128k-preview",
     "alt_models": ["ernie-4.5-turbo-128k-preview", "ernie-4.5-21b-a3b", "ernie-4.5-0.3b", "ernie-4.0-turbo-8k"],
     "note": "千帆 V2 OpenAI 兼容入口，Key 用控制台 bce-v3/... 的 API Key；模型以控制台模型列表为准。"},
    {"key": "hunyuan", "name": "腾讯混元（Tencent Hunyuan）",
     "base_url": "https://api.hunyuan.cloud.tencent.com/v1", "model": "hunyuan-turbos-latest",
     "alt_models": ["hunyuan-turbos-latest", "hunyuan-a13b", "hunyuan-role-latest", "hunyuan-translation-lite"],
     "note": "混元 OpenAI 兼容接口（旧平台，官方正往 TokenHub 迁移）；API Key 在腾讯云控制台「混元大模型」里创建。"},
    {"key": "minimax", "name": "MiniMax",
     "base_url": "https://api.minimax.cn/v1", "model": "MiniMax-M2.5",
     "alt_models": ["MiniMax-M2.5", "MiniMax-M3", "MiniMax-M2.7-highspeed", "MiniMax-M2.5-highspeed"],
     "note": "国内站 api.minimax.cn/v1（国际站 api.minimax.io）；M2.x 默认带思考模式。"},
    {"key": "siliconflow", "name": "硅基流动 SiliconFlow",
     "base_url": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen3-8B",
     "alt_models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-14B", "Qwen/Qwen3-32B", "deepseek-ai/DeepSeek-V3.2"],
     "note": "一个 Key 聚合多家开源模型；模型名要带「厂商/模型名」前缀（如 Qwen/Qwen3-8B）。"},
    {"key": "stepfun", "name": "阶跃星辰 StepFun",
     "base_url": "https://api.stepfun.com/v1", "model": "step-3.5-flash",
     "alt_models": ["step-3.5-flash", "step-3.7-flash", "step-5", "step-5-preview"],
     "note": "按量付费走 /v1；Step Plan 订阅套餐用 /step_plan/v1，两者密钥体系不同，别混用。"},
    {"key": "custom", "name": "自定义（OpenAI 兼容接口）",
     "base_url": "", "model": "", "alt_models": [],
     "note": "自己填 Base URL（一般以 /v1 结尾）和模型名，任何 OpenAI 兼容的 /chat/completions 接口都行。"},
]


def preset_by_key(key: str) -> dict | None:
    for p in API_PRESETS:
        if p["key"] == key:
            return p
    return None


def preset_by_base_url(url: str) -> dict | None:
    u = (url or "").strip().rstrip("/")
    if not u:
        return None
    for p in API_PRESETS:
        if p["base_url"] and p["base_url"].rstrip("/") == u:
            return p
    return None


# 个人知识库产物（单集目录里）
COVER_NAME = "cover.jpg"
COVER_MAX_SIDE = 720
SUMMARY_NAME = "summary.json"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# HuggingFace 走国内镜像（模型下载只发生一次）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


# ============================================================================
# 配置
# ============================================================================

def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.is_file():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def load_push_state() -> dict:
    if PUSH_STATE_PATH.is_file():
        try:
            return json.loads(PUSH_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_push_state(state: dict) -> None:
    PUSH_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


# ============================================================================
# 曲库版本号（电脑 / 手表对齐用，防止同步错位）
# ============================================================================

LIB_STATE_PATH = HERE / "library.json"


def load_lib_state() -> dict:
    data = _read_json(LIB_STATE_PATH, None)
    if not isinstance(data, dict):
        data = {}
    data.setdefault("lib_rev", 0)
    data.setdefault("episodes", {})
    return data


def save_lib_state(state: dict) -> None:
    LIB_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def bump_lib(eid: str | None = None) -> dict:
    """曲库版本 +1；给了 eid 时这一集的内容版本也 +1。任何改动（导入/重译/重总结/改专辑/拉回）都调它。"""
    st = load_lib_state()
    st["lib_rev"] = int(st.get("lib_rev") or 0) + 1
    st["updatedAt"] = int(time.time() * 1000)
    if eid:
        rec = st["episodes"].get(eid) or {}
        rec["rev"] = int(rec.get("rev") or 0) + 1
        rec["updatedAt"] = st["updatedAt"]
        st["episodes"][eid] = rec
    save_lib_state(st)
    return st


def forget_lib_episode(eid: str) -> None:
    """删除单集：从版本表里移除并给曲库版本 +1。"""
    st = load_lib_state()
    st["episodes"].pop(eid, None)
    st["lib_rev"] = int(st.get("lib_rev") or 0) + 1
    st["updatedAt"] = int(time.time() * 1000)
    save_lib_state(st)


# ============================================================================
# 外部工具查找（adb / ffmpeg / ffprobe）
# ============================================================================

def find_tool(name: str) -> str | None:
    exe = name + (".exe" if os.name == "nt" else "")
    candidates: list[Path] = []
    env_keys = {
        "adb": ["ANDROID_HOME", "ANDROID_SDK_ROOT"],
        "ffmpeg": [],
        "ffprobe": [],
    }.get(name, [])
    for k in env_keys:
        v = os.environ.get(k)
        if v:
            if name == "adb":
                candidates.append(Path(v) / "platform-tools" / exe)
            else:
                candidates.append(Path(v) / exe)
    w = shutil.which(name)
    if w:
        return w
    local = os.environ.get("LOCALAPPDATA", "")
    candidates += [
        Path(r"D:\android\platform-tools") / exe,
        Path(local) / "Android" / "Sdk" / "platform-tools" / exe,
        Path(local) / "Microsoft" / "WinGet" / "Links" / exe,
        Path(r"C:\ProgramData\chocolatey\bin") / exe,
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def run_capture(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
        creationflags=0x08000000 if os.name == "nt" else 0,  # CREATE_NO_WINDOW
    )


# ============================================================================
# ADB / 手表
# ============================================================================

class AdbError(RuntimeError):
    pass


class Adb:
    def __init__(self, exe: str | None = None):
        self.exe = exe or find_tool("adb")
        if not self.exe:
            raise AdbError("找不到 adb（需要 Android platform-tools）")

    def run(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
        return run_capture([self.exe, *args], timeout=timeout)

    def devices(self) -> list[str]:
        """返回在线的设备序列号列表（不含 unauthorized / offline）。"""
        try:
            cp = self.run("devices", timeout=15)
        except Exception:
            return []
        out = []
        for line in (cp.stdout or "").splitlines():
            parts = line.strip().split("\t")
            if len(parts) == 2 and parts[1].strip() == "device":
                out.append(parts[0].strip())
        return out

    def connect(self, addr: str) -> str:
        if ":" not in addr:
            addr = addr + ":5555"
        cp = self.run("connect", addr, timeout=25)
        return ((cp.stdout or "") + (cp.stderr or "")).strip()

    def shell(self, cmd: str, serial: str, timeout: float = 60) -> str:
        cp = self.run("-s", serial, "shell", cmd, timeout=timeout)
        return (cp.stdout or "").strip()

    def push(self, local: str, remote: str, serial: str, timeout: float = 1800) -> str:
        cp = self.run("-s", serial, "push", local, remote, timeout=timeout)
        txt = ((cp.stdout or "") + (cp.stderr or "")).strip()
        if cp.returncode != 0:
            raise AdbError(f"adb push 失败：{txt}")
        return txt

    def pull(self, remote: str, local: str, serial: str, timeout: float = 1800) -> str:
        cp = self.run("-s", serial, "pull", remote, local, timeout=timeout)
        txt = ((cp.stdout or "") + (cp.stderr or "")).strip()
        if cp.returncode != 0:
            raise AdbError(f"adb pull 失败：{txt}")
        return txt


def pick_watch(adb: Adb, cfg: dict | None = None) -> str | None:
    """挑一台在线的设备：优先配置里指定的序列号 / 手表地址，其次其它真机（IP:端口）。
    配置过手表地址但手表不在线时返回 None（让上层继续重连），绝不悄悄落到模拟器上——
    否则会把新单集推给模拟器还记成「已推送」，真手表永远收不到。"""
    devs = adb.devices()
    if not devs:
        return None
    cfg = cfg or {}
    want = (cfg.get("serial") or "").strip()
    if want and want in devs:
        return want
    addr = (cfg.get("watch_addr") or "").strip()
    if addr and addr in devs:
        return addr
    real = [d for d in devs if not d.startswith("emulator-")]
    if real:
        return real[0]
    if addr:
        return None
    return devs[0]


def watch_info(adb: Adb, serial: str) -> dict:
    def prop(name: str) -> str:
        try:
            return adb.shell(f"getprop {name}", serial, timeout=15)
        except Exception:
            return ""
    return {
        "serial": serial,
        "model": prop("ro.product.model"),
        "android": prop("ro.build.version.release"),
        "sdk": prop("ro.build.version.sdk"),
    }


def app_installed(adb: Adb, serial: str) -> bool:
    out = adb.shell(f"pm list packages {PKG}", serial, timeout=20)
    return f"package:{PKG}" in out


# 与 dist/EarRead-watch3-debug.apk 对应的 versionCode；以后升级 APK 时一起改这里，
# 窗口发现手表上装的版本比它旧，就会显示「更新手表 App」按钮。
APP_VERSION_CODE = 6
APP_VERSION_NAME = "1.2.0"


def installed_version_code(adb: Adb, serial: str) -> int:
    """手表上已装耳读 App 的 versionCode；没装或读不到返回 0。"""
    try:
        out = adb.shell(f"dumpsys package {PKG}", serial, timeout=20) or ""
    except Exception:
        return 0
    m = re.search(r"versionCode=(\d+)", out)
    return int(m.group(1)) if m else 0


def installed_version_name(adb: Adb, serial: str) -> str:
    try:
        out = adb.shell(f"dumpsys package {PKG}", serial, timeout=20) or ""
    except Exception:
        return ""
    m = re.search(r"versionName=([^\s]+)", out)
    return m.group(1) if m else ""


def install_apk(adb: Adb, serial: str, apk: str | None = None, log=print) -> None:
    """华为 Watch 3 侧载：临时停用系统「应用安装器」→ 安装 → 立刻恢复。"""
    apk_path = apk or next((str(p) for p in APK_CANDIDATES if p.is_file()), None)
    if not apk_path:
        raise AdbError("找不到 APK 文件（应为 dist/EarRead-watch3-debug.apk）")
    installer = "com.android.packageinstaller"
    log("· 临时停用系统安装器（装完会自动恢复）")
    adb.shell(f"pm disable-user --user 0 {installer}", serial, timeout=30)
    try:
        log("· 正在安装 耳读 APK …")
        cp = adb.run("-s", serial, "install", "-r", apk_path, timeout=180)
        out = ((cp.stdout or "") + (cp.stderr or "")).strip()
        log("  " + out.replace("\n", " | "))
        if "Success" not in out:
            raise AdbError("安装失败：" + out)
    finally:
        res = adb.shell(f"pm enable {installer}", serial, timeout=30)
        log("· 已恢复系统安装器：" + (res or "ok"))


def launch_app(adb: Adb, serial: str) -> None:
    adb.shell(f"am start -n {PKG}/.ui.MainActivity", serial, timeout=30)


def remote_episodes(adb: Adb, serial: str) -> list[str]:
    out = adb.shell(f"ls {REMOTE_ROOT} 2>/dev/null", serial, timeout=20)
    return [x.strip() for x in out.splitlines() if x.strip() and "No such" not in x]


def push_episode(adb: Adb, serial: str, ep_dir: Path, log=print) -> None:
    """把一集推到手表并校验文件大小。"""
    ep_dir = Path(ep_dir)
    info = json.loads((ep_dir / "info.json").read_text(encoding="utf-8"))
    eid = info.get("id") or ep_dir.name
    adb.shell(f"mkdir -p '{REMOTE_ROOT}'", serial, timeout=20)
    log(f"· 正在推送「{info.get('title', eid)}」…")
    # 逐文件推送到 <REMOTE_ROOT>/<eid>/：有些 adb 版本 push 整个目录时会把内容拍平，不能依赖
    remote_ep = f"{REMOTE_ROOT}/{eid}"
    adb.shell(f"mkdir -p '{remote_ep}'", serial, timeout=20)
    files = [f for f in sorted(ep_dir.iterdir()) if f.is_file()]
    extras = [f.name for f in files if f.name in (COVER_NAME, SUMMARY_NAME)]
    audio_name = info.get("audio", "audio.m4a")
    remote_audio = f"{remote_ep}/{audio_name}"
    want = (ep_dir / audio_name).stat().st_size
    got_s = adb.shell(f"stat -c %s '{remote_audio}' 2>/dev/null", serial, timeout=20).strip()
    for f in files:
        if f.name == audio_name and got_s == str(want):
            continue  # 手表上的音频大小一致 → 不重传（改完翻译/总结/专辑后补推小文件就够了）
        adb.push(str(f), f"{remote_ep}/{f.name}", serial)
    # 校验
    if got_s == str(want):
        got = want
    else:
        got_s = adb.shell(f"stat -c %s '{remote_audio}' 2>/dev/null", serial, timeout=20).strip()
        try:
            got = int(got_s)
        except ValueError:
            got = -1
    if got != want:
        raise AdbError(f"推送后校验失败：本地 {want} 字节，手表上 {got_s or '没找到'}")
    state = load_push_state()
    state[eid] = {"pushedAt": int(time.time() * 1000), "bytes": want,
                  "lineCount": info.get("lineCount", 0)}
    save_push_state(state)
    log(f"✓ 已传到手表：{info.get('title', eid)}" + (f"（含 {' / '.join(extras)}）" if extras else ""))


WATCH_LIB_NAME = "library.json"


def watch_library(adb: "Adb", serial: str) -> dict[str, dict[str, int]]:
    """一条 shell 读回手表曲库的文件清单：{单集id: {文件名: 字节数}}。"""
    cmd = (f'for d in {REMOTE_ROOT}/*/; do echo "EP ${{d%/}}"; '
           f'stat -c "%n %s" "$d"* 2>/dev/null; done')
    out = adb.shell(cmd, serial, timeout=30)
    lib: dict[str, dict[str, int]] = {}
    cur: str | None = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("EP "):
            name = line[3:].strip().rstrip("/").rsplit("/", 1)[-1]
            cur = None if "*" in name else name
            if cur is not None:
                lib.setdefault(cur, {})
        elif cur and line:
            parts = line.rsplit(" ", 1)
            if len(parts) == 2 and parts[1].isdigit():
                lib[cur][parts[0].rsplit("/", 1)[-1]] = int(parts[1])
    return lib


def watch_lib_state(adb: "Adb", serial: str) -> dict | None:
    """读手表上记的曲库版本号（library.json）；旧手表没有这个文件 → None。"""
    txt = adb.shell(f"cat '{REMOTE_ROOT}/{WATCH_LIB_NAME}' 2>/dev/null", serial, timeout=20)
    try:
        val = json.loads(txt)
        return val if isinstance(val, dict) else None
    except Exception:  # noqa: BLE001
        return None


def write_watch_lib_state(adb: "Adb", serial: str, state: dict) -> None:
    """同步完成后把对齐后的版本号写回手表，下次比对就不会错位。"""
    tmp = Path(tempfile.mkdtemp(prefix="earread_lib_")) / WATCH_LIB_NAME
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    adb.shell(f"mkdir -p '{REMOTE_ROOT}'", serial, timeout=20)
    adb.push(str(tmp), f"{REMOTE_ROOT}/{WATCH_LIB_NAME}", serial)


def ep_needs_push(ep_dir, watch_files: dict, watch_state: dict | None,
                  state: dict | None = None) -> bool:
    """这一集要不要（重）推手表：手表缺这集 / 版本落后 / 小文件大小对不上 / 没推过。"""
    ep_dir = Path(ep_dir)
    info = _read_json(ep_dir / "info.json", {}) or {}
    eid = str(info.get("id") or ep_dir.name)
    if eid not in watch_files:
        return True
    if not is_pushed(ep_dir, state):
        return True
    if watch_state:
        wrev = int(((watch_state.get("episodes") or {}).get(eid) or {}).get("rev") or 0)
        prev = int(((load_lib_state().get("episodes") or {}).get(eid) or {}).get("rev") or 0)
        if prev > wrev:
            return True
    wfiles = watch_files.get(eid) or {}
    for name in ("info.json", "subs.json", SUMMARY_NAME, COVER_NAME, info.get("audio", "audio.m4a")):
        f = ep_dir / name
        if f.is_file() and wfiles.get(name) != f.stat().st_size:
            return True
    return False


def pull_episode(adb: "Adb", serial: str, eid: str, dest_root=None) -> Path:
    """把手表独有的单集拉回电脑曲库（双向同步的反方向）。"""
    dest_root = Path(dest_root or EPISODES_DIR)
    local = dest_root / eid
    adb.pull(f"{REMOTE_ROOT}/{eid}", str(local), serial)
    info = _read_json(local / "info.json", None)
    if not isinstance(info, dict):
        raise AdbError(f"拉回的 {eid} 缺 info.json，已忽略")
    bump_lib(eid)
    return local


def is_pushed(ep_dir: Path, state: dict | None = None) -> bool:
    state = load_push_state() if state is None else state
    try:
        info = json.loads((Path(ep_dir) / "info.json").read_text(encoding="utf-8"))
    except Exception:
        return False
    eid = info.get("id") or Path(ep_dir).name
    rec = state.get(eid)
    if not rec:
        return False
    audio = Path(ep_dir) / info.get("audio", "audio.m4a")
    if not audio.is_file():
        return False
    return rec.get("bytes") == audio.stat().st_size and rec.get("lineCount") == info.get("lineCount", 0)


def _read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def episode_cover_path(ep_dir) -> Path | None:
    """单集目录里的封面文件（info.json 的 cover 字段优先，其次 cover.jpg）。"""
    ep_dir = Path(ep_dir)
    info = _read_json(ep_dir / "info.json", {}) or {}
    name = (info.get("cover") or "").strip()
    for cand in ([ep_dir / name] if name else []) + [ep_dir / COVER_NAME]:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def read_summary(ep_dir) -> dict | None:
    """读单集的 summary.json；没有或损坏返回 None。"""
    data = _read_json(Path(ep_dir) / SUMMARY_NAME, None)
    if not isinstance(data, dict):
        return None
    tldr = str(data.get("tldr") or "").strip()
    pts = data.get("points")
    if not isinstance(pts, list):
        pts = []
    pts = [str(x).strip() for x in pts if str(x).strip()]
    if not tldr and not pts:
        return None
    return {"tldr": tldr, "points": pts,
            "source": str(data.get("source") or "offline"),
            "model": str(data.get("model") or ""),
            "provider": str(data.get("provider") or ""),
            "generatedAt": int(data.get("generatedAt") or 0)}


def list_episodes() -> list[dict]:
    out = []
    if not EPISODES_DIR.is_dir():
        return out
    for d in EPISODES_DIR.iterdir():
        f = d / "info.json"
        if d.is_dir() and f.is_file():
            try:
                info = json.loads(f.read_text(encoding="utf-8"))
                info.setdefault("id", d.name)
                info["_dir"] = str(d)
                cv = episode_cover_path(d)
                info["_cover"] = str(cv) if cv else ""
                sm = read_summary(d)
                info["_summary"] = sm
                info["_hasSummary"] = bool(sm)
                out.append(info)
            except Exception:
                pass
    out.sort(key=lambda x: x.get("addedAt", 0), reverse=True)
    return out


def list_albums(episodes: list[dict] | None = None) -> list[dict]:
    """
    专辑 = 按 info.json 的 podcast 字段分组（空 → 「未分类」）。
    专辑封面 = 该专辑里 addedAt 最新、且有 cover.jpg 的那一集；都没有则 cover 为空（界面画占位图）。
    返回按最新一集时间倒序排列：
      [{"name","podcast","episodes":[...],"count","cover":"路径"|"","addedAt":ms}]
    """
    eps = list_episodes() if episodes is None else episodes
    groups: dict[str, list[dict]] = {}
    for e in eps:
        name = (e.get("podcast") or "").strip() or "未分类"
        groups.setdefault(name, []).append(e)
    albums: list[dict] = []
    for name, items in groups.items():
        items = sorted(items, key=lambda x: x.get("addedAt", 0), reverse=True)
        cover = next((x.get("_cover") for x in items if x.get("_cover")), "")
        albums.append({
            "name": name,
            "podcast": "" if name == "未分类" else name,
            "episodes": items,
            "count": len(items),
            "cover": cover or "",
            "addedAt": max((x.get("addedAt", 0) for x in items), default=0),
        })
    albums.sort(key=lambda a: a.get("addedAt", 0), reverse=True)
    return albums


# ============================================================================
# 单集二次编辑：重新翻译 / 改专辑 / 删除 / 标记待同步
# ============================================================================

def retranslate_episode(ep_dir, cfg: dict | None = None, *, engine: str = "api",
                        api: dict | None = None, progress=None, cancel=None,
                        log=None) -> dict:
    """
    重新翻译一集的中文字幕：英文原句、时间轴、音频都不动，只把 subs.json 里每句的 zh 换成新译文。
      engine="api"      用 cfg["api"]；api 参数可临时覆盖 provider/base_url/api_key/model（换厂商/换模型）
      engine="offline"  用本机离线翻译模型
    progress(frac: float) 0~1（只算真正要翻的句子）
    返回 {"count": 翻了多少句, "engine": "api"|"offline", "provider": "...", "model": "..."}
    """
    ep_dir = Path(ep_dir)
    base = cfg or load_config()
    run_cfg = dict(base)
    run_cfg["api"] = dict(base.get("api") or {})
    if api:
        run_cfg["api"].update({k: v for k, v in api.items() if v is not None})
    if api and str(api.get("model") or "").strip():
        # 对话框里明确选了模型 → 以选的为准，不吃翻译专用快模型
        run_cfg["api"].pop("translate_model", None)
    elif engine == "api":
        tm = str(run_cfg["api"].get("translate_model") or "").strip()
        if tm:
            run_cfg["api"]["model"] = tm
    if engine not in ("api", "offline"):
        raise ValueError("未知翻译引擎：" + str(engine))
    subs_path = ep_dir / "subs.json"
    lines = _read_json(subs_path, None)
    if not isinstance(lines, list) or not lines:
        raise RuntimeError("这一集没有字幕（subs.json 为空或不存在），没法重新翻译")
    texts = [str(ln.get("en") or "") if isinstance(ln, dict) else "" for ln in lines]
    todo = [i for i, t in enumerate(texts) if t.strip()]
    if not todo:
        raise RuntimeError("这一集的英文字幕全是空的，没什么可翻译")
    if log:
        who = ("在线 API：" + str(run_cfg["api"].get("model") or "")) if engine == "api" else "本机离线模型"
        log(f"· 重新翻译 {len(todo)} 句（{who}）…")
    zhs = translate_lines([texts[i] for i in todo], run_cfg, engine=engine,
                          progress=progress, cancel=cancel)
    if len(zhs) != len(todo):
        raise RuntimeError("翻译结果条数和原句不一致")
    for k, i in enumerate(todo):
        lines[i]["zh"] = str(zhs[k] or "").strip()
    # 先写临时文件再替换：中途出错时原来的字幕不受影响
    tmp = subs_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(lines, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, subs_path)

    info_path = ep_dir / "info.json"
    info = _read_json(info_path, {}) or {}
    info["zhEngine"] = engine
    info["zhUpdatedAt"] = int(time.time() * 1000)
    if engine == "api":
        info["zhProvider"] = str(run_cfg["api"].get("provider") or "")
        info["zhModel"] = str(run_cfg["api"].get("model") or "")
    else:
        info.pop("zhProvider", None)
        info.pop("zhModel", None)
    info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    bump_lib(str(info.get("id") or ep_dir.name))
    if log:
        log(f"✓ 已重新翻译 {len(todo)} 句")
    return {"count": len(todo), "engine": engine,
            "provider": str(info.get("zhProvider") or ""), "model": str(info.get("zhModel") or "")}


def set_episode_podcast(ep_dir, podcast: str) -> dict:
    """改一集的「所属专辑」：写进 info.json 的 podcast 字段（空字符串 = 未分类）。返回新的 info。"""
    ep_dir = Path(ep_dir)
    info_path = ep_dir / "info.json"
    info = _read_json(info_path, None)
    if not isinstance(info, dict):
        raise FileNotFoundError("找不到这一集的 info.json")
    info["podcast"] = (podcast or "").strip()
    info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    bump_lib(str(info.get("id") or ep_dir.name))
    return info


def delete_episode(ep_dir, *, adb: "Adb | None" = None, serial: str | None = None, log=None) -> dict:
    """
    删除一集：给了 adb + serial 时先删手表上的副本，再删电脑上的单集文件夹，最后清掉 pushed.json 里的记录。
    返回 {"id", "title", "watch": "removed"|"absent"|"skipped"|"failed", "watchMsg": str}
    """
    ep_dir = Path(ep_dir)
    if not ep_dir.is_dir():
        raise FileNotFoundError(str(ep_dir))
    info = _read_json(ep_dir / "info.json", {}) or {}
    eid = str(info.get("id") or ep_dir.name)
    title = str(info.get("title") or eid)
    watch_state, watch_msg = "skipped", ""
    if adb is not None and serial:
        try:
            if eid not in remote_episodes(adb, serial):
                watch_state = "absent"
            else:
                adb.shell(f"rm -rf '{REMOTE_ROOT}/{eid}'", serial, timeout=60)
                watch_state = "removed" if eid not in remote_episodes(adb, serial) else "failed"
        except Exception as e:  # noqa: BLE001
            watch_state, watch_msg = "failed", str(e)
        if log:
            log({"removed": "· 已删掉手表上的副本", "absent": "· 手表上本来就没有这一集",
                 "failed": "· 手表上的副本没删掉：" + watch_msg}.get(watch_state, ""))
    shutil.rmtree(ep_dir)
    state = load_push_state()
    if eid in state:
        state.pop(eid, None)
        save_push_state(state)
    if watch_state in ("skipped", "failed"):
        # 当时手表没连 / 没删掉 → 记下来，等手表连上后由 flush_pending_deletes 补删
        pend = load_pending_deletes()
        if eid not in pend:
            pend.append(eid)
            save_pending_deletes(pend)
    forget_lib_episode(eid)
    return {"id": eid, "title": title, "watch": watch_state, "watchMsg": watch_msg}


def mark_need_sync(ep_dir) -> bool:
    """
    把一集标成「待重新同步到手表」：删掉 pushed.json 里它的记录（is_pushed 就变 False）。
    改完翻译 / 总结 / 专辑后调用；下次同步只补推变过的小文件——音频大小一样不会重传。
    返回它原来是不是「已推送」状态。
    """
    ep_dir = Path(ep_dir)
    info = _read_json(ep_dir / "info.json", {}) or {}
    eid = str(info.get("id") or ep_dir.name)
    state = load_push_state()
    if eid in state:
        state.pop(eid, None)
        save_push_state(state)
        return True
    return False


def load_pending_deletes() -> list[str]:
    """「电脑上已删、但手表上还留着」的单集 id 列表，等手表连上后补删。"""
    data = _read_json(PENDING_DELETE_PATH, [])
    return [str(x) for x in data] if isinstance(data, list) else []


def save_pending_deletes(ids: list[str]) -> None:
    PENDING_DELETE_PATH.write_text(json.dumps(sorted(set(ids)), ensure_ascii=False, indent=2),
                                   encoding="utf-8")


def flush_pending_deletes(adb: "Adb", serial: str) -> list[str]:
    """把手表上残留的「已删除单集」补删掉；返回还没删掉的 id 列表。"""
    pend = load_pending_deletes()
    if not pend:
        return []
    try:
        remote = set(remote_episodes(adb, serial))
    except Exception:
        return pend
    for eid in pend:
        if eid in remote:
            try:
                adb.shell(f"rm -rf '{REMOTE_ROOT}/{eid}'", serial, timeout=60)
            except Exception:
                pass
    try:
        left = set(remote_episodes(adb, serial))
    except Exception:
        left = remote
    remain = [e for e in pend if e in left]
    if remain != pend:
        save_pending_deletes(remain)
    return remain


# ============================================================================
# 字幕解析 / 句子切分
# ============================================================================

@dataclass
class Word:
    text: str
    s: int
    e: int


_TS = r"(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}"


def _ts_to_ms(t: str) -> int:
    t = t.strip().replace(",", ".")
    parts = t.split(":")
    if len(parts) == 2:
        h, m, sec = 0, int(parts[0]), float(parts[1])
    elif len(parts) == 3:
        h, m, sec = int(parts[0]), int(parts[1]), float(parts[2])
    else:
        raise ValueError(t)
    return int(round((h * 3600 + m * 60 + sec) * 1000))


def _read_text_any(path: Path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "utf-16", "gb18030"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _clean_cue_text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)          # <i> <font> 等
    s = re.sub(r"\{\\[^}]*\}", " ", s)      # {\an8} 等 ASS 标签
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_subtitle_file(path) -> list[dict]:
    """解析 .srt / .vtt → [{'s':ms,'e':ms,'text':str}]，解析不到返回 []。"""
    text = _read_text_any(Path(path)).replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text)
    cues: list[dict] = []
    for b in blocks:
        lines = [l for l in b.split("\n") if l.strip() != ""]
        if not lines:
            continue
        ti = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ti is None:
            continue
        m = re.search(rf"({_TS})\s*-->\s*({_TS})", lines[ti])
        if not m:
            continue
        try:
            s, e = _ts_to_ms(m.group(1)), _ts_to_ms(m.group(2))
        except ValueError:
            continue
        body = " ".join(_clean_cue_text(l) for l in lines[ti + 1:])
        body = _clean_cue_text(body)
        if body and e > s:
            cues.append({"s": s, "e": e, "text": body})
    return cues


def cues_to_words(cues: list[dict]) -> list[Word]:
    """把字幕条目按字数比例拆成逐词时间（字幕一般一句一条，这样能细到词）。"""
    words: list[Word] = []
    for c in cues:
        toks = c["text"].split()
        if not toks:
            continue
        total = sum(max(1, len(t)) for t in toks)
        dur = max(1, c["e"] - c["s"])
        t = float(c["s"])
        for tk in toks:
            wd = dur * max(1, len(tk)) / total
            words.append(Word(tk, int(t), int(t + wd)))
            t += wd
    return words


def _is_cjk_char(ch: str) -> bool:
    """汉字 / 中文标点 / 全角符号（用来判断中文断句，不要给中文句子之间插空格）。"""
    if not ch:
        return False
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
            or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF)


def _join_words(ws: list[Word]) -> str:
    out = ""
    for w in ws:
        t = w.text.strip()
        if not t:
            continue
        if not out:
            out = t
        elif t[0] in "'’" or t[0] in ",.!?;:%)]}":
            out += t
        elif _is_cjk_char(t[0]) and _is_cjk_char(out[-1]):
            out += t          # 中文和中文之间不插空格
        else:
            out += " " + t
    out = re.sub(r"\s+", " ", out).strip()
    return out


_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
    "a.m", "p.m", "u.s", "u.k", "u.n", "no", "fig", "inc", "ltd", "co", "corp",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "gen", "gov", "sen", "rep", "capt", "lt", "col", "sgt", "dept", "est", "approx",
    "min", "max", "vol", "pp", "ed", "al", "ph.d", "mt",
}


def _ends_sentence(ws: list[Word]) -> bool:
    if not ws:
        return False
    last = ws[-1].text.strip()
    if not re.search(r"[.!?…。！？][\"'”’)\]]*$", last):
        return False
    # 缩写（Dr. / U.S. / e.g.）或单个首字母（J.）不算句末
    key = last.lower().rstrip('"\')]}”’').rstrip(".")
    if key in _ABBREV:
        return False
    if len(key) == 1 and key.isalpha():
        return False
    return True


def group_words_to_sentences(words: list[Word], max_len: int = 150) -> list[dict]:
    """把逐词时间合并成一句一条的字幕：[{'s','e','en'}]。"""
    out: list[dict] = []
    cur: list[Word] = []
    for i, w in enumerate(words):
        cur.append(w)
        text = _join_words(cur)
        end_now = _ends_sentence(cur)
        too_long = len(text) >= max_len
        soft_end = len(text) >= 80 and text.rstrip()[-1:] in ",;:，；："
        if (end_now and len(text) >= 12) or too_long or soft_end or i == len(words) - 1:
            if text:
                out.append({"s": cur[0].s, "e": cur[-1].e, "en": text})
            cur = []
    # 太碎的短句（"Right." "Yeah."）并到下一句
    merged: list[dict] = []
    for seg in out:
        if (merged and len(merged[-1]["en"]) < 14 and len(merged[-1]["en"]) + 1 + len(seg["en"]) <= max_len):
            sep = "" if _is_cjk_char(merged[-1]["en"][-1:]) and _is_cjk_char(seg["en"][:1]) else " "
            merged[-1]["en"] = merged[-1]["en"] + sep + seg["en"]
            merged[-1]["e"] = seg["e"]
        else:
            merged.append(seg)
    return merged


def sentences_from_cues(cues: list[dict], max_len: int = 150) -> list[dict]:
    if not cues:
        return []
    return group_words_to_sentences(cues_to_words(cues), max_len=max_len)


# ============================================================================
# 视频内嵌字幕 / 音频编码 / 时长
# ============================================================================

def _run_ff(args: list[str], timeout: float = 3600) -> subprocess.CompletedProcess:
    ff = find_tool(args[0])
    if not ff:
        raise RuntimeError(f"找不到 {args[0]}，请确认已安装 ffmpeg 并加入 PATH")
    return run_capture([ff, *args[1:]], timeout=timeout)


def probe_duration_ms(path) -> int:
    cp = _run_ff(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "default=nw=1:nk=1", str(path)])
    try:
        return int(float((cp.stdout or "").strip()) * 1000)
    except Exception:
        return 0


def probe_subtitle_streams(path) -> list[dict]:
    """返回文件里的字幕流：codec_name / 语言 / 是否文本字幕。"""
    cp = _run_ff(["ffprobe", "-v", "error", "-select_streams", "s",
                  "-show_entries", "stream=index,codec_name:stream_tags=language,title",
                  "-of", "json", str(path)])
    try:
        data = json.loads(cp.stdout or "{}")
    except Exception:
        return []
    res = []
    for st in data.get("streams", []):
        tags = st.get("tags") or {}
        codec = (st.get("codec_name") or "").lower()
        res.append({
            "index": st.get("index"),
            "codec": codec,
            "language": (tags.get("language") or "").lower(),
            "title": tags.get("title") or "",
            "text_based": codec in TEXT_SUB_CODECS,
        })
    return res


def extract_embedded_subtitle(video, stream_index, out_srt: Path) -> bool:
    cp = _run_ff(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                  "-map", f"0:{stream_index}", "-c:s", "srt", str(out_srt)])
    return out_srt.is_file() and out_srt.stat().st_size > 0 and cp.returncode == 0


def encode_m4a(src, dst: Path, bitrate: str = "40k") -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cp = _run_ff(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                  "-vn", "-map_metadata", "-1", "-ac", "1", "-ar", "24000",
                  "-c:a", "aac", "-b:a", bitrate, "-movflags", "+faststart", str(dst)])
    if cp.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        raise RuntimeError("ffmpeg 转码失败：" + (cp.stderr or "")[-400:])


# ============================================================================
# Whisper 听写
# ============================================================================

def _decode_16k_mono(audio_path) -> "np.ndarray":
    """用 ffmpeg 把任意音频解成 16k 单声道 float32 数组（绕开 PyAV 版本兼容问题）。"""
    import wave
    import numpy as np
    ff = find_tool("ffmpeg")
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a16k.wav"
        cp = subprocess.run([ff, "-y", "-v", "error", "-i", str(audio_path),
                             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
                            capture_output=True)
        if cp.returncode != 0 or not wav.is_file():
            raise RuntimeError("ffmpeg 解码音频失败：" + (cp.stderr or b"").decode("utf-8", "replace")[-300:])
        with wave.open(str(wav), "rb") as w:
            raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_words(audio_path, model_name: str = "small.en", lang: str = "en",
                     progress=None, cancel=None) -> list[Word]:
    """faster-whisper 转写，带逐词时间戳。progress(0..1) 回调。"""
    os.environ.setdefault("HF_HOME", str(CACHE_DIR / "hf"))
    from faster_whisper import WhisperModel  # 延迟导入：只有需要听写时才加载

    # 优先用本地已下载好的模型目录（.cache/whisper_models/<name>/），没有再走镜像下载
    local_dir = CACHE_DIR / "whisper_models" / model_name
    src = str(local_dir) if (local_dir / "model.bin").is_file() else model_name
    model = WhisperModel(src, device="cpu", compute_type="int8",
                         download_root=str(CACHE_DIR / "whisper"),
                         cpu_threads=min(12, os.cpu_count() or 4))
    audio = _decode_16k_mono(audio_path)

    def _pass(vad: bool) -> list[Word]:
        segments, info = model.transcribe(
            audio, language=(lang or None), beam_size=5,
            vad_filter=vad, word_timestamps=True, condition_on_previous_text=False,
        )
        total = float(getattr(info, "duration", 0) or 0)
        out: list[Word] = []
        for seg in segments:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("已取消")
            for w in (seg.words or []):
                t = (w.word or "").strip()
                if t:
                    out.append(Word(t, int(w.start * 1000), int(w.end * 1000)))
            if progress and total > 0:
                progress(min(0.99, seg.end / total))
        return out

    words = _pass(True)
    if not words:
        # 歌曲 / 背景音乐很响的视频会被人声检测（VAD）整段滤掉：关掉 VAD 再听写一遍
        words = _pass(False)
    if progress:
        progress(1.0)
    return words


# ============================================================================
# 云端听写（阿里云百炼 · qwen-audio-3.1-asr-flash，词级时间戳）
# 音频切在静音处、约 50 秒一片 → 几路并发上传 → 按分段偏移把词级时间戳拼回
# ============================================================================

CLOUD_ASR_MODEL = "qwen-audio-3.1-asr-flash"
# 注意：别图省事一次发 290 秒（接口上限 5 分钟）——实测 290 秒长片的词级时间戳会漂移
# （有的片结尾偏 20~60 秒），50 秒左右的小片才准（误差 ±1 秒内）。所以按 50 秒切、
# 并且尽量切在停顿（静音）中间，避免把单词劈成两半。
CLOUD_ASR_TARGET_MS = 50_000      # 目标片长
CLOUD_ASR_MIN_MS = 35_000
CLOUD_ASR_MAX_MS = 65_000
CLOUD_ASR_WORKERS = 6             # 同时上传几片
CLOUD_ASR_TIMEOUT = 75.0          # 单次请求超时（实测一片只要几秒；别用 300 秒，半挂连接会把任务拖几分钟）
CLOUD_ASR_ATTEMPTS = 3
CLOUD_ASR_FAIL_TOLERANCE = 20     # 最多容忍 1/20 的片重试用尽后仍失败（其余正常片照样拼起来）


class _NoSpeechChunk(RuntimeError):
    """接口说这一片没识别到词（纯音乐 / 静音 / 片尾）——不是故障，当空片跳过。"""


class _AsrStopped(RuntimeError):
    """被取消，或别的片接连失败后主动中止。"""


def _find_silences_ms(audio_path) -> list[tuple[int, int]]:
    """ffmpeg silencedetect 找停顿：[(start_ms, end_ms)]，用来把分片切在静音处。"""
    cp = _run_ff(["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio_path), "-vn",
                  "-af", "silencedetect=noise=-35dB:d=0.25", "-f", "null", "-"], timeout=600)
    text = cp.stderr or ""
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", text)]
    out: list[tuple[int, int]] = []
    for i, s in enumerate(starts):
        if i < len(ends) and ends[i] > s:
            out.append((int(s * 1000), int(ends[i] * 1000)))
    return out


def _cloud_asr_plan(dur_ms: int, silences: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """把总时长切成 35~65 秒的小片（目标 50 秒），尽量切在静音中间。返回 [(start_ms, end_ms)]。"""
    cuts: list[tuple[int, int]] = []
    st = 0
    while dur_ms - st > CLOUD_ASR_MAX_MS:
        target = st + CLOUD_ASR_TARGET_MS
        cands = [(s + e) // 2 for s, e in silences
                 if st + CLOUD_ASR_MIN_MS <= (s + e) // 2 <= st + CLOUD_ASR_MAX_MS]
        cut = min(cands, key=lambda x: abs(x - target)) if cands else target
        if dur_ms - cut < 8000:       # 剩下的尾巴太短就并进这一片
            break
        cuts.append((st, cut))
        st = cut
    cuts.append((st, dur_ms))
    return cuts


def _cloud_asr_url(cfg: dict) -> str:
    """用现有百炼 API Key 调 Qwen-ASR 的接口地址；没配 Key 或不是百炼（DashScope）返回空串。"""
    api = cfg.get("api") or {}
    key = (api.get("api_key") or "").strip()
    base = (api.get("base_url") or "").strip()
    if not key or not base:
        return ""
    p = urllib.parse.urlparse(base)
    if "dashscope" not in (p.hostname or "").lower():
        return ""
    return f"{p.scheme or 'https'}://{p.netloc}/api/v1/services/aigc/multimodal-generation/generation"


_CJK_BREAK_PUNCT = "，。！？；：、,.!?;:…"


def _qwen_tokens_to_words(tokens: list, offset_ms: int = 0) -> list[Word]:
    """把 Qwen-ASR 的子词块（'Sub' 'scriptions' ' is' … + punctuation）拼回正常的词。
    英文：带前导空格的 token 开一个新词；不带空格的接在上一个词后面（Sub+scriptions）；
          纯空白 token 当分隔；标点（可能带尾随空格）粘到当前词尾。
    中文：词块之间没有空格（'泰山' '之' '阳' …），按标点断成小句，每句一个「词」；
          不这么做的话一整片 50 秒中文会被并成 1 个词 → 字幕只剩 4~5 条 50 秒的巨行。"""
    words: list[Word] = []
    cur = ""
    cur_s = cur_e = 0

    def flush():
        nonlocal cur
        if cur.strip():
            words.append(Word(cur.strip(), int(cur_s) + offset_ms, int(cur_e) + offset_ms))
        cur = ""

    for t in tokens or []:
        raw = str(t.get("text") or "")
        punc = str(t.get("punctuation") or "").strip()
        if not raw.strip():
            if cur:
                flush()
            continue
        bt = int(t.get("begin_time") or 0)
        et = int(t.get("end_time") or bt)
        if _is_cjk_char(raw[:1]) or _is_cjk_char(punc[:1]):
            # 中文/中文标点：直接接上，碰到标点就断一句
            if not cur:
                cur_s = bt
            cur += raw.strip() + punc
            cur_e = et
            endp = punc[-1:] if punc else raw[-1:]
            if endp and endp in _CJK_BREAK_PUNCT:
                flush()
            continue
        # 英文：带前导空格开新词，不带空格续写（子词合并）
        if raw[:1].isspace() or not cur:
            flush()
            cur = raw.strip()
            cur_s = bt
            cur_e = et
        else:
            cur += raw
            cur_e = et
        if punc:
            cur += punc
    flush()
    return words


def _cloud_asr_chunk(url: str, key: str, model: str, path: Path, lang: str,
                     timeout: float = CLOUD_ASR_TIMEOUT, cancel=None, stop=None) -> dict:
    """上传一个小分片（m4a → base64 data URI）听写，返回接口 JSON。临时错误自动重试。
    片里没人说话（纯音乐 / 静音 / 片尾）时接口回 HTTP 400 ASR_RESPONSE_HAVE_NO_WORDS
    → 抛 _NoSpeechChunk 当空片，不重试、也不算失败。"""
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    parameters = {"format": "m4a", "sample_rate": "16000"}
    if lang:
        parameters["language_hints"] = [lang]
    payload = {
        "model": model,
        "input": {"messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": "data:audio/mp4;base64," + data}}]}]},
        "parameters": parameters,
    }
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key,
               "X-DashScope-SSE": "disable"}
    last = ""
    for attempt in range(1, CLOUD_ASR_ATTEMPTS + 1):
        if cancel is not None and cancel.is_set():
            raise _AsrStopped("已取消")
        if stop is not None and stop.is_set():
            raise _AsrStopped("别的分片接连失败，跳过")
        try:
            return _http_json(url, payload, headers, timeout)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")
            except Exception:
                pass
            msg = body[:200]
            code = ""
            try:
                jb = json.loads(body)
                msg = jb.get("message") or jb.get("msg") or msg
                code = str(jb.get("code") or "")
            except Exception:
                pass
            last = f"HTTP {e.code}：{msg}"
            up = (code + " " + str(msg)).upper()
            if "NO_WORDS" in up or "NO_SPEECH" in up or "EMPTY" in up:
                raise _NoSpeechChunk(last)       # 这片就是没说话 / 只有音乐 → 空片
            if e.code in (400, 401, 403, 404):   # 请求参数 / 密钥 / 额度问题，重试也没用
                break
        except Exception as e:  # noqa: BLE001  超时 / 断网
            last = str(e) or e.__class__.__name__
        if attempt < CLOUD_ASR_ATTEMPTS:
            time.sleep(1.5 * attempt)
    raise RuntimeError(last or "请求失败")


def transcribe_words_cloud(audio_path, cfg: dict, lang: str = "en",
                           progress=None, cancel=None, log=None) -> list[Word]:
    """云端听写（qwen-audio-3.1-asr-flash），带逐词时间戳。progress(0..1) 回调。
    失败抛异常，由 transcribe_auto 决定是否回退本机 Whisper。

    容错（2026-12-31 修「云听写总是卡住」）：
      · 片里只有音乐/静音时接口回 HTTP 400 ASR_RESPONSE_HAVE_NO_WORDS → 当空片跳过
        （以前这会当成致命错误 → 整集云听写白跑 → 悄悄回退本机 Whisper 慢 7~8 分钟）
      · 单次超时 75 秒（以前 300 秒×3 次，一个半挂连接能拖 15 分钟）
      · 3 片接连失败就判定云端不可用，立刻中止（不再让剩下几十片一片片等超时）
      · 只有 1~2 片重试用尽仍失败时，跳过那几十秒，其余片照常拼起来用"""
    api = cfg.get("api") or {}
    key = (api.get("api_key") or "").strip()
    url = _cloud_asr_url(cfg)
    if not url or not key:
        raise RuntimeError("云听写要用通义千问（百炼）的 API Key，请在「API 设置」里选通义千问并填 Key")
    model = (cfg.get("cloud_asr_model") or CLOUD_ASR_MODEL).strip() or CLOUD_ASR_MODEL
    dur_ms = probe_duration_ms(audio_path)
    if dur_ms <= 0:
        raise RuntimeError("读不到音频时长，听写不了")
    cuts = _cloud_asr_plan(dur_ms, _find_silences_ms(audio_path))
    n = len(cuts)
    workers = max(1, min(CLOUD_ASR_WORKERS, n))

    with tempfile.TemporaryDirectory(prefix="earread_asr_") as td:
        td = Path(td)

        def cut_one(i: int) -> Path:
            a, b = cuts[i]
            out = td / f"part{i:02d}.m4a"
            cp = _run_ff(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                          "-ss", f"{a / 1000:.3f}", "-t", f"{(b - a) / 1000:.3f}",
                          "-i", str(audio_path), "-vn", "-ac", "1", "-ar", "16000",
                          "-c:a", "aac", "-b:a", "48k", str(out)], timeout=600)
            if cp.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
                raise RuntimeError("音频切片失败：" + (cp.stderr or "")[-200:])
            return out

        # 切片并发跑：51 片串行切要 20 秒，并发 6 路只要 4 秒左右
        with ThreadPoolExecutor(max_workers=min(6, n)) as ex:
            parts = list(ex.map(cut_one, range(n)))

        results: list[list[Word]] = [[] for _ in range(n)]
        real_fail: dict[int, str] = {}
        stop = threading.Event()          # 接连失败 → 让还没开始的片别再发请求
        lock = threading.Lock()
        done = 0

        def work(i: int) -> list[Word]:
            j = _cloud_asr_chunk(url, key, model, parts[i], lang, CLOUD_ASR_TIMEOUT,
                                 cancel=cancel, stop=stop)
            out = j.get("output") or {}
            toks: list = []
            sent = out.get("sentence")
            if isinstance(sent, dict) and sent.get("words"):
                toks = sent["words"]
            elif isinstance(out.get("sentences"), list):   # 开说话人分离时结构不同
                for s in out["sentences"]:
                    toks.extend(s.get("words") or [])
            return _qwen_tokens_to_words(toks, offset_ms=cuts[i][0])

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(work, i): i for i in range(n)}
            for fut in as_completed(futs):
                i = futs[fut]
                try:
                    words_i = fut.result()
                except _NoSpeechChunk:
                    words_i = []          # 纯音乐/静音片，跳过
                except _AsrStopped:
                    continue
                except Exception as e:  # noqa: BLE001
                    with lock:
                        real_fail[i] = str(e) or e.__class__.__name__
                        if len(real_fail) >= 3:
                            stop.set()
                    continue
                with lock:
                    results[i] = words_i
                    done += 1
                    if progress:
                        progress(done / n)

        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        if real_fail:
            skipped = n - done - len(real_fail)
            tolerated = max(1, n // CLOUD_ASR_FAIL_TOLERANCE)
            if skipped > 0 or len(real_fail) > tolerated or done == 0:
                msg = "；".join(f"第 {i + 1}/{n} 片：{v}" for i, v in sorted(real_fail.items())[:2])
                raise RuntimeError(msg)
            if log:
                secs = sum(cuts[i][1] - cuts[i][0] for i in real_fail) // 1000
                log(f"· 云听写有 {len(real_fail)} 片没听出来（约 {secs} 秒），已跳过，其余正常")
        words: list[Word] = []
        for r in results:
            words.extend(r)
        if not words:
            raise RuntimeError("云听写没有识别到语音")
        if progress:
            progress(1.0)
        return words


def transcribe_auto(audio_path, cfg: dict, whisper_model: str = "small.en",
                    progress=None, cancel=None, log=None) -> tuple[list[Word], str]:
    """按 cfg['asr_engine'] 选「云端 Qwen-ASR」或「本机 Whisper」听写。
    云听写失败（断网 / 没额度 / 不是百炼 Key）自动回退本机 Whisper。返回 (words, 字幕来源标签)。"""
    eng = (cfg.get("asr_engine") or "cloud").strip().lower()
    if eng != "local":
        if _cloud_asr_url(cfg):
            if log:
                log("· 没有现成字幕，用云端 Qwen-ASR 自动听写…")
            try:
                words = transcribe_words_cloud(audio_path, cfg, progress=progress, cancel=cancel, log=log)
                if words:
                    return words, "Qwen-ASR 云听写"
            except Exception as e:  # noqa: BLE001
                if log:
                    log(f"· 云听写没成功（{e}），自动改用本机 Whisper（{whisper_model}）听写，会慢一些…")
        elif log:
            log("· 云听写要用通义千问（百炼）的 API Key，先用本机 Whisper 听写…")
    elif log:
        log(f"· 没有现成字幕，用 Whisper（{whisper_model}）自动听写…")
    words = transcribe_words(audio_path, model_name=whisper_model, progress=progress, cancel=cancel)
    return words, f"Whisper 听写（{whisper_model}）"


# ============================================================================
# 翻译
# ============================================================================

_ZH_PROMPT = (
    "你是专业的英译中字幕翻译。用户会给你一个 JSON 字符串数组，每一项是一条英文播客字幕。"
    "请逐条翻译成自然、口语化的简体中文。要求："
    "1) 只输出一个 JSON 字符串数组，长度和顺序与输入完全一致；"
    "2) 每条只翻译对应的一条，不合并、不拆分、不解释；"
    "3) 人名、地名、品牌、数字保留准确（人名可音译）；"
    "4) 不要输出 JSON 以外的任何文字。"
)


def _http_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _extract_json_array(text: str) -> list | None:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    i, j = text.find("["), text.rfind("]")
    if i < 0 or j <= i:
        return None
    try:
        val = json.loads(text[i:j + 1])
        return val if isinstance(val, list) else None
    except Exception:
        return None


def _api_translate_batch(batch: list[str], api: dict) -> list[str]:
    base = (api.get("base_url") or "").rstrip("/")
    key = (api.get("api_key") or "").strip()
    model = (api.get("model") or "").strip()
    if not base or not key or not model:
        raise RuntimeError("API 未配置完整：请在「API 设置」填写 Base URL、API Key、模型名")
    url = base + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.2,
        "stream": False,
        "messages": [
            {"role": "system", "content": _ZH_PROMPT},
            {"role": "user", "content": json.dumps(batch, ensure_ascii=False)},
        ],
    }
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    data = _http_json(url, payload, headers, float(api.get("timeout", 180)))
    content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    arr = _extract_json_array(content)
    if arr is None or len(arr) != len(batch):
        raise ValueError("API 返回格式不符合预期")
    return [str(x).strip() for x in arr]


def translate_api(texts: list[str], cfg: dict, progress=None, cancel=None) -> list[str]:
    api = dict(cfg["api"])
    # 翻译专用快模型（可选 translate_model）：字幕翻译用 flash/turbo 级别就够，
    # 比 max 级快几倍；总结仍走 api.model。手动「重新翻译」选了模型时以选的为准。
    tm = str(api.get("translate_model") or "").strip()
    if tm:
        api["model"] = tm
    if not texts:
        return []

    # 「一次对话翻完」：估算整集译文输出量，装得下就整集一个请求发上去、一次拿回全部译文。
    # 模型单次输出有上限（约 8k token），682 句那种超长集硬塞会被截断整批报废，
    # 所以超出预算时按预算贪心装成尽量少的几个大批，再 4 路并发。
    # 估算：英文字符数 × 0.5 + 每句 8 token 的 JSON 开销（偏保守）。
    budget = max(100, int(api.get("single_call_budget") or 6000))

    def est(chunk: list[str]) -> int:
        return int(sum(len(t) for t in chunk) * 0.5 + 8 * len(chunk))

    batches: list[list[str]] = []
    cur: list[str] = []
    cur_est = 0
    for t in texts:
        e = int(len(t) * 0.5 + 8)
        if cur and (cur_est + e > budget or len(cur) >= 200):
            batches.append(cur)
            cur, cur_est = [], 0
        cur.append(t)
        cur_est += e
    if cur:
        batches.append(cur)
    results: list[list[str] | None] = [None] * len(batches)

    def call(chunk: list[str]) -> list[str]:
        last_err: Exception | None = None
        for attempt in range(2):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("已取消")
            try:
                return _api_translate_batch(chunk, api)
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    pass
                last_err = RuntimeError(f"HTTP {e.code}：{body}")
                if e.code in (400, 401, 403, 404, 429) and attempt == 0:
                    time.sleep(1.5)
            except Exception as e:  # noqa: BLE001
                last_err = e
        raise RuntimeError(f"在线翻译失败：{last_err}")

    def translate_chunk(chunk: list[str]) -> list[str]:
        try:
            return call(chunk)
        except Exception:
            if len(chunk) == 1:
                raise
            # 整批失败 / 被截断 → 对半拆再试，比直接拆单句快得多
            mid = len(chunk) // 2
            return translate_chunk(chunk[:mid]) + translate_chunk(chunk[mid:])

    def work(bi: int) -> tuple[int, list[str]]:
        return bi, translate_chunk(batches[bi])

    workers = max(1, int(api.get("workers") or 4))
    done_n = 0
    with ThreadPoolExecutor(max_workers=min(workers, len(batches))) as ex:
        futs = [ex.submit(work, bi) for bi in range(len(batches))]
        for fut in as_completed(futs):
            bi, res = fut.result()
            results[bi] = res
            done_n += len(res)
            if progress:
                progress(done_n / max(1, len(texts)))
    out: list[str] = []
    for r in results:
        out.extend(r or [])
    return out


_offline_pipe = None
_offline_name = None


def _polish_zh(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    t = re.sub(r"(?<=[\u4e00-\u9fff\u3000-\u303f“”‘’])\s+(?=[\u4e00-\u9fff\u3000-\u303f“”‘’])", "", t)
    t = t.replace("， ", "，").replace("。 ", "。").replace("？ ", "？").replace("！ ", "！")
    # 中文旁边的英文标点改成全角
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s*,\s*", "，", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s*\?", "？", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s*!", "！", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s*:\s*", "：", t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s*;\s*", "；", t)
    t = re.sub(r"(?<!\d)\.(?!\d)", "。", t)
    t = t.replace("。 ", "。")
    return t.strip()


def translate_offline(texts: list[str], cfg: dict, progress=None, cancel=None) -> list[str]:
    """本机离线翻译（默认 Helsinki-NLP/opus-mt-en-zh，约 300MB，第一次用会下载）。"""
    global _offline_pipe, _offline_name
    os.environ.setdefault("HF_HOME", str(CACHE_DIR / "hf"))
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    name = cfg.get("offline_mt_model") or "Helsinki-NLP/opus-mt-en-zh"
    if _offline_pipe is None or _offline_name != name:
        torch.set_num_threads(min(12, os.cpu_count() or 4))
        # 已经下载过就只读本地缓存，不再联网检查（避免被镜像限流拖慢几十秒）
        try:
            tok = AutoTokenizer.from_pretrained(name, local_files_only=True)
            model = AutoModelForSeq2SeqLM.from_pretrained(name, local_files_only=True)
        except Exception:
            tok = AutoTokenizer.from_pretrained(name)
            model = AutoModelForSeq2SeqLM.from_pretrained(name)
        model.eval()
        _offline_pipe = (tok, model)
        _offline_name = name
    tok, model = _offline_pipe
    is_nllb = "nllb" in name.lower()
    if is_nllb:
        tok.src_lang = "eng_Latn"
        forced = tok.convert_tokens_to_ids("zho_Hans")
    else:
        forced = None

    out: list[str] = []
    bs = 8
    for i in range(0, len(texts), bs):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        batch = texts[i:i + bs]
        enc = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=256)
        with torch.no_grad():
            kwargs = {"max_new_tokens": 300, "num_beams": 4}
            if forced is not None:
                kwargs["forced_bos_token_id"] = forced
            gen = model.generate(**enc, **kwargs)
        dec = tok.batch_decode(gen, skip_special_tokens=True)
        out.extend(_polish_zh(x) for x in dec)
        if progress:
            progress(min(1.0, (i + len(batch)) / max(1, len(texts))))
    return out


def translate_lines(texts: list[str], cfg: dict, engine: str | None = None, progress=None, cancel=None) -> list[str]:
    engine = (engine or cfg.get("translator") or "api").lower()
    if engine == "none":
        return ["" for _ in texts]
    if engine == "offline":
        return translate_offline(texts, cfg, progress, cancel)
    if engine == "api":
        return translate_api(texts, cfg, progress, cancel)
    raise ValueError("未知翻译引擎：" + engine)


def test_api(cfg: dict) -> str:
    """设置窗口里「测试连接」用：翻译一句话。"""
    res = _api_translate_batch(["Hello! This is a quick test of the translation API."], cfg["api"])
    return res[0]


# ============================================================================
# 封面（单集 cover.jpg）
# ============================================================================

def _ensure_gui_app():
    """用 QPainter 画文字需要 QGuiApplication；命令行里没有就建一个（优先用系统字体库，实在不行才离屏）。"""
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    if app is None:
        try:
            app = QGuiApplication([])
        except Exception:  # noqa: BLE001
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            app = QGuiApplication([])
    return app


def _qt_image_read(path):
    from PySide6.QtGui import QImage, QImageReader
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        img = QImage(str(path))
    return img


def save_cover(src, dst, max_side: int = COVER_MAX_SIDE) -> Path | None:
    """把任意图片（jpg/png/webp…）压成最长边 ≤720px 的 JPG 存到 dst。成功返回 dst。"""
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QPainter
        img = _qt_image_read(src)
        if not img.isNull():
            if img.width() > max_side or img.height() > max_side:
                img = img.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            if img.hasAlphaChannel():
                bg = QImage(img.size(), QImage.Format.Format_RGB32)
                bg.fill(QColor("#0B1220"))
                p = QPainter(bg)
                p.drawImage(0, 0, img)
                p.end()
                img = bg
            if img.save(str(dst), "JPG", 88) and dst.is_file() and dst.stat().st_size > 0:
                return dst
    except Exception:  # noqa: BLE001
        pass
    # 兜底：ffmpeg 缩放
    ff = find_tool("ffmpeg")
    if ff:
        try:
            cp = run_capture([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                              "-vf", f"scale='min({max_side},iw)':'min({max_side},ih)':force_original_aspect_ratio=decrease",
                              "-q:v", "3", str(dst)], timeout=120)
            if cp.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
                return dst
        except Exception:  # noqa: BLE001
            pass
    return None


def make_placeholder_cover(dst, title: str = "", subtitle: str = "EarRead", icon=None) -> Path | None:
    """没有封面的单集：画一张占位封面（iOS 深灰渐变 + 品牌图标 + 标题）。"""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter,
                                   QPainterPath, QRadialGradient)
        _ensure_gui_app()
        size = COVER_MAX_SIDE
        img = QImage(size, size, QImage.Format.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0.0, QColor("#3A3A3C"))
        g.setColorAt(0.52, QColor("#2C2C2E"))
        g.setColorAt(1.0, QColor("#1C1C1E"))
        p.fillRect(0, 0, size, size, g)
        rg = QRadialGradient(size * 0.80, size * 0.14, size * 0.66)
        rg.setColorAt(0.0, QColor(255, 255, 255, 26))
        rg.setColorAt(0.55, QColor(255, 255, 255, 8))
        rg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(0, 0, size, size, rg)
        # 装饰同心环（像声波）
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = size * 0.5, size * 0.42
        for r, a in ((318, 14), (262, 20), (206, 26)):
            p.setPen(QColor(255, 255, 255, a))
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        # 品牌图标
        icon_path = Path(icon) if icon else (ROOT / "assets" / "earread-icon.png")
        ic = None
        if icon_path.is_file():
            try:
                ic = QImage(str(icon_path))
            except Exception:  # noqa: BLE001
                ic = None
        if ic is not None and not ic.isNull():
            side = 248
            ic = ic.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            x = int((size - ic.width()) / 2)
            y = int(cy - ic.height() / 2)
            # 圆角裁切（图标自带深色方底，裁成圆角更像 App 图标）
            p.save()
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, ic.width(), ic.height()), 52, 52)
            p.setClipPath(path)
            p.drawImage(x, y, ic)
            p.restore()
            p.setPen(QColor(255, 255, 255, 40))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(x, y, ic.width(), ic.height()), 52, 52)
        else:
            p.setPen(QColor("#FFFFFF"))
            f = QFont("Microsoft YaHei UI", 96)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(0, cy - 110, size, 220), Qt.AlignmentFlag.AlignCenter, "耳读")
        # 底部文字：播客名 + 标题
        sub = (subtitle or "EarRead").strip()[:26]
        f1 = QFont("Microsoft YaHei UI", 15)
        f1.setBold(True)
        f1.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.2)
        p.setFont(f1)
        p.setPen(QColor("#98989F"))
        p.drawText(QRectF(48, size - 190, size - 96, 32),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub.upper())
        t = re.sub(r"\s+", " ", (title or "").strip())
        if len(t) > 42:
            t = t[:41] + "…"
        f2 = QFont("Microsoft YaHei UI", 24)
        f2.setBold(True)
        p.setFont(f2)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(48, size - 152, size - 96, 116),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, t)
        p.end()
        if img.save(str(dst), "JPG", 90) and dst.is_file() and dst.stat().st_size > 0:
            return dst
    except Exception:  # noqa: BLE001
        pass
    return None


def find_cover_source(media_path) -> Path | None:
    """给一个本地音频/视频文件找同目录的封面图（同名字，或同名前缀）。"""
    src = Path(media_path)
    d, stem = src.parent, src.stem
    if not d.is_dir():
        return None
    exact = [d / (stem + e) for e in (".jpg", ".jpeg", ".png", ".webp")]
    for c in exact:
        if c.is_file() and c.stat().st_size > 0:
            return c
    pref = sorted((f for f in d.iterdir()
                   if f.is_file() and f.suffix.lower() in IMAGE_EXT
                   and f.stem.lower().startswith(stem.lower())), key=lambda f: -f.stat().st_size)
    return pref[0] if pref else None


def build_cover(ep_dir, cover_src=None, *, title: str = "", podcast: str = "",
                icon=None, force: bool = False) -> Path | None:
    """生成单集目录里的 cover.jpg：优先用传入 / 同目录的封面图，否则画一张占位封面。"""
    ep_dir = Path(ep_dir)
    dst = ep_dir / COVER_NAME
    if dst.is_file() and dst.stat().st_size > 0 and not force:
        return dst
    if cover_src and Path(cover_src).is_file():
        ok = save_cover(cover_src, dst)
        if ok:
            return ok
    return make_placeholder_cover(dst, title=title, subtitle=podcast or "EarRead", icon=icon)


# ============================================================================
# AI 总结（summary.json：tldr + 5~7 条中文要点；无 Key 时离线摘录）
# ============================================================================

SUMMARY_PROMPT = (
    "你是一个播客内容编辑。用户会给你一集英文播客的播客名、标题和字幕文本（英文原句，部分带中文翻译；过长时已截断）。"
    "请用简体中文写一份结构化的内容总结。要求：\n"
    "1) 只输出一个 JSON 对象，形如 {\"tldr\": \"一句话概括\", \"points\": [\"要点1\", ...]}，不要输出 JSON 以外的任何文字，也不要用 markdown 代码块；\n"
    "2) tldr 一句话（60 字以内）说清这集在讲什么、核心结论是什么；\n"
    "3) points 给 5~7 条，每条 20~60 字，按重要程度排序，覆盖核心观点、关键事实或论据、结论或可行动建议；\n"
    "4) 每条都要具体、有信息量，不要空话套话，不要以「本期」「主播」等词开头；\n"
    "5) 保留关键人名、数字、产品名和机构名。"
)

_EN_STOP = set("""a about above after again against all am an and any are aren't as at be because been before
being below between both but by can't cannot could couldn't did didn't do does doesn't doing don't down during
each few for from further had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers
herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself let's me more most
mustn't my myself no nor not of off on once only or other ought our ours ourselves out over own same shan't she
she'd she'll she's should shouldn't so some such than that that's the their theirs them themselves then there
there's these they they'd they'll they're they've this those through to too under until up very was wasn't we
we'd we'll we're we've were weren't what what's when when's where where's which while who who's whom why why's
with won't would wouldn't you you'd you'll you're you've your yours yourself yourselves""".split())

_EN_FILLER = set("""yeah yep okay ok really actually basically literally maybe kinda gonna wanna gotta like well right
think thinks know knows want wants going get gets got thing things sort kind lot lots way ways make makes made
see look looks say says said come comes mean means just also even still back around bit stuff something
anything everything nothing someone anyone everyone people first second third next last new good great many
much little big long today day days year years time times another other others much""".split())


def _extract_json_object(text: str) -> dict | None:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        val = json.loads(text[i:j + 1])
    except Exception:  # noqa: BLE001
        return None
    return val if isinstance(val, dict) else None


def _summary_transcript(info: dict, lines: list[dict], max_chars: int = 12000) -> str:
    """把字幕拼成给大模型的文本；太长时 开头 45% + 结尾 15% + 中间均匀抽样 40%。"""
    parts: list[str] = []
    for ln in lines:
        en = re.sub(r"\s+", " ", str(ln.get("en") or "")).strip()
        zh = re.sub(r"\s+", " ", str(ln.get("zh") or "")).strip()
        if not en and not zh:
            continue
        parts.append(f"{en}｜{zh}" if zh else en)
    if not parts:
        return ""
    full = "\n".join(parts)
    if len(full) <= max_chars:
        return full
    head_budget, tail_budget = int(max_chars * 0.45), int(max_chars * 0.15)
    head: list[str] = []
    used = 0
    for p in parts:
        if used + len(p) + 1 > head_budget:
            break
        head.append(p)
        used += len(p) + 1
    tail: list[str] = []
    used = 0
    for p in reversed(parts):
        if used + len(p) + 1 > tail_budget:
            break
        tail.append(p)
        used += len(p) + 1
    tail.reverse()
    a = len(head)
    b = len(parts) - len(tail)
    mid_pool = parts[a:b] if b > a else []
    mid_budget = max_chars - sum(len(x) + 1 for x in head) - sum(len(x) + 1 for x in tail)
    mid: list[str] = []
    if mid_pool and mid_budget > 200:
        total = sum(len(x) + 1 for x in mid_pool)
        avg = max(20, total // len(mid_pool))
        k = max(1, mid_budget // avg)
        stride = max(1, -(-len(mid_pool) // k))
        mid = mid_pool[::stride][:k]
    out = "\n".join(head + ["……（中间略）……"] + mid + ["……（后略）……"] + tail)
    return out


def _api_summarize(info: dict, lines: list[dict], api: dict) -> dict:
    base = (api.get("base_url") or "").rstrip("/")
    key = (api.get("api_key") or "").strip()
    model = (api.get("model") or "").strip()
    if not base or not key or not model:
        raise RuntimeError("API 未配置完整：请在「API 设置」填写厂商、API Key 与模型")
    title = info.get("title") or ""
    podcast = info.get("podcast") or ""
    text = _summary_transcript(info, lines)
    if not text.strip():
        raise ValueError("字幕为空，无法总结")
    user = f"播客：{podcast or '未知'}\n标题：{title}\n\n字幕文本：\n{text}"
    payload = {
        "model": model,
        "temperature": 0.3,
        "stream": False,
        "messages": [
            {"role": "system", "content": SUMMARY_PROMPT},
            {"role": "user", "content": user},
        ],
    }
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    data = _http_json(base + "/chat/completions", payload, headers, float(api.get("timeout", 180)))
    content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    obj = _extract_json_object(content)
    if not obj:
        raise ValueError("API 返回的不是 JSON 总结")
    tldr = str(obj.get("tldr") or "").strip()
    pts = obj.get("points")
    if not isinstance(pts, list):
        pts = []
    pts = [str(x).strip() for x in pts if str(x).strip()][:7]
    if not tldr or len(pts) < 3:
        raise ValueError("API 返回的总结字段不完整")
    return {"tldr": tldr, "points": pts}


def _offline_zh_available(cfg: dict) -> bool:
    """离线翻译模型是否已在本地缓存（没缓存就别为总结去下载 300MB）。"""
    cache = CACHE_DIR / "hf" / "hub"
    if not cache.is_dir():
        return False
    name = (cfg.get("offline_mt_model") or "Helsinki-NLP/opus-mt-en-zh").replace("/", "--")
    return any(p.name.lower().startswith("models--" + name.lower()) for p in cache.iterdir())


def _offline_summarize(info: dict, lines: list[dict], cfg: dict) -> dict:
    """离线摘录：挑关键句（标题/开头/高频词），用现成中文译文（没有就离线翻译）拼 tldr + 要点。"""
    title = (info.get("title") or "").strip()

    def _short(s: str, n: int = 80) -> str:
        s = re.sub(r"\s+", " ", s or "").strip()
        s = re.sub(r"[。.!！?？；;，,、：:]+$", "", s)
        return s if len(s) <= n else s[:n - 1] + "…"

    # 1) 词频 → 关键词
    freq: dict[str, int] = {}
    for ln in lines:
        for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", str(ln.get("en") or "")):
            w = w.lower().strip("'-")
            if len(w) < 4 or w in _EN_STOP or w in _EN_FILLER:
                continue
            freq[w] = freq.get(w, 0) + 1
    top = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    kw = [w for w, c in top[:16] if c >= 2][:8]
    kwset = set(kw)
    title_words = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", title) if len(w) >= 4}

    # 2) 给每句打分
    cands: list[dict] = []
    n = len(lines)
    for i, ln in enumerate(lines):
        en = (ln.get("en") or "").strip()
        zh = (ln.get("zh") or "").strip()
        if not en:
            continue
        toks = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", en)]
        if len(toks) < 7:
            continue
        sc = 0.0
        for w in toks:
            if w in kwset:
                sc += 1.0 + min(2.0, freq.get(w, 0) * 0.25)
        sc /= (len(toks) ** 0.5)
        sc += 1.2 * len(title_words & set(toks))
        if i < 8:
            sc += 1.6
        elif i < 25:
            sc += 0.5
        if i >= max(0, n - 5):
            sc += 0.6
        if re.search(r"\d", en):
            sc += 0.4
        if "?" in en:
            sc -= 0.3
        if re.match(r"(?i)(yeah|yes|yep|oh|okay|ok|well|and|but|so|right|no|sure|huh)\b[ ,.!]", en.strip()):
            sc -= 0.8
        cands.append({"i": i, "en": en, "zh": zh, "score": sc})
    if not cands:
        cands = [{"i": i, "en": (ln.get("en") or "").strip(), "zh": (ln.get("zh") or "").strip(), "score": 0.0}
                 for i, ln in enumerate(lines) if (ln.get("en") or "").strip()]
    if not cands:
        return {"tldr": title or "（无字幕）", "points": []}

    # 3) 取 5~7 条得分最高且不重复的，按时间顺序
    picked: list[dict] = []
    seen: list[str] = []
    for c in sorted(cands, key=lambda x: -x["score"]):
        key = re.sub(r"[^a-z0-9]+", " ", c["en"].lower()).strip()
        if not key or any(key[:28] == s[:28] for s in seen):
            continue
        seen.append(key)
        picked.append(c)
        if len(picked) >= 7:
            break
    if len(picked) < 5:
        for c in cands:
            if c not in picked:
                picked.append(c)
            if len(picked) >= 5:
                break
    picked.sort(key=lambda x: x["i"])

    # 4) 没有中文译文时用离线翻译补（只翻选中的几句）
    need = [c for c in picked if not c["zh"]]
    if need and _offline_zh_available(cfg):
        try:
            zhs = translate_offline([c["en"] for c in need], cfg)
            for c, z in zip(need, zhs):
                c["zh"] = _polish_zh(z)
        except Exception:  # noqa: BLE001
            pass
    lead = max(cands, key=lambda x: x["score"])
    lead_txt = lead.get("zh") or (
        translate_offline([lead["en"]], cfg)[0] if _offline_zh_available(cfg) else lead["en"])
    lead_txt = _short(lead_txt, 46)
    kws = "、".join(kw[:4])
    tldr = _short(f"{kws}：{lead_txt}" if kws else lead_txt, 76)

    points: list[str] = []
    for c in picked:
        pt = _short(c.get("zh") or c.get("en") or "", 78)
        if pt and pt not in points:
            points.append(pt)
    return {"tldr": tldr, "points": points}


def generate_summary(ep_dir, cfg: dict | None = None, *, force: bool = False,
                     use_api: bool = True, log=None) -> dict | None:
    """给单集生成 summary.json：有 API Key → 在线总结；无 Key 或失败 → 离线摘录。"""
    ep_dir = Path(ep_dir)
    cfg = cfg or load_config()
    out = ep_dir / SUMMARY_NAME
    if out.is_file() and not force:
        existing = read_summary(ep_dir)
        if existing:
            return existing
    info = _read_json(ep_dir / "info.json", {}) or {}
    lines = _read_json(ep_dir / "subs.json", []) or []
    if not isinstance(lines, list) or not lines:
        return None
    api = cfg.get("api") or {}
    result: dict | None = None
    if use_api and (api.get("api_key") or "").strip():
        try:
            result = _api_summarize(info, lines, api)
            result["source"] = "api"
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"· 在线总结失败，改用离线摘录：{e}")
            result = None
    if result is None:
        result = _offline_summarize(info, lines, cfg)
        result["source"] = "offline"
    data = {
        "tldr": str(result.get("tldr") or "").strip(),
        "points": [str(x).strip() for x in (result.get("points") or []) if str(x).strip()],
        "source": result.get("source", "offline"),
        "generatedAt": int(time.time() * 1000),
    }
    if data["source"] == "api":
        # 记下是哪个厂商 / 模型总结的，界面能显示「AI 总结 · deepseek-flash」
        data["provider"] = str(api.get("provider") or "")
        data["model"] = str(api.get("model") or "")
    if not data["tldr"] and not data["points"]:
        return None
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    bump_lib(str(info.get("id") or ep_dir.name))
    return data


# ============================================================================
# 打包一集
# ============================================================================

def slugify(title: str) -> str:
    t = title.strip().lower()
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "-", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return (t or "episode")[:36]


def _clean_title(stem: str) -> str:
    t = stem.replace("_", " ").replace(".", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:80] or "未命名单集"


def prepare_episode(
    src,
    cfg: dict,
    *,
    subs_path=None,
    title: str | None = None,
    podcast: str = "",
    engine: str | None = None,
    whisper_model: str | None = None,
    bitrate: str | None = None,
    out_dir=None,
    cover=None,
    progress=None,
    log=None,
) -> dict:
    """
    处理一个音频/视频文件，产出单集文件夹。
    cover：可选，封面图路径（不传就找同目录同名图片；都没有就画一张占位封面）。
    progress(stage: str, frac: float)  stage: '准备' | '听写' | '翻译' | '打包' | '总结'
    """
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    ext = src.suffix.lower()
    if ext not in AUDIO_EXT and ext not in VIDEO_EXT:
        raise ValueError(f"不支持的文件类型：{ext}")

    def say(msg):
        if log:
            log(msg)

    def prog(stage, frac):
        if progress:
            progress(stage, frac)

    engine = (engine or cfg.get("translator") or "api").lower()
    whisper_model = whisper_model or cfg.get("whisper_model") or "small.en"
    bitrate = bitrate or cfg.get("bitrate") or "40k"
    title = (title or _clean_title(src.stem)).strip()
    out_root = Path(out_dir) if out_dir else EPISODES_DIR
    out_root.mkdir(parents=True, exist_ok=True)

    prog("准备", 0.02)
    # ---------------- 1. 拿字幕 ----------------
    sents: list[dict] = []
    subs_used = ""

    if subs_path:
        cues = parse_subtitle_file(subs_path)
        sents = sentences_from_cues(cues)
        if sents:
            subs_used = f"外挂字幕 {Path(subs_path).name}"
        else:
            say("· 外部字幕文件里没解析出带时间轴的句子，改用自动听写")

    if not sents:
        # 同名 srt / vtt
        for se in (".srt", ".vtt"):
            cand = src.with_suffix(se)
            if cand.is_file():
                sents = sentences_from_cues(parse_subtitle_file(cand))
                if sents:
                    subs_used = f"同名字幕 {cand.name}"
                    break

    if not sents and ext in VIDEO_EXT:
        for st in probe_subtitle_streams(src):
            if not st["text_based"]:
                continue
            tmp = CACHE_DIR / "tmp_embedded.srt"
            tmp.parent.mkdir(parents=True, exist_ok=True)
            if extract_embedded_subtitle(src, st["index"], tmp):
                sents = sentences_from_cues(parse_subtitle_file(tmp))
                if sents:
                    subs_used = f"视频内嵌字幕（{st['codec']} / {st['language'] or '未标语言'}）"
                    break

    if not sents:
        prog("听写", 0.05)

        def wp(frac):
            prog("听写", 0.05 + 0.50 * frac)

        words, subs_used = transcribe_auto(src, cfg, whisper_model=whisper_model,
                                           progress=wp, log=say)
        sents = group_words_to_sentences(words)

    if not sents:
        raise RuntimeError("没有得到任何字幕句子（音频是静音的吗？）")

    # 规整时间轴
    prev_end = 0
    for i, s in enumerate(sents):
        s["s"] = max(int(s["s"]), prev_end if prev_end and s["s"] < prev_end - 600 else int(s["s"]))
        s["e"] = max(int(s["e"]), s["s"] + 400)
        prev_end = s["e"]

    # ---------------- 2. 翻译 ----------------
    texts = [s["en"] for s in sents]
    if engine == "none":
        zh = ["" for _ in texts]
        say("· 按设置跳过翻译")
    else:
        say(f"· 翻译 {len(texts)} 句（{'在线 API：' + cfg['api'].get('model', '') if engine == 'api' else '本机离线模型'}）…")
        prog("翻译", 0.58)
        zh = translate_lines(texts, cfg, engine=engine,
                             progress=lambda f: prog("翻译", 0.58 + 0.27 * f))
    if len(zh) != len(texts):
        raise RuntimeError("翻译结果条数和原句不一致")

    # ---------------- 3. 编码 + 写文件 ----------------
    prog("打包", 0.87)
    digest = hashlib.md5(f"{src.resolve()}|{time.time_ns()}".encode("utf-8")).hexdigest()[:4]
    eid = f"{slugify(title)}-{digest}"
    ep_dir = out_root / eid
    ep_dir.mkdir(parents=True, exist_ok=True)

    audio_out = ep_dir / "audio.m4a"
    encode_m4a(src, audio_out, bitrate)
    duration_ms = probe_duration_ms(audio_out) or probe_duration_ms(src)
    for s in sents:
        if duration_ms and s["e"] > duration_ms:
            s["e"] = duration_ms

    lines = [{"s": int(s["s"]), "e": int(s["e"]), "en": s["en"], "zh": (zh[i] or "")}
             for i, s in enumerate(sents)]
    (ep_dir / "subs.json").write_text(
        json.dumps(lines, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---------------- 4. 封面 cover.jpg ----------------
    cover_src = Path(cover) if cover and Path(cover).is_file() else find_cover_source(src)
    cover_out = build_cover(ep_dir, cover_src, title=title, podcast=podcast or "")
    if not cover_out:
        cover_src = find_cover_source(src)
        cover_out = build_cover(ep_dir, cover_src, title=title, podcast=podcast or "", force=True)

    info = {
        "id": eid,
        "title": title,
        "podcast": podcast or "",
        "audio": "audio.m4a",
        "durationMs": int(duration_ms),
        "addedAt": int(time.time() * 1000),
        "lineCount": len(lines),
        "lang": "en",
        "source": src.name,
        "subsSource": subs_used,
        "bitrate": bitrate,
    }
    if cover_out:
        info["cover"] = COVER_NAME
    (ep_dir / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    bump_lib(eid)
    prog("打包", 0.94)

    # ---------------- 5. AI 总结 summary.json ----------------
    prog("总结", 0.95)
    summary = None
    try:
        summary = generate_summary(ep_dir, cfg, force=True,
                                   log=lambda m: say(m))
    except Exception as e:  # noqa: BLE001
        say(f"· 总结生成失败（不影响收听）：{e}")
    prog("打包", 1.0)
    info["_dir"] = str(ep_dir)
    info["_sizeMB"] = round(audio_out.stat().st_size / 1048576, 2)
    if summary:
        info["_summary"] = summary
        info["_hasSummary"] = True
    info["_cover"] = str(cover_out) if cover_out else ""
    return info


# ============================================================================
# 视频 / 播客链接下载（yt-dlp：支持 YouTube、B 站、小宇宙等上千个站点）
# ============================================================================

DOWNLOADS_DIR = ROOT / "downloads"
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.I)


def find_urls(text: str) -> list[str]:
    """从一段文字里找出所有 http(s) 链接（去重、去掉尾部标点）。"""
    urls: list[str] = []
    for u in _URL_RE.findall(text or ""):
        u = u.strip().rstrip("，。；、！？）】》」.,;!?)]}")
        if u and u not in urls:
            urls.append(u)
    return urls


def _ytdlp_cmd() -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp"]
    # yt-dlp 默认只启用 deno；本机靠 node 解 YouTube 签名/n 挑战，必须显式启用，
    # 否则只剩故事板格式、报 Requested format is not available
    node = None
    for cand in (r"C:\Program Files\nodejs\node.exe",
                 r"C:\Program Files (x86)\nodejs\node.exe"):
        if os.path.isfile(cand):
            node = cand
            break
    if not node:
        node = shutil.which("node")
    cmd += ["--js-runtimes", f"node:{node}" if node else "node"]
    return cmd


def ytdlp_available() -> bool:
    try:
        cp = run_capture(_ytdlp_cmd() + ["--version"], timeout=25)
        return cp.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _friendly_download_error(tail: str) -> str:
    low = (tail or "").lower()
    if "unsupported url" in low:
        return "这个链接 yt-dlp 不认识（可能不是音视频页面）"
    if "sign in" in low or "login" in low or "cookies" in low or "premium" in low:
        return "这个视频需要登录：可在 pc-tools\\config.json 里填 cookies_browser（比如 chrome）再试"
    if ("timed out" in low or "timeout" in low or "connection" in low or "resolve" in low
            or "network" in low or "proxy" in low or "ssl" in low):
        return "网络连不上（YouTube 在国内需要代理：在 pc-tools\\config.json 里填 proxy，比如 http://127.0.0.1:7890）"
    if "geo" in low or "not available in your country" in low or "region" in low:
        return "这个视频有地区限制"
    lines = [l.strip() for l in (tail or "").splitlines() if l.strip()]
    return (lines[-1] if lines else "yt-dlp 下载失败")[:220]


# ============================================================================
# genyoutube.online 在线解析通道
# yt-dlp 直接下 YouTube 被风控（Sign in to confirm you're not a bot）时自动改走这里：
#   1) 无头 Chrome 打开 https://genyoutube.online/zh-cn2/ ，粘贴链接点解析（过 Cloudflare Turnstile）
#   2) 从结果 HTML 里挑音频格式（m4a-128k）
#   3) POST /mates/en/convert?id=<任务 id>（没就绪就每 4 秒轮询 /mates/en/convert/status）拿临时直链
#   4) 把直链下回来；封面从 i.ytimg.com 取。网站不给字幕 → subs=None，交给 Whisper 听写
# ============================================================================

GENY_BASE = "https://genyoutube.online"
GENY_PAGE = GENY_BASE + "/zh-cn2/"
_GENY_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")
# onclick="download('url','title','id','ext',size,'note','format')"
_GENY_BTN_RE = re.compile(
    r"download\(\s*'((?:[^'\\]|\\.)*)'\s*,\s*'((?:[^'\\]|\\.)*)'\s*,\s*'((?:[^'\\]|\\.)*)'\s*,"
    r"\s*'([^']*)'\s*,\s*(\d+)\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*\)")
_YOUTUBE_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")


def _is_youtube_url(url: str) -> bool:
    low = (url or "").lower()
    return "youtube.com/" in low or "youtu.be/" in low


# yt-dlp 被 YouTube 风控（要登录）的记录：记下来后 3 小时内再粘 YouTube 链接就直接走在线解析，不白等 yt-dlp 失败那 ~20 秒
_YT_BLOCK_FILE = CACHE_DIR / "yt_blocked.json"
_YT_BLOCK_TTL = 3 * 3600


def _ytdlp_blocked_recently() -> bool:
    try:
        j = json.loads(_YT_BLOCK_FILE.read_text(encoding="utf-8"))
        return time.time() - float(j.get("ts") or 0) < _YT_BLOCK_TTL
    except Exception:  # noqa: BLE001
        return False


def _mark_ytdlp_blocked() -> None:
    try:
        _YT_BLOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        _YT_BLOCK_FILE.write_text(json.dumps({"ts": time.time()}), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _clear_ytdlp_blocked() -> None:
    try:
        _YT_BLOCK_FILE.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


def _geny_unescape(s: str) -> str:
    """onclick 里是 JS 单引号字符串（\\' 转义）+ innerHTML 的 HTML 实体。"""
    return html.unescape(s.replace("\\'", "'").replace("\\\\", "\\")).strip()


def _find_browser_exe() -> str | None:
    cands: list[str] = []
    for env, sub in (
        ("PROGRAMFILES", r"Google\Chrome\Application\chrome.exe"),
        ("PROGRAMFILES(X86)", r"Google\Chrome\Application\chrome.exe"),
        ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
        ("PROGRAMFILES(X86)", r"Microsoft\Edge\Application\msedge.exe"),
        ("PROGRAMFILES", r"Microsoft\Edge\Application\msedge.exe"),
        ("LOCALAPPDATA", r"Microsoft\Edge\Application\msedge.exe"),
    ):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, sub))
    for p in cands:
        if os.path.isfile(p):
            return p
    return shutil.which("chrome") or shutil.which("msedge")


def _free_local_port() -> int:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


class _Cdp:
    """极简 Chrome DevTools Protocol 客户端（websocket-client，延迟导入）。"""

    def __init__(self, ws_url: str, timeout: float = 30):
        import websocket  # websocket-client
        self._ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
        self._seq = 0

    def send(self, method: str, **params) -> dict:
        self._seq += 1
        want = self._seq
        self._ws.send(json.dumps({"id": want, "method": method, "params": params}))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == want:
                if "error" in msg:
                    raise RuntimeError(f"{method} 失败：{msg['error']}")
                return msg.get("result") or {}

    def ev(self, expr: str):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(f"页面脚本出错：{str(r['exceptionDetails'])[:160]}")
        return (r.get("result") or {}).get("value")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001
            pass


def _geny_analyze_in_browser(url: str, cfg: dict, log=None) -> str:
    """用无头浏览器把链接粘进 genyoutube 页面并点解析（顺带过 Cloudflare Turnstile），返回结果区 HTML。"""
    exe = _find_browser_exe()
    if not exe:
        raise RuntimeError("电脑上没找到 Chrome / Edge，在线解析需要本机有浏览器")
    try:
        import websocket  # noqa: F401
    except Exception:
        raise RuntimeError("缺 websocket-client 库（在 pc-tools\\.venv 里执行 pip install websocket-client）")

    prof = tempfile.mkdtemp(prefix="earread_geny_prof_")
    port = _free_local_port()
    args = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={prof}",
        "--headless=new",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--disable-background-networking", "--disable-sync", "--disable-gpu",
        "--window-size=1200,900", f"--user-agent={_GENY_UA}", "--lang=zh-CN",
    ]
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        args.append("--proxy-server=" + re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", proxy).rstrip("/"))
    args.append("about:blank")
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    cdp = None
    try:
        ws_url = ""
        t0 = time.time()
        while time.time() - t0 < 25 and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1.5) as r:
                    pages = json.loads(r.read().decode("utf-8", "replace"))
                for t in pages:
                    if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                        ws_url = t["webSocketDebuggerUrl"]
                        break
                if ws_url:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.3)
        if not ws_url:
            raise RuntimeError("无头浏览器没启动起来")
        cdp = _Cdp(ws_url)
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Page.navigate", url=GENY_PAGE)

        # 等页面 + 输入框就绪
        ok = False
        t0 = time.time()
        while time.time() - t0 < 45:
            try:
                if cdp.ev("document.readyState") == "complete" and cdp.ev("!!document.getElementById('video-url-input')"):
                    ok = True
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
        if not ok:
            raise RuntimeError("下载网站 genyoutube.online 一直没打开（网络或代理问题？）")

        # 等 Turnstile 脚本就绪，再粘贴 + 点解析
        t0 = time.time()
        while time.time() - t0 < 15:
            try:
                if cdp.ev("typeof turnstile !== 'undefined'"):
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
        cdp.ev(
            "(()=>{const i=document.getElementById('video-url-input');"
            f"i.value={json.dumps(url)};"
            "i.dispatchEvent(new Event('input',{bubbles:true}));"
            "document.getElementById('analyze-submit').click();return 1;})()")

        last = ""
        t0 = time.time()
        while time.time() - t0 < 150:
            time.sleep(1.5)
            try:
                cur = cdp.ev("document.getElementById('result').innerHTML || ''") or ""
            except Exception:  # noqa: BLE001
                cur = last
            if cur:
                last = cur
            if "download(" in last and "video_title" in last:
                break
            if last and ("验证失败" in last or "alert-danger" in last):
                break
        if "download(" in last and "video_title" in last:
            return last
        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", last)).strip()
        raise RuntimeError(plain[:160] if plain else "在线解析超时了（Cloudflare 人机验证没过去）")
    finally:
        if cdp is not None:
            cdp.close()
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
        shutil.rmtree(prof, ignore_errors=True)


def _parse_geny_result(page_html: str, src_url: str) -> dict:
    """把 analyze 结果 HTML 拆成 {items:[下载条目], title, duration(秒), vid}。"""
    items: list[dict] = []
    for m in _GENY_BTN_RE.finditer(page_html or ""):
        items.append({
            "url": _geny_unescape(m.group(1)),
            "title": _geny_unescape(m.group(2)),
            "id": _geny_unescape(m.group(3)),
            "ext": (m.group(4) or "").strip().lower(),
            "size": int(m.group(5) or 0),
            "note": _geny_unescape(m.group(6)),
            "format": _geny_unescape(m.group(7)),
        })
    if not items:
        raise RuntimeError("解析结果里没找到下载按钮")
    tm = re.search(r'id="video_title"[^>]*>(.*?)</span>', page_html, re.S)
    title = _geny_unescape(re.sub(r"<[^>]+>", "", tm.group(1))) if tm else ""
    title = title or items[0]["title"] or "未命名播客"
    dm = re.search(r"(?:时长|Duration)[^\d]{0,6}(\d{1,2}:\d{2}(?::\d{2})?)", page_html)
    duration = 0.0
    if dm:
        secs = 0
        for part in dm.group(1).split(":"):
            secs = secs * 60 + int(part)
        duration = float(secs)
    vid = ""
    for it in items:
        mm = _YOUTUBE_ID_RE.search(it["url"]) or _YOUTUBE_ID_RE.search(src_url or "")
        if mm:
            vid = mm.group(1)
            break
    if not vid:
        mm = _YOUTUBE_ID_RE.search(src_url or "")
        vid = mm.group(1) if mm else hashlib.sha1((src_url or "").encode("utf-8")).hexdigest()[:10]
    return {"items": items, "title": title, "duration": duration, "vid": vid}


def _geny_openers(cfg: dict) -> list:
    """按 [配置的代理, 直连] 顺序给出 urlopen 器，哪个通走哪个。"""
    hdrs = [("User-Agent", _GENY_UA), ("Accept-Language", "zh-CN,zh;q=0.9"),
            ("Accept", "application/json, text/javascript, */*; q=0.01")]
    ops = []
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        o = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        o.addheaders = list(hdrs)
        ops.append(o)
    o = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    o.addheaders = list(hdrs)
    ops.append(o)
    return ops


def _geny_post(cfg: dict, path: str, form: dict | None, timeout: float = 60) -> dict:
    data = urllib.parse.urlencode(form or {}).encode("utf-8")
    headers = {"X-Requested-With": "XMLHttpRequest", "Referer": GENY_PAGE, "Origin": GENY_BASE,
               "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
    last_err: Exception | None = None
    for op in _geny_openers(cfg):
        try:
            req = urllib.request.Request(GENY_BASE + path, data=data, headers=headers, method="POST")
            with op.open(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
            try:
                j = json.loads(raw)
            except Exception:
                plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).strip()
                raise RuntimeError("网站返回了看不懂的内容：" + plain[:100])
            if isinstance(j, dict):
                return j
            raise RuntimeError("网站返回了看不懂的内容")
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError(f"连不上在线解析站：{last_err}")


def _geny_convert(cfg: dict, item: dict, timeout: float = 420) -> str:
    """POST convert（没就绪就轮询 status）拿到临时直链 downloadUrlX。"""
    form = {"platform": "youtube", "url": item["url"], "title": item["title"], "id": item["id"],
            "ext": item["ext"], "note": item["note"], "format": item["format"]}
    q = "?id=" + urllib.parse.quote(item["id"], safe="")
    path = "/mates/en/convert" + q
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = _geny_post(cfg, path, form)
        st = str(j.get("status") or "")
        if st == "success" and j.get("downloadUrlX"):
            return str(j["downloadUrlX"])
        if st in ("processing", "convert_ready", "preparing"):
            path = "/mates/en/convert/status" + q
            time.sleep(4.0)
            continue
        if st == "busy":
            raise RuntimeError("下载网站正忙，稍后再试")
        raise RuntimeError(f"下载网站转换失败：{st or '未知状态'}")
    raise RuntimeError("下载网站转换超时")


def _geny_probe_ranges(op, url: str, timeout: float = 30,
                       referer: str | None = GENY_PAGE) -> tuple[int, bool]:
    """探一下直链的总大小 & 支不支持 Range（206）。返回 (total, ranges_ok)。"""
    h = {"User-Agent": _GENY_UA, "Range": "bytes=0-0"}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(url, headers=h)
    with op.open(req, timeout=timeout) as r:
        cr = r.headers.get("Content-Range") or ""
        m = re.search(r"/(\d+)\s*$", cr)
        total = int(m.group(1)) if m else int(r.headers.get("Content-Length") or 0)
        ok = r.status == 206 and total > 0
        try:
            r.read()
        except Exception:  # noqa: BLE001
            pass
    return total, ok


def _geny_single_get(op, url: str, tmp: Path, expected: int, progress=None,
                     timeout: float = 60, referer: str | None = GENY_PAGE) -> None:
    """单线程整文件下载。"""
    h = {"User-Agent": _GENY_UA}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(url, headers=h)
    with op.open(req, timeout=timeout) as r, open(tmp, "wb") as f:
        if "text/html" in (r.headers.get("Content-Type") or "").lower():
            raise RuntimeError("下载站返回的是网页而不是文件（直链可能过期了）")
        total = int(r.headers.get("Content-Length") or 0) or expected or 0
        got = 0
        last_frac = -1.0
        while True:
            chunk = r.read(128 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress and total > 0:
                frac = min(0.999, got / total)
                if frac - last_frac >= 0.01:
                    last_frac = frac
                    progress(frac)


def _geny_parallel_get(op, url: str, tmp: Path, total: int, progress=None,
                       workers: int = 12, chunk_size: int = 2 * 1024 * 1024,
                       referer: str | None = GENY_PAGE) -> None:
    """按 Range 分块多线程下载（实测单线程 ~0.2 MB/s、16 并发能到 ~1.5 MB/s）。
    先把 tmp 预分配成 total 大小，每个任务 seek 到自己的偏移写，断块自动重试。
    referer 传 None 就不带 Referer（googlevideo 直链不需要）。"""
    chunks = [(i, min(i + chunk_size, total)) for i in range(0, total, chunk_size)]
    with open(tmp, "wb") as f:
        f.truncate(total)
    lock = threading.Lock()
    state = {"done": 0, "last_frac": -1.0}

    def fetch(start: int, end: int) -> None:
        last: Exception | None = None
        for attempt in range(5):
            wrote = 0
            try:
                pos = start
                while pos < end:
                    h = {"User-Agent": _GENY_UA, "Range": f"bytes={pos}-{end - 1}"}
                    if referer:
                        h["Referer"] = referer
                    req = urllib.request.Request(url, headers=h)
                    with op.open(req, timeout=45) as r:
                        if r.status != 206:
                            raise RuntimeError(f"分块请求返回 {r.status}")
                        with open(tmp, "r+b", buffering=0) as f:
                            f.seek(pos)
                            while pos < end:
                                buf = r.read(min(64 * 1024, end - pos))
                                if not buf:
                                    break
                                f.write(buf)
                                pos += len(buf)
                                wrote += len(buf)
                                with lock:
                                    state["done"] += len(buf)
                                    frac = min(0.999, state["done"] / total)
                                    if frac - state["last_frac"] >= 0.01:
                                        state["last_frac"] = frac
                                        if progress:
                                            progress(frac)
                    if pos < end:
                        raise RuntimeError("分块提前断了")
                return
            except Exception as e:  # noqa: BLE001
                last = e
                if wrote:      # 这一块重试要重下，把多算的进度扣回去，免得进度条提前跑到 100%
                    with lock:
                        state["done"] = max(0, state["done"] - wrote)
                        state["last_frac"] = min(state["last_frac"], state["done"] / total)
                time.sleep(0.5 + attempt)
        raise RuntimeError(f"分块 {start}-{end} 下载失败：{last}")

    errors: list[Exception] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(fetch, a, b) for a, b in chunks]
        for fu in futs:
            try:
                fu.result()
            except Exception as e:  # noqa: BLE001
                errors.append(e)
    if errors:
        raise errors[0]


def _geny_fetch_file(url: str, dst: Path, cfg: dict, expected: int = 0, progress=None,
                     timeout: float = 60) -> None:
    """把直链下载到 dst：支持 Range 就多线程分块下，否则/失败后退回单线程整文件下。"""
    last_err: Exception | None = None
    tmp = dst.with_suffix(dst.suffix + ".part")
    workers = int(cfg.get("genyoutube_threads") or 12)
    for op in _geny_openers(cfg):
        try:
            total, ranges_ok = _geny_probe_ranges(op, url)
            if ranges_ok and total >= 4 * 1024 * 1024:
                _geny_parallel_get(op, url, tmp, total, progress=progress, workers=workers)
            else:
                _geny_single_get(op, url, tmp, expected, progress=progress, timeout=timeout)
            if tmp.stat().st_size < 1024:
                raise RuntimeError("下载到的文件是空的")
            tmp.replace(dst)
            if progress:
                progress(1.0)
            return
        except Exception as e:  # noqa: BLE001
            last_err = e
            try:
                tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
    raise RuntimeError(f"文件下载失败：{last_err}")


def _genyoutube_download(url: str, work: Path, cfg: dict, progress=None, log=None) -> dict:
    """走 genyoutube.online 在线解析下载 YouTube 音频。返回结构和 download_link() 一致。"""
    def say(m: str):
        if log:
            log(m)

    def prog(f: float):
        if progress:
            progress(f)

    prog(0.0)
    say("· 走 genyoutube.online 在线解析（无头浏览器过人机验证，约 15 秒）…")
    page_html = _geny_analyze_in_browser(url, cfg, log=log)
    meta = _parse_geny_result(page_html, url)
    items: list[dict] = meta["items"]
    title = meta["title"]
    vid = meta["vid"]

    audios = [it for it in items if it["ext"] in ("mp3", "m4a")]
    videos = [it for it in items if it["ext"] == "mp4"]
    pick = next((it for it in audios if "128" in it["note"]), audios[0] if audios else None)
    if pick is None:
        if not videos:
            raise RuntimeError("解析站没给出能下载的音频或视频格式")
        pick = min(videos, key=lambda it: it["size"])
        say(f"· 这个视频解析站只给了视频格式，取最小的 {pick['note']}")
    else:
        say(f"· 在线解析到了：{title}（音频 {pick['note']}，约 {pick['size'] / 1048576:.1f} MB）")

    # 清掉 yt-dlp 失败时可能留下的半截文件
    for p in list(work.iterdir()):
        try:
            if p.is_file():
                p.unlink()
            else:
                shutil.rmtree(p, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    prog(0.03)
    direct = _geny_convert(cfg, pick)
    say("· 拿到直链，开始下载…")
    prog(0.08)
    out_ext = "m4a" if pick["ext"] in ("mp3", "m4a") else "mp4"
    out = work / f"{vid}.{out_ext}"
    _geny_fetch_file(direct, out, cfg, expected=pick["size"],
                     progress=lambda f: prog(0.08 + 0.87 * f))

    # 封面：i.ytimg.com（被墙就走配置的代理；都拿不到就让流水线画占位封面）
    cover: Path | None = None
    for name in ("maxresdefault.jpg", "hqdefault.jpg", "0.jpg"):
        for op in _geny_openers(cfg):
            try:
                req = urllib.request.Request(f"https://i.ytimg.com/vi/{vid}/{name}",
                                             headers={"User-Agent": _GENY_UA})
                with op.open(req, timeout=15) as r:
                    data = r.read()
                if len(data) > 1000:
                    cp = work / f"{vid}.jpg"
                    cp.write_bytes(data)
                    cover = cp
                    break
            except Exception:  # noqa: BLE001
                continue
        if cover is not None:
            break

    if progress:
        progress(1.0)
    if log:
        log(f"· 已下载（在线解析）：{title}")
    return {"dir": str(work), "audio": str(out), "subs": None,
            "cover": str(cover) if cover else None,
            "title": title, "uploader": "", "id": vid,
            "duration": float(meta.get("duration") or 0.0), "url": url}


# ============================================================================
# YouTube 快速通道
# 2026-12-31 实测：YouTube 对这个代理出口 IP 弹「Sign in to confirm you're not a bot」，
# 常规 yt-dlp 全挂。两条路：
#   ① 登录通道：借 Chrome 的 YouTube 登录 cookies 解析（音质好、最稳）。
#      Chrome 136+ 不允许在默认配置目录开调试端口、151+ 的 cookies 又被 app-bound
#      加密绑死在原配置上（复制出来会被清空），所以不走日常 Chrome，而是用耳读专用
#      配置目录 yt_chrome_profile：用户点「打开登录窗口」在那个 Chrome 窗口里登录一次
#      YouTube，之后无头 Chrome 用同一配置目录经 CDP 读出 cookies，存
#      yt_cookies_auto.txt（24 小时内有效，不用再开登录窗口）。
#   ② 免登录通道：web_embedded 客户端解析（有时也给格式 18 直链）。
# 拿到 https 直链后都用 16 路 Range 分块下载（单连接走代理 ~0.2 MB/s，
# 16 路实测 ~1.5 MB/s，快 7 倍左右）。
# 注：genyoutube.online 2026-12 末改版成 YTGet，还加了 Cloudflare Turnstile，
#     自动解析过不了验证（旧代码留着没删，但 download_link 不再走它）。
# ============================================================================

_YOUTUBE_EMBED_THREADS = 16
_YOUTUBE_EMBED_CHUNK = 2 * 1024 * 1024
_YT_AUTO_COOKIES = HERE / "yt_cookies_auto.txt"
_YT_PROFILE_DIR = HERE / "yt_chrome_profile"   # 耳读专用 Chrome 登录配置（和日常 Chrome 互不影响）
_YT_COOKIE_MAX_AGE = 24 * 3600


class _CookieInvalid(RuntimeError):
    """YouTube 明确说这份 cookies 已经失效（被浏览器轮换了）。"""


def _find_chrome_exe() -> str | None:
    for cand in (os.environ.get("PROGRAMFILES", "") + r"\Google\Chrome\Application\chrome.exe",
                 os.environ.get("PROGRAMFILES(X86)", "") + r"\Google\Chrome\Application\chrome.exe",
                 os.environ.get("LOCALAPPDATA", "") + r"\Google\Chrome\Application\chrome.exe"):
        if os.path.isfile(cand):
            return cand
    return shutil.which("chrome")


def _chrome_user_data_dir(cfg: dict) -> str:
    p = (cfg.get("chrome_user_data") or "").strip()
    if p:
        return os.path.expandvars(os.path.expanduser(p))
    return str(_YT_PROFILE_DIR)


def open_youtube_login(cfg: dict | None = None) -> str:
    """打开耳读专用配置的 Chrome 窗口，让用户登录一次 YouTube（之后自动记住，不用再登）。"""
    cfg = cfg or load_config()
    exe = _find_chrome_exe()
    if not exe:
        raise RuntimeError("电脑上没找到 Google Chrome")
    prof = _chrome_user_data_dir(cfg)
    os.makedirs(prof, exist_ok=True)
    args = [exe, f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
            "--window-size=1100,820", "https://www.youtube.com/"]
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"打不开 Chrome：{e}")
    return prof


def _profile_is_open(prof: str) -> bool:
    """Chrome 正在用这个配置目录时 lockfile 被独占；用来快速判断登录窗口是否还开着。"""
    lock = os.path.join(prof, "lockfile")
    if not os.path.isfile(lock):
        return False
    try:
        f = open(lock, "r+b")
        f.close()
        return False
    except Exception:  # noqa: BLE001
        return True


def _export_chrome_youtube_cookies(dest: Path, cfg: dict, timeout: float = 25.0) -> int:
    """用无头 Chrome 打开耳读专用的 Chrome 配置目录（非默认路径，Chrome 136+ 才允许开调试端口；
    配置也是 Chrome 自己建的，app-bound 加密能正常解开），经 CDP 读出 YouTube / Google
    的登录 cookies，写成 yt-dlp 用的 Netscape 文件。"""
    if os.name != "nt":
        raise RuntimeError("只有 Windows 的 Chrome 支持自动读登录")
    exe = _find_chrome_exe()
    if not exe:
        raise RuntimeError("电脑上没找到 Google Chrome")
    user_data = _chrome_user_data_dir(cfg)
    if not os.path.isdir(user_data):
        raise RuntimeError("还没在登录窗口里登录过 YouTube")
    if _profile_is_open(user_data):
        raise RuntimeError("登录窗口还开着：先把它关掉再试")
    port = _free_local_port()
    args = [exe, f"--user-data-dir={user_data}", f"--remote-debugging-port={port}",
            "--remote-allow-origins=*", "--headless=new", "--no-first-run",
            "--no-default-browser-check", "--disable-gpu", "--disable-extensions",
            "--window-size=400,300", "about:blank"]
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, creationflags=flags)
    cdp = None
    try:
        ws_url = ""
        t0 = time.time()
        while time.time() - t0 < 15 and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
                    j = json.loads(r.read().decode("utf-8", "replace"))
                ws_url = j.get("webSocketDebuggerUrl") or ""
                if ws_url:
                    break
            except Exception:  # noqa: BLE001
                time.sleep(0.25)
        if not ws_url:
            raise RuntimeError("无头 Chrome 没启动起来（登录窗口还开着？先把它关掉）")
        cdp = _Cdp(ws_url, timeout=timeout)
        res = cdp.send("Storage.getCookies")
        cookies = res.get("cookies") or []
        try:
            cdp.send("Browser.close")
        except Exception:  # noqa: BLE001
            pass
    finally:
        if cdp is not None:
            cdp.close()
        try:
            proc.wait(timeout=4)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    yt = [c for c in cookies if (c.get("domain") or "").lstrip(".").endswith("youtube.com")]
    if not yt:
        raise RuntimeError("登录窗口里还没登录 YouTube（先点「打开登录窗口」登录一次）")
    keep_google = {"SID", "HSID", "SSID", "APISID", "SAPISID", "OSID", "LSID",
                   "__Secure-1PSID", "__Secure-3PSID", "__Secure-1PAPISID", "__Secure-3PAPISID",
                   "__Secure-OSID", "__Secure-1PSIDTS", "__Secure-3PSIDTS",
                   "__Secure-1PSIDCC", "__Secure-3PSIDCC", "SIDCC", "LOGIN_INFO"}
    rows = list(yt)
    for c in cookies:
        dom = (c.get("domain") or "").lstrip(".")
        if dom in ("google.com", "accounts.google.com", "www.google.com") and c.get("name") in keep_google:
            rows.append(c)
    lines = ["# Netscape HTTP Cookie File", "# exported by EarRead from Chrome", ""]
    for c in rows:
        dom = c.get("domain") or ""
        name = c.get("name") or ""
        if not name:
            continue
        exp = c.get("expires")
        try:
            exp_i = int(exp) if exp and float(exp) > 0 else 0
        except (TypeError, ValueError):
            exp_i = 0
        val = str(c.get("value") or "").replace("\t", " ").replace("\n", " ")
        lines.append("\t".join([dom, "TRUE" if dom.startswith(".") else "FALSE",
                                c.get("path") or "/", "TRUE" if c.get("secure") else "FALSE",
                                str(exp_i), name, val]))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(dest)
    return len(rows)


def _youtube_cookie_file(cfg: dict, refresh: bool = False) -> Path | None:
    """找一份能用的 YouTube 登录 cookies：优先自动导出的，其次用户在 config 里填的
    cookies_file。过期（>24h）或 refresh=True 时，自动从耳读专用 Chrome 配置里重导一份。"""
    cands: list[Path] = []
    cf = (cfg.get("cookies_file") or "").strip()
    for p in (_YT_AUTO_COOKIES, Path(cf) if cf else None):
        try:
            if p and p.is_file() and p.stat().st_size > 64:
                cands.append(p)
        except Exception:  # noqa: BLE001
            pass
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if not refresh:
        for p in cands:
            if time.time() - p.stat().st_mtime < _YT_COOKIE_MAX_AGE:
                return p
    _export_chrome_youtube_cookies(_YT_AUTO_COOKIES, cfg)
    return _YT_AUTO_COOKIES


def _yt_int(v, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _ytdlp_youtube_resolve(url: str, cfg: dict, cookies_file: Path, timeout: float = 180.0) -> dict:
    """带登录 cookies 让 yt-dlp 自己挑一个 https 直链格式（避开 HLS），只打印元数据+直链，不下载。
    先挑纯音频（m4a 优先）；用户账号拿不到纯音频直链时退一步挑带音轨的合成 https 格式。"""
    # yt-dlp 退出时会把 cookie 回写（删掉它认为失效的项，还会刷新文件 mtime），
    # 不能让它直接动原文件（否则 24 小时的过期判断就失效了）——用临时副本
    fd, tmp_ck = tempfile.mkstemp(prefix="earread_ytck_", suffix=".txt")
    os.close(fd)
    selectors = [
        "bestaudio[protocol=https]/bestaudio[protocol=http]/best[protocol=https]",
        "best[protocol=https]/best",
    ]
    cp = None
    try:
        shutil.copyfile(cookies_file, tmp_ck)
        proxy = (cfg.get("proxy") or "").strip()
        for sel in selectors:
            cmd = _ytdlp_cmd() + [
                "--no-playlist", "--socket-timeout", "20", "--no-warnings",
                "--extractor-args", "youtube:player_client=default,web;skip=hls",
                "--cookies", tmp_ck,
                "-f", sel,
                "--print", "before_dl:@@YT_ID@@%(id)s",
                "--print", "before_dl:@@YT_TITLE@@%(title)s",
                "--print", "before_dl:@@YT_UP@@%(uploader,channel,creator,uploader_id)s",
                "--print", "before_dl:@@YT_DUR@@%(duration)s",
                "--print", "before_dl:@@YT_EXT@@%(ext)s",
                "--print", "before_dl:@@YT_FMT@@%(format_id)s",
                "--print", "before_dl:@@YT_SIZE@@%(filesize)s",
                "--print", "before_dl:@@YT_SIZE2@@%(filesize_approx)s",
                "--print", "before_dl:@@YT_THUMB@@%(thumbnail)s",
                "--print", "before_dl:@@YT_URL@@%(url)s",
                url,
            ]
            if proxy:
                cmd += ["--proxy", proxy]
            try:
                cp = run_capture(cmd, timeout=timeout)
            except subprocess.TimeoutExpired:
                raise RuntimeError("解析 YouTube 超时了（代理太慢或 YouTube 限流）")
            if cp.returncode == 0:
                break
            low = ((cp.stderr or "") + (cp.stdout or "")).lower()
            if "requested format is not available" in low:
                continue      # 换下一个格式选择器再试
            break
    finally:
        try:
            os.remove(tmp_ck)
        except OSError:
            pass
    out = cp.stdout or ""
    err = cp.stderr or ""
    if cp.returncode != 0:
        tail = (err or out)[-500:]
        low = tail.lower()
        if ("cookies are no longer valid" in low or "sign in to confirm" in low
                or "login_required" in low or "please sign in" in low):
            raise _CookieInvalid("YouTube 登录 cookies 失效了")
        raise RuntimeError(_friendly_download_error(tail))
    meta: dict = {"size": 0, "size2": 0, "fmt": "", "ext": "m4a", "thumb": ""}
    names = {"@@YT_ID@@": "id", "@@YT_TITLE@@": "title", "@@YT_UP@@": "uploader",
             "@@YT_DUR@@": "duration", "@@YT_EXT@@": "ext", "@@YT_FMT@@": "fmt",
             "@@YT_SIZE@@": "size", "@@YT_SIZE2@@": "size2", "@@YT_THUMB@@": "thumb",
             "@@YT_URL@@": "url"}
    for line in out.splitlines():
        for mark, key in names.items():
            if line.startswith(mark):
                meta[key] = line[len(mark):].strip()
                break
    if not meta.get("url"):
        raise RuntimeError("yt-dlp 没给出可下载的直链")
    meta["size"] = _yt_int(meta.get("size"), 0)
    meta["size2"] = _yt_int(meta.get("size2"), 0)
    if (meta.get("uploader") or "").upper() == "NA":
        meta["uploader"] = ""
    return meta


def _youtube_direct_download(meta: dict, url: str, work: Path, cfg: dict,
                             progress=None, log=None) -> dict:
    """按 _ytdlp_youtube_resolve / 内嵌通道拿到的直链，多线程 Range 分块下载。返回结构同 download_link()。"""
    def say(m: str):
        if log:
            log(m)

    def prog(f: float):
        if progress:
            progress(f)

    prog(0.06)
    vid = str(meta.get("id") or "").strip()
    if not vid:
        mm = _YOUTUBE_ID_RE.search(url or "")
        vid = mm.group(1) if mm else hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:10]
    title = (meta.get("title") or "").strip() or "未命名播客"
    uploader = (meta.get("uploader") or "").strip()
    try:
        duration = float(meta.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    total = _yt_int(meta.get("size"), 0) or _yt_int(meta.get("size2"), 0)
    ext = (meta.get("ext") or "m4a").lower()
    out_ext = "m4a" if ext in ("m4a", "mp3") else ext
    out = work / f"{vid}.{out_ext}"
    workers = max(1, int(cfg.get("yt_threads") or _YOUTUBE_EMBED_THREADS))
    say(f"· 解析到了：{title}（{meta.get('fmt') or ext} · 约 {total / 1048576:.0f} MB，{workers} 路并发下载）")

    for p in list(work.iterdir()):
        try:
            if p.is_file():
                p.unlink()
            else:
                shutil.rmtree(p, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    tmp = out.with_suffix(out.suffix + ".part")
    direct = str(meta["url"])
    last_err: Exception | None = None
    for op in _geny_openers(cfg):
        try:
            t_total, ranges_ok = _geny_probe_ranges(op, direct, timeout=25, referer="https://www.youtube.com/")
            if total <= 0:
                total = t_total
            if ranges_ok and t_total >= 4 * 1024 * 1024:
                _geny_parallel_get(op, direct, tmp, t_total, referer="https://www.youtube.com/",
                                   progress=lambda f: prog(0.08 + 0.80 * f),
                                   workers=workers, chunk_size=_YOUTUBE_EMBED_CHUNK)
            else:
                _geny_single_get(op, direct, tmp, total or t_total,
                                 progress=lambda f: prog(0.08 + 0.80 * f), timeout=120,
                                 referer="https://www.youtube.com/")
            if tmp.stat().st_size < 1024:
                raise RuntimeError("下载到的文件是空的")
            tmp.replace(out)
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            try:
                tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
    else:
        raise RuntimeError(f"直链下载失败：{last_err}")

    cover = _fetch_cover_youtube(vid, work, cfg, str(meta.get("thumb") or ""))
    prog(1.0)
    if log:
        log(f"· 已下载：{title}（{uploader or '未知作者'}）")
    return {"dir": str(work), "audio": str(out), "subs": None,
            "cover": str(cover) if cover else None,
            "title": title, "uploader": uploader, "id": vid,
            "duration": duration, "url": url}


def _youtube_resolve_embedded(url: str, cfg: dict, timeout: float = 180.0) -> dict:
    """yt-dlp -J（web_embedded 客户端，跳过 HLS 省时间）→ 视频元数据 + 格式直链。"""
    cmd = _ytdlp_cmd() + [
        "--no-playlist", "--socket-timeout", "20",
        "--extractor-args", "youtube:player_client=web_embedded;skip=hls",
        "-J", url,
    ]
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        cmd += ["--proxy", proxy]
    cp = run_capture(cmd, timeout=timeout)
    if cp.returncode != 0:
        tail = (cp.stderr or cp.stdout or "")[-400:]
        raise RuntimeError(_friendly_download_error(tail))
    try:
        return json.loads(cp.stdout)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"yt-dlp 返回的内容看不懂：{e}")


def _pick_youtube_embedded_format(info: dict) -> dict:
    """挑一个「带声音、体积最小」的 https 直链格式（只为了拿音轨，画质无所谓）。"""
    best = None
    for f in info.get("formats") or []:
        if (f.get("acodec") or "none") == "none":
            continue
        if not f.get("url"):
            continue
        if "m3u8" in (f.get("protocol") or "").lower():
            continue          # HLS 分片实测并发下载也只有 ~0.3 MB/s，不如直链分块
        size = f.get("filesize") or f.get("filesize_approx") or 0
        if not size:
            size = 1 << 60
        if best is None or size < best[0]:
            best = (size, f)
    if best is None:
        raise RuntimeError("YouTube 没返回带音轨的可下载格式")
    return best[1]


def _fetch_cover_youtube(vid: str, work: Path, cfg: dict, thumb_url: str = "") -> Path | None:
    """封面：先用 yt-dlp 给的缩略图地址，取不到再试 i.ytimg.com 常规三张。"""
    dest = work / f"{vid}.jpg"
    urls = [thumb_url] if thumb_url else []
    urls += [f"https://i.ytimg.com/vi/{vid}/{n}" for n in ("hqdefault.jpg", "maxresdefault.jpg", "0.jpg")]
    for u in urls:
        for op in _geny_openers(cfg):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": _GENY_UA})
                with op.open(req, timeout=15) as r:
                    data = r.read()
                if len(data) > 1000:
                    dest.write_bytes(data)
                    return dest
            except Exception:  # noqa: BLE001
                continue
    return None


def _youtube_embedded_download(url: str, work: Path, cfg: dict, progress=None, log=None) -> dict:
    """YouTube 快速通道：yt-dlp web_embedded 解析 → 直链多线程 Range 分块下载。返回结构同 download_link()。"""
    def say(m: str):
        if log:
            log(m)

    def prog(f: float):
        if progress:
            progress(f)

    prog(0.0)
    say("· YouTube 走内嵌客户端解析（不用登录，约 20~30 秒）…")
    try:
        info = _youtube_resolve_embedded(url, cfg)
    except subprocess.TimeoutExpired:
        raise RuntimeError("解析 YouTube 超时了（代理太慢或 YouTube 限流）")
    fmt = _pick_youtube_embedded_format(info)
    vid = str(info.get("id") or "").strip()
    if not vid:
        mm = _YOUTUBE_ID_RE.search(url or "")
        vid = mm.group(1) if mm else hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:10]
    title = (info.get("title") or "").strip() or "未命名播客"
    uploader = (info.get("uploader") or info.get("channel") or "").strip()
    try:
        duration = float(info.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    total = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
    ext = (fmt.get("ext") or "mp4").lower()
    out_ext = "m4a" if ext in ("m4a", "mp3") else ext
    out = work / f"{vid}.{out_ext}"
    say(f"· 解析到了：{title}（{fmt.get('format_id')} · 约 {total / 1048576:.0f} MB，{cfg.get('yt_threads') or _YOUTUBE_EMBED_THREADS} 路并发下载）")
    prog(0.06)

    # 清掉上一次失败留下的半截文件
    for p in list(work.iterdir()):
        try:
            if p.is_file():
                p.unlink()
            else:
                shutil.rmtree(p, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    tmp = out.with_suffix(out.suffix + ".part")
    workers = max(1, int(cfg.get("yt_threads") or _YOUTUBE_EMBED_THREADS))
    direct = fmt["url"]
    last_err: Exception | None = None
    for op in _geny_openers(cfg):
        try:
            t_total, ranges_ok = _geny_probe_ranges(op, direct, timeout=25, referer=None)
            if total <= 0:
                total = t_total
            if ranges_ok and t_total >= 4 * 1024 * 1024:
                _geny_parallel_get(op, direct, tmp, t_total, referer=None,
                                   progress=lambda f: prog(0.08 + 0.80 * f),
                                   workers=workers, chunk_size=_YOUTUBE_EMBED_CHUNK)
            else:
                _geny_single_get(op, direct, tmp, total or t_total, referer=None,
                                 progress=lambda f: prog(0.08 + 0.80 * f), timeout=120)
            if tmp.stat().st_size < 1024:
                raise RuntimeError("下载到的文件是空的")
            tmp.replace(out)
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            try:
                tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
    else:
        raise RuntimeError(f"直链下载失败：{last_err}")

    thumb = ""
    for th in (info.get("thumbnails") or [])[::-1]:
        if th.get("url"):
            thumb = th["url"]
            break
    if not thumb:
        thumb = str(info.get("thumbnail") or "")
    cover = _fetch_cover_youtube(vid, work, cfg, thumb)
    prog(1.0)
    if log:
        log(f"· 已下载：{title}（{uploader or '未知作者'}）")
    return {"dir": str(work), "audio": str(out), "subs": None,
            "cover": str(cover) if cover else None,
            "title": title, "uploader": uploader, "id": vid,
            "duration": duration, "url": url}


def download_link(url: str, out_root=None, cfg: dict | None = None, progress=None, log=None) -> dict:
    """
    用 yt-dlp 把视频/播客链接下到电脑（只取需要的东西，不整段下视频画面）：
      - 只下最佳音频流（bestaudio，m4a 优先），省流量省时间
      - 尝试拿原字幕 / 自动字幕（只认英文的，转成 srt 给流水线直接生成英文字幕）
      - 写 info.json 记录标题、UP 主、时长
    progress(0..1) 下载进度回调。
    返回 {"dir","audio","subs"(可能为 None),"cover"(封面图路径，可能为 None),"title","uploader","id","duration","url"}
    """
    cfg = cfg or load_config()
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("不是有效的链接")
    out_root = Path(out_root) if out_root else DOWNLOADS_DIR
    out_root.mkdir(parents=True, exist_ok=True)
    safe_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    work = out_root / f"link-{safe_id}"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    # YouTube：登录 cookies 通道 → 免登录内嵌通道（拿到 https 直链后 16 路 Range 分块下）
    fast_err = ""
    if _is_youtube_url(url):
        login_err = ""
        if log:
            log("· 这是 YouTube 链接：先试登录通道（用耳读专用 Chrome 配置里的 YouTube 登录）…")
        for attempt in (0, 1):
            try:
                ck = _youtube_cookie_file(cfg, refresh=(attempt == 1))
            except Exception as e:  # noqa: BLE001
                login_err = str(e)
                break
            if not ck:
                login_err = "没有可用的 YouTube 登录 cookies"
                break
            try:
                meta = _ytdlp_youtube_resolve(url, cfg, ck)
                if log:
                    log(f"· YouTube 登录通道解析成功：{meta.get('title') or ''}")
                return _youtube_direct_download(meta, url, work, cfg, progress=progress, log=log)
            except _CookieInvalid as e:
                login_err = str(e)
                if log:
                    log(f"· YouTube 登录 cookies 失效（{login_err}）")
                if attempt == 0:
                    if log:
                        log("· 重新从登录配置导出一份 cookies 再试…")
                    continue
                break
            except Exception as e:  # noqa: BLE001
                login_err = str(e)
                if log:
                    log(f"· YouTube 登录通道没成功（{login_err[:80]}），改用免登录内嵌解析…")
                break
        # 免登录 web_embedded 通道
        emb_err = ""
        try:
            return _youtube_embedded_download(url, work, cfg, progress=progress, log=log)
        except Exception as e:  # noqa: BLE001
            emb_err = str(e)
            if log:
                log(f"· YouTube 内嵌通道也没成功（{emb_err[:80]}）")
        low = (login_err + " " + emb_err).lower()
        if any(k in low for k in ("sign in", "登录", "cookies", "失效", "robot", "bot")):
            raise RuntimeError("YouTube 要验证登录：点弹窗「打开登录窗口」登录一次 YouTube，关掉登录窗口后再点一次下载")
        raise RuntimeError((login_err or emb_err or "YouTube 下载失败")[:200])

    cmd = _ytdlp_cmd() + [
        "--no-playlist", "--newline", "--no-warnings", "--no-mtime",
        "--no-simulate", "--progress",
        "-f", "bestaudio[ext=m4a]/bestaudio/best",
        "-o", str(work / "%(id)s.%(ext)s"),
        "--write-info-json",
        "--write-thumbnail", "--convert-thumbnails", "jpg",
        "--write-subs", "--write-auto-subs",
        "--sub-langs", "en.*,en",
        "--sub-format", "srt/vtt/best",
        "--convert-subs", "srt",
        "--print", "before_dl:@@EARREAD_TITLE@@%(title)s",
        "--print", "before_dl:@@EARREAD_ID@@%(id)s",
        "--print", "before_dl:@@EARREAD_UPLOADER@@%(uploader,channel,creator,uploader_id)s",
        "--print", "before_dl:@@EARREAD_DURATION@@%(duration)s",
    ]
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        cmd += ["--proxy", proxy]
    cf = (cfg.get("cookies_file") or "").strip()
    ck = (cfg.get("cookies_browser") or "").strip()
    if cf and os.path.isfile(cf):
        # yt-dlp 运行结束会把 cookie 回写进 --cookies 文件，直接用主文件会把登录项洗掉；
        # 每次拷一份临时副本给它写，主文件保持干净
        fd, tmp_ck = tempfile.mkstemp(prefix="earread_ck_", suffix=".txt")
        os.close(fd)
        shutil.copyfile(cf, tmp_ck)
        cmd += ["--cookies", tmp_ck]
    elif ck:
        cmd += ["--cookies-from-browser", ck]
    cmd.append(url)

    meta: dict = {}
    tail: list[str] = []
    pct_re = re.compile(r"(\d+(?:\.\d+)?)%")
    last_frac = -1.0
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                            errors="replace", creationflags=flags)
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if line.strip():
                tail.append(line.strip())
                tail = tail[-25:]
            if line.startswith("@@EARREAD_TITLE@@"):
                meta["title"] = line[len("@@EARREAD_TITLE@@"):].strip()
            elif line.startswith("@@EARREAD_ID@@"):
                meta["id"] = line[len("@@EARREAD_ID@@"):].strip()
            elif line.startswith("@@EARREAD_UPLOADER@@"):
                u = line[len("@@EARREAD_UPLOADER@@"):].strip()
                if u and u.upper() != "NA":
                    meta["uploader"] = u
            elif line.startswith("@@EARREAD_DURATION@@"):
                meta["duration"] = line[len("@@EARREAD_DURATION@@"):].strip()
            elif line.startswith("[download]") and progress is not None:
                m = pct_re.search(line)
                if m:
                    frac = min(0.99, float(m.group(1)) / 100.0)
                    if frac - last_frac >= 0.01:
                        last_frac = frac
                        progress(frac)
        rc = proc.wait()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    if rc != 0:
        tail_txt = "\n".join(tail[-12:])
        if "sign in" in tail_txt.lower() or "login" in tail_txt.lower():
            _mark_ytdlp_blocked()
        err = _friendly_download_error(tail_txt)
        if fast_err:
            raise RuntimeError(f"{err}；YouTube 快速通道：{fast_err}")
        raise RuntimeError(err)

    _clear_ytdlp_blocked()
    info: dict = {}
    for f in work.glob("*.info.json"):
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            info = {}
        break
    title = (meta.get("title") or info.get("title") or "").strip() or "未命名播客"
    uploader = (meta.get("uploader") or info.get("uploader") or info.get("channel") or "").strip()
    vid = (meta.get("id") or info.get("id") or "") or safe_id
    duration = info.get("duration") or meta.get("duration") or 0
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        duration = 0.0

    skip_ext = {".json", ".srt", ".vtt", ".ass", ".lrc", ".part", ".ytdl", ".description",
                ".jpg", ".jpeg", ".png", ".webp", ".gif", ".txt", ".xml", ".mhtml"}
    media = [f for f in work.iterdir() if f.is_file() and f.suffix.lower() not in skip_ext
             and f.stat().st_size > 0]
    if not media:
        raise RuntimeError("下载完成了但没找到音频文件（可能这个链接没有声音）")
    audio = max(media, key=lambda f: f.stat().st_size)

    # 封面：yt-dlp 写下的缩略图（已转 jpg；没有就让流水线画占位封面）
    cover: Path | None = None
    icands = [f for f in work.iterdir()
              if f.is_file() and f.suffix.lower() in IMAGE_EXT and f.stat().st_size > 0]
    if icands:
        cover = max(icands, key=lambda f: f.stat().st_size)

    # 英文字幕：只认文件名里带 .en 的 srt/vtt；内容里英文字母要多过汉字，否则丢掉让 Whisper 重听写
    subs: Path | None = None
    cands = [f for f in work.iterdir()
             if f.is_file() and f.suffix.lower() in SUB_EXT and ".en" in f.name.lower()]
    for cand in sorted(cands, key=lambda f: f.name):
        try:
            cues = parse_subtitle_file(cand)
            txt = " ".join((c.get("text") or "") for c in cues[:60])
            latin = sum(1 for ch in txt if ch.isascii() and ch.isalpha())
            cjk = sum(1 for ch in txt if "\u4e00" <= ch <= "\u9fff")
            if len(cues) >= 3 and latin > 0 and latin >= cjk * 3:
                subs = cand
                break
        except Exception:  # noqa: BLE001
            continue
    if progress:
        progress(1.0)
    if log:
        log(f"· 已下载：{title}（{uploader or '未知作者'}）")
    return {"dir": str(work), "audio": str(audio), "subs": str(subs) if subs else None,
            "cover": str(cover) if cover else None,
            "title": title, "uploader": uploader, "id": vid, "duration": duration, "url": url}


# ============================================================================
# 自检（doctor）
# ============================================================================

def doctor(cfg: dict | None = None) -> list[tuple[str, bool, str]]:
    cfg = cfg or load_config()
    rows: list[tuple[str, bool, str]] = []
    ff = find_tool("ffmpeg")
    fp = find_tool("ffprobe")
    rows.append(("ffmpeg", bool(ff), ff or "没找到，请安装 ffmpeg"))
    rows.append(("ffprobe", bool(fp), fp or "没找到（一般和 ffmpeg 一起）"))
    adb_exe = find_tool("adb")
    rows.append(("adb", bool(adb_exe), adb_exe or "没找到 Android platform-tools"))
    if adb_exe:
        try:
            adb = Adb(adb_exe)
            serial = pick_watch(adb, cfg)
            if serial:
                info = watch_info(adb, serial)
                rows.append(("手表", True, f"{serial} · {info.get('model')} · Android {info.get('android')} (SDK {info.get('sdk')})"))
                rows.append(("耳读 App", app_installed(adb, serial), "已安装" if app_installed(adb, serial) else "未安装（运行 watch install 可装）"))
            else:
                rows.append(("手表", False, "adb 下没有在线设备（先在手表打开「通过 WLAN 调试」再 adb connect IP:5555）"))
        except Exception as e:  # noqa: BLE001
            rows.append(("手表", False, str(e)))
    for mod, hint in (("faster_whisper", "pip install faster-whisper（自动听写）"),
                      ("transformers", "pip install transformers sentencepiece（离线翻译）"),
                      ("torch", "pip install torch（离线翻译）")):
        try:
            __import__(mod)
            rows.append((mod, True, "已安装"))
        except Exception:
            rows.append((mod, False, hint))
    rows.append(("yt-dlp（链接下载）", ytdlp_available(),
                 "已安装 · 视频/播客链接直接下" if ytdlp_available() else "没装：pip install yt-dlp"))
    api = cfg.get("api", {})
    preset = preset_by_key(api.get("provider") or "") or preset_by_base_url(api.get("base_url") or "")
    vendor = preset["name"] + " · " if preset else ""
    rows.append(("在线翻译 API", bool(api.get("api_key")),
                 f"{vendor}{api.get('base_url')} · {api.get('model')}" if api.get("api_key") else "还没填 API Key（总结会走离线摘录）"))
    eps = list_episodes()
    albums = list_albums(eps)
    n_cov = sum(1 for e in eps if e.get("_cover"))
    n_sum = sum(1 for e in eps if e.get("_hasSummary"))
    rows.append(("个人知识库", True,
                 f"{len(albums)} 张专辑 · {len(eps)} 集 · 封面 {n_cov}/{len(eps)} · 总结 {n_sum}/{len(eps)}"))
    rows.append(("AI 总结", bool(api.get("api_key")),
                 f"在线总结：{api.get('model')}" if api.get("api_key") else "离线摘录（填 API Key 后自动升级为在线总结）"))
    return rows


if __name__ == "__main__":
    for name, ok, msg in doctor():
        print(("✓" if ok else "✗"), name, "—", msg)