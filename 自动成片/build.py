"""拖入单个视频或视频目录，即可在本机生成跟练成片。"""

import argparse
import sys
import tempfile
from pathlib import Path


def windows_picker():
    import tkinter as tk
    from tkinter import filedialog, messagebox

    ui = tk.Tk()
    ui.withdraw()
    ui.attributes("-topmost", True)
    choice = messagebox.askyesnocancel(
        "跟练自动成片", "选择整个素材目录吗？\n\n是　选择目录\n否　选择一个视频", parent=ui
    )
    path = ""
    if choice is True:
        path = filedialog.askdirectory(parent=ui, title="选择素材目录")
    elif choice is False:
        path = filedialog.askopenfilename(parent=ui, title="选择视频")
    ui.destroy()
    return Path(path) if path else None


def pick():
    """macOS 自带选择器，避免依赖 Tk。"""
    if sys.platform != "darwin":
        return windows_picker()
    import subprocess

    script = """
    try
        set what to button returned of (display dialog "要制作哪种素材？" buttons {"取消", "单个视频", "素材目录"} default button "素材目录" cancel button "取消" with title "肩部跟练")
        if what is "素材目录" then
            return POSIX path of (choose folder with prompt "选择本期素材目录")
        end if
        return POSIX path of (choose file with prompt "选择一个示范视频")
    on error number -128
        return ""
    end try
    """
    answer = subprocess.run(["/usr/bin/osascript", "-e", script], stdout=subprocess.PIPE,
                            text=True, encoding="utf8", check=True).stdout.rstrip("\n")
    return Path(answer) if answer else None


def destination(path):
    for j in range(1, 10000):
        folder = path if j == 1 else path.with_name(f"{path.name} ({j})")
        try:
            folder.mkdir(parents=True)
            (folder / ".成片输出").touch()
            return folder
        except FileExistsError:
            continue
    raise ValueError("输出目录中已有过多重名项目")


def run():
    import mix
    from finish import STYLES, make
    from plans import SOUND, discover
    from studio import ROOT, FPS, overview_title

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path, nargs="?", help="视频路径或目录")
    cli.add_argument("music", type=Path, nargs="?", help="拖放时可同时给一个配乐文件")
    cli.add_argument("--out", type=Path, help="指定新的成片目录，重名时另存")
    cli.add_argument("--check", action="store_true", help="检查配乐、素材匹配和口播时间线")
    cli.add_argument("--cpu", action="store_true", help="使用 CPU 编码")
    cli.add_argument("--full", action="store_true", help="保留完整时长，跳过智能精剪")
    cli.add_argument("--preview", action="store_true", help="只出总动作预览和单动作样图")
    cli.add_argument("--overview-only", action="store_true", help="只输出可截图的片头总览")
    cli.add_argument("--example", type=int, default=6, help="单动作样图的播放序号，默认第 6 项")
    cli.add_argument("--title", help="本次片头标题，{部位} 自动替换为训练部位")
    cli.add_argument("--style", choices=STYLES, default="paper", help="默认墨绿撕纸版，可选 classic 深色版")
    mix.options(cli)
    args = cli.parse_args()
    if args.music and args.bgm:
        cli.error("请只指定一条配乐")
    if args.music and args.input.is_file() and args.input.suffix.lower() in SOUND:
        args.input, args.music = args.music, args.input
    src = args.input or pick()
    if not src:
        return
    src = src.expanduser().resolve()
    print("正在读取", src, flush=True)
    selected = args.bgm or args.music
    if args.music and args.music.suffix.lower() not in SOUND:
        cli.error("拖放时请提供一个视频或目录和一个音频文件")
    music = mix.select_bgm(selected) if args.check or not (args.preview or args.overview_only) else None
    if selected and selected.resolve() == src:
        cli.error("配乐和素材不能是同一个文件")
    items = discover(src, bgm=music[0] if music else selected)
    with tempfile.TemporaryDirectory(prefix="跟练-") as tmp:
        from ingest import prepare

        mapping = prepare(items, Path(tmp), full=args.full)
        cards = [card for item in items for card in mapping[item.path]]
        for j, c in enumerate(cards, 1):
            c.no = f"{j:02d}"
            c.label = c.no + " " + "".join(c.title)
        print(
            f"共 {len(items)} 个视频，{len(cards)} 段，{sum(c.n for c in cards) / FPS:.2f} 秒", flush=True
        )
        mode = "完整模式" if args.full else "智能精剪"
        print(f"剪辑模式  {mode}", flush=True)
        title = overview_title(cards, args.title)
        print(f"片头标题  {title}", flush=True)
        film_type = STYLES[args.style]
        print(f"片头使用{film_type.intro_name}，动作卡使用{film_type.card_name}", flush=True)
        if args.check:
            from ending import check_timing

            for c in cards:
                print(c.label, c.movie.name, c.origin, c.n, "帧", len(c.lines), "条字幕", *c.warnings)
                parts = getattr(c, "parts", ())
                if parts:
                    spans = "、".join(f"{a/FPS:.2f}–{b/FPS:.2f}" for _, a, b in parts)
                    print("  ", getattr(c, "edit_reason", c.origin), "· 原视频秒", spans)
            check_timing(cards, args.intro_seconds)
            return

        name = src.stem if src.is_file() else src.name
        target = args.out.resolve() if args.out else ROOT / "自动成片输出" / (name or "跟练")
        out = destination(target)
        print("输出目录", out, flush=True)
        make(
            cards,
            out,
            args.cpu,
            args.preview,
            args.example,
            args.intro_seconds,
            args.overview_only,
            title=title,
            bgm=music,
            film_type=film_type,
        )
        if args.preview or args.overview_only:
            return
        print("可直接播放", out / "成片.mp4", flush=True)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 1:
            from workbench import serve
            serve()
        else:
            run()
    except KeyboardInterrupt:
        sys.exit("已取消，输入文件保持原样。")
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        sys.exit(f"未完成生成。{exc}")
