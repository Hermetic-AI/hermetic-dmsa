"""在同组原文之间对齐显式的对象、属性和单位。只处理可以逐词核对的请求。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from unicodedata import normalize

_EXPLICIT = re.compile(
    r"本册|这本|本项目|本仓|登记|笔记|记录中|单位|适用对象|计量|每[桌张人组份件天月次]|"
    r"\b(?:notebook|my own|audience|per|unit|in my records?|in this project)\b"
)
_PAIR = re.compile(r"两条|两段|两份|\bboth\b")
_DIRECTIVE = re.compile(
    r"(?:请|只|仅|查一下|查找|查|查询|看|引用|摘录|关于|在本册|在本项目|本册里?|这本|"
    r"我自己|本人|我的?|登记|记下|记录中?|笔记中?|内|指定|全文|规定全文|的)+"
)
_WORDS = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_EN_FILL = frozenset(
    {
        "the",
        "a",
        "an",
        "my",
        "own",
        "from",
        "this",
        "that",
        "in",
        "is",
        "did",
        "what",
        "which",
        "how",
        "of",
        "for",
        "at",
        "i",
        "record",
        "records",
        "notebook",
        "please",
        "retrieve",
        "only",
        "return",
        "quote",
        "just",
        "complete",
        "give",
        "rule",
        "show",
        "tell",
        "me",
        "find",
        "unit",
        "per",
        "each",
    }
)
_COMPLEX = re.compile(
    r"授权|委派|废止|失效|撤[销回]|更正|生效|有效期|截止|例外|除外|未定|待定|尚未|"
    r"暂不|未知|禁止|不适用|不再|未登记|没有记录|"
    r"\b(?:cancel\w*|exception|unknown|pending|not|never|invalid|revok\w*|"
    r"replace\w*|withdr\w*|formerly|unless|if|until|expire\w*|authori[zs]\w*)\b"
)
_MANDATORY = re.compile(r"必须|应当|务必|须|强制|\b(?:must|requires?|mandatory|obliged)\b")
_LOCATION = re.compile(
    r"集合|会合|地点|地址|报到|\b(?:location|meet\w*|address|venue|check in at|gather at)\b"
)
_QUANTITY = re.compile(r"单位|计量|配额|净重|\b(?:unit|per|quota|weight)\b")
_VALUE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:[a-z]+|[一-鿿]+|[%℃])")
_CN = re.compile("[一-鿿]")


def _fold(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


def wants(query: str, *, day: str | None = None) -> bool:
    """不接管修订、授权和日期判断。普通话题检索不加额外限制。"""
    q = _fold(query)
    if day or len(q) > 240 or _COMPLEX.search(re.split(r"[?？。]", q)[0]):
        return False
    if _PAIR.search(q):
        return bool(_MANDATORY.search(q) and _LOCATION.search(q))
    return bool(_EXPLICIT.search(q))


def _split_topic(query: str, pair: bool) -> str:
    """剥离说明文字，保留人群、项目和字段，不补出问句里没有的实体。"""
    if pair:
        if _CN.search(query):
            return re.split(r"集合|会合|地点|地址|报到", query)[0]
        return query.rpartition(" for ")[2].partition(",")[0]
    first = re.split(r"[?。;!]", query)[0]
    if _CN.search(first):
        clauses = first.split(",")
        first = "".join(
            c
            for c in clauses
            if not re.match(
                r"(?:请)?(?:不含|排除|保留|只取|没写|若无|没有|(?:仅|只)?以.{1,15}记录为准$)", c
            )
        )
        first = re.sub(r"^(?:在|于)(?!本册|本项目)", "", first)
        return re.sub(r"(?:是什么|是多少|为多少|叫什么|规定全文|规定原文)$", "", first)
    return re.split(r",\s*(?:including|keep|with|please|include)\b", first)[0]


def _covered(cn: list[str], en: set[str], line: str) -> bool:
    """中文按连续字串分块覆盖，允许主语与属性间插入谓语，不接受孤立单字。"""
    if not en <= set(_WORDS.findall(line)):
        return False
    for part in cn:
        if part in line:
            continue
        if not any(part[:j] in line and part[j:] in line for j in range(2, len(part) - 1)):
            return False
    return True


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """同一条中必须核全所问属性。两个要求只接受同一对象、两条互补原件。"""
    if not wants(query, day=day):
        return None
    q = _fold(query)
    pair = bool(_PAIR.search(q))
    topic = _split_topic(q, pair)
    cn = [p for p in _DIRECTIVE.split(topic) if _CN.search(p)]
    en = set(_WORDS.findall(topic)) - _EN_FILL
    if (cn and any(len(p) < 2 for p in cn)) or (sum(map(len, cn)) < 5 and len(en) < 3):
        return None
    if not topic or re.search(r"\b(?:and|or)\b|或者|以及|、", topic):
        return None
    exact = {}
    for cid, raw in rows.items():
        line = _fold(raw)
        if not _covered(cn, en, line):
            continue
        checked = re.sub(r"\bif you are (?:among |in )?", "", line) if pair else line
        if (
            _COMPLEX.search(checked)
            or "?" in line
            or re.search(
                r"(?:排除|非|不含|不包括|不允许)|\b(?:exclude\w*|except|excepting|rather than)\b",
                line,
            )
        ):
            return None
        if re.search(r"\bper\b", topic):
            unit = re.search(r"\bper\s+([a-z-]+)", topic)
            if not unit or not re.search(rf"\b(?:per|each)\s+{re.escape(unit[1])}\b", line):
                continue
        if _QUANTITY.search(q) and not pair and len(_VALUE.findall(line)) != 1:
            return None
        exact[cid] = line
    if pair:
        locations = [key for key, v in exact.items() if _LOCATION.search(v)]
        conditions = [key for key, v in exact.items() if _MANDATORY.search(v)]
        if len(locations) == len(conditions) == 1 and locations != conditions:
            return locations[0], conditions[0]
        return None
    if len(exact) == 1:
        return tuple(exact)
    abstain = re.search(r"留空|无则不答|\b(?:empty|absent|unrecorded|not on file|no guesses)\b", q)
    if (
        not exact
        and abstain
        and re.search(r"本册|这本|本项目|\bnotebook\b", q)
        and not any(_COMPLEX.search(_fold(raw)) for raw in rows.values())
    ):
        return ()
    return None
