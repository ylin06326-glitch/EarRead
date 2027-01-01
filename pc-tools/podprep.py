#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
耳读 EarRead · 命令行入口（不想开窗口时用；日常用双击「耳读.bat」即可）

常用：
  podprep.py doctor                         自检：ffmpeg / adb / 手表 / 依赖
  podprep.py build 某集.mp4                 处理一集（没有字幕自动听写 + 翻译 + 封面 + AI 总结）
  podprep.py summarize --all                给已有单集（重新）生成 AI 总结 summary.json
  podprep.py push --pending                 把手头还没传的单集推到手表
  podprep.py watch connect 192.168.1.100:5555
  podprep.py watch install                  给手表安装耳读 APK
  podprep.py watch launch                   启动耳读
  podprep.py watch ls                       看手表里有哪些单集
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import earread_core as core  # noqa: E402


def _print_progress(stage: str, frac: float) -> None:
    bar = "█" * int(frac * 24) + "░" * (24 - int(frac * 24))
    sys.stdout.write(f"\r  {stage} [{bar}] {int(frac * 100):3d}%")
    sys.stdout.flush()


def cmd_doctor(args, cfg) -> int:
    ok_all = True
    for name, ok, msg in core.doctor(cfg):
        print(("✓" if ok else "✗"), f"{name:<12}", msg)
        if not ok and name in ("ffmpeg", "adb"):
            ok_all = False
    return 0 if ok_all else 1


def cmd_build(args, cfg) -> int:
    src = Path(args.file)
    if not src.is_file():
        print("找不到文件：", src)
        return 2
    engine = args.engine or cfg.get("translator", "api")
    t0 = time.time()
    print(f"▶ 处理：{src.name}（翻译引擎：{engine}）")
    try:
        info = core.prepare_episode(
            src, cfg,
            subs_path=args.subs,
            title=args.title,
            podcast=args.podcast or "",
            engine=engine,
            whisper_model=args.model,
            bitrate=args.bitrate,
            progress=_print_progress,
            log=lambda m: print("\n" + m),
        )
    except Exception as e:  # noqa: BLE001
        print("\n✗ 失败：", e)
        return 1
    print()
    print(f"✓ 已生成单集：{info['title']}")
    print(f"  目录：{info['_dir']}")
    print(f"  时长：{info['durationMs'] / 1000:.1f} 秒 · {info['lineCount']} 句 · 音频 {info['_sizeMB']} MB · 字幕来源：{info['subsSource']}")
    print(f"  封面：{info.get('_cover') or '（无）'}")
    sm = info.get("_summary") or {}
    if sm:
        print(f"  AI 总结（{'在线 API' if sm.get('source') == 'api' else '离线摘录'}）：{sm.get('tldr', '')}")
        for pt in sm.get("points") or []:
            print("    ·", pt)
    print(f"  用时 {time.time() - t0:.1f} 秒")

    if not args.no_push:
        try:
            adb = core.Adb()
            serial = core.pick_watch(adb, cfg)
            if serial:
                print(f"▶ 发现手表 {serial}，自动推送…")
                core.push_episode(adb, serial, Path(info["_dir"]))
                print("▶ 回到手表，打开「耳读」就能看到这一集了")
            else:
                print("· 手表不在线：以后连上手表，运行 `podprep.py push --pending` 或打开耳读窗口会自动补传")
        except Exception as e:  # noqa: BLE001
            print("· 推送失败（不影响已生成的单集）：", e)
    return 0


def _resolve_episodes(args) -> list[Path]:
    if args.all:
        return [Path(e["_dir"]) for e in core.list_episodes()]
    if args.pending:
        state = core.load_push_state()
        return [Path(e["_dir"]) for e in core.list_episodes() if not core.is_pushed(Path(e["_dir"]), state)]
    if args.dir:
        return [Path(args.dir)]
    return []


def cmd_summarize(args, cfg) -> int:
    """给已有单集（重新）生成 summary.json：有 API Key 用在线总结，否则离线摘录。"""
    if args.dir:
        eps = [Path(args.dir)]
    elif args.all:
        eps = [Path(e["_dir"]) for e in core.list_episodes()]
    else:
        print("用 --all 处理曲库里的全部单集，或者指定一个单集目录：podprep.py summarize episodes/xxx")
        return 2
    if not eps:
        print("曲库是空的，没有可总结的单集。")
        return 0
    failed = 0
    for ep in eps:
        if not (ep / "info.json").is_file():
            print("✗ 不是单集目录：", ep)
            failed += 1
            continue
        try:
            sm = core.generate_summary(ep, cfg, force=args.force,
                                       use_api=not args.offline,
                                       log=lambda m: print("  " + m))
        except Exception as e:  # noqa: BLE001
            print("✗", ep.name, "失败：", e)
            failed += 1
            continue
        if not sm:
            print("✗", ep.name, "没有字幕，生成不了总结")
            failed += 1
            continue
        tag = "在线 API" if sm.get("source") == "api" else "离线摘录"
        print(f"✓ {ep.name}  [{tag}]  {sm.get('tldr', '')}")
        for pt in sm.get("points") or []:
            print("   ·", pt)
    return 1 if failed else 0


def cmd_push(args, cfg) -> int:
    eps = _resolve_episodes(args)
    if not eps:
        print("没有需要推送的单集。")
        return 0
    adb = core.Adb()
    serial = core.pick_watch(adb, cfg)
    if not serial:
        print("✗ 没有在线的手表。先在手表打开「通过 WLAN 调试」，再：podprep.py watch connect IP:5555")
        return 1
    failed = 0
    for ep in eps:
        try:
            core.push_episode(adb, serial, ep)
        except Exception as e:  # noqa: BLE001
            print("✗", ep.name, e)
            failed += 1
    return 1 if failed else 0


def cmd_watch(args, cfg) -> int:
    adb = core.Adb()
    act = args.watch_action
    if act == "connect":
        print(adb.connect(args.addr))
        time.sleep(1.5)
        serial = None
        for d in adb.devices():
            if ":" in d:
                serial = d
        if serial:
            print("已连接：", serial, core.watch_info(adb, serial))
            print("如果手表弹出「允许 USB 调试吗？」，请勾选「一律允许」并确定。")
        else:
            print("还没连上（若手表尚未授权，请在手表上点允许后重试）。")
        return 0
    serial = core.pick_watch(adb, cfg)
    if not serial:
        print("✗ 没有在线的手表，先 watch connect")
        return 1
    if act == "install":
        core.install_apk(adb, serial, args.apk, log=print)
    elif act == "launch":
        core.launch_app(adb, serial)
        print("已启动耳读")
    elif act == "ls":
        print("设备：", serial, core.watch_info(adb, serial))
        print("已安装耳读：", core.app_installed(adb, serial))
        eps = core.remote_episodes(adb, serial)
        print(f"手表里的单集（{len(eps)}）：")
        for e in eps:
            print("  -", e)
    else:
        print("未知 watch 子命令")
        return 2
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="podprep", description="耳读 EarRead · 播客入库工具（命令行）")
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("doctor", help="自检环境")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("build", help="处理一集（转写/翻译/打包/自动推送）")
    sp.add_argument("file", help="音频或视频文件")
    sp.add_argument("--subs", help="外挂字幕（.srt / .vtt）")
    sp.add_argument("--title", help="单集标题（默认用文件名）")
    sp.add_argument("--podcast", help="播客名（可选）")
    sp.add_argument("--engine", choices=["api", "offline", "none"], help="翻译引擎（默认读设置）")
    sp.add_argument("--model", help="Whisper 模型：base.en / small.en / medium.en")
    sp.add_argument("--bitrate", help="音频码率，默认 40k")
    sp.add_argument("--no-push", action="store_true", help="只生成，不推送")
    sp.set_defaults(func=cmd_build)

    sp = sub.add_parser("summarize", help="给已有单集（重新）生成 AI 总结 summary.json")
    sp.add_argument("dir", nargs="?", help="某个单集目录")
    sp.add_argument("--all", action="store_true", help="曲库里的全部单集")
    sp.add_argument("--force", action="store_true", help="已有 summary.json 也重新生成")
    sp.add_argument("--offline", action="store_true", help="强制离线摘录（不调 API）")
    sp.set_defaults(func=cmd_summarize)

    sp = sub.add_parser("push", help="把手表推送单集")
    sp.add_argument("dir", nargs="?", help="某个单集目录")
    sp.add_argument("--all", action="store_true", help="传全部单集")
    sp.add_argument("--pending", action="store_true", help="只传还没传过的")
    sp.set_defaults(func=cmd_push)

    sp = sub.add_parser("watch", help="手表操作：connect / install / launch / ls")
    sp.add_argument("watch_action", choices=["connect", "install", "launch", "ls"])
    sp.add_argument("addr", nargs="?", help="connect 时用：IP:端口")
    sp.add_argument("--apk", help="install 时指定 APK 路径")
    sp.set_defaults(func=cmd_watch)

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    cfg = core.load_config()
    return args.func(args, cfg)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())