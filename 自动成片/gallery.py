"""从通用肌群面板生成可单独打开的离线图鉴和 Markdown 目录。"""

import base64
import html
import json
from pathlib import Path

import cv2
import numpy as np

from studio import CFG, HERE, ROOT, panels

GROUPS = ["胸", "背", "肩", "手臂", "臀腿", "核心"]


def preview(n):
    frames = panels(n)

    def small(idx, w, h):
        rgb = cv2.cvtColor(frames[idx], cv2.COLOR_YUV2BGR_I420)
        return cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)

    def encode(fmt, pixels, params):
        ok, encoded = cv2.imencode(fmt, pixels, params)
        if not ok:
            raise ValueError(f"无法编码 {n} {fmt}")
        return base64.b64encode(encoded).decode("ascii")

    # 每三帧取样一次，最后一格补齐，保持 8 × 4 的排列。
    tiles = np.vstack([
        np.hstack([small(min(90, (j * 8 + i) * 3), 304, 356) for i in range(8)])
        for j in range(4)
    ])
    image = encode(".webp", tiles, [cv2.IMWRITE_WEBP_QUALITY, 80])
    thumb = encode(".jpg", small(60, 108, 126), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return image, thumb


def main():
    data = []
    for n, row in enumerate(CFG["动作"], 1):
        image, thumb = preview(n)
        data.append(dict(n=n, t="".join(row["标题"]), g=row["部位"], region=row["训练区域"], m=row["重点"],
                         view=row.get("机位", ""),
                         s=row.get("协同", ""), deep=row.get("深层示意", False),
                         side=row["标示侧"], parts=row["重点分区"] + row["协同分区"],
                         extra="、".join(row.get("补充协同", [])),
                         stabilizers="、".join(row.get("稳定分区", [])),
                         source=row.get("动作来源", ""), names=row.get("别名", []),
                         img=image, thumb=thumb))
    data.sort(key=lambda a: GROUPS.index(a["g"]))
    template = (HERE / "图鉴模板.html").read_text("utf8")
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = template.replace("__CREDIT__", html.escape(CFG["模型署名"])).replace("__JSON__", encoded)
    out = ROOT / f"全身动作库·{len(data)}项.html"
    out.write_bytes(page.encode())
    lines = ["# 全身动作库", "", "复制完整动作名用于视频文件名、口播或分段字幕。编号为库内编号，成片按实际出场顺序编号。黄绿色标示重点，青蓝色标示主要协同。被遮挡的肌群保留名称。补充协同和稳定肌群只列文字，空栏表示未单独列出。颜色和面积不代表实测发力。"]
    for group in GROUPS:
        rows = [a for a in data if a["g"] == group]
        lines += ["", f"## {group}（{len(rows)}）", "", "| 编号 | 动作 | 训练区域 | 机位 | 重点肌群 | 协同高亮 | 补充协同 | 稳定肌群 | 常用别名 |", "|---|---|---|---|---|---|---|---|---|"]
        for a in rows:
            lines.append(f'| {a["n"]:02} | {a["t"]} | {a["region"]} | {a["view"]} | {a["m"]} | {a["s"] or "—"} | '
                         f'{a["extra"] or "—"} | {a["stabilizers"] or "—"} | {"、".join(a["names"][:3])} |')
    (ROOT / "动作清单.md").write_bytes(("\n".join(lines) + "\n").encode())
    print(out)


if __name__ == "__main__":
    main()
