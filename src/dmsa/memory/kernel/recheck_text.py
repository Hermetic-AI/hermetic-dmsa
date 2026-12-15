"""复查规则的文本解析: 去来源头、抽范围词、同范围判定与引用编号识别.

全部是确定性的字符串处理, 不依赖语料领域词典; 解析只影响「是否值得补查」与
「用哪些词收窄」, 不产生结论, 也不改原文。
"""

from __future__ import annotations

import re

MAX_LOOKUP_TERMS = 3
# 同范围判定: 至少共享四个句内二元片段, 且较短语被较长句覆盖 75% 以上.
MIN_SHARED_TOKENS = 4
CLAUSE_CONTAINMENT = 0.75

_META_LINE = re.compile(r"^\[[^\]\r\n]*\]\s*$", re.M)
_LEADING_META = re.compile(r"^(?:\[[^\]\r\n]{0,200}\]\s*)+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
_ASCII_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,}")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_LIKE_ESCAPE = str.maketrans({"\\": "\\\\", "%": "\\%", "_": "\\_"})
_ID = re.compile(r"(?<![A-Za-z0-9_])([A-Z]{1,3}-?\d{1,4})(?![A-Za-z0-9_])")
_REVISION_ID = re.compile(
    r"(?:修订|修正|版本|revision|rev\.?)[^\n]{0,12}?([A-Z]{1,3}-?\d{1,4})", re.I
)
_EXCEPTION_ID = re.compile(
    r"(?:例外|除外|特例|exception|except(?:ion)?)[^\n]{0,24}?([A-Z]{1,3}-?\d{1,4})", re.I
)
_REVISION_HINT = re.compile(
    r"以.{0,8}(?:修订|修正|更新).{0,6}为准|以最新|修订通知|修订后|最新版本|"
    r"subject to (?:the )?(?:latest )?revision|revised by|superseded by|"
    r"replaces? version|as revised",
    re.I,
)
_EXCEPTION = re.compile(r"例外|除外|特例|exception|except(?:ion)?s?\b", re.I)
_REPLACEMENT = re.compile(
    r"改为|改成|调整为|不再|已废止|已作废|instead of|no longer|now uses|"
    r"supersed|replac(?:e|es|ed)|deprecated",
    re.I,
)
_CUE = re.compile(r"参见|参照|详见|依据|根据|依照|按照|见|按|为准|后续|修订|修正|更新|通知")
_FUNCTION_CHARS = "为是的了和与或按在把被对从向于就都也很更已未不仅"
_STOP_TERMS = frozenset({"为准", "后续", "通知", "修订", "修正", "更新", "以上", "以下"})
_ASCII_STOP = frozenset(
    {"uses", "use", "used", "with", "from", "that", "this", "the", "and", "for", "now", "instead"}
)


def evidence_body(text: str) -> str:
    """去掉来源头与 ``[source=…]`` 前缀, 只保留可判定正文."""
    cleaned = _META_LINE.sub("", text)
    return _LEADING_META.sub("", cleaned.strip()).strip()


def _cjk_pieces(body: str) -> tuple[str, ...]:
    """把中文长句按引用/修订提示语切开并去掉虚词, 得到可比较的范围片段."""
    pieces: list[str] = []
    for run in _CJK_RUN.findall(body):
        for piece in _CUE.split(run):
            term = piece.strip(_FUNCTION_CHARS)
            if len(term) >= 2:
                pieces.append(term)
    return tuple(pieces)


def scope_terms(text: str) -> tuple[str, ...]:
    """从正文抽取有界的范围词, 供补查按词收窄; 不含数字与虚词."""
    body = evidence_body(text)
    terms: list[str] = [
        term
        for term in _cjk_pieces(body)
        if term not in _STOP_TERMS and not any(ch.isdigit() for ch in term)
    ]
    for word in _ASCII_WORD.findall(body):
        low = word.lower()
        if low in _ASCII_STOP or any(ch.isdigit() for ch in low):
            continue
        terms.append(low)
    return tuple(dict.fromkeys(terms))[:MAX_LOOKUP_TERMS]


def clause_tokens(text: str) -> frozenset[str]:
    """生成同范围比较用的句内片段集合; 数字不参与, 避免把金额当范围."""
    body = evidence_body(text).lower()
    tokens: set[str] = set()
    for piece in _cjk_pieces(body):
        tokens.update(piece[index : index + 2] for index in range(len(piece) - 1))
    tokens.update(word.lower() for word in _ASCII_WORD.findall(body))
    return frozenset(token for token in tokens if not any(ch.isdigit() for ch in token))


def same_clause(left: str, right: str, left_key: str = "", right_key: str = "") -> bool:
    """判断两条证据是否在说同一条款; 有显式 clause 键时以键相等为准."""
    if left_key and right_key:
        return left_key == right_key
    first, second = clause_tokens(left), clause_tokens(right)
    shared = len(first & second)
    if shared < MIN_SHARED_TOKENS:
        return False
    return shared / max(1, min(len(first), len(second))) >= CLAUSE_CONTAINMENT


def numeric_values(text: str) -> tuple[float, ...]:
    """抽取正文中的数值; 先剔除形如 R7 的引用编号, 避免把编号当金额."""
    return tuple(float(value) for value in _NUMBER.findall(_ID.sub(" ", evidence_body(text))))


def revision_ids(body: str) -> frozenset[str]:
    """取「修订 / revision」附近出现的编号."""
    return frozenset(match.group(1) for match in _REVISION_ID.finditer(body))


def exception_ids(body: str) -> frozenset[str]:
    """取「例外 / exception」附近出现的编号."""
    return frozenset(match.group(1) for match in _EXCEPTION_ID.finditer(body))


def bare_ids(body: str) -> frozenset[str]:
    """取正文里的全部引用编号(形如 R7), 供「参见 R7」这类指针识别."""
    return frozenset(_ID.findall(body))


def has_revision_hint(body: str) -> bool:
    """正文是否声明「以修订/最新版本为准」但没有给出编号."""
    return bool(_REVISION_HINT.search(body))


def has_exception_marker(body: str) -> bool:
    """正文是否提到例外/除外条款."""
    return bool(_EXCEPTION.search(body))


def has_replacement_marker(body: str) -> bool:
    """正文是否使用「改为/不再/instead of」这类替换表述."""
    return bool(_REPLACEMENT.search(body))


def exception_phrase(body: str) -> str:
    """取出与例外相关的范围片段, 用作引用补查的收窄词."""
    for term in _cjk_pieces(body):
        if _EXCEPTION.search(term):
            return term
    return ""


def like_pattern(value: str) -> str:
    """把检索词转成已转义的 LIKE 模式; 适配器复用同一转义口径."""
    return f"%{value.translate(_LIKE_ESCAPE)}%"
