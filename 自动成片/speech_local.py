"""以独立进程加载本机 Whisper。整个批次只加载一次模型，不下载或上传文件。"""

import json
import os
from pathlib import Path
import re
import sys
import warnings
import numpy as np
from scipy.signal import resample_poly
from opencc import OpenCC

_converter = OpenCC("t2s")


def simplified(text):
    return _converter.convert(text)


def main():
    warnings.filterwarnings("ignore", message="Failed to launch Triton kernels.*")
    from faster_whisper import WhisperModel
    import ctranslate2

    local = Path(__file__).resolve().parents[1] / "运行环境/语音/small"
    if not (local / "model.bin").is_file():
        raise FileNotFoundError("缺少语音模型，请先运行对应平台的安装与自检入口")
    use_int8 = "--cpu" not in sys.argv and "int8" in ctranslate2.get_supported_compute_types("cpu")
    model = WhisperModel(str(local), device="cpu", compute_type="int8" if use_int8 else "float32",
                         cpu_threads=min(6, os.cpu_count() or 4), local_files_only=True)
    for path in json.loads(Path(sys.argv[1]).read_text("utf8")):
        p = Path(path)
        data = np.load(p, mmap_mode="r", allow_pickle=False)
        audio = resample_poly(data.mean(axis=0), 160, 441).astype("f4")
        pred, _ = model.transcribe(
            audio,
            language="zh",
            temperature=0.0,
            condition_on_previous_text=False,
            word_timestamps=True,
            initial_prompt="健身训练。哑铃，肩胛骨，三角肌，侧平举，史密斯，绳索，斜方肌，对握哑铃飞鸟，正手飞鸟，屈髋，俯身哑铃提拉，卧推，夹胸，引体向上，高位下拉，划船，弯举，臂屈伸，深蹲，硬拉，臀推，腿举，提踵，卷腹，平板支撑。",
        )
        cues = []
        for item in pred:
            segment = dict(text=item.text, avg_logprob=item.avg_logprob, no_speech_prob=item.no_speech_prob,
                           start=item.start, end=item.end,
                           words=[dict(word=w.word, start=w.start, end=w.end) for w in (item.words or [])])

            def normalize(s):
                s = simplified(s.strip()).replace(",", "，").replace("?", "？")
                return re.sub(r"中立[为围](?=上|置|时|，|。|$)", "中立位", s)

            content = normalize(segment["text"])
            if (
                not content
                or segment["avg_logprob"] < -1.25
                or (segment["no_speech_prob"] > 0.6 and segment["avg_logprob"] < -0.65)
            ):
                continue
            if re.search("字幕由|请不吝|订阅|点赞转发|明镜与点点|关注我的频道|Amara", content, re.I):
                continue
            if len(cues) >= 2 and cues[-1][2] == content == cues[-2][2]:
                continue
            a, b = segment["start"], segment["end"]
            if np.max(np.abs(audio[int(a * 16000) : int(b * 16000)]), initial=0) < 0.002:
                continue
            # 按实际字词时间定位短句，避免整段识别文本按字数匀分。
            words = segment.get("words", [])
            pieces = []
            begin = a
            buffer = ""
            for j, w in enumerate(words):
                buffer += w["word"]
                end = w["end"]
                gap = words[j + 1]["start"] - end if j + 1 < len(words) else 0
                last = j + 1 == len(words)
                if last or (
                    end - begin >= 0.75
                    and (
                        len(buffer) >= 16
                        or gap > 0.32
                        or re.search(r"[，,。！？!?]$", buffer)
                        and len(buffer) >= 6
                    )
                ):
                    if end > begin and normalize(buffer):
                        pieces.append([begin, end, normalize(buffer)])
                        buffer = ""
                        if not last:
                            begin = max(end, words[j + 1]["start"])
            if b > a:
                cues.extend(pieces if pieces and not buffer.strip() else [[a, b, content]])
        p.with_suffix(".json").write_text(json.dumps(cues, ensure_ascii=False), "utf8")
        print("完成本机转写", p.stem, len(cues), "段", flush=True)


if __name__ == "__main__":
    main()
