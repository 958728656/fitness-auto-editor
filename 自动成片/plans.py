"""匹配本次输入目录内的视频、录音与字幕。"""

import re
from dataclasses import dataclass
from pathlib import Path

VIDEOS = {".mov", ".mp4", ".m4v", ".mkv", ".avi", ".wmv", ".webm", ".ts", ".mts", ".m2ts", ".flv"}
TEXT = (".srt", ".vtt", ".ass", ".txt", ".docx", ".md", ".lrc")
SOUND = (".wav", ".flac", ".m4a", ".mp3", ".aac", ".ogg", ".opus", ".wma")
CUE = r"(?:口播稿?|字幕|解说词?|旁白|文案|文稿|配音|录音|音频|原声|voiceover|narration|script|subtitles?|audio|voice|transcript|zhcn|zh)"
SKIP = {
    "自动成片输出",
    "模板输出",
    "肌群样片",
    "02 单动作知识卡",
    "04 单动作封面",
    "工程",
    "口播模板",
    "自动成片",
    "运行环境",
}


def order(p):
    return [int(v) if v.isdigit() else v.casefold() for v in re.split(r"(\d+)", str(p))]


def norm(s):
    return re.sub(r"[\s_.·()（）\-【】[\]]", "", s).lower()


def key(path):
    return re.sub("^" + CUE + "|" + CUE + "$", "", norm(path.stem))


@dataclass
class Input:
    path: Path
    text: Path = None
    voice: Path = None


def select(path, videos, choices, formats):
    stem = norm(path.stem)
    number = re.match(r"\d+", stem)
    candidates = []
    for p in choices:
        suffix = p.suffix.lower()
        if suffix not in formats or p.name.startswith("~$"):
            continue
        z = norm(p.stem)
        if suffix in SOUND and re.search(r"伴奏|配乐|音乐|bgm|music", z) and z != stem:
            continue
        k = key(p)
        if z == stem:
            rank = 0
        elif k and k in (stem, key(path)):
            rank = 1
        elif (
            number
            and k.isdigit()
            and int(k) == int(number.group())
            and sum(bool(re.match(r"^0*" + str(int(k)) + r"(?!\d)", norm(v.stem))) for v in videos) == 1
        ):
            rank = 2
        elif re.fullmatch(CUE + "+", z):
            rank = 3
        elif (
            len(videos) == 1
            and sum(x.suffix.lower() in formats for x in choices) == 1
            and (
                suffix not in {".md", ".txt", ".docx"}
                or not re.search("readme|说明|日志|记录|log|致谢|清单", z)
            )
        ):
            rank = 4
        else:
            continue
        candidates.append((rank, formats.index(suffix), order(p), p))
    return min(candidates)[-1] if candidates else None


def discover(source, bgm=None):
    if not source.exists():
        raise FileNotFoundError(source)
    root = source.parent if source.is_file() else source
    music = Path(bgm).resolve() if bgm else None

    def available(p):
        return p.is_file() and (music is None or p.resolve() != music)

    def scan(folder):
        if (folder / ".成片输出").exists() and folder != root:
            return
        for p in folder.iterdir():
            if p.name.startswith(".") or p.is_symlink():
                continue
            if p.is_dir() and p.name not in SKIP:
                yield from scan(p)
            elif p.suffix.lower() in VIDEOS and available(p):
                yield p

    paths = [source] if source.is_file() else sorted(scan(root), key=order)
    if not paths or any(p.suffix.lower() not in VIDEOS for p in paths):
        raise ValueError(f"没有可处理的视频 {source}")
    # 目录中独立命名为“口播.mp4”或“旁白.mov”的文件只取声音。
    speakers = [p for p in paths if re.fullmatch(CUE + r"(?:视频)?", norm(p.stem))]
    if len(speakers) < len(paths):
        paths = [p for p in paths if p not in speakers]
    result = []
    for path in paths:
        near = [p for p in path.parent.iterdir() if available(p)]
        local = [p for p in near if p.suffix.lower() in VIDEOS and p not in speakers]
        choices = near.copy()
        for folder in dict.fromkeys([path.parent, root]):
            for sub in ("口播", "配音", "字幕", "文稿", "音频", "旁白", "文案"):
                if (folder / sub).is_dir():
                    choices.extend(p for p in (folder / sub).iterdir() if available(p) and p not in choices)

        def sidecar(formats):
            hit = select(path, local, choices, formats)
            if not hit and root != path.parent:
                hit = select(path, paths, [p for p in root.iterdir() if available(p)], formats)
            return hit

        voice = sidecar(SOUND)
        if not voice:
            sp = [
                p
                for p in near
                if p != path
                and p.suffix.lower() in VIDEOS
                and re.fullmatch(CUE + r"(?:视频)?", norm(p.stem))
            ]
            if not sp:
                sp = [p for p in speakers if p.parent == root and p != path]
            if len(sp) == 1:
                voice = sp[0]
        spec = Input(path, sidecar(TEXT), voice)
        result.append(spec)
    return result
