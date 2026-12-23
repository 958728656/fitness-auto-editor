"""文稿、时间轴、讲解摘录和动作名称的保守匹配。"""

import html
import re
import unicodedata
import numpy as np
from studio import CFG, FPS, SPF, banner
from similar import variants

TIME = r"(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.,]\d+)?"
NAMES = {j: row["标题"] for j, row in enumerate(CFG["动作"], 1)}
ALIASES = {
    1: r"颈伸肌(?:群)?(?:激活|训练|热身)|颈后伸肌激活",
    2: r"地天使|地板天使",
    3: r"跪姿(?:直臂)?肩胛(?:骨)?(?:上顶|前伸)",
    4: r"仰卧(?:位)?(?:双手)?哑铃过顶(?:推举|推)",
    5: r"(?:站姿)?反(?:握|手)(?:哑铃)?侧平举",
    6: r"(?:站姿)?正(?:握|手)(?:哑铃)?侧平举",
    7: r"(?:坐姿)?史密斯(?:机|架)?(?:坐姿)?(?:推肩|肩推)",
    8: r"(?:站姿|站立|直立)(?:双手)?(?:哑铃)?侧平举",
    9: r"仰卧(?:位)?(?:绳索|绳子|龙门架)?面拉",
    10: r"(?:杠铃片|铃片|铁片)前平举",
}
# 新动作的名称、别名和简称随动作库维护。旧条目的匹配规则保留。
ALIASES.update({j: row["匹配"] for j, row in enumerate(CFG["动作"], 1) if row.get("匹配")})
TAGS = [
    ("呼吸", "吸气|呼气|呼吸|吐气"),
    ("握法", "手腕|握住|正握|反握|掌心|对握|正手"),
    ("体位", "站姿|坐姿|仰卧|跪姿|俯身|屈髋|重心|腰背|肋骨|贴紧|中立位"),
    ("发力", "发力|用力|肌肉|三角肌|前锯肌|斜方肌|前束|中束|后束"),
    ("轨迹", "侧方|正上方|向前|向远|向后|向上|外旋|向下|抬高|还原"),
    ("注意", "注意|不要|避免|不能"),
    ("节奏", "速度|缓慢|慢慢|停留|维持|保持"),
]


def clean(s):
    s = html.unescape(re.sub(r"<[^>]*>|\{\\[^}]*\}", "", s))
    s = re.sub(r"\\[Nn]", " ", s)
    s = re.sub(r"[\s\u3000]+", " ", s)
    return re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", s).strip()


def decode(path):
    if path.suffix.lower() == ".docx":
        import docx

        doc = docx.Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "gb18030", "gb18030"):
        try:
            return raw.decode(enc).replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeError:
            continue
    raise ValueError(f"无法读取文稿编码 {path}")


def seconds(s):
    result = 0.0
    for piece in s.replace(",", ".").split(":"):
        result = result * 60 + float(piece)
    return result


def read_script(path):
    raw = decode(path)
    timed = []
    for m in re.finditer(
        rf"(?m)^ *({TIME})\s*-->\s*({TIME})[^\n]*\n((?:(?!\n\s*\n|\n(?:\d+\n)?{TIME}\s*-->).)+)", raw, re.S
    ):
        timed.append((seconds(m[1]), seconds(m[2]), clean(m[3])))
    if not timed:
        for row in raw.splitlines():
            if row.lower().startswith("dialogue:"):
                parts = row.split(",", 9)
                if len(parts) == 10:
                    timed.append((seconds(parts[1]), seconds(parts[2]), clean(parts[-1])))
                continue
            m = re.match(rf"^\s*\[?({TIME})\]?\s*(?:[-~至—]\s*({TIME}))?\s*(.+)$", row)
            if m:
                timed.append((seconds(m[1]), seconds(m[2]) if m[2] else 0, clean(m[3])))
    if timed:
        return timed, ""
    if path.suffix.lower() in (".srt", ".vtt", ".ass", ".lrc"):
        raise ValueError(f"无法解析字幕 {path}")
    raw = re.sub(r"(?m)^\s*(?:#{1,6}\s*|[-*]\s+|(?:口播稿?|文案|旁白|解说词)[：:]\s*)", "", raw)
    return [], raw.replace("**", "").strip()


def split_text(text, limit=19):
    """尽量在句读处分行。不能把长文稿截断。"""
    result = []
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[。！？!?；;])", clean(line)):
            s = sentence.strip()
            while len(s) > limit:
                breaks = [i + 1 for i, w in enumerate(s[:limit]) if w in "，、,：: " and i >= 3]
                end = breaks[-1] if breaks else limit
                if len(s) - end < 4 and end > 9:
                    end -= 4 - (len(s) - end)
                result.append(s[:end].strip())
                s = s[end:].strip()
            if s:
                result.append(s)
    return [s for s in result if s]


def timed_lines(rows, n):
    result = []
    rows = sorted((round(a * FPS), round(b * FPS), clean(text)) for a, b, text in rows if clean(text))
    for j, (a, b, text) in enumerate(rows):
        next_a = rows[j + 1][0] if j + 1 < len(rows) else n
        b = min(n, next_a, b if b > a else next_a)
        a = max(a, 0)
        if b <= a:
            continue
        parts = split_text(text)
        total = sum(map(len, parts))
        cur = a
        running = 0
        for msg in parts:
            running += len(msg)
            stop = a + round((b - a) * running / total)
            if stop > cur:
                result.append((cur, stop, msg))
            cur = stop
    return result


def align(text, pcm):
    """把无时间码的讲稿按有效语音和停顿对齐。"""
    parts = split_text(text)
    n = pcm.shape[1] // SPF
    if not parts or not n:
        return []
    if len(parts) > n:
        raise ValueError("口播稿行数超过视频帧数，请检查视频和稿件是否匹配")
    power = np.sqrt(np.mean(pcm.mean(axis=0).reshape(n, SPF) ** 2, axis=1))
    ref = np.percentile(power, 86)
    voice = np.flatnonzero(power > max(ref * 0.09, 0.0007))
    a, b = (max(0, voice[0] - 3), min(n, voice[-1] + 5)) if voice.size else (0, n)
    if b - a < max(len(parts) * 5, n * 0.4):
        a, b = 0, n
    activity = np.cumsum(0.25 + np.clip(power[a:b] / max(0.001, ref * 0.4), 0, 1))
    weights = np.cumsum([sum(1 if ch.isalnum() else 0.45 for ch in line) for line in parts])
    start = int(a)
    lines = []
    for j, msg in enumerate(parts):
        remaining = len(parts) - j - 1
        if remaining:
            center = int(a + np.searchsorted(activity, activity[-1] * weights[j] / weights[-1]))
            low = max(start + 1, center - 9)
            high = min(b - remaining, center + 9)
            if high > low:
                center = min(range(low, high + 1), key=lambda i: power[i] + 0.04 * ref * abs(i - center))
            end = int(np.clip(center, start + 1, b - remaining))
        else:
            end = int(b)
        lines.append((start, end, msg))
        start = end
    return lines


def normalize(s):
    value = re.sub(r"[\s·_-]", "", unicodedata.normalize("NFKC", s)).casefold()
    value = re.sub("对[我卧](?=的?哑铃飞鸟)", "对握", value)
    return re.sub("雅[铃玲](?=的?提拉|飞鸟)", "哑铃", value)


def compile_names():
    for n, row in enumerate(CFG["动作"], 1):
        words = {normalize(name) for name in ["".join(row["标题"]), *row.get("别名", [])]}
        variants = [re.escape(w) for w in sorted(words, key=len, reverse=True) if w]
        if n in ALIASES:
            variants.append(ALIASES[n])
        yield n, re.compile("|".join(variants), re.I)


PATTERNS = dict(compile_names())
# 未收录的变化式不应仅因名称结尾相同就套用标准动作。
MODIFIER = re.compile(
    r"(?:上斜|下斜|窄距|宽距|窄握|宽握|正握|反握|反手|对握|单臂|单手|单腿|单脚|"
    r"反向|背后|侧向|侧|俯身|俯卧|仰卧|坐姿|站姿|跪姿|斜板|直腿|钻石|负重|史密斯机?|"
    r"杠铃|哑铃|壶铃|绳索|弹力带|器械|龙门架)(?:的)?$"
)


def exact_spans(value):
    candidates = []
    for n, pattern in PATTERNS.items():
        for match in pattern.finditer(value):
            a, b = match.span()
            candidates.append((a - b, a, b, n))
    taken = []
    for _, a, b, n in sorted(candidates):
        if any(a < stop and start < b for start, stop in taken):
            continue
        taken.append((a, b))
        if MODIFIER.search(value[:a]):
            continue
        # 已收录的是地面屈体、自由倒立和标准双脚开合，避免误套器械及降阶变式。
        if n in (107, 108) and re.search(
            r"(?:垫高|脚抬高|高位|高脚|箱上|靠墙|扶墙|贴墙|借力|屈膝)(?:的)?$", value[:a]
        ):
            continue
        if n == 110 and re.search(
            r"(?:低冲击|无跳跃|不跳|交叉|深蹲|半蹲|平板|支撑|单侧|交替|胯下|踏步)(?:的)?$", value[:a]
        ):
            continue
        yield a, b, n


def find_profiles(s):
    """只返回精确命中的编号。图鉴别名校验和精确查询不包含近似参考。"""
    return {n for _, _, n in exact_spans(normalize(s))}


def matches(s):
    """(示意编号，库外动作名)。精确匹配时第二项为空。同一图可以被多个变式引用。"""
    value = normalize(s)
    spans = list(exact_spans(value))
    hits = set()
    for a, b, name, n in variants(value):
        if any(x <= a and b <= y for x, y, _ in spans):
            continue
        if any(x < b and a < y and not (a <= x and y <= b) for x, y, _ in spans):
            continue
        # “开肘杠铃划船”中的“杠铃划船”不能吃掉表示肘部轨迹的限定词。
        spans = [(x, y, k) for x, y, k in spans if not (a <= x and y <= b)]
        name = re.sub(r"[a-z]+", lambda token: token[0].upper(), name)
        hits.add((n, name))
    return hits | {(n, "") for _, _, n in spans}


def denied(s):
    return any(matches(m[1]) for m in re.finditer(r"(?:不是|不要做|而非|不同于|区别于|对比)([^，。！？,!?]{1,24})", s))


def resolve(a, b, match, spoken, stem=""):
    n, source = match
    start, end, profile, reason = validated(a, b, n, spoken, stem)
    if not profile:
        return start, end, 0, reason
    return start, end, profile, source


def validated(a, b, n, spoken, stem=""):
    # 02 和 04 的特定肌群高亮需要实际讲解支持。
    if n == 2 and not re.search("颈伸|后颈|颈部发力", spoken):
        return a, b, 0, "地天使缺少颈伸肌提示"
    if n == 4 and not re.search("外旋|冈下|小圆肌", spoken):
        return a, b, 0, "仰卧过顶推缺少肩外旋提示"
    if n == 51 and re.search("仰卧|躺在|躺下|躺着|坐姿|跪姿", spoken):
        return a, b, 0, "面拉口播中存在其他体位，无法确认站姿"
    if n == 103:
        # 坐姿本身不足以区分训练重点。合辑只用本段口播判断。
        context = normalize(stem + "。" + spoken)
        cue = r"肩胛(?:骨)?(?:向|往)?前(?:引|伸|推)|前锯肌"
        if re.search(r"(?:不要|避免|不能|不是|而非)[^，。！？,!?]{0,6}(?:" + cue + ")", context):
            return a, b, 0, "肩胛前引提示被否定"
        if not re.search(cue, context):
            if "坐姿哑铃颈后臂屈伸" in context:
                return a, b, 64, ""
            return a, b, 0, "坐姿颈后臂屈伸缺少肩胛前引或前锯肌提示"
    return a, b, n, ""


def infer(stem, lines, length):
    """返回起止帧、示意编号和说明。命中参考图时说明为原动作名，编号为零时说明为未匹配原因。"""
    file_hits = matches(stem)
    spoken = "".join(s for a, b, s in lines)
    hits = matches(spoken)
    markers = []
    for a, b, s in lines:
        ids = matches(s)
        if len(ids) != 1 or re.search(r"不要做|不是|不同于|而非|区别于|对比", s):
            continue
        match = next(iter(ids))
        if not markers or markers[-1][1] != match:
            markers.append((a, match))
    if (
        len(markers) > 1
        and len(hits) > 1
        and (not file_hits or len(file_hits) > 1)
        and all(b[0] - a[0] >= FPS * 2 for a, b in zip(markers, markers[1:]))
        and length - markers[-1][0] >= FPS
    ):
        markers[0] = (0, markers[0][1])
        result = []
        for j, (a, match) in enumerate(markers):
            end = markers[j + 1][0] if j + 1 < len(markers) else length
            part = "".join(s for x, y, s in lines if a <= x < end)
            result.append(resolve(a, end, match, part))
        return result
    ids = hits | file_hits
    if len({n for n, _ in ids}) == 1 and not denied(spoken) and not denied(stem):
        # 同一段中出现全称和简称，保留变式的完整名称。
        variants_seen = {m for m in ids if m[1]}
        if len(variants_seen) <= 1:
            return [resolve(0, length, next(iter(variants_seen or ids)), spoken, stem)]
    return [(0, length, 0, "动作信息冲突" if ids else "缺少可确认轨迹和发力部位的动作名")]


def reference_title(name):
    # 保持两行版式，同时在合辑进度、片尾和记录中保留完整原名。
    split = (len(name) + 1) // 2
    return [name[:split], name[split:]]


def title_for(stem, n):
    if n:
        return NAMES[n]
    s = re.sub(r"^[\d._\- ]+|[<>:" + '"' + r"/\\|?*\n\r]", "", stem).strip()
    if not s or re.fullmatch(
        r"(?i)(?:视频|video|IMG|DSC|clip|mov|source|test|素材|合辑|动作示范|训练示范|示范|动作)[\s_\d-]*", s
    ):
        return ["动作", "示范"]
    if len(s) <= 5:
        return ["动作示范", s]
    return [s[: min(7, (len(s) + 1) // 2)], s[min(7, (len(s) + 1) // 2) : 14]]


def notes(lines, title):
    samples = []
    seen = set()
    for a, b, msg in lines:
        parts = split_text(msg, 17)
        starts = np.cumsum([0] + [len(s) for s in parts])
        for i, part in enumerate(parts):
            s = re.sub(r"^(?:然后|接下来|就是说)[，, ]*", "", part).strip("，、, ")
            if len(s) < 2 or s in seen:
                continue
            seen.add(s)
            tag = next((t for t, pat in TAGS if re.search(pat, s)), "讲解")
            samples.append((a + int((b - a) * starts[i] / starts[-1]), tag, s))
    if not samples:
        return [(0, "动作", "".join(title))]
    choices = []
    # 按时间分组取原句，避免凭动作名自动补写教学建议。
    for ids in np.array_split(np.arange(len(samples)), min(4, len(samples))):
        choices.append(
            max(
                (samples[i] for i in ids),
                key=lambda v: (v[1] != "讲解", min(13, len(v[2])), v[2][-1] in "。！"),
            )
        )
    return choices


def dress(c, profile, lines, *, reference_name=""):
    c.profile = profile
    zh, en = banner([profile])
    c.theme = dict(
        CFG,
        栏目=zh,
        英文栏名=en,
        署名="动作示范   /   口播摘录" if lines else "动作示范   /   跟练记录",
    )
    c.no = "01"
    c.reference_name = reference_name
    c.title = reference_title(reference_name) if reference_name else title_for(c.movie.stem, profile)
    if reference_name:
        c.warnings.append(f"{reference_name}使用相近示意《{''.join(NAMES[profile])}》（库内编号 {profile:02}）")
    c.label = "01 " + "".join(c.title)
    c.lines = lines
    rows = notes(lines, c.title)
    c.notes = [[tag, s] for t, tag, s in rows]
    events = {0: ""}
    for a, b, s in lines:
        events[a] = s
        if b < c.n:
            events[b] = ""
    # 口播摘录可能短于当前整句字幕，单独切换笔记高亮。
    # 即使接缝两侧都没有字幕，也要在切点断开 CSV 的原片时间。
    cuts = {pos for pos, _, _ in getattr(c, "parts", ())}
    points = sorted(set(events) | {t for t, _, _ in rows} | cuts) + [c.n]
    c.cues = []
    caption = ""
    for a, b in zip(points, points[1:]):
        caption = events.get(a, caption)
        k = max([j for j, (t, tag, s) in enumerate(rows) if t <= a] or [0])
        c.cues.append((a, b, k, caption))
    if lines:
        a, b, _ = min(lines, key=lambda t: abs(t[0] + t[1] - c.n))
        c.poster = (a + b - 1) // 2
