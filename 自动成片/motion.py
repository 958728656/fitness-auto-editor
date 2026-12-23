"""在每个剪辑点重置跟踪。按动作选取关节估计阶段，不推断肌电。"""

import os
import numpy as np
import cv2
from scipy.ndimage import median_filter, gaussian_filter1d
from studio import CFG, FPS, ROOT

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
MODEL = ROOT / "运行环境" / "pose.task"


def track(c):
    import mediapipe as mp

    vision = mp.tasks.vision
    opt = vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=MODEL.read_bytes()),
        running_mode=vision.RunningMode.VIDEO,
        min_pose_detection_confidence=0.36,
        min_pose_presence_confidence=0.35,
        min_tracking_confidence=0.38,
    )
    results = []
    with vision.PoseLandmarker.create_from_options(opt) as detector:
        for i, yuv in c.images():
            if i % 3:
                continue
            rgb = cv2.cvtColor(yuv, cv2.COLOR_YUV2RGB_I420)
            if hasattr(c, "box"):
                x, y, w, h = c.box
                rgb = np.ascontiguousarray(rgb[y : y + h, x : x + w])
            im = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            res = detector.detect_for_video(im, round(i * 1000 / FPS))
            if not res.pose_landmarks:
                continue
            keys = np.array(
                [(p.x * im.width, p.y * im.height, p.visibility) for p in res.pose_landmarks[0]]
            )
            results.append((i, keys))
    return results


# 角度采用图像平面投影，用于在同一镜头内比较相对变化。
# 每项给出 MediaPipe 同侧的三个关节与方向，正号表示伸展。
JOINTS = {
    "伸肘": ((11, 13, 15), 1), "屈肘": ((11, 13, 15), -1),
    "抬臂": ((23, 11, 13), 1), "收臂": ((23, 11, 13), -1),
    "伸髋": ((11, 23, 25), 1), "屈髋": ((11, 23, 25), -1),
    "伸膝": ((23, 25, 27), 1), "屈膝": ((23, 25, 27), -1),
    "屈躯": ((11, 23, 25), -1), "提踵": ((25, 27, 31), 1),
}
SPAN = {"合臂": (15, -1), "展臂": (15, 1), "外展": (25, 1), "内收": (25, -1)}
STAGES = {n: row.get("阶段") for n, row in enumerate(CFG["动作"], 1)}


def measure(mode, keys, side):
    if mode in JOINTS:
        indices, sign = JOINTS[mode]
        tri = keys[np.array(indices) + side]
        a, b, c = tri[:, :2]
        u, v = a - b, c - b
        x, y = np.linalg.norm(u), np.linalg.norm(v)
        if min(x, y) < 12:
            return None
        angle = np.arccos(np.clip(u @ v / (x * y), -1, 1))
        return sign * angle, tri[:, 2].min()
    if mode == "侧屈":
        # 躯干相对骨盆的偏角，取两侧幅度。侧身或肩髋遮挡时不推测。
        pts = keys[[11, 12, 23, 24]]
        trunk = pts[:2, :2].mean(axis=0) - pts[2:, :2].mean(axis=0)
        hips = pts[3, :2] - pts[2, :2]
        height = np.linalg.norm(trunk)
        width = np.linalg.norm(hips)
        if height < 25 or width < max(12, height * 0.18):
            return None
        return abs(trunk @ hips) / (height * width), pts[:, 2].min()
    if mode in SPAN:
        k, sign = SPAN[mode]
        points = keys[[11, 12, 23, 24, k, k + 1]]
    elif mode == "耸肩":
        points = keys[[11 + side, 23 + side, 7 + side]]
    elif mode == "转体":
        points = keys[[11, 12, 23, 24, 15, 16]]
    else:
        return None
    xy = points[:, :2]
    if mode == "耸肩":
        length = np.linalg.norm(xy[0] - xy[1])
        value = -np.linalg.norm(xy[0] - xy[2])
    else:
        axis = xy[:2].mean(axis=0) - xy[2:4].mean(axis=0)
        length = np.linalg.norm(axis)
        if mode == "转体":
            delta = xy[4:].mean(axis=0) - xy[2:4].mean(axis=0)
            value = delta @ np.array([-axis[1], axis[0]]) / max(1, length)
        else:
            value = sign * np.linalg.norm(xy[4] - xy[5])
    if length < 25 or abs(value) > length * 4:
        return None
    return value / length, points[:, 2].min()


def estimate(n, pts, length, side):
    mode = STAGES.get(n)
    # 俯视或侧视时，取沿躯干向头侧的分量。面拉与平举的腕肘权重不同。
    along = n in (2, 4, 9)
    values, quality = [], []
    for i, keys in pts:
        if mode:
            result = measure(mode, keys, side)
            if result is not None:
                value, confidence = result
                if confidence >= 0.45 and np.isfinite(value):
                    values.append((i, value))
                    quality.append(confidence)
            continue
        a, b, d, hip = keys[[11 + side, 13 + side, 15 + side, 23 + side]]
        confidence = min(a[2], b[2], d[2])
        axis = a[:2] - hip[:2]
        size = np.linalg.norm(axis)
        if confidence < 0.39 or size < 25 or size > 490:
            continue
        if along:
            if abs(axis[0]) < 0.4 * size:
                continue
            direction = axis / size
        else:
            if axis[1] > -0.45 * size:
                continue
            direction = np.array([0.0, -1.0])
        # 俯身提拉的肘部主导运动，腕部会受屈肘角度影响。
        wrist = 0.15 if n == 13 else 0.7
        value = (wrist * d[:2] + (1 - wrist) * b[:2] - a[:2]) @ direction / size
        if abs(value) > 1.85:
            continue
        quality.append(confidence)
        values.append((i, value))
    if len(values) < max(5, length / 3 * 0.38):
        return 0, None
    x, y = np.asarray(values).T
    sm = gaussian_filter1d(median_filter(y, 3, mode="nearest"), 0.8)
    low, high = np.percentile(sm, [4, 96])
    threshold = {"耸肩": 0.06, "提踵": 0.13, "屈躯": 0.14}.get(mode, 0.15 if along else 0.24)
    if high - low < threshold:
        return 0, None
    t = np.arange(length)
    signal = np.interp(t, x, np.clip((sm - low) / (high - low), 0, 1))
    # 不在失去跟踪的长区间制造额外次数。
    for a, b in zip(x, x[1:]):
        if b - a > 18:
            signal[int(a) : int(b) - 3] = signal[int(a)]
    return sum(quality), gaussian_filter1d(signal, 1.25)


def phases(c):
    n = c.profile
    if not n:
        return np.zeros(c.n), "未套用肌群"
    hold = {1: 0.96, 3: 0.96, 7: 0.5, 9: 0.86}.get(n, 0.7)
    result = np.full(c.n, hold, dtype=float)
    pts = []
    if n not in (1, 3) and STAGES.get(n) != "保持":
        try:
            pts = track(c)
        except (ImportError, RuntimeError, OSError, ValueError) as exc:
            c.warnings.append(f"跟踪不可用，保留示意姿势。{exc}")
    notes = []
    for start, a, b in c.parts:
        length = b - a
        section = result[start : start + length]
        points = [(i - start, k) for i, k in pts if start <= i < start + length]
        score, signal = max((estimate(n, points, length, s) for s in (0, 1)), key=lambda x: x[0])
        if signal is not None:
            section[:] = signal
            note = "关节估计"
        else:
            note = "保持示意"
        # 可选校对轨迹用原视频帧号定位，在边缘与估计值做十帧过渡。
        reference = getattr(c, "phase_reference", None)
        if reference is not None:
            first, values = reference
            t = np.arange(a, b) - first
            last = len(values) - 1
            if np.any((t >= 0) & (t <= last)):
                weight = np.clip(1 - np.maximum(-t, t - last) / 10, 0, 1)
                section[:] = section * (1 - weight) + values[np.clip(t, 0, last)] * weight
                note += "＋复核轨迹"
        notes.append(note)
    return result, " / ".join(notes)
