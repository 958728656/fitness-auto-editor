"""根据带时间码的讲解选取连续示范和补充提醒。时间均为原视频的 30 fps 帧号。"""

import re

from captions import NAMES, TAGS, matches, infer
from studio import FPS

# 明确的教学过渡也可作为分界。仅分段，不用转场词猜肌群。
CHANGE = re.compile(
    r"下一个动作|下一项训练|第[一二三四五六七八九十百\d]+个动作(?!都|的|要做|做完)"
    r"|接下来(?:是|也|做|练|$)|然后我们(?:再去做$|也[是做].{0,4}热身动作|再做一组.{0,3}(?:正手|反手|左侧|右侧))"
    r"|(?:推|拉|练|做)完之后.{0,4}(?:开始|做|练)|(?:开始|做|进入)正式的(?!.{0,2}(?:准备|热身))"
)
NEXT = re.compile(r"下一个动作|下一项训练|第[二三四五六七八九十百2-9]个动作")
NUMBER = r"[零一二两三四五六七八九十百半\d]+(?:[到至、~～\-—][零一二两三四五六七八九十百\d]+)?"
SETS = re.compile(
    rf"(?:[两二三四五六七八九十百\d]{{1,3}}|{NUMBER}[到至~～\-—]{NUMBER})\s*组"
    rf"|(?:只做|仅做|安排|做完)一组|(?:每组|每边|每侧|重复|做|完成|休息|间歇).{{0,4}}{NUMBER}\s*(?:次|秒|分钟)"
    rf"|(?:每组|每边|每侧).{{0,4}}[二两三四五六七八九十\d]+\s*个"
    r"|[二两三四五六七八九十\d]+\s*个(?:一组|为一组|左右)|(?<!第)[两二三四五六七八九十百\d]+\s*次"
    r"|\d+\s*[x×X]\s*\d+"
)
CAUTION = re.compile(
    r"量力|拉伤|刺痛|有痛感|痛就|停下|停止|别硬|不要硬|别勉强|小心|警告|安全|禁忌|避免|保护好"
    r"|(?:不要|别|不能|切勿|千万别)(?:憋气|借力|耸肩|反弓|硬撑|超伸|锁死|塌腰)"
)
RISK = re.compile(r"不适(?!合)|不舒服|难受|疼|痛|弹响|受伤")
RESPONSE = re.compile(r"不要|不用|不能|不必|及时|立刻|马上|停下|停止|减小|缩小|减少|降低|量力|换成|休息|退阶")
TIMER = re.compile(
    rf"倒计时|计时开始|跟着我数|(?:保持|坚持|持续|跟练|支撑|做|练|还剩|最后)(?:住|好|这个姿势|动作)?\s*{NUMBER}\s*(?:秒|分钟)"
    r"|(?:五[、，,\s]*四[、，,\s]*三[、，,\s]*二[、，,\s]*一|5[、，,\s]+4[、，,\s]+3[、，,\s]+2[、，,\s]+1)"
)
MOVE = re.compile(
    r"吸气|呼气|吐气|呼吸|抬起|向[上下前后远外内]|往[上下前后外内]|下放|回落|回到|收紧|挺胸"
    r"|贴[住紧]|蹬地|撑起|顶高|屈[髋膝肘]|伸[直展]|握[紧住]|推[开起远]|夹紧|还原|外旋|内旋"
    r"|站稳|跪姿|仰卧|俯卧|握距|掌心|手腕|肘部|身体重心|肩胛|抬高|下蹲|起身|弯曲|弯举|下拉"
)
CHAT = re.compile(r"点赞|关注我|评论区|下期|再见|拜拜|大家好|感谢观看|谢谢大家|转发|直播间|点个赞")
CATEGORIES = [re.compile(pattern) for _, pattern in TAGS]
TITLES = {"".join(title) for title in NAMES.values()}


def chapters(stem, lines, length):
    """先识别动作，再用长课中明确的换动作提示补充分段，保留完整帧覆盖。"""
    original = infer(stem, lines, length)
    if length < 90 * FPS or len(matches(stem)) == 1:
        return original
    markers = []
    for a, _, text in lines:
        if a < 12 * FPS or length - a < 8 * FPS:
            continue
        if CHANGE.search(text) and (not markers or a - markers[-1] >= 12 * FPS):
            markers.append(a)
    if not markers or (len(markers) == 1 and not any(
        a == markers[0] and NEXT.search(s) for a, _, s in lines
    )):
        return original

    # 保留清晰的动作名分界。避开重复解释、收尾回顾和单独蹦出的同音词。
    for i, (a, _, text) in enumerate(lines):
        if a < 20 * FPS or length - a < 8 * FPS or any(abs(a - m) < 12 * FPS for m in markers):
            continue
        ids = matches(text)
        if len(ids) != 1 or re.search("不是|不要做|而非|对比|区别|刚才|这就是|之前", text):
            continue
        repeated = any(matches(s) == ids for t, _, s in lines[i+1:i+4] if t - a < 7 * FPS)
        if repeated or re.search("开始|接着|接下来|换成|直接做|现在做", text) or (
            a >= markers[0] and text.strip("。！") in TITLES
        ):
            markers.append(a)
    boundaries = sorted([0, *markers, length])
    if len(original) >= len(boundaries) - 1:
        return original
    result = []
    for a, b in zip(boundaries, boundaries[1:]):
        part = [(x - a, y - a, s) for x, y, s in lines if a <= x < b]
        # 一段讲解中出现不同动作名时，不根据其中一个名称强行套图。
        guesses = infer(stem, part, b - a)
        if len(guesses) == 1:
            _, _, n, reason = guesses[0]
            if n and not any((x < 15 * FPS or a == 0) and (n, reason) in matches(s)
                             and not re.search("完之后|之后|后，|推完|上一个", s) for x, _, s in part):
                n, reason = 0, "动作名称仅见于回顾或后段"
        else:
            n, reason = 0, "同一段讲解提及多个动作"
        result.append((a, b, n, reason))
    return result


def units(lines):
    """连续的短字幕按停顿或句末合并，字幕内部永不设切点。"""
    start = 0
    for i, (_, end, msg) in enumerate(lines):
        if i + 1 < len(lines):
            gap = lines[i+1][0] - end
            span = end - lines[start][0]
            complete = re.search(r"[。！？.!?]$", msg)
            fragment = re.search(
                r"[，,、：:]$|(?:因为|如果|或者|然后|的时候|就是|我们|你的|这个|一定要|不要|不用|可以|没有|把|和|的)$",
                msg,
            )
            if gap < FPS and not complete and (fragment or gap < 5 and span < 3 * FPS):
                continue
        text = "".join(s for _, _, s in lines[start:i+1])
        yield lines[start][0], end, text
        start = i + 1


def merged(intervals, gap=0):
    spans = []
    for a, b in sorted(intervals):
        if spans and a <= spans[-1][1] + gap:
            spans[-1] = (spans[-1][0], max(b, spans[-1][1]))
        else:
            spans.append((a, b))
    return spans


# 只用讲解选择要保留的原声，不据此给未知动作指定肌群。
TARGET_AREA = re.compile(
    r"中上背|中下背|[上中下]背(?:部)?|背部(?:[上中下]侧?)?|背阔肌?|[大小]圆肌|斜方肌?|菱形肌?|竖脊肌?|前锯肌?"
    r"|[上中下]胸|胸大肌|胸小肌|胸肌|胸部|三角肌|肩[前中后]束|肩袖|肩膀|肩部|冈[上下]肌|[前中后]束"
    r"|肱?[二三]头肌?|肱肌|肱桡肌|上臂|前臂|手臂|股四头肌?|腘绳肌?|臀[大中小]肌?|臀部|大腿[前后内外]侧|臀腿|小腿|内收肌"
    r"|腓肠肌|比目鱼肌|髂腰肌|腹直肌|腹[内外]斜肌|[上下]腹|腹部|腹肌|侧腹|核心|腰背|颈部|颈伸肌"
)
TARGET_SUBJECT = re.compile(rf"(?:{TARGET_AREA.pattern}).{{0,6}}(?:主导|主要发力|在发力|是重点)")
TARGET_VERB = re.compile(r"主练|锻炼|训练|针对|刺激|重点(?:放在|是)|目标(?:肌群|部位)?|练(?:的|到|习)?|感受")
OFF_TARGET = re.compile(
    r"一旦|如果|假如|否则|容易|变成|反而|不要|不能|练不到|练错|不练|不该|不是|并非|"
    r"又练|就会练|练偏|代偿|错误|误区|练的却是|只会练|前者|后者|上一个|下一个|刚才|之前|对比|相比|[?？]"
)


def target_span(blocks, required):
    """优先保留一次明确的训练目标。已在主示范内的说明不额外重复。"""
    candidates = []
    for i, (start, end, text) in enumerate(blocks):
        # 短句有时恰好在“主要练的是 / 中背和上背”处断开。
        if i and start - blocks[i - 1][1] < FPS:
            prev = blocks[i - 1][2]
            if re.search(r"(?:主练|练的|目标肌群|针对|锻炼|训练|练到|主要练)(?:就是|是|我们的|你的|，|,)*$", prev):
                start, text = blocks[i - 1][0], prev + text
        # 识别字幕常把“背阔肌 / 的拉伸感”“中背 / 和上背”拆在两行。
        if i + 1 < len(blocks):
            x, y, tail = blocks[i + 1]
            if x - end < FPS and re.match(r"^(?:的(?:发力|拉伸|收缩|感觉)|和|以及|还有|、)", tail):
                text, end = text + tail, y
        if CHAT.search(text) or OFF_TARGET.search(text):
            continue
        areas = set(TARGET_AREA.findall(text))
        if not areas:
            continue
        direct = any(TARGET_AREA.search(text[m.end():m.end() + 15]) for m in TARGET_VERB.finditer(text))
        if not direct and not TARGET_SUBJECT.search(text):
            continue
        explicit = bool(re.search(r"主练|主要|重点|目标|针对|练的|锻炼|这个动作", text))
        score = 3 * explicit + min(3, len(areas)) + int(direct)
        if any(x <= start and end <= y for x, y in required):
            if explicit or len(areas) > 1:
                return None
            continue
        candidates.append((score, -start, end))
    if candidates:
        _, negative_start, end = max(candidates)
        return -negative_start, end


def select(a, b, lines):
    """选取一段主要示范，按原顺序补入训练部位、风险提示和组次，绝不按总时长硬截。"""
    def keep(reason):
        return [(a, b)], reason

    if b - a <= 30 * FPS:
        return keep("短片保留")
    if len(lines) < 4 or sum(y - x for x, y, _ in lines) < max(5 * FPS, (b - a) / 10):
        return keep("口播不足，保留全段")
    spoken = "".join(s for _, _, s in lines)
    if TIMER.search(spoken):
        return keep("计时跟练，保留全段")
    if len(matches(spoken)) > 1:
        return keep("动作分界不明确，保留全段")
    blocks = list(units(lines))
    # 每个候选段同时看动作词、不同类型的要点、重复程度和无讲解时长。
    features = []
    for x, y, text in blocks:
        tags = {i for i, pat in enumerate(CATEGORIES) if pat.search(text)}
        features.append((tags, set(MOVE.findall(text)), bool(CHAT.search(text))))
    if not any(moves for _, moves, _ in features):
        return keep("示范线索不足，保留全段")
    best = None
    for i, (x, _, _) in enumerate(blocks):
        tags, moves, repeats = set(), set(), set()
        score = 0
        for j in range(i, len(blocks)):
            start, end, text = blocks[j]
            seconds = (end - x) / FPS
            if seconds > 28 or (j > i and start - blocks[j-1][1] > 5 * FPS):
                break
            cats, verbs, chat = features[j]
            key = re.sub(r"\W", "", text)
            score += 3 * len(cats - tags) + 2 * len(verbs - moves)
            score -= 6 * chat + 3 * (key in repeats)
            if j > i:
                score -= max(0, (start - blocks[j-1][1]) / FPS - 1)
            tags.update(cats)
            moves.update(verbs)
            repeats.add(key)
            if seconds >= 8 and moves:
                rank = score - 0.8 * abs(seconds - 18)
                if best is None or rank > best[0]:
                    best = rank, x, end
    if best is None:
        return keep("缺少连续示范，保留全段")

    required = [(best[1], best[2])]
    seen = set()
    for i, (x, y, text) in enumerate(blocks):
        # 区分具体提醒和一般讨论。若下一句才说如何处理，连同条件一起留下。
        risk = RISK.search(text)
        warning = CAUTION.search(text) or (risk and (
            RESPONSE.search(text, risk.end()) or re.search("如果|一旦|万一|感到|感觉到|遇到", text)
        ))
        if i + 1 < len(blocks) and blocks[i+1][0] - y < FPS:
            following = blocks[i+1]
            if risk and not RESPONSE.search(text, risk.end()) and RESPONSE.search(following[2]):
                warning = True
                y = following[1]
        if not (warning or SETS.search(text)):
            continue
        key = re.sub(r"\W", "", text)
        if key in seen and not warning:
            continue
        seen.add(key)
        required.append((x, y))
    focus = target_span(blocks, required)
    if focus:
        required.append(focus)
    # 只从字幕间空隙借少量余量，不把相邻半句带入成片。
    spans = []
    for x, y in merged(required, FPS):
        prev_end = max((end for _, end, _ in lines if end <= x), default=a)
        next_start = min((start for start, _, _ in lines if start >= y), default=b)
        spans.append((max(x - 5, prev_end), min(y + 7, next_start)))
    spans = merged(spans, FPS)
    if sum(y - x for x, y in spans) >= b - a - 2 * FPS:
        return keep("保留讲解与提醒")
    return spans, "智能精剪"


def plan(unit, a, b, full=False):
    lines = [(max(x, a), min(y, b), s) for x, y, s in unit.lines if x < b and y > a]
    if full:
        spans, reason = [(a, b)], "完整模式"
    elif unit.synthetic or unit.plain or "估时" in unit.origin or "画面字幕识别" in unit.origin:
        spans, reason = [(a, b)], "口播仅估时，保留全段"
    else:
        spans, reason = select(a, b, lines)
    parts, selected = [], []
    pos = 0
    for x, y in spans:
        parts.append((pos, x, y))
        selected.extend((pos + i - x, pos + j - x, s) for i, j, s in lines if x <= i and j <= y)
        pos += y - x
    return parts, selected, reason
