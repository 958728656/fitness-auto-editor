"""跟练片头与动作进度栏。序号按本次播放顺序生成，模型编号只决定解剖图。"""

from copy import copy
from functools import lru_cache
from math import ceil

from PIL import Image, ImageDraw
import numpy as np

from studio import CFG, HERE, SPF, layout, overview_title, MINT

X, RIGHT = 64, 1016
WIDTH = RIGHT - X
PAGE = 10
POSTER = HERE / "素材" / "片尾纹理.npz"
NOTES_TOP = 1184
PROGRESS_Y = 1586
RULE = "#383d50"
SHORT = {
    1: "颈伸肌激活",
    2: "仰卧地天使",
    3: "肩胛上顶",
    4: "仰卧过顶推",
    5: "反手侧平举",
    6: "正手侧平举",
    7: "史密斯推肩",
    8: "站姿侧平举",
    9: "仰卧面拉",
    10: "杠铃片前平举",
}


SHORT.update({j: row["简称"] for j, row in enumerate(CFG["动作"], 1) if row.get("简称")})


@lru_cache(maxsize=1)
def poster():
    """加载片头、训练笔记与片尾共用的三块底纹。"""
    with np.load(POSTER, allow_pickle=False) as src:
        art = {key: Image.fromarray(src[key]) for key in ("header", "edge", "paper")}
    # 旧撕边的暗部带有旧版蓝底。仅用它的亮度提取纸边，露出当前底色。
    edge = art["edge"]
    edge.putalpha(edge.convert("L").point(lambda v: (v - 50) * 2))
    return art


def label(card):
    return "".join(card.title)


def type_at(d, x, y, s, size, color, weight=1, mx=960, anchor="left"):
    """y 是字面中心，避免中英混排时数字跳动。"""
    f = layout.font(layout.fit(s, size, mx, weight), weight)
    x0, t, r, b = f.getbbox(s)
    left = x - {"left": x0, "right": r, "center": (x0 + r) * 0.5}[anchor]
    d.text((round(left), round(y - (b + t) * 0.5)), s, fill=color, font=f)


@lru_cache(1)
def wordmark():
    """倾斜的 F、尾迹和浮尘二字。各个模板共用透明字标。"""
    scale = 3
    layer = Image.new("RGBA", (198 * scale, 60 * scale))
    d = ImageDraw.Draw(layer)
    for color, points in (
        (MINT, [(21, 6), (78, 6), (63, 19), (32, 19), (29, 26), (57, 26),
                (43, 38), (25, 38), (19, 53), (4, 53)]),
        (layout.yellow, [(5, 6), (16, 6), (12, 17), (1, 17)]),
        (MINT, [(4, 25), (10, 25), (8, 31), (2, 31)]),
    ):
        d.polygon([(x * scale, y * scale) for x, y in points], fill=color)
    font = layout.font(49 * scale)
    left, top, _, bottom = font.getbbox("浮尘")
    d.text((82 * scale - left, 30 * scale - (top + bottom) // 2), "浮尘", font=font,
           fill=layout.white, stroke_width=3)
    layer = layer.transform(layer.size, Image.Transform.AFFINE,
                            (1, 0.09, -5 * scale, 0, 1, 0), Image.Resampling.BICUBIC)
    return layer.resize((198, 60), Image.Resampling.LANCZOS)


def header(im):
    """总览、动作卡与完成页共用左侧的「浮尘 · 训练笔记」。"""
    d = ImageDraw.Draw(im)
    layout.rect(d, 0, 0, 1080, 108, layout.ink)
    logo = wordmark()
    im.paste(logo, (57, 24), logo)
    d.ellipse((255, 49, 265, 59), fill=MINT)
    type_at(d, 282, 54, "训练笔记", 36, layout.white, mx=152)


def poster_frame(c):
    """和单片封面取同一帧，不需要渲染整段视频。"""
    if getattr(c, "source_offset", None) is not None:
        return next(c.images(poster=True))[1]
    view = copy(c)
    pos, a, _ = next(part for part in c.parts if part[0] <= c.poster < part[0] + part[2] - part[1])
    start = a + c.poster - pos
    view.parts = [(0, start, start + 1)]
    frame = next(view.images())[1]
    c.box = view.box
    return frame


def overview_note(card):
    """从当前讲解中选择用于预览的短句。"""
    edited = getattr(card, "overview_note", "").strip()
    if edited:
        return edited
    notes = [
        (tag, text.strip())
        for tag, text in card.notes
        if text.strip() and text.strip("。 ，,") != label(card)
    ]
    if not notes:
        return ""
    _, note = max(notes, key=lambda pair: (pair[0] not in {"动作", "讲解"}, min(len(pair[1]), 17)))
    return note.rstrip("，,、 ")


def two_lines(text):
    """在中间附近找停顿，避免标点单独出现在行首。"""
    mid = len(text) / 2
    stops = "，、。；！？,.:： "
    candidates = [i for i in range(1, len(text)) if text[i] not in stops]
    cut = min(candidates, key=lambda i: abs(i - mid) - 2 * (text[i - 1] in stops),
              default=max(1, len(text) // 2))
    return text[:cut].strip(), text[cut:].strip()


def overview(cards, start=0, title=None):
    """一屏最多十项，名称和要点各占一行，截图后仍保留动作的先后顺序。"""
    im = Image.new("RGB", (layout.W, layout.H), layout.ink)
    d = ImageDraw.Draw(im)
    header(im)
    page = cards[start : start + PAGE]
    title = title or overview_title(cards)
    if layout.font(52).getlength(title) > 690:
        for i, line in enumerate(two_lines(title)):
            type_at(d, X, 162 + i * 74, line, 62, layout.white if not i else layout.yellow, mx=690)
    else:
        type_at(d, X, 202, title, 86, layout.white, mx=690)
    if len(cards) > PAGE:
        text = f"{start // PAGE + 1:02d} / {ceil(len(cards) / PAGE):02d}"
        type_at(d, RIGHT, 204, text, 46, layout.yellow, 3, 230, "right")
    else:
        type_at(d, RIGHT - 120, 203, str(len(cards)), 64, layout.yellow, 2, 130, "right")
        type_at(d, RIGHT, 211, "个动作", 33, layout.white, 1, 108, "right")
    top = 290
    layout.rect(d, X, top, WIDTH, 3, layout.blue)
    step = min(244, (1830 - top) // len(page))
    top += (1830 - top - step * len(page)) // 2
    field_x = X + 104
    field_width = RIGHT - field_x
    for i, c in enumerate(page):
        center = top + step * i + step // 2
        note = overview_note(c)
        name_y = center - 28 if note else center
        type_at(d, X, name_y, f"{start + i + 1:02d}", 52, layout.yellow, 2, 82)
        type_at(d, field_x, name_y, label(c), 51, layout.white, 1, field_width)
        if note:
            type_at(d, field_x, center + 32, note, 40, "#d4d9e7", 0, field_width)
        if i < len(page) - 1:
            layout.rect(d, X, top + step * (i + 1), WIDTH, 2, "#2e3241")
    return im


def status(j, active):
    return "done" if j < active else ("current" if j == active else "next")


def progress_grid(d, cards, active, finished=False):
    """active 从 0 开始；等于动作数时最后一项也已完成。"""
    total = len(cards)
    checked = min(total, active + int(finished))
    last = checked >= total
    current = min(active, total - 1)
    first = current // PAGE * PAGE
    count = min(total - first, PAGE)
    cols = count if count <= 5 else ceil(count / 2)
    rows = ceil(count / cols)
    gap = 10
    tile_h = 91 if rows == 2 else 135
    top = 1667 if rows == 2 else 1684
    if last:
        type_at(d, X, 1625, "全部完成", 38, layout.yellow)
    else:
        type_at(d, X, 1625, f"{active + 1:02d}", 42, layout.yellow, 2, 68)
        type_at(d, 137, 1625, label(cards[current]), 37, layout.white, 1, 595)
    type_at(d, 784, 1626, "已完成", 28, layout.soft, 1, 92)
    type_at(d, RIGHT, 1625, f"{checked:02d} / {total:02d}", 32, layout.white, 3, 129, "right")
    for slot in range(count):
        j = first + slot
        row, col = divmod(slot, cols)
        x = X + round(col * (WIDTH + gap) / cols)
        y = top + row * (tile_h + gap)
        w = round((col + 1) * (WIDTH + gap) / cols) - gap + X - x
        state = "done" if j < checked else status(j, active)
        fill, ink, digit = {
            "done": (layout.blue, layout.white, layout.white),
            "current": (layout.yellow, layout.ink, layout.ink),
            "next": ("#122630", "#B9CED2", "#9EB7BC"),
        }[state]
        layout.rect(d, x, y, w, tile_h, fill)
        if state == "next":
            d.rectangle((x, y, x + w - 1, y + tile_h - 1), outline="#324750", width=2)
        type_at(d, x + 14, y + 24, f"{j + 1:02d}", 30, digit, 2, 65)
        if state == "done":
            d.line(
                [(x + w - 43, y + 23), (x + w - 34, y + 32), (x + w - 16, y + 13)],
                width=5,
                fill=layout.yellow,
                joint="curve",
            )
        if state == "current":
            d.polygon([(x + w - 34, y + 12), (x + w - 14, y + 24), (x + w - 34, y + 36)], fill=ink)
        title = label(cards[j])
        if cols >= 4 and not getattr(cards[j], "reference_name", ""):
            title = SHORT.get(cards[j].profile, title)
        type_at(d, x + 12, y + tile_h - 29, title, 30 if rows == 2 else 37, ink, 1, w - 22)


def lower_card(c, k, cards, active):
    im = Image.new("RGB", (layout.W, layout.H - NOTES_TOP), layout.ink)
    # 绘制整栏后一次性转为 4:2:0。底栏只在高亮切换时重排。
    full = Image.new("RGB", (layout.W, layout.H), layout.ink)
    d = ImageDraw.Draw(full)
    type_at(d, X, 1214, "动作要点", 34, layout.yellow)
    layout.rect(d, 235, 1213, RIGHT - 235, 2, RULE)
    step = 316 / len(c.notes)
    for j, (tag, note) in enumerate(c.notes):
        y = 1249 + round(j * step)
        cy = y + round((step - 5) * 0.5)
        if j == k:
            layout.rect(d, X, y, WIDTH, round(step) - 5, layout.hi)
            layout.rect(d, X, y, 8, round(step) - 5, layout.blue)
        elif j < len(c.notes) - 1:
            layout.rect(d, X + 10, y + round(step) - 3, WIDTH - 10, 1, layout.rule)
        color = layout.yellow if j == k else layout.soft
        type_at(d, 88, cy, f"{j + 1:02d}", 31, color, 2)
        type_at(d, 149, cy, tag, 36, color, 1, 100)
        type_at(d, 260, cy, note, 39, layout.white if j == k else "#d9dbe6", 1, 737)
    layout.rect(d, X, PROGRESS_Y, WIDTH, 5, "#383e4e")
    progress_grid(d, cards, active)
    return layout.to420(full.crop((0, NOTES_TOP, im.width, layout.H)))


def paste_bottom(planes, fragment, fraction):
    for j, (p, block, yellow) in enumerate(zip(planes, layout.planes(fragment), layout.yuv(layout.yellow))):
        z = 2 if j else 1
        p[NOTES_TOP // z :, :] = block
        p[PROGRESS_Y // z : (PROGRESS_Y + 5) // z, X // z : (X + round(WIDTH * fraction)) // z] = yellow


class Slate:
    """片头没有口播，连看字幕须计入开场时长。"""

    def __init__(self, images, frames, label):
        # 多页平分片头总时长，页数增加时不延长开场。
        self.n = max(frames, len(images))
        self.images = images
        self.label = label
        self.lines = []
        self.cues = []

    def audio(self):
        return np.zeros((2, self.n * SPF), np.float32)

    def compose(self, pcm):
        for j, im in enumerate(self.images):
            data = layout.to420(im)
            for i in range(j * self.n // len(self.images), (j + 1) * self.n // len(self.images)):
                yield i, data
