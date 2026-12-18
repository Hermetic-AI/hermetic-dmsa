"""用短句中的主语和属性对齐单事实问题，不用答案相似度推断身份。"""

import re

_ZH_UPDATE = re.compile(
    r"(?:即日起|从现在起|现在|现已|目前|正式|已经|已|现|后)?"
    r"(?:变更为|更正为|更新为|调整[为到至成]|切换[为到至成]|改[为成在用到至]|换[为成到]|迁[往至到])"
)
_ZH_ASSERT = re.compile(
    r"(?:确定为|定为|定在|设在|安排在|位于|交给|提交给|采用|选定|使用|叫做|叫|是|为|在)"
)
_EN_UPDATE = re.compile(
    r"\b(?:chang(?:ed|es)|switch(?:ed|es)|mov(?:ed|es)|relocated|updated|revised|"
    r"transferred|rescheduled|replaced|reassigned|replace|elected|appointed|now)\b"
)
_EN_COPULA = re.compile(r"\b(?:is|are|was|were|equals|became|will be)\b")
_FILLERS = frozenset(
    {
        "a",
        "an",
        "the",
        "my",
        "i",
        "we",
        "our",
        "its",
        "of",
        "for",
        "to",
        "at",
        "by",
        "in",
        "on",
        "do",
        "does",
        "did",
        "is",
        "are",
        "was",
        "were",
        "be",
        "has",
        "have",
        "what",
        "where",
        "which",
        "who",
        "how",
        "when",
        "now",
        "currently",
        "current",
        "latest",
    }
)
_EQUIVALENTS = {
    "paid": "pay",
    "payment": "pay",
    "payments": "pay",
    "ordered": "order",
    "subscription": "subscribe",
    "delivery": "deliver",
    "courier": "deliver",
    "parking": "park",
    "parked": "park",
    "chairperson": "chair",
    "location": "place",
    "venue": "place",
    "address": "place",
}
_VERBS = frozenset({"chair", "answer", "dock", "deliver", "manage", "lead", "run", "host"})
_ZH_TRAIL = re.compile(
    r"(?:是|在|叫|用|采用|交给|提交给)?(?:哪里|哪儿|哪(?:个|种|位|首|站|家|里|层)?|谁|什么|多少|几时|几点)"
)
_PLACE = re.compile(r"(?:地点|位置|场地|地址)$")


def _zh(text: str) -> str:
    """消除第一人称和结构助词，保留其他人的姓名和限定语。"""
    text = re.sub(r"^(?:现在|目前|当前)", "", text)
    text = re.sub(r"^(?:我的|我(?:订|买|选)的|我)", "", text)
    return re.sub(r"的|[\s，,:：]", "", text)


def _zh_match(query: str, line: str) -> bool | None:
    """只认完整左侧主题，不让更长的人名或另一个字段命中。"""
    ask = _ZH_TRAIL.search(query)
    if not ask:
        return None
    target = _zh(query[: ask.start()])
    if len(target) < 2:
        return None
    update = _ZH_UPDATE.search(line)
    predicate = update or _ZH_ASSERT.search(line)
    if not predicate:
        # 只有完整主题之后的“用”才能引出值，不能截断“常用”等限定词。
        return (
            False
            if any(_zh(line[: m.start()]) == target for m in re.finditer(r"用(?=.)", line))
            else None
        )
    if not line[predicate.end() :].strip():
        return None
    subject = _zh(line[: predicate.start()])
    if (
        ask.group().endswith(("哪里", "哪儿", "哪"))
        and _PLACE.search(target)
        and (predicate.group().endswith(("在", "于")) or update)
    ):
        target = _PLACE.sub("", target)
        subject = _PLACE.sub("", subject)
    if "交给" in ask.group():
        subject = re.sub(r"(?:接收人|收件人|接收方)$", "", subject)
    if query[ask.end() :] and subject.startswith(target):
        field = query[ask.end() :]
        if subject == target + field or (subject == target + "订单" and "订" in query):
            subject = target
    subject = re.sub(r"(?:当前|现在|目前)$", "", subject)
    target = re.sub(r"(?:当前|现在|目前)$", "", target)
    if not subject or subject != target:
        return None
    return update is not None


def _terms(text: str) -> tuple[str, ...]:
    """英文保留词界与数字，只归一常用屈折变化和关系词。"""
    terms: list[str] = []
    for word in re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.replace("'s ", " ")):
        if word in _FILLERS:
            continue
        if word.endswith("s") and word[:-1] in _VERBS:
            word = word[:-1]
        token = _EQUIVALENTS.get(word, word)
        if not terms or token != terms[-1]:
            terms.append(token)
    return tuple(terms)


def _english_match(query: str, line: str) -> bool | None:
    """比较谓词两侧的主题，允许疑问代词和被动语态改变语序。"""
    target = _terms(query)
    if not target or ("my " in query and "our " in line) or ("our " in query and "my " in line):
        return None
    owner = re.search(r"\b([a-z0-9-]+)'s\b", query)
    if owner and not re.search(rf"\b{re.escape(owner[1])}(?:'s)?\b", line):
        return None
    update = _EN_UPDATE.search(line)
    left = ""
    if update:
        left = line[: update.start()]
        tail = line[update.end() :].strip()
        if not tail:
            return None
        if update.group() in {"elected", "appointed"}:
            _, sep, role = tail.partition(" as ")
            if not sep:
                return None
            left += " " + re.sub(r"^(?:its |the )?new ", "", role)
        elif update.group().startswith("replace"):
            item, sep, _ = tail.partition(" with ")
            if not sep:
                return None
            left = re.sub(r"\bvoted to\s*$", "", left) + " " + item
        elif update.group() != "now":
            parts = re.split(r"\b(?:to|with|from)\b", tail, maxsplit=1)
            if len(parts) != 2 or not parts[1].strip():
                return None
            left += " " + parts[0]
    elif pred := _EN_COPULA.search(line):
        left = line[: pred.start()]
        rest = line[pred.end() :].strip()
        if not rest:
            return None
        if verb := re.match(r"(\w+ed|paid)\s+(?:by|at|in|on|with)\b", rest):
            left += " " + verb[1]
    elif relation := re.search(r"\b(?:at|to|in|by|on)\b", line):
        left = line[: relation.start()]
    elif re.match(r"^(who|which)\b", query):
        left = re.sub(r"^\S+\s+", "", line)
    words = _terms(left.strip())
    # 只有疑问词前置或任命句式才会改变属性的位置。
    reorder = query.startswith(("who ", "which ", "what ")) and not query.startswith(
        ("who is ", "what is ", "which is ")
    )
    # 疑问词前置时允许受词单复数变化，不对姓名、所有格或地点前缀作词干裁剪。
    if update and reorder and not owner:
        target = tuple(w[:-1] if w.endswith("s") and w[:-1] in words else w for w in target)
    if words == target or (update and reorder and sorted(words) == sorted(target)):
        return update is not None
    if not update and re.match(r"^what\b", query):
        # 询问订购对象的属性时，值在动词与介词之间。
        pair = re.fullmatch(r"(i|we) (\w+ed) (.+) for (.+)", line)
        if pair and _terms(pair[2] + " " + pair[4]) == target[1:]:
            return False
        if (
            words[-1:] == ("answer",)
            and target[-1:] == ("name",)
            and words[:-1]
            and words[:-1] == target[:-2]
        ):
            return False
    if not update and query.startswith("which "):
        if len(target) >= 2 and words == target[1:] and target[1] == "subscribe":
            return False
        # 疑问主语对应的答案可以有多个词，后面的动作和宾语须完整一致。
        verb = re.search(r"\b\w+s\b", query)
        if (
            verb
            and (found := re.search(rf"\b{re.escape(verb[0])}\b", line))
            and found.start() > 0
            and _terms(line[found.start() :]) == target
        ):
            return False
    if (
        update
        and update.group().startswith(("mov", "relocat"))
        and query.startswith("where ")
        and target[-1] in {"park", "place"}
    ):
        return words == target[:-1] or None
    return None


def matches(query: str, line: str) -> bool | None:
    """返回明确修订、普通陈述或无法对齐。"""
    if re.search(r"[\u3400-\u9fff]", query):
        return _zh_match(query, line)
    return _english_match(query, line)


def related(query: str, line: str) -> bool:
    """只用于识别可能相关的限制信号，不据此合并实体。"""
    if re.search(r"[\u3400-\u9fff]", query):
        ask = _ZH_TRAIL.search(query)
        topic = _zh(query[: ask.start()]) if ask else ""
        return any(topic[i : i + 2] in line for i in range(len(topic) - 1))
    return bool(set(_terms(query)).intersection(_terms(line)))
