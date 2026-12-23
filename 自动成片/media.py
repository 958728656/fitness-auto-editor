"""按时间戳读取输入，在 30 fps 的竖屏画布中保留完整画面。"""

import re
import av
import cv2
import numpy as np
from studio import FPS, RATE, SPF, layout

W, H = layout.VW, layout.VH


def probe(file):
    with av.open(str(file)) as f:
        if not f.streams.video:
            raise ValueError(f"{file} 里没有画面")
        v = f.streams.video[0]
        rate = float(v.average_rate or v.guessed_rate or FPS)
        first = next(f.decode(v), None)
        if first is None:
            raise ValueError(f"无法解码 {file}")
        start = float(first.time or 0)
        duration = float((v.duration or 0) * v.time_base) or v.frames / rate
        if not duration:
            duration = float((f.duration or 0) / 1e6)
        if not duration:
            for j, frame in enumerate(f.decode(v), 2):
                duration = frame.time - start + 1 / rate if frame.time is not None else j / rate
        return max(1, round(duration * FPS)), start, rate


def read_audio(path, origin=None, limit=None):
    # 保留视频内部音画的起始偏移。独立音频文件从首个样本开始。
    with av.open(str(path)) as f:
        if not f.streams.audio:
            return np.zeros((2, 0), np.float32)
        audio = next(
            (
                a
                for a in f.streams.audio
                if re.search(r"口播|旁白|解说|narration|voice", a.metadata.get("title", ""), re.I)
            ),
            f.streams.audio[0],
        )
        rs = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        arrays = []
        pos = 0

        def chunks():
            for block in f.decode(audio):
                yield from rs.resample(block)
            yield from rs.resample(None)

        for frame in chunks():
            if origin is None:
                origin = frame.time or 0
            index = round((frame.time - origin) * RATE) if frame.time is not None else pos
            if abs(index - pos) < 4:
                index = pos
            if limit and index >= limit:
                break
            if index > pos:
                arrays.append(np.zeros((2, index - pos), dtype=np.float32))
                pos = index
            if index + frame.samples > pos:
                arr = frame.to_ndarray()[:, pos - index :]
                arrays.append(arr)
                pos += arr.shape[1]
            if limit and pos >= limit:
                break
        if not arrays:
            return np.zeros((2, 0), np.float32)
        return np.concatenate(arrays, axis=1)[:, :limit]


def duration_match(samples, frames):
    end = frames * SPF
    if samples.shape[1] >= end:
        return samples[:, :end]
    return np.pad(samples, ((0, 0), (0, end - samples.shape[1])))


def speech_regions(mono16):
    """只检查加入配乐前的原声。优先使用本机转写工具自带的语音检测，无需转写或下载。"""
    if not np.any(mono16):
        return [], "静音"
    try:
        from faster_whisper.vad import get_speech_timestamps

        regions = get_speech_timestamps(
            mono16,
            threshold=0.4,
            min_speech_duration_ms=90,
            min_silence_duration_ms=280,
            speech_pad_ms=55,
        )
        return [(r["start"] / 16000, r["end"] / 16000) for r in regions], "本机语音检测"
    except (ImportError, OSError, RuntimeError):
        # 精简环境没有本地语音检测组件时，仅用原声中人声频带的变化控制让位。
        from scipy.signal import butter, sosfilt

        voice = sosfilt(butter(3, [160, 4200], fs=16000, btype="bandpass", output="sos"), mono16)
        rms = np.sqrt(np.mean(np.pad(voice, (0, -len(voice) % 320)).reshape(-1, 320) ** 2, axis=1))
        gate = max(0.0008, np.percentile(rms, 95) * 0.10)
        hits = np.flatnonzero(rms > gate)
        groups = np.split(hits, np.flatnonzero(np.diff(hits) > 13) + 1)
        return [(int(g[0]) * 0.02, int(g[-1] + 1) * 0.02) for g in groups if len(g) >= 3], "原声频带估计"


def embedded(file, start):
    with av.open(str(file)) as f:
        tracks = [
            s
            for s in f.streams.subtitles
            if s.codec_context.name in {"mov_text", "srt", "subrip", "ass", "ssa", "webvtt", "text"}
        ]
        if not tracks:
            return []
        stream = next((s for s in tracks if s.language in ("zh", "zho", "chi")), tracks[0])
        lines = []
        for packet in f.demux(stream):
            if packet.pts is None or not packet.size:
                continue
            a = float(packet.pts * stream.time_base) - start
            b = a + float((packet.duration or 0) * stream.time_base)
            data = bytes(packet)
            if stream.codec_context.name == "mov_text":
                data = data[2 : 2 + int.from_bytes(data[:2], "big")]
            text = data.decode("utf8", errors="ignore")
            if stream.codec_context.name in ("ass", "ssa"):
                text = text.split(",", 8)[-1]
            if text.strip():
                lines.append((a, b, text))
        return lines


def fit_frame(frame, card, sar):
    rotation = (frame.rotation // 90) % 4
    ratio = frame.width * sar / frame.height
    if rotation % 2:
        ratio = 1 / ratio
    w = min(W, max(2, round(H * ratio / 2) * 2))
    h = min(H, max(2, round(W / ratio / 2) * 2))
    x, y = (W - w) // 2, (H - h) // 2
    card.box = (x, y, w, h)
    if (w, h) == (W, H) and not rotation:
        return frame.reformat(
            width=W, height=H, format="yuv420p", interpolation="BICUBIC", threads=2
        ).to_ndarray()
    destw, desth = (h, w) if rotation % 2 else (w, h)
    arr = frame.reformat(
        width=destw, height=desth, format="bgr24", interpolation="BICUBIC", threads=2
    ).to_ndarray()
    if rotation:
        arr = np.ascontiguousarray(np.rot90(arr, rotation))
    if x or y:
        bw, bh = max(1, min(w, round(h * W / H))), max(1, min(h, round(w * H / W)))
        ox, oy = (w - bw) // 2, (h - bh) // 2
        bg = cv2.resize(arr[oy : oy + bh, ox : ox + bw], (42, 74), interpolation=cv2.INTER_AREA)
        bg = cv2.convertScaleAbs(cv2.GaussianBlur(bg, (19, 19), 5), alpha=0.46)
        image = cv2.resize(bg, (W, H))
        image[y : y + h, x : x + w] = arr
        arr = image
    return cv2.cvtColor(arr, cv2.COLOR_BGR2YUV_I420)


class Clip:
    def __init__(self, unit, a, b, *, parts=None):
        self.unit = unit
        self.movie = unit.spec.path
        self.sound = unit.spec.voice or self.movie
        self.source_span = (a, b)
        self.parts = [(0, a, b)] if parts is None else parts
        self.n = 0
        previous = a
        for pos, start, end in self.parts:
            if pos != self.n or not previous <= start < end <= b:
                raise ValueError(f"选段时间不连续或越界 {self.movie}")
            previous = end
            self.n += end - start
        if not self.n:
            raise ValueError(f"没有可用画面 {self.movie}")
        self.poster = self.n // 2
        self.warnings = unit.warnings.copy()
        self.origin = unit.origin

    def audio(self):
        pcm = np.load(self.unit.audiofile, mmap_mode="r", allow_pickle=False)
        blocks = [pcm[:, a * SPF : b * SPF] for _, a, b in self.parts]
        if len(blocks) == 1:
            return blocks[0]
        joined = np.concatenate(blocks, axis=1)
        # 接缝两侧各淡化 4 毫秒，不改变采样数或字幕时点。
        ramp = np.linspace(0, 1, round(RATE * 0.004), dtype=np.float32)
        for pos, _, _ in self.parts[1:]:
            sample = pos * SPF
            joined[:, sample - len(ramp) : sample] *= ramp[::-1]
            joined[:, sample : sample + len(ramp)] *= ramp
        return joined

    def images(self):
        for pos, a, b in self.parts:
            for i, frame in self._decode(a, b):
                yield pos + i, frame

    def _decode(self, a, b):
        u = self.unit
        with av.open(str(self.movie)) as f:
            stream = f.streams.video[0]
            stream.thread_type = "AUTO"
            stream.codec_context.thread_count = 4
            sar = float(stream.sample_aspect_ratio or 1)
            if a and stream.start_time is not None:
                try:
                    f.seek(
                        round((u.start + min(a, u.original - 1) / FPS) / stream.time_base), stream=stream
                    )
                except av.FFmpegError:
                    f.seek(0)
            current = None
            pos = a
            last_time = None
            for j, fr in enumerate(f.decode(stream)):
                if fr.time is None:
                    t = j / u.rate
                else:
                    t = fr.time - u.start
                if current is None:
                    current = fr
                    last_time = t
                # 只对实际需要的帧执行一次尺寸变换。
                boundary = min(b, round((t + last_time) * 0.5 * FPS + 0.5))
                if pos < boundary:
                    view = fit_frame(current, self, sar)
                    while pos < boundary:
                        yield pos - a, view
                        pos += 1
                if pos >= b:
                    return
                current, last_time = fr, t
            if current is None or (
                min(b, u.original) - pos > FPS
                and last_time is not None
                and last_time + 1 / u.rate < (min(b, u.original) - 1) / FPS - 1
            ):
                raise ValueError(f"画面提前结束，检查文件完整性 {self.movie}")
            view = fit_frame(current, self, sar)
            while pos < b:
                yield pos - a, view
                pos += 1
