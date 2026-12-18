"""显式全文引用只选唯一的标题原件；调用方负责可见性、完整性和交付预算。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from dmsa.memory.kernel import quote_focus_group, quote_focus_notice


@dataclass(frozen=True)
class _Heading:
    """标题和可选的署名范围。两者都不能靠正文补齐。"""

    title: str
    owner: str = ""


_PAIRS = {"《": "》", "〈": "〉", "「": "」", "『": "』", "“": "”", "‘": "’", '"': '"', "'": "'"}
_MARKED = re.compile(
    "|".join(
        re.escape(a) + r"([^" + re.escape(a + b) + r"\r\n]{1,160})" + re.escape(b)
        for a, b in _PAIRS.items()
    )
)
_SUFFIX = re.compile(
    r"(?:包括|包含|含|连同|保留|带上|务必含)[^，,。；;]*"
    r"|(?:不|不要|无需|勿)(?:附|加|带上|删|省略|改写|解释|总结)[^，,。；;]*"
    r"|(?:including|include|keeping|keep|with)\s+(?:(?:the|its|all|both|original)\s+)*"
    r"(?:headings?|titles?|footers?|endings?|restrictions?|exceptions?|conditions?|punctuation)\b[^,.;]*"
    r"|(?:without|no|do not|don't)\s+(?:edits?|changes?|commentary|other|add|omit|summari[sz]e)"
    r"\b[^,.;]*",
    re.I,
)
_PART = re.compile(
    r"不要|不必|无需|最后一句|只要标题|只要开头|只要末尾|摘要|概括|缩写|节选|片段|部分内容|翻译|仅摘|最新|之前|第[一二三四五六七八九十\d]+[段句章节条]"
    r"|\b(?:summary|summari[sz]e|translate|paraphrase|excerpt|paragraph|clause|section|"
    r"sentence|qualifier|restriction|except|excluding|omit|instead|latest|previous|as of|not)\b"
)
_CN_PREFIX = re.compile(
    r"请问|请|帮我|麻烦|只|仅|直接|给我|把|将|按原样|原样|逐字逐句|逐字|一字不差地?|"
    r"完整地?|全文|整篇|整份|整条|全部|复制|照抄|抄录|抄写|抄出|引用|复述|给出|提供|"
    r"显示|返回|输出|列出|展示|原文|题为|标题为|名为|发我|发送|原封不动地?|照录"
)
_CN_END = re.compile(
    r"(?:的|请|逐字|原样|完整|整篇|整份|整条|全部|一字不差|文本|全文|原文|原件|原封不动|"
    r"内容|正文|给我|给出|抄录|照抄|抄写|引用|复制|输出|返回|显示|提供|展示|出来|是什么)+"
)
_EN_ACTION = re.compile(
    r"^(?:please )?(?:(?:could|can|would) you )?(?:please )?(?:(?:just|only) )?"
    r"(?:quote|copy|transcribe|reproduce|print|show|give|provide|return|display|recite|read)"
    r"(?: me)?\s+"
)
_EN_PREFIX = re.compile(
    r"^(?:(?:the|a|just|only|entire|whole|full|complete|original|exact|verbatim|unaltered|"
    r"text of|contents of|wording of|copy of|version of|document titled|titled|entitled|named) )+"
)
_EN_END = re.compile(
    r"(?: verbatim| word[- ]for[- ]word| in full| in its entirety| exactly(?: as written)?|"
    r" unchanged| only)+$"
)
_DOCUMENT = re.compile(
    r"[\w'-]+(?: [\w'&/-]+){0,18} (?:notice|bulletin|memo|policy|message|announcement|letter|"
    r"statement|document|circular|instructions|agreement|guidelines|declaration|report|advisory|"
    r"manual|charter|newsletter|email|record|minutes|poster|invitation|transcript)"
)
_OWNER = re.compile(r"[\w·&' -]{1,64}")
_REFERENCE = re.compile(
    r"参见|见下|另见|提到|提及|关于|据说|转述|根据|详见|读过|参考|引用|讨论|解读|摘要|"
    r"\b(?:see|refer|summary|mentions?|about|review|excerpt|from|discuss)\b"
)


def _norm(text: str) -> str:
    """仅供比较，保留有语义的数字、标点和词边界。"""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _main(query: str) -> str:
    """只去掉句末附带的排版要求，未识别的限制保留在问题里。"""
    head = query.strip().rstrip("。.!！?？")
    while True:
        parts = re.split(r"[,，;；。]|\.\s+", head)
        if len(parts) < 2 or not _SUFFIX.fullmatch(parts[-1].strip()):
            return head
        head = head[: -len(parts[-1])].rstrip(" ,，;；。.")


def _zh(head: str, mark: re.Match[str]) -> _Heading | None:
    """书名号外的主体是独立约束，不能靠同名文档替换。"""
    left, right = head[: mark.start()].strip(), head[mark.end() :].strip()
    if right and not _CN_END.fullmatch(right):
        return None
    if not re.search(
        r"全文|原文|整[条篇份]|逐字|完整|原样|照抄|一字不差|原封不动|照录", left + right
    ):
        return None
    while token := _CN_PREFIX.match(left):
        left = left[token.end() :].lstrip()
    owner = left.removesuffix("的").strip()
    if owner and (not _OWNER.fullmatch(owner) or _REFERENCE.search(owner)):
        return None
    return _Heading(mark[0][1:-1].strip(), owner)


def _parse(query: str, day: str | None) -> _Heading | None:
    """只接收原样索取整份文档的请求，日期、局部摘录与多目标留给原流程。"""
    if day is not None or len(query) > 512:
        return None
    normalized = _norm(query)
    if len(list(_MARKED.finditer(normalized))) > 1:
        return None
    head = _main(normalized)
    marks = list(_MARKED.finditer(head))
    if (
        not head
        or any(not re.search(r"\w", m[0]) for m in marks)
        or _PART.search(_MARKED.sub("", head))
    ):
        return None
    if marks and re.search("[\u4e00-\u9fff]", _MARKED.sub("", head)):
        return _zh(head, marks[0])
    action = _EN_ACTION.match(head)
    if not action or not re.search(
        r"\b(?:verbatim|word[- ]for[- ]word|whole|entire|entirety|full|complete|unaltered|"
        r"original text|exact text|exactly as written)\b",
        _MARKED.sub("", head),
    ):
        return None
    target = _EN_END.sub("", head[action.end() :])
    target = _EN_PREFIX.sub("", target, count=1)
    target = re.sub(
        r"^(?:notice|memo|letter|announcement|document|report) (?:titled|named|called|entitled) ",
        "",
        target,
    )
    if marked := _MARKED.fullmatch(target):
        return _Heading(marked[0][1:-1].strip())
    if not _DOCUMENT.fullmatch(target) or re.search(
        r"\b(?:and|or|from|in|of|for|this|that|my|your|other|any|all)\b", target
    ):
        return None
    return _Heading(target)


def _matches(wanted: _Heading, raw: str) -> bool | None:
    """只认行首标题，不能从普通正文中的同名引用或标题片段补齐。"""
    text = unicodedata.normalize("NFC", raw).strip()
    text = re.sub(r"^(?:#{1,6}\s+|(?:标题|title)\s*[:：]\s*)", "", text, flags=re.I)
    opening = _MARKED.search(text)
    if opening and (not opening.start() or _OWNER.fullmatch(text[: opening.start()])):
        owner = _norm(text[: opening.start()])
        if (wanted.owner and owner != wanted.owner) or _REFERENCE.search(owner):
            return False
        if (
            owner
            and not wanted.owner
            and (
                owner.isascii()
                or re.search("我|请|阅读|读了|看了|发送|请看|转发|收录|据|见", owner)
            )
        ):
            return False
        title = _norm(opening[0][1:-1])
        rest = text[opening.end() :]
        if rest and rest[0].isascii() and rest[0].isalnum():
            return False
        body = rest.lstrip(" \n\t\r:：。.-—")
    else:
        pieces = re.split(r"[:：。\r\n]|\.(?=\s|$)", text, maxsplit=1)
        if wanted.owner or len(pieces) != 2:
            return False
        title, body = _norm(pieces[0]), pieces[1]
    if title != wanted.title:
        return False
    # 同名残片与完整原件并存时也无法排除版本冲突，不能算作唯一。
    if not re.search(r"\w", body) or re.search(
        r"^(?:的|修订版|摘要|节选|另见|详见|见附件|已撤销|已作废|已取消|was |is |summary\b|"
        r"see (?:attached|attachment)|revoked\b|withdrawn\b)|(?:…|\.\.\.)$",
        _norm(body),
    ):
        return None
    return True


def wants(query: str, *, day: str | None = None) -> bool:
    """查询是否明确指定标题或公告的来源并要求完整原文。"""
    if day is not None or len(query) > 512:
        return False
    q = _norm(query)
    return any((quote_focus_group.parse(q), _parse(query, day), quote_focus_notice.parse(q)))


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """整组请求缺证时返回空元组。单篇引用无把握时仍交由原流程。"""
    if day is not None or len(query) > 512:
        return None
    if group := quote_focus_group.parse(_norm(query)):
        return quote_focus_group.select(group, {key: _norm(value) for key, value in rows.items()})
    target = _parse(query, day)
    if not target or not target.title:
        notice = quote_focus_notice.parse(_norm(query))
        if notice is None:
            return None
        return quote_focus_notice.choose(notice, {key: _norm(value) for key, value in rows.items()})
    found = None
    for key, text in rows.items():
        match = _matches(target, text)
        if match is None or (match and found is not None):
            return None
        if match:
            found = key
    return (found,) if found is not None else None
