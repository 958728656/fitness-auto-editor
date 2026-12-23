"""只检查公共素材与本机运行环境，不读取用户片库或输出视频。"""
import hashlib
from importlib import import_module
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

RT = Path(__file__).resolve().parent
ROOT = RT.parent
APP = ROOT / "自动成片"
sys.path.insert(0, str(APP))
MODEL = "运行环境/语音/small/model.bin"
URL = ("https://huggingface.co/Systran/faster-whisper-small/resolve/"
       "536b0662742c02347bc0e980a01041f333bce120/model.bin")


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
        return h.hexdigest()


def ensure_model(expected):
    path = ROOT / MODEL
    if path.exists():
        if digest(path) != expected:
            raise ValueError(f"语音模型校验失败，请移走此文件后重试，或放入完整模型 {path}")
        return
    print("准备 Whisper small 语音模型，首次下载约 484 MB。")
    tool = shutil.which("curl.exe" if sys.platform == "win32" else "curl")
    if tool is None:
        raise RuntimeError("没有找到 curl，请按 README 的离线方式复制语音模型。")
    part = path.with_suffix(".bin.part")
    args = [tool, "--fail", "--location", "--retry", "3", "--connect-timeout", "30",
            "--progress-bar", "--output", str(part)]
    if part.is_file() and part.stat().st_size >= 483546902:
        if digest(part) == expected:
            part.replace(path)
            return
        part.unlink()
    if part.is_file():
        args.extend(["--continue-at", "-"])
    result = subprocess.run([*args, URL])
    if result.returncode:
        raise RuntimeError(f"语音模型下载未完成，可重新运行或按 README 将模型复制到 {path}")
    if digest(part) != expected:
        part.unlink()
        raise ValueError("模型校验失败，请重新运行安装与自检。")
    part.replace(path)


def run():
    print("1/4  正在核对通用素材与模型")
    sums = json.loads((RT / "资源校验.json").read_text("utf8"))
    for name, expected in sums.items():
        if name == MODEL:
            continue
        path = ROOT / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"文件缺失或已改动，请用仓库版本核对 {name}")
    ensure_model(sums[MODEL])
    print("2/4  检查字体、动作库肌群示意、片尾和音视频工具")
    import av
    import numpy as np
    import studio
    import mix
    import ending
    import sequence
    from docx import Document
    Document()
    import media
    from speech_local import simplified

    av.codec.Codec("libx264", "w")
    av.codec.Codec("aac", "w")
    if not shutil.which("ffmpeg"):
        from imageio_ffmpeg import get_ffmpeg_exe
        get_ffmpeg_exe()
    from captions import find_profiles
    for n, entry in enumerate(studio.CFG["动作"], 1):
        title = "".join(entry["标题"])
        if find_profiles(title) != {n} or n not in sequence.SHORT:
            raise ValueError(f"动作名匹配或简称有误 {n:02} {title}")
        if f"自动成片/素材/肌群示意/{n:02}.npz" not in sums:
            raise ValueError(f"肌群资源未登记校验值 {n:02}")
        studio.panels(n)
    if set(sequence.poster()) != {"header", "paper", "edge"}:
        raise RuntimeError("片尾素材不完整")
    studio.layout.font(36, 1).getbbox("练肩现场")
    ending.base(True)
    ending.base(False)
    ending.face(32, False)
    mix.select_bgm()
    with tempfile.TemporaryDirectory() as tmp:
        from scipy.io import wavfile
        wave = np.arange(3 * mix.RATE) / mix.RATE
        samples = np.repeat((0.08 * np.sin(2 * np.pi * 220 * wave))[:, None], 2, axis=1).astype("f4")
        sample = Path(tmp) / "level.wav"
        wavfile.write(sample, mix.RATE, samples)
        mix.master(Path(tmp), sample, sample, -6, -9, len(samples))
    print("3/4  检查语音、姿态和字幕识别")
    from faster_whisper import WhisperModel
    from rapidocr_onnxruntime import RapidOCR
    import ctranslate2
    import mediapipe as mp
    import motion
    if simplified("啞鈴") != "哑铃":
        raise RuntimeError("中文转换测试未通过")
    precision = "int8" if "int8" in ctranslate2.get_supported_compute_types("cpu") else "float32"
    model = WhisperModel(str((ROOT / MODEL).parent), device="cpu", compute_type=precision,
                         local_files_only=True, cpu_threads=2)
    del model
    _, method = media.speech_regions(np.ones(16000, dtype="f4") * 0.01)
    if method != "本机语音检测":
        raise RuntimeError("人声检测组件未能加载")
    RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    vision = mp.tasks.vision
    opts = vision.PoseLandmarkerOptions(base_options=mp.tasks.BaseOptions(
        model_asset_buffer=motion.MODEL.read_bytes()))
    with vision.PoseLandmarker.create_from_options(opts):
        pass
    if sys.platform == "win32":
        import tkinter
        from win32com.client import Dispatch
        if not callable(Dispatch):
            raise RuntimeError("Windows 本机朗读组件未正确安装")
        tkinter.Tcl()
    elif sys.platform == "darwin":
        subprocess.run(["/usr/bin/osascript", "-e", 'return "ok"'], check=True, capture_output=True)
    print("4/4  检查成片入口和处理模块")
    for module in ("build", "plans", "ingest", "finish"):
        import_module(module)
    # 仅正式自动安装的虚拟环境写入完成标记。
    if Path(sys.prefix).resolve() == (RT / ".venv").resolve():
        (RT / ".venv" / ".ready").write_text("ok\n", encoding="ascii")
    print("自检通过。双击 01_开始制作，选择视频或目录。")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        sys.exit(f"自检未通过。{type(exc).__name__}  {exc}")
