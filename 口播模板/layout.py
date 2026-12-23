"""用 Pillow 绘制固定文字，在 YUV 平面合成示范、声波和进度。"""

from pathlib import Path
from functools import lru_cache
import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
X, Y, VW, VH = 76, 148, 504, 896
ink = "#101117"
blue = "#3544ed"
yellow = "#e3ff4a"
white = "#f8f8f5"
soft = "#b4b8c9"
rule = "#3b3f4b"
hi = "#232b56"


@lru_cache(None)
def font(px, w=1):
    path = Path(__file__).resolve().parents[1] / "运行环境/fonts/NotoSansSC-VF.ttf"
    face = ImageFont.truetype(str(path), px)
    face.set_variation_by_axes([[400, 800, 900, 800, 800][w]])
    return face


def fit(s, px, mx, w=1):
    while font(px, w).getlength(s) > mx and px > 14:
        px -= 1
    return px


def txt(d, x, y, s, sz, color=white, w=1, mx=954, extra=0):
    f = font(fit(s, sz, mx, w), w)
    b = f.getbbox(s)
    d.text(
        (x - b[0], y - b[1]),
        s,
        font=f,
        fill=color,
        stroke_width=extra,
        stroke_fill=color,
    )


def rect(d, x, y, w, h, col):
    d.rectangle((x, y, x + w - 1, y + h - 1), fill=col)


def dyn(c, k, sub):
    # 每组文字依次给出用途、内容、左上角、字号和颜色。
    a, b = c.title
    yield ("标题 1", a, 628, 180, fit(a, 72, 383), white)
    yield ("标题 2", b, 628, 277, fit(b, 80, 383), white)
    yield ("当前要点", c.notes[k][0], 628, 736, fit(c.notes[k][0], 72, 382), white)
    for j, (label, note) in enumerate(c.notes):
        y = 1290 + j * 103
        yield (
            "标签 " + str(j + 1),
            label,
            150,
            y + 1,
            fit(label, 39, 105),
            yellow if k == j else soft,
        )
        yield (
            "笔记 " + str(j + 1),
            note,
            266,
            y,
            fit(note, 41, 715),
            white if k == j else "#d9dbe6",
        )
    if sub:
        yield ("原声字幕", sub, 114, 1096, fit(sub, 52, 890), white)


def plate(c, k, sub):
    im = Image.new("RGB", (W, H), ink)
    d = ImageDraw.Draw(im)
    rect(d, 0, 0, W, 108, blue)
    for j in range(3):
        x = 66 + j * 23
        d.polygon([(x + 13, 37), (x + 27, 37), (x + 14, 71), (x, 71)], fill=yellow)
    txt(d, 168, 35, c.theme["栏目"], 36, mx=490)
    txt(d, 694, 43, c.theme["英文栏名"], 24, white, 4, 314)
    rect(d, X, Y, VW, VH, "#090a10")
    rect(d, 64, Y, 12, VH, blue)
    rect(d, 630, 412, 378, 2, rule)
    txt(d, 632, 468, "动作要点", 33, soft)
    txt(d, 630, 542, f"{k+1:02}", 144, yellow, 2)
    txt(d, 810, 635, "/  04", 44, soft, 4)
    rect(d, 630, 878, 378, 2, rule)
    rect(d, 64, 1080, 12, 84, yellow)
    txt(d, 66, 1210, "训练笔记", 35, yellow)
    rect(d, 242, 1228, 580, 2, rule)
    txt(d, 863, 1214, "口播归纳", 29, soft)
    for j in range(4):
        y = 1290 + j * 103
        if j == k:
            rect(d, 64, y - 26, 946, 94, hi)
            rect(d, 64, y - 26, 8, 94, blue)
        else:
            rect(d, 75, y + 72, 933, 1, rule)
        txt(d, 89, y + 4, f"{j+1:02}", 32, yellow if k == j else soft, 2)
    rect(d, 66, 1720, 942, 8, "#3d424f")
    txt(d, 66, 1792, c.theme["署名"], 29, soft, 0, 674)
    txt(d, 776, 1794, "FORM NOTES", 23, soft, 4, 162)
    txt(d, 949, 1787, c.no, 34, yellow, 2)
    for label, s, x, y, sz, col in dyn(c, k, sub):
        txt(d, x, y, s, sz, col)
    return im


def to420(im):
    v = av.VideoFrame.from_image(im).reformat(
        format="yuv420p", dst_colorspace="ITU709", threads=3
    )
    return v.to_ndarray()


def planes(arr):
    h = arr.shape[0] * 2 // 3
    w = arr.shape[1]
    return arr[:h], *arr[h:].reshape(2, h // 2, w // 2)


@lru_cache(None)
def yuv(col):
    return tuple(int(x[0, 0]) for x in planes(to420(Image.new("RGB", (16, 16), col))))


def anim(p, i, n, amps):
    def box(x, y, w, h, col):
        for j, (q, c) in enumerate(zip(p, yuv(col))):
            z = 1 if j == 0 else 2
            q[y // z : (y + h) // z, x // z : (x + w) // z] = c

    box(64, Y, 12, round(VH * (i + 1) / n), yellow)
    box(66, 1720, round(942 * (i + 1) / n), 8, yellow)
    for j, h in enumerate(amps[i : i + 38]):
        box(630 + j * 10, 977 - h, 6, h * 2, yellow if j < 19 else "#757da8")


def composite(p, sub):
    for j, (a, b) in enumerate(zip(p, planes(sub))):
        z = 2 if j else 1
        a[Y // z : (Y + VH) // z, X // z : (X + VW) // z] = b


def still(y):
    return (
        av.VideoFrame.from_ndarray(y, format="yuv420p")
        .reformat(format="rgb24", src_colorspace="ITU709")
        .to_image()
    )


def set_theme(settings):
    global ink, blue, yellow, hi
    colors = settings["配色"]
    ink, blue, yellow, hi = [colors[k] for k in ("背景", "栏目", "重点", "高亮底")]
    for col in (ink, blue, yellow, hi):
        yuv(col)


def waveform(samples):
    rms = np.std(samples.mean(axis=0).reshape(-1, 1470), axis=1)
    peak = max(0.01, np.percentile(rms, 94))
    return np.pad(
        (4 + np.minimum(1, (rms / peak) ** 0.65) * 37).round().astype(int),
        (19, 19),
        mode="edge",
    )


def frame(background, video, amps, i, total):
    data = background.copy()
    p = planes(data)
    anim(p, i, total, amps)
    composite(p, video)
    return data
