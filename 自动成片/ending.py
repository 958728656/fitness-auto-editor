"""合辑专用的两秒收尾，按本次播放顺序点亮最后一项。配乐由整片时间线提供。"""

from pathlib import Path
from functools import lru_cache
from math import sin, cos, pi, radians
from random import Random

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageOps

from studio import FPS, layout, section
from sequence import PAGE, POSTER, SHORT, label, poster, Slate, header

W, H = 1080, 1920
INK, TEAL, LIME, WHITE = layout.ink, layout.blue, layout.yellow, layout.white
END = 2 * FPS
R = Image.Resampling.LANCZOS
FONTS = Path(__file__).resolve().parents[1] / "运行环境/fonts"


def p(t, start, duration):
    return min(1.0, max(0.0, (t - start) / duration))


def out(x):
    return 1 - (1 - x) ** 3


def ease(x):
    return x * x * (3 - 2 * x)


@lru_cache(None)
def face(size, digits):
    if digits:
        return layout.font(size, 2)
    if (FONTS / "NotoSansSC-VF.ttf").exists():
        f = ImageFont.truetype(str(FONTS / "NotoSansSC-VF.ttf"), size)
        f.set_variation_by_axes([900])
        return f
    return layout.font(size, 1)


@lru_cache(None)
def glyph(txt, width, height, color, skew=0.165, angle=0, stroke=0, digits=False):
    # 以高分辨率字形蒙版生成印刷字，保留斜切、倾角与粗细。
    font = face(360 if height >= 100 else 150, digits)
    left, top, right, bot = font.getbbox(txt, stroke_width=stroke)
    mask = Image.new("L", (right - left + 4, bot - top + 4))
    ImageDraw.Draw(mask).text((2 - left, 2 - top), txt, font=font, fill=255, stroke_width=stroke)
    dx = round(height * skew)
    mask = mask.crop(mask.getbbox()).resize(((width - dx) * 2, height * 2), R)
    mask = mask.transform(
        (width * 2, height * 2),
        Image.Transform.AFFINE,
        (1, skew, -2 * dx, 0, 1, 0),
        resample=Image.Resampling.BICUBIC,
    )
    if angle:
        mask = mask.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    mask = mask.resize((mask.width // 2, mask.height // 2), R)
    mask = mask.crop(mask.getbbox())
    layer = Image.new("RGBA", mask.size, color)
    layer.putalpha(mask)
    return layer


def put(im, layer, x, y, scale=1.0):
    if scale <= 0:
        return
    if abs(scale - 1) > 0.0005:
        w, h = layer.size
        layer = layer.resize((max(1, round(w * scale)), max(1, round(h * scale))), R)
        x += (w - layer.width) / 2
        y += (h - layer.height) / 2
    im.paste(layer, (round(x), round(y)), layer)


def text(im, x, y, *args, **kw):
    put(im, glyph(*args, **kw), x, y)


def rgb(hexcode):
    return tuple(bytes.fromhex(hexcode[1:]))


def streaks(im, start, end, half, color, seed, opacity=1):
    # 随笔触方向铺开的墨绿线条。
    rng = Random(seed)
    overlay = Image.new("RGBA", im.size)
    d = ImageDraw.Draw(overlay)
    dx, dy = end[0] - start[0], end[1] - start[1]
    for _ in range(round(half * 16)):
        q = rng.gauss(0, 0.57)
        a, b = rng.uniform(-0.16, 0.65), rng.uniform(0.68, 1.16)
        alpha = int(180 * opacity * max(0, 1 - abs(q)) ** 1.5 * rng.uniform(0.35, 1))
        if alpha:
            points = [
                (start[0] + v * dx, start[1] + v * dy + q * half + rng.uniform(-0.036, 0.036) * half)
                for v in (a, b)
            ]
            d.line(points, fill=(*rgb(color), alpha), width=rng.choice([1, 1, 2, 4]))
    im.paste(overlay, (0, 0), overlay)


@lru_cache(2)
def base(shoulders):
    rng = np.random.default_rng(59)
    y, x = np.ogrid[:H, :W]
    sheen = np.exp(-((x - 924) ** 2 + (y - 488) ** 2) / (2 * 376**2))[:, :, None]
    val = np.array([8, 22, 30]) + sheen * np.array([0, 40, 28]) + rng.normal(0, 3.3, (H, W, 1))
    im = Image.fromarray(np.clip(val, 0, 255).astype("uint8"))
    art = poster()
    for yy in (0, 100):
        streaks(im, (775, 256 + yy), (1140, 38 + yy), 65, TEAL, 51 + yy, 0.47)
    streaks(im, (253, 900), (1160, 526), 112, "#007769", 161, 0.7)
    streaks(im, (-150, 1900), (650, 1690), 115, "#008374", 52, 0.85)
    streaks(im, (460, 2020), (1350, 1685), 119, "#00957D", 53, 0.70)
    header(im)
    edge = art["edge"]
    blank = art["paper"]
    paper = Image.new("RGB", (W, 1020))
    for k in range(15):
        paper.paste(blank if k % 2 == 0 else ImageOps.flip(blank), (0, k * 70))
    im.paste(paper.crop((0, 0, W, 877)), (0, 894))
    im.paste(edge, (0, 820), edge)
    lower_edge = edge.rotate(180)
    im.paste(lower_edge, (0, 1768), lower_edge)
    # 余下的底边铺上短斜纹。
    d = ImageDraw.Draw(im)
    for i in range(3):
        x0 = 912 + i * 36
        d.polygon([(x0, 1883), (x0 + 17, 1844), (x0 + 37, 1844), (x0 + 20, 1883)], fill=LIME)
    return im


@lru_cache(None)
def inkstroke(width, height, color, seed, tilt):
    rng = Random(seed)
    layer = Image.new("RGBA", (width, height))
    d = ImageDraw.Draw(layer)
    for j in range(height * 2):
        h = j / 2
        q = (h - height * 0.5) / (0.5 * height)
        left = width * (0.02 + 0.04 * abs(q) + 0.01 * rng.random() + 0.048 * rng.random() * q**4)
        right = width * (0.98 - 0.026 * abs(q) - 0.025 * rng.random() - 0.1 * rng.random() * q**4)
        if abs(q) > 0.85 and rng.random() < 0.34:
            continue
        d.line((left, h, right, h - rng.random() * 1.8), fill=color, width=2)
    return layer.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True)


@lru_cache(None)
def ring():
    # 用独立鬃毛线刻出笔锋和稀疏的外缘。
    size = 494
    layer = Image.new("RGBA", (size * 2, size * 2))
    d = ImageDraw.Draw(layer)
    rng = Random(120)
    for j in range(330):
        off = rng.uniform(-32, 32)
        a = rng.uniform(-14, 45) if abs(off) < 24 else rng.uniform(-18, 126)
        b = rng.uniform(320, 365) if abs(off) < 15 else rng.uniform(200, 358)
        pts = []
        for deg in np.arange(a, b, 1.8):
            theta = radians(deg - 46)
            radius = 175 + off * (1 - 0.74 * (deg / 370) ** 2) + rng.uniform(-1.4, 1.4)
            yy = radius * sin(theta)
            pts.append((2 * (243 + radius * cos(theta) - 0.14 * yy), 2 * (248 + yy)))
        d.line(
            pts,
            fill=rng.choice([TEAL, "#007264", "#009785", "#00796B", "#009579"]),
            width=rng.randrange(1, 6) if abs(off) > 23 else 6,
        )
    return layer.resize((size, size), R)


@lru_cache(None)
def check(progress=1.0):
    # 单笔两段。前段厚重，抬笔时逐渐收尖，最后一笔越过圆环。
    im = Image.new("RGBA", (455 * 2, 372 * 2))
    d = ImageDraw.Draw(im)
    rng = Random(39)
    for j in range(245):
        off = rng.uniform(-1, 1)
        a = rng.uniform(0, 0.03) + rng.random() * 0.13 * off**4
        b = rng.uniform(0.95, 1.0) - rng.random() * 0.1 * off**4
        points = []
        for v in np.linspace(a, b, 100):
            if v < 0.32:
                q = v / 0.32
                x = 38 + 98 * q + 36 * off
                y = 191 + 147 * q - 23 * off - 18 * q * (1 - q)
            else:
                q = (v - 0.32) / 0.68
                x = 136 + 298 * q + 36 * off * (1 - q)
                y = 338 - 323 * q - 23 * off * (1 - q) - 31 * sin(q * pi)
            pt = (2 * (x + rng.uniform(-1.5, 1.5)), 2 * (y + rng.uniform(-1.2, 1.2)))
            if v <= progress:
                points.append(pt)
        pigment = rng.choice([LIME, "#DFFD48", "#DCFB5C"])
        if len(points) > 1:
            d.line(points, fill=pigment, width=5 if abs(off) < 0.91 else 2)
    return im.resize((455, 372), R)


def hero(im, t, title):
    # 标题先落位，打勾与第二拍对齐。
    q = out(p(t, 0, 0.27))
    text(im, 62 - (1 - q) * 34, 149 + (1 - q) * 32, title, 911, 217, WHITE, 0.18, 3.5, 1)
    mark = inkstroke(741, 100, TEAL, 5, 6)
    w = round(mark.width * out(p(t, 0.16, 0.37)))
    if w:
        put(im, mark.crop((0, 0, w, mark.height)), -89, 634)
    f = p(t, 0.25, 0.32)
    if f:
        word = glyph("完成", 593, 288, LIME, 0.185, 4, 1)
        put(
            im,
            word,
            32 - 54 * (1 - out(f)),
            409 + 72 * (1 - out(f)),
            1 - 0.32 * (1 - out(f)) + 0.096 * sin(pi * f),
        )
    a = p(t, 0.315, 0.44)
    if a:
        imring = ring()
        if a < 1:
            m = Image.new("L", imring.size)
            ImageDraw.Draw(m).pieslice((-130, -130, 624, 624), -65, -65 + 360 * ease(a), fill=255)
            imring = imring.copy()
            imring.putalpha(ImageChops.multiply(m, imring.getchannel("A")))
        put(im, imring, 556, 344)
    u = p(t, 0.62, 0.31)
    if u:
        put(im, check(u), 608, 358)
    burst(im, p(t, 0.89, 0.42), 1010, 406, 45, (-150, 96))


def burst(im, u, cx, cy, seed, angles):
    if u == 0 or u == 1:
        return
    d = ImageDraw.Draw(im)
    rng = Random(seed)
    for _ in range(23):
        rad = radians(rng.uniform(*angles))
        unit = np.array([cos(rad), sin(rad)])
        c0 = np.array([cx, cy]) + unit * (12 + out(u) * rng.uniform(50, 156))
        c1 = c0 + unit * rng.uniform(12, 56) * (1 - u)
        d.line(
            [tuple(c0), tuple(c1)],
            fill=rng.choice([LIME, WHITE, TEAL]),
            width=round(1 + rng.random() * 9 * (1 - u)),
        )


@lru_cache(32)
def tag(j, title, done, sw, sh):
    tile = Image.new("RGB", (sw, sh), TEAL if done else LIME)
    shade = "#00594F" if done else "#D4ED40"
    d = ImageDraw.Draw(tile)
    d.polygon([(0, sh), (0, sh - 36), (sw, sh - 66), (sw, sh)], fill=shade)
    color = WHITE if done else INK
    serial = f"{j:02d}"
    text(tile, 13, 14, serial, min(100, 53 + 22 * (len(serial) - 2)), 46, color, 0.14, digits=True)
    size = 31 if sh == 132 else 40
    # 宽卡片用单行，长标题在窄卡片里平分成两行。
    if len(title) * 19 > sw - 26:
        half = (len(title) + 1) // 2
        for k, part in enumerate((title[:half], title[half:])):
            width = min(sw - 26, len(part) * 26)
            text(tile, (sw - width) // 2, sh - 65 + 29 * k, part, width, 25, color, 0.045)
    else:
        width = min(sw - 26, len(title) * (size + 1))
        text(tile, (sw - width) // 2, sh - size - 17, title, width, size, color, 0.045)
    if done:
        tick = check().resize((48, 40), R)
        tile.paste(tick, (sw - 61, 15), tick)
    else:
        d.polygon([(sw - 47, 14), (sw - 47, 55), (sw - 15, 34)], fill=INK)
    return tile


def progress(total, t):
    q = ease(p(t, 0.065, 0.26))
    if q > 0.93:
        return total, 100, 1.0
    return total - 1, min(99, round(100 * (total - 1 + q) / total)), q


def check_timing(cards, intro_seconds):
    """复用片头分页和结尾计时规则，只读素材信息，不进入编码流程。"""
    if not POSTER.is_file():
        raise FileNotFoundError(f"缺少完成动画底图 {POSTER}")
    opening = Slate(range(0, len(cards), PAGE), round(intro_seconds * FPS), "动作预览")
    closing = Closing(cards)
    body = sum(c.n for c in cards)
    total = opening.n + body + closing.n
    print(
        f"合辑预计 {total / FPS:.2f} 秒（{total} 帧），片头 {opening.n / FPS:.2f} 秒，"
        f"跟练 {body / FPS:.2f} 秒，结尾「{closing.title}完成」{closing.n / FPS:.2f} 秒。"
    )
    return total


def board(im, t, total, items):
    completed, num, q = progress(total, t)
    done = completed == total
    text(im, 54, 934, f"{completed:02d}", 153, 121, TEAL, 0.155, digits=True)
    text(im, 212, 949, "/", 43, 101, INK, 0, digits=True)
    text(im, 265, 956, f"{total:02d}", 104, 91, INK, 0.15, digits=True)
    text(im, 396, 1002, "全部动作完成" if done else "即将完成", 255 if done else 170, 42, INK, 0.11)
    number_w = {1: 59, 2: 121, 3: 161}[len(str(num))]
    text(im, 958 - number_w, 954, str(num), number_w, 95, TEAL, 0.14, digits=True)
    text(im, 960, 984, "%", 61, 64, TEAL, 0.15, digits=True)
    d = ImageDraw.Draw(im)
    # 动作很多时改为连续进度条，避免窄到不可辨认的分隔。
    cells = total if total <= 32 else 1
    for k in range(cells):
        x = 52 + round(980 * k / cells)
        cell_w = round(980 * (k + 1) / cells) - round(980 * k / cells) - 9

        def bar(f, col):
            v = cell_w * f
            d.polygon([(x, 1125), (x + 10, 1097), (x + 10 + v, 1097), (x + v, 1125)], fill=col)

        bar(1, "#c4c6d2")
        filled = q if k == cells - 1 else 1
        if cells == 1:
            filled = (total - 1 + q) / total
        if filled:
            bar(filled, TEAL)
    for j, title, x, y, w, h in items:
        tile = tag(j, title, j <= completed, w, h)
        if j == total:
            beat = sin(pi * p(t, 0.175, 0.28)) ** 2
            s = 1 + min(0.095, 18 / w) * beat
            tile = tile.resize((round(w * s), round(h * s)), R)
            x -= round((tile.width - w) / 2)
            y -= round(13 * beat)
        im.paste(tile, (x, y))
    layout.rect(d, 54, 1491, 970, 3, "#1d2433")


def invite(im, t):
    # 收藏文字以短距离上移入场，结束留出静止阅读时间。
    u = p(t, 1.03, 0.34)
    if u == 0:
        return
    rise = round(70 * (1 - out(u)))
    strip = inkstroke(385, 79, LIME, 62, 2)
    n = round(strip.width * out(p(t, 1.14, 0.37)))
    if n:
        put(im, strip.crop((0, 0, n, strip.height)), 124, 1596 + rise)
    layer = Image.new("RGBA", (970, 130))
    d = ImageDraw.Draw(layer)
    d.polygon([(23, 19), (93, 19), (81, 108), (48, 84), (10, 108)], fill=TEAL)
    d.line([(31, 54), (43, 68), (70, 40)], fill=WHITE, width=8, joint="curve")
    text(layer, 110, 22, "收藏起来，下次接着练", 829, 85, INK, 0.12, 0, 1)
    layer.putalpha(layer.getchannel("A").point(lambda i: round(i * min(1, u * 2.2))))
    put(im, layer, 55, 1555 + rise)


class Closing:
    n = END
    label = "全部完成"
    lines = ()
    cues = ()

    def __init__(self, cards):
        if not cards:
            raise ValueError("结尾至少需要一个动作")
        self.total = len(cards)
        _, area, self.title = section(c.profile for c in cards)
        self.shoulders = area == "SHOULDER"
        # 显示本次实际的动作顺序和编号，超过一屏只列最后十项，总数仍含全片。
        visible = cards[-PAGE:]
        count = len(visible)
        cols = count if count <= 5 else (count + 1) // 2
        w = round(990 / cols) - 14
        h = 176 if count <= 5 else 132
        self.items = []
        for i, c in enumerate(visible):
            row, col = divmod(i, cols)
            cells = min(cols, count - row * cols)
            x = round((W - (w + 14) * cells + 14) / 2) + col * (w + 14) + 1
            y = 1221 if count <= 5 else 1171 + 145 * row
            short = None if getattr(c, "reference_name", "") else SHORT.get(c.profile)
            name = short or " ".join(label(c).split()) or "动作示范"
            self.items.append((self.total - count + i + 1, name, x, y, w, h))

    def compose(self, pcm):
        for frame in range(self.n):
            im = base(self.shoulders).copy()
            t = frame / FPS
            hero(im, t, self.title)
            board(im, t, self.total, self.items)
            invite(im, t)
            yield frame, layout.to420(im)
