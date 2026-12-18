"""按公告的明确发布者或服务范围选择原件，不用转述问题猜测正文。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

_KIND_RE = re.compile(
    r"公告|通知|通告|告示|启事|声明|\b(?:notice|announcement|bulletin|advisory|statement)\b"
)
_CN_INTRO = re.compile(
    r"请|帮我|麻烦|想|我想|先|关于|查询|查阅|查|问|看看|核对|了解|找|看|针对|有关|"
    r"引用|完整|逐字|抄录|把|给出|将|原样|提供|摘录"
)
_CN_SCOPE = re.compile(
    r"(?P<owner>[\w·-]{2,40}?)的(?P<topic>[\w·-]{2,40}?)"
    r"(?:的?(?:公告|通知|通告|告示|启事|声明))?"
)
_EN_SCOPE = re.compile(
    r"(?:for|at|about|regarding|concerning|as for|in relation to|in regard to) "
    r"(?P<owner>[\w'’&-]+(?: [\w'’&-]+){0,9})"
)
_NEGATIVE = re.compile(
    r"只(?:要|给|取|摘|引|抄)(?:出|用)?(?:首|最|第|其|后|前|一)|第[一二三四五六七八九十\d]+句|"
    r"(?:不要|别|不必|无需|不需|不要再|不想)(?:引用|抄|完整|引出|给出|返回|逐字)|"
    r"摘要|大意|最新|历史版本|截至|翻译|删去|省去|去掉|省略|删掉|转述公告|选取|节选|"
    r"\b(?:summary|summari[sz]e|instead|first|last|second|third|latest|previous|as of|"
    r"translate|paraphrase|exclude|excluding|except|skip|either|don't|omit|"
    r"leaving out|not|previously|version)\b"
)
_SCOPE_UNCLEAR = re.compile(
    r"(?:这个|那个|这里|那里|上述|本店|某个|某家|他们|它们|我们的|我听说|据说|据称|转述|或者|以及)"
    r"|\b(?:the|this|that|some|any|other|both|their|our|your|my|it|them|unknown|"
    r"or|and|versus|via|from|before|after)\b"
)
_CN_ACTION = re.compile(r"引出|引用|照录|抄写|照抄|抄录|摘录|引述|给出|返回|复现|原文|逐字")
_EN_ACTION = re.compile(
    r"\b(?:quote|copy|transcribe|reproduce|recite|cite|print|provide|give|return)\b"
)
_FULL = re.compile(
    r"完整|全部|整[段篇份条]|原样|逐字|全文|原文|一字不差|"
    r"\b(?:full|complete|whole|entire|both|all|verbatim|word[- ]for[- ]word|entirety)\b"
)
_COUNTS = {
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "both": 2,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
}
_NUMBER = re.compile(
    r"(?:[一二两三四五六七八九十\d]+)(?=句话?|个句子)|"
    r"\b(?:both|two|three|four|five|\d+)(?= (?:quoted )?sentences?\b)"
)
_PARTIAL = re.compile(
    r"(?:不|别|勿|无需|不要|不得)(?:要)?(?:省略|省掉|漏掉|删去|删掉|去掉|截断|遗漏)|"
    r"\b(?:don't|do not|without|never)\s+(?:omit|skip|drop|leave out|omitting|skipping)\b"
)


@dataclass(frozen=True)
class Notice:
    """以可核实的公告标识和请求句数为约束，不推断询问中的同义词。"""

    scope: str
    kind: str
    count: int | None


def parse(query: str) -> Notice | None:
    """识别前置范围和整段引用指令。拒绝单句、节选、无署名及多主题。"""
    if len(query) > 512:
        return None
    q = _PARTIAL.sub("", query)
    kinds = _KIND_RE.findall(q)
    if len(kinds) != 1 or _NEGATIVE.search(q) or not _FULL.search(q):
        return None
    kind = kinds.pop()
    first = re.split(r"[,，。；;:：?？!！]|\.(?=\s|$)", q, maxsplit=1)[0].strip()
    if kind.isascii():
        scope = _EN_SCOPE.fullmatch(first)
        if (
            not scope
            or not _EN_ACTION.search(q)
            or not re.search(r"\b(?:sentences|quoted|quotation|quotation marks|in quotes)\b", q)
        ):
            return None
        key = scope["owner"]
        # 无标题时只接受回指发布者的公告，不能忽略另一来源或有名称的服务。
        if len(key) < 3 or re.search(r"\b(?:only the|without the)\b", q):
            return None
        if not re.search(
            r"\b(?:the|its|this|that) "
            rf"(?:(?:quoted|full|whole|entire|complete|original) )?{kind}\b",
            q,
        ) or re.search(
            rf"\b{kind} (?:from|by|of|for|about|on|issued|posted|published|regarding)\b", q
        ):
            return None
    else:
        if re.search(r"(?:和|及|或|与|、)", first):
            return None
        while intro := _CN_INTRO.match(first):
            first = first[intro.end() :].strip()
        scope = _CN_SCOPE.fullmatch(first)
        if (
            not scope
            or not _CN_ACTION.search(q)
            or not re.search(r"引号|引文|句子|句话|[两二三四五\d]句", q)
        ):
            return None
        key = scope["owner"] + "的" + scope["topic"]
        if (
            "的" in scope["owner"]
            or "的" in scope["topic"]
            or _KIND_RE.search(scope["topic"])
            or _KIND_RE.search(scope["owner"])
        ):
            return None
    if _SCOPE_UNCLEAR.search(key) or not re.search(r"[a-z\u4e00-\u9fff]", key):
        return None
    counts = set(_NUMBER.findall(q))
    if len(counts) > 1:
        return None
    count = None
    if counts:
        n = counts.pop()
        count = int(n) if n.isdecimal() else _COUNTS.get(n)
        if count is None or count < 2:
            return None
    return Notice(key, kind, count)


_PAIRS = {"“": "”", "「": "」", "『": "』", "‘": "’", '"': '"', "'": "'"}
_EN_VERB = r"(?:posted|published|issued|released|displayed|printed)"
_CN_VERB = r"(?:发布|张贴|公布|刊登|发出)"
_LEAD = r"(?:\s*[.:：。！!；;—]\s*|\s+)"
_CUT = re.compile(
    r"\.{3}|…|另见附件|详见附件|下略|节选|已撤销|已作废|\b(?:withdrawn|revoked|excerpt|truncated)\b"
)


def _prefix(target: Notice) -> re.Pattern[str]:
    """公告应为直接陈述而非第三方转述，主体或服务名都不做前缀近似。"""
    scope = re.escape(target.scope)
    kind = target.kind
    if kind.isascii():
        return re.compile(
            rf"^(?:{scope} {_EN_VERB} (?:(?:a|an|the|this|its|the following) )?{kind}"
            rf"|{scope}(?:'s|’s)? {kind}(?: (?:reads?|states?|says?))?"
            rf"|(?:the )?{kind} (?:from|by|issued by|posted by) {scope}){_LEAD}"
        )
    return re.compile(
        rf"^{scope}(?:的|{_CN_VERB}(?:了|的)?)?{kind}"
        r"(?:写着|写明|载明|注明|规定|内容|原文|上写着|中写道|写道|称|如下|说)?"
        r"(?:如下|为)?[\s:：。，,；;—-]*(?!\w)"
    )


def _whole(text: str, count: int | None) -> bool:
    """整条引文必须闭合，句读可以混用。无法核实句数或疑似省略时不取。"""
    value = text.strip()
    if value.endswith(("。", ".", "!", "！", "?", "？")):
        value = value[:-1].rstrip()
    if not value or value[0] not in _PAIRS or value[-1] != _PAIRS[value[0]]:
        return False
    body = value[1:-1].strip()
    if not body or _CUT.search(body) or re.search(r'["“”「」『』]|(?<!\w)[‘\']|[’\'](?!\w)', body):
        return False
    pieces = re.split(r"[。！？!?]+|\.(?=\s|$|[\u4e00-\u9fff])", body)
    if pieces[-1].strip() or not all(re.search(r"\w", p) for p in pieces[:-1]):
        return False
    total = len(pieces) - 1
    return total >= 2 and (count is None or total == count)


def choose(target: Notice, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """同一范围多个候选或缺少完整引文均交回原流程，不以写入顺序猜测版本。"""
    prefix = _prefix(target)
    result = None
    for key, text in rows.items():
        if match := prefix.match(text):
            if result is not None or not _whole(text[match.end() :], target.count):
                return None
            result = (key,)
    return result
