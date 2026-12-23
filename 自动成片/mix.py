"""整条时间线只混音一次。独立视频从连续母带取样，单独处理端点。"""

import argparse
import json
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from scipy.io import wavfile

from media import speech_regions
from studio import HERE, RATE, SPF

DEFAULT_BGM = HERE / "配乐" / "起势-96BPM.wav"
INTRO_SECONDS = 2.5
DUCK_DB = 11
TARGET = "loudnorm=I=-16:TP=-1.9:LRA=11:print_format=json"


def options(parser):
    parser.add_argument("--bgm", type=Path, help="指定背景音乐，省略时使用内置《起势》")
    parser.add_argument("--intro-seconds", type=seconds, default=INTRO_SECONDS, help="片头总秒数，默认 2.5")


def seconds(value):
    n = float(value)
    if not math.isfinite(n) or n <= 0:
        raise argparse.ArgumentTypeError("片头秒数须为正数")
    return n


def run(*args):
    import shutil
    tool = shutil.which("ffmpeg")
    if not tool:
        from imageio_ffmpeg import get_ffmpeg_exe
        tool = get_ffmpeg_exe()
    flags = ["-nostdin", "-hide_banner", "-nostats"]
    result = subprocess.run([tool, *flags, *args], capture_output=True)
    report = result.stderr.decode("utf8", "replace")
    if result.returncode:
        raise ValueError(f"{tool} 处理音频失败\n{report[-500:]}")
    return result.stdout, report


def probe(path):
    import av

    with av.open(str(path)) as media:
        if not media.streams.audio:
            raise ValueError(f"文件没有音轨 {path}")
        stream = media.streams.audio[0]
        length = (float(stream.duration * stream.time_base) if stream.duration is not None
                  else (media.duration or 0) / av.time_base)
        return {"channels": stream.channels, "sample_rate": str(stream.rate), "duration": f"{length:.6f}"}


def meter(path):
    _, report = run(
        "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-"
    )

    def value(name):
        found = re.findall(r"\b" + name + r":\s+(-?[\d.]+|-inf)\s", report)
        if not found:
            raise ValueError(f"无法测量音量 {path}")
        return float(found[-1]) if found[-1] != "-inf" else None

    return {"LUFS": value("I"), "LRA": value("LRA"), "dBTP": value("Peak")}


def select_bgm(path=None):
    chosen = (Path(path).expanduser() if path is not None else DEFAULT_BGM).resolve()
    if not chosen.is_file():
        raise FileNotFoundError(f"找不到{'指定' if path is not None else '默认'}配乐 {chosen}")
    stats = {**probe(chosen), **meter(chosen)}
    if stats["dBTP"] is None or stats["dBTP"] < -68:
        raise ValueError(f"配乐无有效声音 {chosen}")
    print("背景音乐", chosen, stats["LUFS"], "LUFS", flush=True)
    return chosen, stats


def loop(track, size, seamless=False):
    length = track.shape[1]
    if not length:
        raise ValueError("配乐解码后为空")
    if length >= size:
        return track[:, :size].copy()
    overlap = 0 if seamless else min(round(0.12 * RATE), length // 5)
    out = np.empty((2, size), np.float32)
    out[:, :length] = track
    pos = length
    curve = np.linspace(0, np.pi / 2, overlap, dtype=np.float32)
    while pos < size:
        if overlap:
            out[:, pos - overlap : pos] *= np.cos(curve)
            out[:, pos - overlap : pos] += track[:, :overlap] * np.sin(curve)
        count = min(length - overlap, size - pos)
        out[:, pos : pos + count] = track[:, overlap : overlap + count]
        pos += count
    return out


def duck(track, regions):
    """提前 120 ms 压低音乐，尾音后保持 200 ms，再用 500 ms 平滑恢复。"""
    gain = np.ones(track.shape[1], np.float32)
    floor = 10 ** (-DUCK_DB / 20)
    for a, b in regions:
        i = max(0, round(a * RATE))
        j = min(len(gain), round((b + 0.20) * RATE))
        if j <= i:
            continue
        gain[i:j] = floor
        for ramp, start, stop in [(0.12, i, -1), (0.50, j, 1)]:
            span = round(ramp * RATE)
            section = gain[max(0, start - span) : start][::-1] if stop < 0 else gain[start : start + span]
            smooth = (1 - np.cos(np.arange(len(section), dtype=np.float32) * np.pi / span)) / 2
            np.minimum(section, floor + (1 - floor) * smooth, out=section)
    track *= gain


def fade(track, start, end):
    for data, duration in [(track, start), (track[:, ::-1], end)]:
        count = min(round(duration * RATE), track.shape[1] // 2)
        data[:, :count] *= np.linspace(0, 1, count, dtype=np.float32)


def master(folder, voice, bed, voice_db, music_db, size):
    # 预留总线余量，只在少数峰值过高时限制瞬态，补偿滤镜延迟。
    bus = folder / "总线.wav"
    chain = (
        f"[0:a]volume={voice_db:.3f}dB[v];[1:a]volume={music_db:.3f}dB[m];"
        "[v][m]amix=inputs=2:normalize=0:duration=first,"
        "alimiter=limit=0.309:attack=5:release=75:level=0:latency=1"
    )
    run("-i", voice, "-i", bed, "-filter_complex", chain, "-c:a", "pcm_f32le", bus)
    _, log = run("-i", bus, "-af", TARGET, "-f", "null", "-")
    measured = json.loads(log[log.rfind("{") : log.rfind("}") + 1])
    if not math.isfinite(float(measured["input_i"])):
        raise ValueError("成片有效音频不足，请检查配乐开头是否有长时间静音")
    second = (
        f"{TARGET}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true,aresample={RATE},apad,atrim=end_sample={size}"
    )
    raw, log = run("-i", bus, "-af", second, "-ar", str(RATE), "-ac", "2", "-f", "f32le", "-")
    result = json.loads(log[log.rfind("{") : log.rfind("}") + 1])
    pcm = np.frombuffer(raw, dtype="<f4").reshape(size, 2).T
    if not np.isfinite(pcm).all():
        raise ValueError("混音电平异常")
    return pcm, result


def program(cards, opening, closing, bgm=None):
    path, stats = bgm if isinstance(bgm, tuple) else select_bgm(bgm)
    counts = [opening, *(c.n for c in cards), closing]
    edges = np.cumsum([0, *counts]) * SPF
    size = int(edges[-1])
    print("正在检测原声中的口播并混音", flush=True)
    with TemporaryDirectory(prefix="跟练混音-") as tmp:
        folder = Path(tmp)
        voice, bed = folder / "原声.wav", folder / "配乐.wav"
        dry = np.zeros((size, 2), np.float32)
        for i, card in enumerate(cards, 1):
            arr = card.audio()
            if arr.shape != (2, card.n * SPF):
                raise ValueError(card.label + " 音频采样数错误")
            dry[edges[i] : edges[i + 1]] = arr.T
        wavfile.write(voice, RATE, dry)
        del dry
        source = meter(voice)
        mono, _ = run("-i", voice, "-ac", "1", "-ar", "16000", "-f", "f32le", "-")
        regions, detector = speech_regions(np.frombuffer(mono, dtype="<f4"))
        del mono
        raw, _ = run(
            "-i",
            path,
            "-map",
            "0:a:0",
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-t",
            str(size / RATE),
            "-f",
            "f32le",
            "-",
        )
        music = np.frombuffer(raw, dtype="<f4").reshape(-1, 2).T
        track = loop(music, size, path == DEFAULT_BGM)
        del raw, music
        duck(track, regions)
        fade(track, 0.012, 0.5)
        wavfile.write(bed, RATE, track.T)
        del track
        # 以整段口播的响度定一个固定增益，保留各段之间的强弱关系。
        voice_db = min(18 if regions else 0, -22 - source["LUFS"])
        music_i = stats["LUFS"] if stats["LUFS"] > -70 else stats["dBTP"] - 10
        music_db = (-27 if regions else -22) - music_i
        pcm, normalized = master(folder, voice, bed, voice_db, music_db, size)
    log = {
        "文件": str(path),
        "内置": path == DEFAULT_BGM,
        "配乐原始读数": stats,
        "原声读数": source,
        "人声判断": detector,
        "人声时降低dB": DUCK_DB,
        "人声区间秒": [[round(a, 3), round(b, 3)] for a, b in regions],
        "原声增益dB": round(voice_db, 2),
        "配乐基础增益dB": round(music_db, 2),
        "总线归一化": normalized,
    }
    print(f"{detector}，{len(regions)} 段人声，归一化 {normalized['normalization_type']}", flush=True)
    return pcm, edges, log


def excerpt(pcm, edges, index):
    clip = pcm[:, edges[index] : edges[index + 1]].copy()
    fade(clip, 0.006, 0.045)
    return clip
