"""检查视频帧顺序、音轨和字幕。"""
import hashlib
import av
from timeline import require, tc


def hashes(path):
    with av.open(str(path)) as f:
        return [
            hashlib.sha256(bytes(p)).digest()
            for p in f.demux(video=0)
            if p.dts is not None
        ]


def correlation(path, pcm):
    x2 = y2 = xy = 0.0
    pos = 0
    with av.open(str(path)) as f:
        for chunk in f.decode(audio=0):
            x = pcm[:, pos : pos + chunk.samples]
            y = chunk.to_ndarray()[:, : x.shape[1]]
            x2 += float((x * x).sum())
            y2 += float((y * y).sum())
            xy += float((x * y).sum())
            pos += x.shape[1]
    require(
        pos >= pcm.shape[1] - 45 and x2 > 0 and y2 > 0,
        str(path) + " 音轨长度或电平错误",
    )
    score = xy / (x2 * y2) ** 0.5
    require(score > 0.97, str(path) + " 音轨与原声不一致")
    return round(score, 6)


def subtitles(file, lines):
    srt = file.read_text(encoding="utf-8-sig").strip().split("\n\n") if lines else []
    for j, (item, (a, b, text)) in enumerate(zip(srt, lines, strict=True), 1):
        require(
            item.splitlines() == [str(j), tc(a) + " --> " + tc(b), text],
            f"{file} 第 {j} 条字幕不一致",
        )
