"""竖屏成片、封面、原声复验。所有导出先写入独立目录。"""

import contextlib
import json
import os
import time
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import av
import cv2
import numpy as np
import mix
import paper
from PIL import Image, ImageDraw
from studio import CFG, FPS, STEPS, layout, panels, MUSCLES, SUPPORT, CREDIT, render, timeline, verify
from studio import assist_lines, overview_title
from motion import phases
from ending import Closing
from sequence import PAGE, Slate, lower_card, overview, paste_bottom, poster_frame


@contextlib.contextmanager
def quiet_tracker():
    # 只重定向本地推理引擎初始化时写入 stderr 的诊断信息。
    backup = os.dup(2)
    try:
        with open(os.devnull, "w") as dev:
            os.dup2(dev.fileno(), 2)
            yield
    finally:
        os.dup2(backup, 2)
        os.close(backup)


@contextlib.contextmanager
def metadata(uses_model):
    writer = render.movie

    @contextlib.contextmanager
    def with_tags(file, count):
        with writer(file, count) as f:
            f.metadata["title"] = file.stem
            if uses_model:
                f.metadata.update(
                    comment=CREDIT,
                    description="肌群位置与动作阶段仅作示意，颜色和面积不代表实测肌电或发力大小。",
                )
            yield f

    render.movie = with_tags
    try:
        yield
    finally:
        render.movie = writer


def muscle_heading(d, c):
    layout.rect(d, 604, 418, 452, 648, layout.ink)
    if c.profile:
        row = CFG["动作"][c.profile - 1]
        tag = "深层透视" if row.get("深层示意") else "肌群示意"
        if getattr(c, "reference_name", ""):
            tag = "相近透视" if row.get("深层示意") else "相近示意"
        # 示意图从 y=600 开始，较长的协同列表在其上方分两行显示。
        layout.txt(d, 628, 428, row["训练区域"], 38, layout.white, 1, 231)
        layout.txt(d, 894, 435, tag, 27, layout.soft, 1, 116)
        label = MUSCLES[c.profile]
        lines = assist_lines(SUPPORT[c.profile]) if SUPPORT[c.profile] else ()
        tall = len(lines) == 2
        height = 51 if tall else 62
        size = layout.fit(label, height, 380)
        y = 474 if tall else (478 if lines else 493)
        layout.txt(d, 628, y + (height - size) // 2, label, size, layout.yellow, 1, 380)
        if lines:
            size = min(layout.fit(line, 27, 380) for line in lines)
            for i, line in enumerate(lines):
                layout.txt(d, 630, (534 + 31 * i) if tall else 554, line, size, "#62dcff", 1, 380)
    else:
        layout.txt(d, 630, 455, "跟练进度", 33, layout.soft)
        layout.txt(d, 842, 464, "TRAINING", 22, layout.soft, 4, 165)
        layout.txt(d, 625, 530, c.no, 154, layout.yellow, 2, 330)
        layout.rect(d, 630, 750, 378, 2, layout.rule)
        layout.txt(d, 630, 816, "片段时长", 31, layout.soft)
        seconds = round(c.n / FPS)
        layout.txt(d, 630, 891, f"{seconds // 60:02d}:{seconds % 60:02d}", 84, layout.white, 3, 350)


def background(c, k, sub, title=None, number=None):
    im = layout.plate(c, k, sub)
    d = ImageDraw.Draw(im)
    im.paste(paper.action_header(title or overview_title([c]), number or int(c.no)))
    muscle_heading(d, c)
    layout.rect(d, 833, 1194, 231, 65, layout.ink)
    layout.txt(
        d,
        863,
        1214,
        "口播摘录" if c.lines else "动作记录",
        29,
        layout.soft,
    )
    if len(c.notes) < 4:
        layout.rect(d, 64, 1261, 946, 441, layout.ink)
        step = 412 / len(c.notes)
        for j, (tag, note) in enumerate(c.notes):
            y = round(1264 + step * j)
            y0 = round(y + step * 0.5 - 22)
            if j == k:
                layout.rect(d, 64, y, 946, round(step) - 8, layout.hi)
                layout.rect(d, 64, y, 8, round(step) - 8, layout.blue)
            else:
                layout.rect(d, 75, y + round(step) - 6, 933, 1, layout.rule)
            color = layout.yellow if k == j else layout.soft
            layout.txt(d, 89, y0 + 4, f"{j + 1:02}", 32, color, 2)
            layout.txt(d, 150, y0 + 1, tag, 39, color, 1, 105)
            layout.txt(d, 266, y0, note, 43, layout.white, 1, 715)
    return layout.to420(im)


class Film:
    overview = staticmethod(overview)
    intro_name = "深色文字总览"
    card_name = "深色动作卡"
    plate = staticmethod(background)
    footer = staticmethod(lower_card)
    confirm_frames = 0
    header_title = None

    def __init__(self, cards, active):
        self.cards = cards
        self.active = active
        card = cards[active]
        self.card = card
        self.n = card.n
        with quiet_tracker():
            self.track, card.tracking = phases(card)
        self.table = panels(card.profile) if card.profile else None

    def compose(self, pcm, sample=None):
        c = self.card
        title = self.header_title or overview_title(self.cards)
        stop = 0
        cues = iter(c.cues)
        fragments = {}
        frames = c.images() if sample is None else [(c.poster, sample)]
        for i, video in frames:
            if i >= stop:
                a, stop, k, caption = next(row for row in cues if row[0] <= i < row[1])
                bg = self.plate(c, k, caption, title=title, number=self.active + 1)
            done = i >= self.n - min(self.confirm_frames, max(1, self.n // 2))
            if (k, done) not in fragments:
                options = {"finished": True} if done else {}
                fragments[k, done] = self.footer(c, k, self.cards, self.active, **options)
            final = bg.copy()
            planes = layout.planes(final)
            layout.composite(planes, video)
            paste_bottom(planes, fragments[k, done], (i + 1) / self.n)
            if self.table is not None:
                value = np.clip(self.track[i], 0, 1) * STEPS
                index = min(int(value), STEPS - 1)
                w = value - index
                patch = layout.planes(
                    cv2.addWeighted(self.table[index], 1 - w, self.table[index + 1], w, 0)
                )
            for j, (p, color) in enumerate(zip(planes, layout.yuv(layout.yellow))):
                z = 1 if j == 0 else 2
                if self.table is not None:
                    x, y = 628 // z, 600 // z
                    p[y : y + 444 // z, x : x + 380 // z] = patch[j]
                else:
                    p[714 // z : 722 // z, 630 // z : (630 + round(378 * (i + 1) / self.n)) // z] = color
                p[148 // z : (148 + round(896 * (i + 1) / self.n)) // z, 64 // z : 76 // z] = color
            if i == c.poster:
                self.cover = layout.still(final)
            yield i, final


class PaperFilm(Film):
    overview = staticmethod(paper.overview)
    intro_name = "墨绿笔刷无人版总览"
    card_name = "墨绿笔刷和撕纸训练笔记"
    footer = staticmethod(paper.bottom)
    confirm_frames = 9

    @staticmethod
    def plate(c, k, sub, title=None, number=None):
        im = paper.top(c, sub, title, number)
        muscle_heading(ImageDraw.Draw(im), c)
        return layout.to420(im)


STYLES = {"paper": PaperFilm, "classic": Film}


def clean_audio_score(path, pcm):
    if not np.any(pcm):
        with av.open(str(path)) as f:
            if any(np.max(np.abs(x.to_ndarray())) > 0.0001 for x in f.decode(audio=0)):
                raise ValueError("静音轨有意外声音")
        return "静音"
    return verify.correlation(path, pcm)


@contextlib.contextmanager
def album_parts(out, files, last_film, pcm, enc):
    """独立短片在最后 9 帧点亮。合辑保留相同画面长度，把最后一次点亮交给收尾动画。"""
    if not last_film.confirm_frames:
        yield files
        return
    # 复用已求出的轨迹，只为合辑临时编码最后一个动作，不改独立短片。
    with TemporaryDirectory(prefix=".连看-", dir=out) as tmp:
        pending = copy(last_film)
        pending.confirm_frames = 0
        path = Path(tmp) / files[-1].name
        render.encode(pending, pcm, path, enc)
        yield [*files[:-1], path]


def make(
    cards,
    out,
    cpu=False,
    preview=False,
    example=6,
    intro_seconds=mix.INTRO_SECONDS,
    overview_only=False,
    *,
    film_type=PaperFilm,
    intro=None,
    title=None,
    bgm=None,
):
    now = time.perf_counter()
    print("正在准备动作总览", flush=True)
    title = title or overview_title(cards)
    pages = [intro] if intro is not None else [
        film_type.overview(cards, j, title=title) for j in range(0, len(cards), PAGE)
    ]
    for j, page in enumerate(pages):
        suffix = "" if len(pages) == 1 else f"·{j + 1:02d}"
        page.save(out / ("总动作预览" + suffix + ".png"))
    if overview_only:
        print("已输出片头总览图", flush=True)
        return

    def action_film(index):
        film = film_type(cards, index)
        film.header_title = title
        return film

    if preview:
        idx = min(len(cards), max(1, example)) - 1
        film = action_film(idx)
        next(film.compose(None, sample=poster_frame(cards[idx])))
        film.cover.save(out / "单动作卡片.png")
        if any(c.profile for c in cards):
            (out / "模型署名.txt").write_text(CREDIT + "\n", "utf-8-sig")
        print("已输出总动作预览和单动作卡片", flush=True)
        return
    opening = Slate(pages, max(1, round(intro_seconds * FPS)), "动作预览")
    closing = Closing(cards)
    sequence = [opening, *cards, closing]
    master, edges, music_log = mix.program(cards, opening.n, closing.n, bgm)
    for sub in ["单动作", "封面", "字幕"]:
        (out / sub).mkdir()
    enc = render.codec(cpu)
    files, posters, records = [], [], []
    for j, c in enumerate(cards, 1):
        print(f"[{j}/{len(cards)}] {c.label} · {c.origin} · {c.n / FPS:.2f} 秒", flush=True)
        file = out / "单动作" / (c.label + ".mp4")
        pcm = mix.excerpt(master, edges, j)
        film = action_film(j - 1)
        with metadata(c.profile):
            render.encode(film, pcm, file, enc)
        score = clean_audio_score(file, pcm)
        files.append(file)
        film.cover.save(out / "封面" / (c.label + ".jpg"), quality=96, subsampling=0)
        posters.append(film.cover.resize((324, 576), Image.Resampling.LANCZOS))
        srt = out / "字幕" / (c.label + ".srt")
        timeline.write_srt(srt, c.lines)
        verify.subtitles(srt, c.lines)
        records.append(
            {
                "片段": c.label,
                "画面": str(c.movie),
                "声音": str(c.sound),
                "口播": c.origin,
                "帧数": c.n,
                "剪辑方式": getattr(c, "edit_reason", c.origin),
                "原片选段帧（左闭右开）": [[a, b] for _, a, b in getattr(c, "parts", ())],
                "精剪前帧数": c.source_span[1] - c.source_span[0] if hasattr(c, "source_span") else None,
                "字幕条数": len(c.lines),
                "训练区域": CFG["动作"][c.profile - 1]["训练区域"] if c.profile else None,
                "示意匹配": "相近" if getattr(c, "reference_name", "") else ("精确" if c.profile else "无"),
                "示意编号": c.profile or None,
                "示意来源": "".join(CFG["动作"][c.profile - 1]["标题"]) if c.profile else None,
                "肌群": MUSCLES.get(c.profile),
                "协同": SUPPORT.get(c.profile),
                "动作阶段": c.tracking,
                "音轨相关性": score,
                "提示": c.warnings,
            }
        )
        for message in c.warnings:
            print("  提示", message, flush=True)
        if j == len(cards):
            last_film = film
        del film, pcm
    album = out / "成片.mp4"
    uses_model = any(c.profile for c in cards)
    with metadata(uses_model):
        intro_file = out / "动作预览.mp4"
        render.encode(opening, mix.excerpt(master, edges, 0), intro_file, enc)
        print("正在合成完成动画和连续配乐", flush=True)
        end_file = out / "全部完成.mp4"
        end_audio = mix.excerpt(master, edges, len(sequence) - 1)
        render.encode(closing, end_audio, end_file, enc)
        end_score = clean_audio_score(end_file, end_audio)
        with album_parts(out, files, last_film, master[:, edges[-3] : edges[-2]], enc) as parts:
            sources = [intro_file, *parts, end_file]
            hashes = [digest for part in sources for digest in verify.hashes(part)]
            audio = (master[:, edges[j] : edges[j + 1]] for j in range(len(sequence)))
            render.combine(sequence, sources, audio, album)
    render.test_file(album, sum(c.n for c in sequence))
    score = clean_audio_score(album, master)
    music_log["成片实测"] = {**mix.probe(album), **mix.meter(album)}
    if verify.hashes(album) != hashes:
        raise ValueError("连看画面与合辑各片段校验不一致")
    render.sheet(posters, out / "动作总览.jpg")
    timeline.index(out, "成片", sequence)
    marks, offset = [], 0
    for c in sequence:
        marks.extend((a + offset, b + offset, text) for a, b, text in c.lines)
        offset += c.n
    verify.subtitles(out / "字幕" / "成片.srt", marks)
    if uses_model:
        (out / "模型署名.txt").write_text(CREDIT + "\n", "utf-8-sig")
    info = {
        "时长秒": round(offset / FPS, 3),
        "剪辑模式": "、".join(dict.fromkeys(getattr(c, "edit_mode", "已校对选段") for c in cards)),
        "开场秒": opening.n / FPS,
        "片头标题": title if intro is None else None,
        "片头版式": intro.info.get("title", "指定海报") if isinstance(intro, Image.Image) else film_type.intro_name,
        "动作卡版式": film_type.card_name,
        "跟练秒": sum(c.n for c in cards) / FPS,
        "完成停帧秒": 0,
        "结尾秒": closing.n / FPS,
        "结尾起始秒": round((offset - closing.n) / FPS, 3),
        "结尾标题": closing.title + "完成",
        "结尾音轨相关性": end_score,
        "帧数": offset,
        "编码": enc,
        "连看音轨相关性": score,
        "配乐": music_log,
        "字幕条数": len(marks),
        "校验": "单条音轨、分辨率、时间戳、连看视频包和字幕均通过",
        "片段": records,
    }
    (out / "生成记录.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), "utf8")
    print(f"完成 {offset / FPS:.2f} 秒，渲染及校验用时 {time.perf_counter() - now:.1f} 秒", flush=True)
