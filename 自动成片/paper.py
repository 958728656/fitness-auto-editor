"""无人版动作总览和撕纸训练笔记。画面只使用通用底纹与本次输入的信息。"""

from functools import lru_cache
from math import ceil
from random import Random

from PIL import Image, ImageDraw

import ending
import studio
from sequence import NOTES_TOP, PAGE, header, label, overview_note, poster, progress_grid, two_lines, type_at
from studio import MINT, layout


def brush(d, x, y, width, height, color, seed):
    """横向运动笔触。随机种子固定，字幕变更时纹理保持稳定。"""
    rand = Random(seed)
    for i in range(height):
        edge = abs(2 * i / height - 1)
        if edge > 0.93 and rand.random() < 0.24:
            continue
        slope = (height - i) * 0.26
        left = x + slope + rand.uniform(-0.035, 0.015) * width * (edge**4 + 0.24)
        right = x + width + slope + rand.uniform(-0.024, 0.04) * width * (edge**4 + 0.29)
        d.line((left, y + i, right, y + i - 2), fill=color, width=1)


def slant(im, x, y, text, size, mx, color, stroke=1):
    size = layout.fit(text, size, mx - 18)
    f = layout.font(size)
    bbox = f.getbbox(text)
    layer = Image.new("RGBA", (mx + 20, size + 22))
    d = ImageDraw.Draw(layer)
    d.text(
        (3 - bbox[0], (size - bbox[3] - bbox[1]) // 2 + 10),
        text,
        font=f,
        fill=color,
        stroke_width=stroke,
        stroke_fill=color,
    )
    tilted = layer.transform(
        layer.size,
        Image.Transform.AFFINE,
        (1, 0.155, -(size + 18) * 0.155, 0, 1, 0),
        Image.Resampling.BICUBIC,
    )
    im.paste(tilted, (x, y - size // 2 - 10), tilted)


@lru_cache(maxsize=4)
def action_header(title, number):
    """一整期沿用同一标题，右侧为实际播放序号，独立于热身和正式阶段。"""
    im = Image.new("RGB", (1080, 114), layout.ink)
    header(im)
    d = ImageDraw.Draw(im)
    layout.rect(d, 456, 35, 2, 38, "#49605F")
    if layout.font(27).getlength(title) > 308:
        for i, line in enumerate(two_lines(title)):
            type_at(d, 628, 34 + i * 40, line, 30, "#D1E4E2", mx=308, anchor="center")
    else:
        type_at(d, 628, 54, title, 37, "#D1E4E2", mx=308, anchor="center")
    brush(d, 798, 23, 206, 64, MINT, 33)
    slant(im, 812, 54, f"第 {number:02d} 个动作", 34, 201, layout.ink, stroke=0)
    layout.rect(d, 64, 111, 952, 2, "#30464C")
    return im


def top(c, caption, title=None, number=None):
    im = Image.new("RGB", (1080, 1920), layout.ink)
    im.paste(action_header(title or studio.overview_title([c]), number or int(c.no)))
    d = ImageDraw.Draw(im)
    layout.rect(d, 64, 148, 12, 896, layout.blue)
    layout.rect(d, 630, 412, 378, 2, layout.rule)
    layout.rect(d, 64, 1080, 12, 84, layout.yellow)
    slant(im, 620, 225, c.title[0], 76, 392, layout.white, 2)
    slant(im, 620, 329, c.title[1], 85, 394, layout.yellow, 2)
    if caption:
        type_at(d, 108, 1121, caption, 50, layout.white, 1, 904)
    return im


@lru_cache(maxsize=2)
def paper(top, stop):
    art = poster()
    block = Image.new("RGB", (1080, 1920), layout.ink)
    edge, blank = art["edge"], art["paper"]
    block.paste(edge, (0, top), edge)
    for y in range(top + edge.height, stop, blank.height):
        block.paste(blank.crop((0, 0, 1080, min(blank.height, stop - y))), (0, y))
    return block


def bottom(c, k, cards, active, finished=False):
    im = paper(1184, 1585).copy()
    d = ImageDraw.Draw(im)
    brush(d, 56, 1236, 211, 52, layout.blue, 12)
    slant(im, 80, 1261, "动作要点", 36, 185, "#ffffff", stroke=0)
    layout.rect(d, 294, 1260, 722, 3, layout.blue)
    step = 280 / len(c.notes)
    for j, (tag, tip) in enumerate(c.notes):
        cy = 1291 + round((j + 0.5) * step)
        if j:
            layout.rect(d, 64, 1291 + round(j * step), 952, 1, "#b2b3b8")
        if j == k:
            length = min(784, round(layout.font(layout.fit(tip, 39, 777)).getlength(tip)) + 14)
            brush(d, 230, cy - 9, length, 31, layout.yellow, j + 15)
        type_at(d, 68, cy, f"{j + 1:02d}", 36, layout.blue, 2, 56)
        type_at(d, 141, cy, tag, 36, layout.ink, 1, 96)
        type_at(d, 239, cy, tip, 39, layout.ink, 1, 777)
    layout.rect(d, 64, 1586, 952, 5, "#383e4e")
    progress_grid(d, cards, active, finished=finished)
    return layout.to420(im.crop((0, NOTES_TOP, 1080, 1920)))


def single(im, card, index):
    """单项页面用空余位置列出已有的笔记，不补写教学内容。"""
    d = ImageDraw.Draw(im)
    type_at(d, 45, 927, f"{index + 1:02d}", 88, layout.blue, 2, 149)
    type_at(d, 215, 927, label(card), 90, ending.INK, 1, 815)
    if card.profile:
        row = studio.CFG["动作"][card.profile - 1]
        focus = row["训练区域"] + " · " + row["重点"]
        if getattr(card, "reference_name", ""):
            focus = "相近示意  " + focus
        assist = studio.assist_label(row.get("协同", ""))
        if assist:
            type_at(d, 55, 1045, focus, 47, layout.blue, 1, 960)
            type_at(d, 55, 1114, "协同  " + assist, 38, layout.blue, 1, 960)
        else:
            type_at(d, 55, 1070, focus, 47, layout.blue, 1, 960)
    tips = [tip for _, tip in card.notes if tip.strip("。， ") not in {"", label(card)}]
    for j, tip in enumerate(tips):
        cy = 1270 + 155 * j
        layout.rect(d, 48, cy - 76, 980, 2, "#b2b3b8")
        px = layout.fit(tip, 57, 895)
        brush(d, 111, cy, round(layout.font(px).getlength(tip)), px // 2, layout.yellow, j)
        slant(im, 42, cy, "/", 62, 62, layout.blue, 2)
        type_at(d, 119, cy, tip, px, ending.INK, 1, 895)
    return im


def headline(head, title):
    """短标题整行排，破折号后的训练主题用亮色。长标题按字宽分两行。"""
    font = layout.font(100)
    units = font.getlength(title) / 100
    if units > 12:
        for i, line in enumerate(two_lines(title)):
            length = max(1, font.getlength(line))
            width = min(960, round(length * 1.03))
            height = max(1, min(100, round(width * 96 / length)))
            ending.text(head, 58, 186 + 118 * i - height // 2, line, width, height,
                        layout.white if i == 0 else layout.yellow, 0.12, stroke=1)
        return
    first, sep, last = title.partition("—")
    size = min(166, 968 / max(units, 1))
    height = round(size * 0.98)
    y = 248 - height // 2
    if not first or not last or not sep:
        ending.text(head, 54, y, title, round(units * size), height, layout.white, 0.13, stroke=2)
        return
    width = round(font.getlength(first) * size / 100)
    suffix = round(font.getlength(last) * size / 100)
    x = 54 + width + round(size)
    mark = ending.inkstroke(suffix + 74, 44, layout.blue, 26, 4)
    ending.put(head, mark, x - 43, y + height - 26)
    ending.text(head, 54, y, first, width, height, layout.white, 0.15, stroke=2)
    mid = 54 + width + round(size * 0.08)
    layout.rect(ImageDraw.Draw(head), mid, 242, round(size * 0.76), 13, layout.white)
    ending.text(head, x, y, last, suffix, height, layout.yellow, 0.15, stroke=2)


def overview(cards, start=0, title=None):
    """与动作卡使用相同笔刷及纸纹，每页保留原始播放序号。"""
    page = cards[start : start + PAGE]
    im = paper(388, 1920).copy()
    head = ending.base(False).crop((0, 0, 1080, 388 + poster()["edge"].height))
    d = ImageDraw.Draw(head)
    layout.rect(d, 64, 111, 952, 2, "#30464C")
    if len(cards) > PAGE:
        caption = f"第 {start // PAGE + 1} 页  /  共 {ceil(len(cards) / PAGE)} 页"
        type_at(d, 755, 55, caption, 30, layout.white, 1, 400, "right")
    type_at(d, 890, 55, f"{len(cards):02d}", 51, MINT, 2, 110, "right")
    type_at(d, 1016, 54, "个动作", 35, layout.white, 1, 116, "right")
    headline(head, title or studio.overview_title(cards))
    im.paste(head)
    edge = poster()["edge"]
    im.paste(edge, (0, 388), edge)
    d = ImageDraw.Draw(im)
    brush(d, 49, 482, 276, 74, layout.blue, 27)
    slant(im, 79, 518, "训练清单", 53, 251, ending.WHITE)
    has_column = len(page) >= 7 and any(overview_note(c) for c in page)
    layout.rect(d, 361, 518, 164 if has_column else 658, 3, layout.blue)
    if len(page) == 1:
        return single(im, page[0], start)
    step = min(420, 1260 // len(page))
    top = 582 + (1260 - len(page) * step) // 2
    stacked = step >= 194
    if has_column:
        layout.rect(d, 750, 518, 269, 3, layout.blue)
        type_at(d, 559, 518, "动作要点", 39, layout.blue, 1, 260)
    for i, card in enumerate(page):
        cy = top + i * step + step // 2
        note = overview_note(card)
        name_y = cy - step // 6 if stacked and note else cy
        size = 61 if stacked else 49
        type_at(d, 59, name_y, f"{start + i + 1:02d}", size + 10, layout.blue, 2, 86)
        width = 369 if note and not stacked else 852
        type_at(d, 161, name_y, label(card), size, layout.ink, 1, width)
        if note:
            x, y, mx = (161, cy + step // 6, 852) if stacked else (559, cy, 465)
            if not stacked and layout.font(34).getlength(note) > mx:
                for j, line in enumerate(two_lines(note)):
                    type_at(d, x, y - 24 + j * 48, line, 37, "#32474A", 1, mx)
            else:
                type_at(d, x, y, note, 45 if stacked else 39, "#32474A", 1, mx)
        layout.rect(d, 56, top + (i + 1) * step, 966, 2, "#B7C3BF")
    return im
