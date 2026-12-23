"""合辑及单片编码与帧校验。"""
from pathlib import Path
import sys
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from fractions import Fraction

import av
import numpy as np
from PIL import Image

import layout
from timeline import FPS, RATE, TIME_BASE, SPF, require


def codec(cpu):
    if not cpu and sys.platform != "darwin":
        try:
            encoder = av.CodecContext.create("h264_nvenc", "w")
            encoder.width = layout.W
            encoder.height = layout.H
            encoder.pix_fmt = "yuv420p"
            encoder.time_base = TIME_BASE
            encoder.open()
            return "h264_nvenc"
        except (av.error.FFmpegError, ValueError, RuntimeError) as err:
            print("硬件编码不可用，将使用 CPU", err)
    return "libx264"


def test_file(file, count):
    with av.open(str(file)) as video:
        v = video.streams.video[0]
        a = video.streams.audio[0]
        require(
            (v.width, v.height, v.average_rate, v.frames) == (1080, 1920, 30, count),
            f"画幅或帧数错误 {file}",
        )
        require(
            a.rate == RATE
            and a.channels == 2
            and abs(a.duration * a.time_base - count / FPS) < 0.002,
            f"音频时长异常 {file}",
        )
        packets = 0
        for p in video.demux(v):
            if p.dts is None:
                continue
            require(
                p.pts * p.time_base == Fraction(packets, FPS),
                f"帧时间异常 {file} {packets}",
            )
            packets += 1
        require(packets == count, "未写全视频帧")


class Sound:
    def __init__(self, container):
        self.container = container
        self.stream = container.add_stream("aac", rate=RATE)
        self.stream.layout = "stereo"
        self.stream.bit_rate = 192000
        self.pos = 0

    def write(self, pcm):
        a = av.AudioFrame.from_ndarray(
            np.ascontiguousarray(pcm), format="fltp", layout="stereo"
        )
        a.sample_rate = RATE
        a.pts = self.pos
        a.time_base = Fraction(1, RATE)
        self.pos += a.samples
        self.container.mux(self.stream.encode(a))

    def finish(self):
        self.container.mux(self.stream.encode())


@contextmanager
def movie(path, count):
    """只在编码和时间检查都通过后替换同名成片。"""
    with TemporaryDirectory(prefix=".build-", dir=path.parent) as folder:
        temp = Path(folder) / path.name
        with av.open(
            str(temp),
            "w",
            options={"movflags": "+faststart", "movie_timescale": str(RATE)},
        ) as out:
            yield out
        test_file(temp, count)
        temp.replace(path)


def encode(c, pcm, file, encoder):
    with movie(file, c.n) as out:
        s = out.add_stream(encoder, rate=FPS)
        s.width = layout.W
        s.height = layout.H
        s.pix_fmt = "yuv420p"
        s.codec_context.colorspace = 1
        s.codec_context.color_trc = 1
        s.codec_context.color_primaries = 1
        s.options = {
            "g": "60",
            "bf": "0",
            **(
                {"preset": "p5", "cq": "17", "b": "0", "rc": "vbr", "tune": "hq"}
                if encoder == "h264_nvenc"
                else {"preset": "veryfast", "crf": "16", "threads": "6"}
            ),
        }
        audio = Sound(out)
        for i, yuv in c.compose(pcm):
            frame = av.VideoFrame.from_ndarray(yuv, format="yuv420p")
            frame.pts = i
            frame.time_base = TIME_BASE
            out.mux(s.encode(frame))
            audio.write(pcm[:, i * SPF : (i + 1) * SPF])
        out.mux(s.encode())
        audio.finish()


def combine(cards, files, sounds, output):
    """复用已编码的视频帧。用连续的原声采样生成一条 AAC，避免分段编码间隙。"""
    with movie(output, sum(c.n for c in cards)) as out:
        vs = None
        total = 0
        for c, file, pcm in zip(cards, files, sounds, strict=True):
            with av.open(str(file)) as f:
                v = f.streams.video[0]
                if vs is None:
                    vs = out.add_stream_from_template(v)
                    extra = v.codec_context.extradata
                    audio = Sound(out)
                require(v.codec_context.extradata == extra, "片段编码参数不一致")
                step = TIME_BASE / v.time_base
                require(step.denominator == 1, "时间基准不兼容")
                step = int(step)
                n = 0
                for packet in f.demux(v):
                    if packet.dts is None:
                        continue
                    require(
                        packet.dts == packet.pts == n * step
                        and (n or packet.is_keyframe),
                        "拼接处关键帧或时间有误",
                    )
                    packet.dts = packet.pts = total * step
                    packet.stream = vs
                    out.mux(packet)
                    audio.write(pcm[:, n * SPF : (n + 1) * SPF])
                    n += 1
                    total += 1
                require(n == c.n, c.label + " 帧数有误")
        audio.finish()


def sheet(posters, output):
    cols = min(5, len(posters))
    rows = (len(posters) + cols - 1) // cols
    im = Image.new("RGB", (cols * 336 + 12, rows * 588 + 12), "#282b36")
    for n, pic in enumerate(posters):
        im.paste(pic, (12 + n % cols * 336, 12 + n // cols * 588))
    im.save(output, quality=96, subsampling=0)
