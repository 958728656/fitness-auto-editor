"""共用现有知识卡版式及复核版 3D 模型。缓存只含解剖示意图，不含用户画面。"""
import json
import sys
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "口播模板"))
import layout
import render as render
import timeline
import verify as verify

CFG = json.loads((HERE / "动作库.json").read_text("utf8"))
MUSCLES = {j: row["重点"] for j, row in enumerate(CFG["动作"], 1)}
SUPPORT = {j: row.get("协同") for j, row in enumerate(CFG["动作"], 1)}
CREDIT = CFG["模型署名"]
layout.set_theme(CFG)
MINT = CFG["配色"]["点缀"]
TITLE_FILE = HERE / "片头标题.txt"
DEFAULT_TITLE = "健身跟练—{部位}"
cv2.setNumThreads(2)
STEPS = 90
FPS, RATE, SPF = timeline.FPS, timeline.RATE, timeline.SPF


def assist_label(text):
    """窄屏合并相邻束和同功能肌群。图鉴和导出清单保留全名。"""
    return (text.replace("斜方肌中束、斜方肌上束、斜方肌下束", "斜方肌上中下束")
                .replace("斜方肌中束、斜方肌下束", "斜方肌中下束")
                .replace("斜方肌上束、斜方肌下束", "斜方肌上束和下束")
                .replace("肱二头肌、肱肌、肱桡肌", "肱二头肌等屈肘肌")
                .replace("腹外斜肌、腹内斜肌", "腹内外斜肌"))


@lru_cache(256)
def assist_lines(text):
    """按肌群名称分行，避免断在肌名中间。"""
    label = assist_label(text)
    if layout.fit("协同 " + label, 27, 380) >= 24:
        return ("协同 " + label,)
    label = label.replace("胸大肌锁骨部", "上胸")
    names = label.split("、")
    # 划船时将肩后束和屈肘肌群排在一起，给第一行的肩胛区名称留足空间。
    if names[-1] == "肱二头肌等屈肘肌" and "三角肌后束" in names:
        names.remove("三角肌后束")
        names.insert(-1, "三角肌后束")
    if len(names) < 2:
        return ("协同 " + label,)
    choices = [("协同 " + "、".join(names[:i]), "、".join(names[i:]))
               for i in range(1, len(names))]
    font = layout.font(25, 1)
    return min(choices, key=lambda pair: max(map(font.getlength, pair)))


# 短标题、英文栏名、结尾标题
SECTIONS = {
    "胸": ("练胸", "CHEST", "今日练胸"),
    "背": ("练背", "BACK", "今日练背"),
    "肩": ("练肩", "SHOULDER", "今日练肩"),
    "手臂": ("手臂", "ARMS", "手臂训练"),
    "臀腿": ("臀腿", "LOWER BODY", "臀腿训练"),
    "核心": ("核心", "CORE", "核心训练"),
    "": ("跟练", "FORM", "今日训练"),
}


def section(profiles):
    groups = {CFG["动作"][n - 1].get("部位", "") if n else "" for n in profiles}
    return SECTIONS.get(next(iter(groups)) if len(groups) == 1 else "", SECTIONS[""])


def overview_title(cards, template=None):
    """一次按整期解析，分页时沿用同一标题。只替换约定的占位符。"""
    if template is None and TITLE_FILE.is_file():
        template = TITLE_FILE.read_text("utf-8-sig")
    template = " ".join((template or "").split()) or DEFAULT_TITLE
    group = section(c.profile for c in cards)[0]
    topic = {"练肩": "肩部", "练背": "背部", "练胸": "胸部", "跟练": "综合训练"}.get(group, group)
    return template.replace("{部位}", topic)


def banner(profiles):
    short, en, _ = section(profiles)
    return short + ("训练" if short in {"臀腿", "手臂", "核心"} else "现场"), en + "   /   TRAINING"


@lru_cache(2)
def panels(profile):
    # 预渲染阶段和 Windows 版逐字节一致，不需要新电脑支持 OpenGL 4.3。
    path = HERE / "素材" / "肌群示意" / f"{profile:02}.npz"
    with np.load(path, allow_pickle=False) as archive:
        data = archive["panels"]
    if data.shape != (STEPS + 1, 666, 380) or data.dtype != np.uint8:
        raise ValueError(f"肌群示意图尺寸或格式有误，请重新解压 {path}")
    return data


if __name__ == "__main__":
    for n in MUSCLES:
        try:
            print(n, panels(n).shape, flush=True)
        except Exception as exc:
            print(n, repr(exc), flush=True)
