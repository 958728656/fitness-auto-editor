"""只在本机运行的跟练制作页面。渲染任务仍交给 build.py。"""
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections import deque
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from plans import SKIP, VIDEOS, SOUND, TEXT, discover

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LIB = json.loads((HERE / "动作库.json").read_text("utf8"))
TOKEN = secrets.token_urlsafe(32)
lock = threading.RLock()
state = dict(status="idle", stage="", log=[], images=[], movie=False, folder=False)
folder = None
last_visit = time.monotonic()
picker = threading.Lock()
drop_types = VIDEOS | set(SOUND) | set(TEXT)
drop_sources = {}
receiving = threading.Lock()


def receive_drop(stream, size):
    """One JSON manifest line, then the original file bytes in manifest order."""
    header = stream.readline(min(size, 1024 * 1024))
    if not header.endswith(b"\n"):
        raise ValueError("文件清单过长或不完整，请使用「选择文件夹」。")
    manifest = json.loads(header)
    files = manifest["files"]
    if not files or not any(Path(name).suffix.lower() in VIDEOS for name, _ in files):
        raise ValueError("没有找到视频，请拖入视频或包含视频的文件夹。")
    if sum(length for _, length in files) != size - len(header):
        raise ValueError("文件大小不符，请重新拖入。")
    cache = tempfile.TemporaryDirectory(prefix="workout-drop-")
    try:
        root = Path(cache.name) / "拖入素材"
        for name, length in files:
            parts = name.split("/")
            if (type(length) is not int or length <= 0 or
                    any(not part or part.startswith(".") or part.endswith((" ", ".")) or
                        re.search(r'[\\:\x00-\x1f]', part) or Path(part).is_reserved()
                        for part in parts) or Path(name).suffix.lower() not in drop_types):
                raise ValueError(f"空文件或不支持的文件名：{name}")
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                while length:
                    chunk = stream.read(min(length, 1024 * 1024))
                    if not chunk:
                        raise ValueError("素材传输中断，请重新拖入。")
                    out.write(chunk)
                    length -= len(chunk)
        entries = list(root.iterdir())
        videos = [p for p in entries if p.suffix.lower() in VIDEOS]
        if len(videos) == 1 and all(p.is_file() for p in entries):
            src = str(videos[0])
        else:
            src = str(entries[0] if len(entries) == 1 else root)
        result = api("inspect", {"src": src, "music": manifest.get("music")})
        with lock:
            drop_sources[src] = cache
        return dict(result, src=src)
    except Exception:
        cache.cleanup()
        raise


def choose(kind):
    label = {"video": "选择训练视频", "folder": "选择素材文件夹",
             "music": "选择背景音乐", "output": "选择保存位置"}[kind]
    directory = kind in ("folder", "output")
    if sys.platform == "darwin":
        what = "folder" if directory else "file"
        script = f'''try
            activate
            return POSIX path of (choose {what} with prompt "{label}")
        on error number -128
            return ""
        end try'''
        return subprocess.check_output(["/usr/bin/osascript", "-e", script], encoding="utf8").strip()
    import tkinter as tk
    from tkinter import filedialog
    ui = tk.Tk()
    ui.withdraw()
    ui.attributes("-topmost", True)
    try:
        if directory:
            return filedialog.askdirectory(parent=ui, title=label)
        types = VIDEOS if kind == "video" else SOUND
        return filedialog.askopenfilename(parent=ui, title=label,
            filetypes=[("媒体文件", " ".join("*" + ext for ext in sorted(types))), ("所有文件", "*.*")])
    finally:
        ui.destroy()


def path(value):
    return Path(value.strip().strip('"').strip("'")).expanduser().resolve()


def inspect(data):
    if not data.get("src", "").strip():
        raise ValueError("请先选择训练视频或素材文件夹。")
    src = path(data["src"])
    music = path(data["music"]) if data.get("music") else None
    if music and (not music.is_file() or music.suffix.lower() not in SOUND):
        raise ValueError("请选择可读取的音乐文件，例如 MP3 或 WAV。")
    items = discover(src, bgm=music)
    return src, music, items


def command(data):
    src, music, _ = inspect(data)
    args = [sys.executable, "-B", "-X", "utf8", "-u", str(HERE / "build.py"), str(src)]
    if data.get("output"):
        dest = path(data["output"])
        if not dest.is_dir():
            raise ValueError("保存位置不存在，请重新选择。")
        args.extend(["--out", str(dest / ((src.stem if src.is_file() else src.name) or "跟练"))])
    if music:
        args.extend(["--bgm", str(music)])
    if data.get("full"):
        args.append("--full")
    if data.get("cpu"):
        args.append("--cpu")
    if data.get("classic"):
        args.extend(["--style", "classic"])
    if data.get("title", "").strip():
        args.append("--title=" + data["title"].strip())
    seconds = float(data.get("seconds", 2.5))
    if not 0.1 <= seconds <= 60:
        raise ValueError("请将片头时长设为 0.1 至 60 秒。")
    args.extend(["--intro-seconds", str(seconds)])
    action = data["action"]
    if action == "preview":
        args.extend(["--preview", "--example", str(max(1, int(data.get("example", 1))))])
    elif action in ("check", "overview-only"):
        args.append("--" + action)
    elif action != "render":
        raise ValueError("请重新选择制作方式。")
    return args


def work(data):
    global folder
    lines = deque(maxlen=500)
    try:
        args = command(data)
        with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf8", errors="replace", stdin=subprocess.DEVNULL) as proc:
            for raw in proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                lines.append(line)
                with lock:
                    state["log"] = list(lines)
                    if line.startswith("输出目录 "):
                        folder = Path(line[5:])
                    if line.startswith(("共 ", "在本机转写", "检查画面字幕", "正在准备", "正在合成", "完成 ")):
                        state["stage"] = line
                    if re.match(r"^\[\d+/\d+\]", line):
                        state["stage"] = "制作动作卡 " + line.split(" · ")[0]
        if proc.returncode:
            raise ValueError(lines[-1] if lines else "制作中断，请检查素材并重试。")
        with lock:
            images = sorted(folder.glob("总动作预览*.png")) if folder else []
            if folder and (folder / "单动作卡片.png").is_file():
                images.append(folder / "单动作卡片.png")
            movie = bool(folder and (folder / "成片.mp4").is_file())
            if data["action"] == "render" and not movie:
                raise ValueError("未找到成片，请检查制作详情。")
            state.update(status="done", stage={"check": "检查完成", "preview": "样图已生成",
                         "overview-only": "总览已生成", "render": "成片已生成"}[data["action"]],
                         folder=str(folder or ""), images=[p.name for p in images], movie=movie)
    except Exception as exc:
        with lock:
            state.update(status="error", stage=str(exc), folder=str(folder or ""))


@lru_cache(2)
def panels(index):
    import numpy as np
    with np.load(HERE / "素材" / "肌群示意" / f"{index:02}.npz", allow_pickle=False) as archive:
        return archive["panels"]


def api(route, data):
    global folder
    if route == "release":
        with lock:
            if state["status"] == "running" and state["settings"]["src"] == data["src"]:
                return {}
            cache = drop_sources.pop(data["src"], None)
        if cache:
            cache.cleanup()
        return {}
    if route == "pick":
        with picker:
            value = subprocess.check_output([sys.executable, "-B", "-X", "utf8", __file__,
                                             "pick", data["kind"]], encoding="utf8")
        return {"path": value.strip()}
    if route == "inspect":
        src, _, items = inspect(data)
        return {"name": src.name, "count": len(items), "items": [
            [x.path.name, x.voice.name if x.voice else "", x.text.name if x.text else ""] for x in items]}
    with lock:
        if route == "state":
            return state.copy()
        if route == "start":
            if state["status"] == "running":
                raise ValueError("已有任务正在运行。")
            folder = None
            state.update(status="running", stage="读取素材，分析口播与动作…", log=[], images=[],
                         movie=False, folder=False, action=data["action"], job=str(time.time_ns()),
                         settings={k: data.get(k) for k in ("src", "title", "music", "full", "classic",
                                                           "seconds", "example", "cpu", "output")})
            threading.Thread(target=work, args=(data,)).start()
            return state.copy()
        if route == "open" and folder and state["folder"]:
            target = folder / "成片.mp4" if data.get("movie") and state["movie"] else folder
            if sys.platform == "win32":
                os.startfile(target)
            else:
                subprocess.Popen(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", str(target)])
            return {}
    raise ValueError("没有可打开的结果。")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, content, mime="application/json", status=200):
        if mime == "application/json":
            content = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != self.server.address:
            return self.send({}, status=403)
        if self.path == "/":
            html = (HERE / "工作台.html").read_text("utf-8-sig").replace("@TOKEN@", TOKEN)
            return self.send(html.encode(), "text/html; charset=utf-8")
        self.send({}, status=404)

    def do_POST(self):
        global last_visit
        if (self.headers.get("Host") != self.server.address or
                self.headers.get("Origin") != "http://" + self.server.address or
                self.headers.get("X-Studio") != TOKEN):
            return self.send({}, status=403)
        last_visit = time.monotonic()
        try:
            size = int(self.headers["Content-Length"])
            route = self.path[1:]
            if route == "drop" and size > 0:
                with receiving:
                    self.connection.settimeout(60)
                    result = receive_drop(self.rfile, size)
                return self.send(result)
            if not 0 < size <= 65536:
                raise ValueError("请求大小异常")
            data = json.loads(self.rfile.read(size))
            if route == "init":
                return self.send(dict(title=(HERE / "片头标题.txt").read_text("utf-8-sig").strip(),
                    dropTypes=sorted(drop_types), skipFolders=sorted(SKIP),
                    library=[["".join(a["标题"]), a["重点"], a.get("机位", "")] for a in LIB["动作"]],
                    credit=LIB["模型署名"]))
            if route == "frame":
                import cv2
                index, frame = int(data["index"]), int(data["frame"])
                if not 1 <= index <= len(LIB["动作"]) or not 0 <= frame <= 90:
                    raise ValueError("动作超出范围")
                bgr = cv2.cvtColor(panels(index)[frame], cv2.COLOR_YUV2BGR_I420)
                return self.send(cv2.imencode(".jpg", bgr)[1].tobytes(), "image/jpeg")
            if route == "image":
                with lock:
                    if data["job"] != state["job"] or data["name"] not in state["images"]:
                        raise ValueError("请刷新预览")
                    image = folder / data["name"]
                return self.send(image.read_bytes(), "image/png")
            self.send(api(route, data))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.send({"error": str(exc)}, status=400)


def serve():
    global last_visit
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.address = "127.0.0.1:%d" % server.server_port
        url = "http://" + server.address + "/"
        print("制作页面已启动。若未自动打开，请在浏览器访问", url, flush=True)
        print("制作时请保留此窗口。关闭页面后，空闲 5 分钟自动退出。", flush=True)
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.timeout = 2
        while True:
            server.handle_request()
            if state["status"] == "running" or picker.locked() or receiving.locked():
                last_visit = time.monotonic()
            elif time.monotonic() - last_visit > 300:
                break


if __name__ == "__main__":
    if sys.argv[1:2] == ["pick"]:
        print(choose(sys.argv[2]))
    else:
        serve()
