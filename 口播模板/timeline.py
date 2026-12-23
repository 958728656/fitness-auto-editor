"""公共时间基准、字幕及时间表写入。"""
import csv
from fractions import Fraction


FPS = 30
RATE = 44100
SPF = RATE // FPS
TIME_BASE = Fraction(1, FPS)


def require(value, message):
    if not value:
        raise ValueError(message)


def tc(f):
    ms = f * 1000 // FPS
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def write_srt(path, lines):
    path.write_text(
        "\n".join(
            f"{j+1}\n{tc(a)} --> {tc(b)}\n{text}\n"
            for j, (a, b, text) in enumerate(lines)
        ),
        encoding="utf-8-sig",
    )


def index(out, name, cards):
    with (out / "动作与口播时间表.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "动作",
                "连看起点",
                "单片起点",
                "单片终点",
                "源片起点",
                "源片终点",
                "字幕",
                "要点序号",
                "标签",
                "笔记归纳",
            ]
        )
        base = 0
        lines = []
        for c in cards:
            lines.extend((a + base, b + base, text) for a, b, text in c.lines)
            for a, b, k, text in c.cues:
                pos, x, y = next(
                    seg for seg in c.parts if seg[0] <= a < seg[0] + seg[2] - seg[1]
                )
                writer.writerow(
                    [
                        c.label,
                        tc(a + base),
                        tc(a),
                        tc(b),
                        tc(x + a - pos),
                        tc(x + b - pos),
                        text,
                        k + 1,
                        *c.notes[k],
                    ]
                )
            base += c.n
    write_srt(out / "字幕" / (name + ".srt"), lines)
