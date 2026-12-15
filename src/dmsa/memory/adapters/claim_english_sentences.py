"""英文断言的句级解析: 与中文解析同一条流程 —— 子句间继承、保留、否定与不确定降级.

对应开发手册 01 方向「拆出事实和限制」的英文面。:mod:`claim_sentences.parse_claims` 把
纯英文的行交到这里 (含汉字的行仍走中文规则); 本模块只做分句与流程, 词表在
:mod:`claim_english`, 日期与时刻在 :mod:`claim_english_dates`。分句按逗号、分号与
but / except / while 切, 句子按句号 / 问号 / 叹号切 (小数点里的句号不算); 保留、语气档位
与否定挂接沿用中文解析的同一组函数, 保证两种语言同一口径。多出的一条: 否定出现在本句
第一条断言之前时 (「I no longer drink coffee, I drink tea now」), 旧值挂到随后那条断言上。
"""

from __future__ import annotations

import re

from dmsa.memory.adapters import claim_english as table
from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_RETRACT,
    MODALITY_UNCERTAIN,
    ScopedClaim,
)
from dmsa.memory.adapters.claim_sentences import (
    _attach_negation,
    _lines,
    _mark_preserved,
    _pick_modality,
)
from dmsa.memory.kernel.scope_guards import normalize_guard

# 分句: 分号、逗号与转折连词。「March 3rd, 2025」里夹着年份的逗号与「1,200」里的千分位不算;
# 冒号出现在时刻里, 也不算。
CLAUSE_SPLIT = re.compile(
    r";|,(?!\s*(?:19|20)\d{2}\b)(?!\d{3}\b)|\b(?:but|except|while|whereas)\b", re.I
)
BELONGS_SPLIT = re.compile(r"belongs?\s+to|part\s+of|falls?\s+under", re.I)


Sentence = tuple[str, int, int, bool, str]


def parse_english_claims(
    content: str, *, role: str, default_year: int, offset: int = 0
) -> list[ScopedClaim]:
    """把纯英文的消息拆成带范围与更正气味的断言列表; ``offset`` 是这段文字在整条消息里的起点."""
    claims: list[ScopedClaim] = []
    for line_start, line in _lines(content):
        for piece, start, end, question, body in _sentences(line):
            if _fact_owned(body):
                continue
            claims.extend(
                _parse_sentence(
                    piece,
                    offset + line_start + start,
                    offset + line_start + end,
                    role=role,
                    default_year=default_year,
                    question=question,
                    body=body,
                )
            )
    return claims


def _fact_owned(body: str) -> bool:
    """带起止日期、且 FACT 正则自己就能提取的句子交给事实层, 断言层不再记一条.

    事实层对生效区间有完整语义 (到期回落、尚未生效不取代); 断言层在写入时按「同范围
    最新表述」立即撤销旧值, 再记一条只会在区间开始之前就把旧值撤掉。
    """
    try:
        from dmsa.memory.adapters.text import FACT  # 延迟导入: 写入路径同时加载两边
    except ImportError:  # 没有事实层的副本里按普通句子处理
        return False
    stripped = body.rstrip(" .!?")
    dated = table.extract_date_window(stripped, 2000)[2]
    return dated and bool(FACT.fullmatch(body) or FACT.fullmatch(stripped))


def _sentences(line: str) -> list[Sentence]:
    """按句末标点切分, 保留每段在行内的字符区间 (左闭右开)、「是不是问句」与正文.

    正文带着句末标点, 与 FACT 路径记下的整行一致 (定位键会去掉句末标点, 两种写法等价)。
    小数点里的句号不算句末; 问号在切分时被去掉, 所以单独记下来交给语气判断。
    """
    parts: list[Sentence] = []
    start = 0
    for index, char in enumerate(line):
        closing = index + 1 == len(line) or line[index + 1].isspace() or line[index + 1] in "\"'”)"
        if char in "!?" or (char == "." and closing):
            if line[start:index].strip():
                parts.append(
                    (line[start:index], start, index, char == "?", line[start : index + 1].strip())
                )
            start = index + 1
    tail = line[start:]
    if tail.strip():
        parts.append((tail, start, len(line), False, tail.strip()))
    return parts


def _clauses(sentence: str) -> list[tuple[str, int, int]]:
    """按逗号、分号与转折连词切分, 保留每段在句内的字符区间 (左闭右开)."""
    parts: list[tuple[str, int, int]] = []
    start = 0
    for found in CLAUSE_SPLIT.finditer(sentence):
        if sentence[start : found.start()].strip():
            parts.append((sentence[start : found.start()], start, found.start()))
        start = found.end()
    tail = sentence[start:]
    if tail.strip():
        parts.append((tail, start, len(sentence)))
    return parts


def _claim(
    piece: str,
    start: int,
    end: int,
    body: str,
    role: str,
    subject: str,
    relation: str,
    value: str,
    guard: list[tuple[str, str]],
    valid_from: str,
    valid_to: str,
    modality: str,
    old_value: str = "",
) -> ScopedClaim:
    """按原句位置拼一条断言 (与中文解析的字段一一对应)."""
    return ScopedClaim(
        subject=subject,
        relation=relation,
        value=value,
        guard=normalize_guard(guard),
        valid_from=valid_from,
        valid_to=valid_to,
        modality=modality,
        span_start=start,
        span_end=end,
        body=body.strip(),
        role=role,
        old_value=old_value,
    )


def _belongs_to_value(piece: str) -> str:
    """「X belongs to Y」的 Y 值; 没有写明归属时返回空, 不猜地名."""
    matched = BELONGS_SPLIT.split(piece, maxsplit=1)
    if len(matched) == 2:
        tail = re.sub(r"^[,;:!\?.\s]+|[,;:!\?.\s]+$", "", matched[1])
        tail = re.sub(r"^(?:the|a|an)\s+", "", tail, flags=re.I)
        if tail:
            return tail[:24].casefold()  # 与 FACT 路径同一写法 (主语和值都折叠大小写)
    return ""


def _parse_sentence(
    sentence: str,
    start: int,
    end: int,
    *,
    role: str,
    default_year: int,
    question: bool = False,
    body: str = "",
) -> list[ScopedClaim]:
    """解析一个句子: 子句间继承主语、关系、范围与有效期 (与中文解析同一流程).

    范围按维度继承: 子句自己写明了某一维度 (如「on weekends」) 就取代沿用的那一维, 没有
    写明的维度才沿用前面子句的。
    """
    text = body or sentence.strip()
    carry_subject = ""
    carry_relation = ""
    carry_guard: list[tuple[str, str]] = []
    carry_from = ""
    carry_to = ""
    carry_month_from_date = False
    pending_old = ""  # 本句第一条断言之前出现的否定所指的旧值
    claims: list[ScopedClaim] = []
    uncertain_sentence = question
    for piece, piece_start, piece_end in _clauses(sentence):
        flags = table.signals(piece)
        uncertain_sentence = uncertain_sentence or flags["uncertain"] or flags["question"]
        window_from, window_to, found_window = table.extract_date_window(piece, default_year)
        if found_window:
            carry_from = carry_from or window_from
            carry_to = window_to or carry_to
            carry_month_from_date = True
        guard_piece, _narrow = table.extract_guards(piece, month_from_date=carry_month_from_date)
        negation = table.negated_value(piece)
        relation = table.extract_relation(piece) or carry_relation
        value = "" if negation else table.extract_value(piece, relation)
        if flags["preserve"] and not negation and not value:
            claims = _mark_preserved(claims)
            continue
        stated = {key for key, _value in guard_piece}
        carry_guard = [pair for pair in carry_guard if pair[0] not in stated]
        carry_guard.extend(guard_piece)
        subject = table.extract_subject(piece) or carry_subject
        if flags["retract"] and (subject or relation):
            claims.append(
                _claim(
                    piece, start + piece_start, start + piece_end, text, role, subject,
                    relation, "", carry_guard, carry_from, carry_to, MODALITY_RETRACT,
                )
            )
            carry_subject = subject
            carry_relation = relation
            continue
        if relation == "belongs_to":
            value = _belongs_to_value(piece)
        if negation:
            if claims:
                claims = [*claims[:-1], _attach_negation(claims[-1], negation)]
            pending_old = pending_old or negation
            carry_subject = subject
            carry_relation = relation
            continue
        if not value:
            carry_subject = subject
            carry_relation = relation
            continue
        modality = _pick_modality(flags)
        if not relation and modality == MODALITY_ASSERT:
            carry_subject = subject  # 既没有关系词也没有更正气味的子句不强行造断言
            continue
        claims.append(
            _claim(
                piece, start + piece_start, start + piece_end, text, role, subject, relation,
                value, carry_guard, carry_from, carry_to, modality, pending_old,
            )
        )
        pending_old = ""
        carry_subject = subject
        carry_relation = relation
    if uncertain_sentence:
        # 句中出现不确定或疑问语气时, 整句更新降级为不确定证据, 不覆盖已确认值。
        return [claim.with_modality(MODALITY_UNCERTAIN) for claim in claims]
    return claims


__all__ = ["parse_english_claims"]
