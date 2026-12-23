"""从独立稿件、字幕轨、音轨或画面建立本期的讲解时间线。"""

from collections import defaultdict
import json
import re
import subprocess
import sys
import numpy as np

from studio import HERE, FPS, SPF
from captions import align, dress, read_script, timed_lines
from smartcut import chapters, plan
from media import Clip, duration_match, embedded, probe, read_audio


class Unit:
    def __init__(self, spec, audiofile):
        self.spec = spec
        self.audiofile = audiofile
        self.original, self.start, self.rate = probe(spec.path)
        self.n = self.original
        self.origin = ""
        self.warnings = []
        self.lines = []
        self.synthetic = False
        self.tc = []
        self.plain = ""

    def samples(self):
        return np.load(self.audiofile, mmap_mode="r", allow_pickle=False)

    def store(self, samples, external):
        if external:
            extra = (samples.shape[1] + SPF - 1) // SPF - self.n
            if extra > 1:
                self.n += extra
                self.warnings.append(f"独立口播较长，末帧延长 {extra / FPS:.2f} 秒以保留完整讲解")
            elif extra < -FPS:
                self.warnings.append(f"配音短于视频 {-extra / FPS:.2f} 秒，尾部保留示范画面")
        pcm = duration_match(samples, self.n)
        self.silent = np.max(np.abs(pcm), initial=0) < 1.0e-5
        if self.silent:
            pcm = np.zeros_like(pcm)
        np.save(self.audiofile, pcm)

    def name(self):
        return self.spec.path.name


def grouped(units, field):
    files = defaultdict(list)
    for u in units:
        path = getattr(u.spec, field)
        if path:
            files[path].append(u)
    return files.items()


def load_sound(units):
    for file, group in grouped(units, "voice"):
        print("配音", file.name, flush=True)
        samples = read_audio(file)
        if not samples.shape[1]:
            raise ValueError(f"独立口播没有音轨 {file}")
        sample = 0
        for j, u in enumerate(group):
            end = sample + u.n * SPF if j + 1 < len(group) else samples.shape[1]
            u.store(samples[:, sample:end], True)
            sample = end
    for u in units:
        if not u.spec.voice:
            u.store(read_audio(u.spec.path, u.start, u.n * SPF), False)


def distribute(group, lines):
    start = 0
    for u in group:
        stop = start + u.n
        u.lines = [
            (max(start, a) - start, min(stop, b) - start, s) for a, b, s in lines if a < stop and b > start
        ]
        start = stop


def separate_script(text, group):
    """优先识别分段稿件的文件名、编号标题或每个视频一段的空行。"""
    blocks = [s.strip() for s in re.split(r"\n\s*\n", text) if s.strip()]
    labels = [u.spec.path.stem for u in group]
    sections = [[] for _ in group]
    index = -1
    for row in text.splitlines():
        line = row.strip()
        match = next(
            (
                j
                for j, label in enumerate(labels)
                if re.match(r"^【?" + re.escape(label) + r"(?:】|[:：]|$)", line)
            ),
            None,
        )
        m = re.match(r"^(?:第|动作|视频|片段)?\s*0*(\d+)\s*(?:个动作|段|条)?[、.：:]\s*(.*)$", line)
        if match is not None:
            index = match
            line = re.sub(r"^【?" + re.escape(labels[index]) + r"(?:】|[:：])?\s*", "", line)
        elif m and 1 <= int(m[1]) <= len(group):
            index = int(m[1]) - 1
            line = m[2]
        if index >= 0 and line:
            sections[index].append(line)
    if all(sections):
        return ["\n".join(section) for section in sections]
    if len(blocks) == len(group):
        return blocks
    return []


def windows_speech(u):
    import win32com.client as com

    voice = com.Dispatch("SAPI.SpVoice")
    chinese = voice.GetVoices("Language=804")
    if not chinese.Count:
        raise ValueError("电脑未安装中文语音")
    voice.Voice = chinese.Item(0)
    file = u.audiofile.with_suffix(".wav")
    sink = com.Dispatch("SAPI.SpFileStream")
    sink.Open(str(file), 3, False)
    try:
        voice.AudioOutputStream = sink
        voice.Speak(u.plain, 16)  # 强制纯文本
    finally:
        sink.Close()
    samples = read_audio(file)
    if not samples.shape[1]:
        raise ValueError("未生成中文声音")
    u.store(samples, True)
    u.synthetic = True
    u.warnings.append("原视频静音，已使用本机中文合成朗读口播稿")


def speak(u):
    if sys.platform == "win32":
        return windows_speech(u)
    if sys.platform != "darwin":
        raise RuntimeError("本系统没有配置合成朗读")
    # 静音视频搭配纯文稿时用系统普通话朗读。正文通过 stdin 传入。
    names = subprocess.check_output(["/usr/bin/say", "-v", "?"], text=True, encoding="utf8")
    match = re.search(r"^(.+?)\s+zh[_-]CN\b", names, re.M | re.I)
    if not match:
        raise ValueError("请在 macOS 系统设置中添加普通话语音")
    output = u.audiofile.with_suffix(".aiff")
    subprocess.run(["/usr/bin/say", "-v", match[1].strip(), "-o", str(output)],
                   input=u.plain, text=True, encoding="utf8", check=True)
    samples = read_audio(output)
    if not samples.shape[1]:
        raise ValueError("未生成中文声音")
    u.store(samples, True)
    u.synthetic = True
    u.warnings.append("原视频静音，已使用本机中文合成朗读口播稿")


def load_text(units):
    for file, group in grouped(units, "text"):
        print("稿件", file.name, flush=True)
        rows, text = read_script(file)
        if not rows and not text:
            raise ValueError(f"稿件为空 {file}")
        if rows:
            lines = timed_lines(rows, sum(u.n for u in group))
            if not lines:
                raise ValueError(f"字幕时间全部超出画面 {file}")
            distribute(group, lines)
            for u in group:
                u.origin = "外部字幕 · " + file.name
        elif len(group) == 1:
            group[0].plain = text
        else:
            chunks = separate_script(text, group)
            if chunks:
                for u, chunk in zip(group, chunks):
                    u.plain = chunk
            else:
                # 共用一篇文稿时跟随全目录的音频顺序分配，不能给每条重复整篇。
                if all(u.silent for u in group):
                    from captions import split_text

                    segments = split_text(text)
                    times = np.cumsum([u.n for u in group])
                    weights = np.cumsum([len(s) for s in segments])
                    groups = np.searchsorted(
                        times,
                        (weights - np.array([len(s) for s in segments]) / 2) * times[-1] / weights[-1],
                    )
                    for j, u in enumerate(group):
                        u.plain = "\n".join(s for k, s in zip(groups, segments) if k == j)
                else:
                    distribute(group, align(text, np.concatenate([u.samples() for u in group], axis=1)))
                    for u in group:
                        u.origin = "共用文稿按原声估时 · " + file.name
                for u in group:
                    u.warnings.append("共用文稿未分段，按视频顺序和时长分配")
    for u in units:
        if u.plain:
            if u.silent:
                try:
                    speak(u)
                except Exception as e:
                    u.warnings.append(f"本机朗读不可用，保留文字和静音。{e}")
            u.lines = align(u.plain, u.samples())
            u.origin = ("本机合成朗读 · " if u.synthetic else "文稿按原声估时 · ") + u.spec.text.name
        elif not u.spec.text and not u.spec.voice:
            u.lines = timed_lines(embedded(u.spec.path, u.start), u.n)
            if u.lines:
                u.origin = "内嵌字幕轨"


def transcribe(group, tmp):
    if not group:
        return
    print(f"在本机转写 {len(group)} 条音轨", flush=True)
    for flag in ([], ["--cpu"]):
        todo = [str(u.audiofile) for u in group if not u.audiofile.with_suffix(".json").exists()]
        if not todo:
            break
        jobs = tmp / "jobs.json"
        jobs.write_text(json.dumps(todo), "utf8")
        rc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-u", str(HERE / "speech_local.py"), str(jobs), *flag]
        )
        if rc.returncode == 0:
            break
        if not flag:
            print("本地转写中断，正在重试", flush=True)
    for u in group:
        output = u.audiofile.with_suffix(".json")
        if output.is_file():
            u.lines = timed_lines(json.loads(output.read_text("utf8")), u.n)
            if u.lines:
                u.origin = "faster-whisper small 本地转写 · " + (u.spec.voice or u.spec.path).name
        else:
            u.warnings.append("转写进程未完成，将查找画面字幕")


def ocr(u):
    """只在没有可读稿件、字幕轨和转写时尝试读取硬字幕。"""
    from rapidocr_onnxruntime import RapidOCR
    import cv2

    reader = RapidOCR(intra_op_num_threads=3, inter_op_num_threads=1)
    shots = []
    c = Clip(u, 0, u.original)
    for i, frame in c.images():
        if i % 24:
            continue
        x, y, w, h = c.box
        rgb = cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_I420)
        area = rgb[y + int(h * 0.48) : y + int(h * 0.96), x : x + w]
        spans, _ = reader(area, use_cls=False)
        words = []
        for box, s, prob in spans or []:
            center = (box[0][0] + box[1][0]) / 2
            if abs(center - w / 2) < w * 0.23 and float(prob) > 0.84 and len(re.findall("[一-龥]", s)) >= 3:
                words.append(s)
        text = "，".join(words)
        if text and shots and shots[-1][2] == text and shots[-1][1] == i:
            shots[-1][1] = i + 24
        elif text:
            shots.append([i, i + 24, text])
    if len(shots) > 1 or u.n <= 3 * FPS:
        u.lines = timed_lines(
            [(a / FPS, b / FPS, s) for a, b, s in shots if b - a < max(5 * FPS, u.n * 0.8)], u.n
        )
        if u.lines:
            u.origin = "画面字幕识别"
            u.warnings.append("画面字幕为抽样识别，时间和文字可能有误")


def prepare(specs, tmp, *, full=False):
    units = [Unit(s, tmp / f"speech_{j:03}.npy") for j, s in enumerate(specs, 1)]
    load_sound(units)
    load_text(units)
    transcribe([u for u in units if not u.lines and not u.silent and not u.spec.text], tmp)
    result = {}
    for u in units:
        if not u.lines and not u.spec.text and not u.spec.voice:
            print("检查画面字幕", u.name(), flush=True)
            try:
                ocr(u)
            except Exception as e:
                u.warnings.append(f"画面文字识别失败。{e}")
        if not u.lines:
            u.origin = "未识别出有效口播"
            u.warnings.append("没有有效口播文本，未填入推测的讲解")
        if u.silent:
            u.warnings.append("音轨静音")
        if len("".join(s for a, b, s in u.lines)) * FPS > 10 * u.n:
            u.warnings.append("稿件较密，请核对文稿和视频时长")
        cards = []
        for a, b, n, reason in chapters(u.spec.path.stem, u.lines, u.n):
            parts, lines, decision = plan(u, a, b, full)
            c = Clip(u, a, b, parts=parts)
            c.edit_reason = decision
            c.edit_mode = "完整模式" if full else "智能精剪"
            if not n and reason:
                c.warnings.append(reason + "，省略肌群图")
            dress(c, n, lines, reference_name=reason if n else "")
            if u.synthetic:
                c.theme["署名"] = "口播稿   /   本机合成朗读"
            cards.append(c)
        result[u.spec.path] = cards
    return result
