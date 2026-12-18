"""断言的句级解析: 按句号与逗号切分, 拆出带范围与更正气味的结构化断言.

对应开发手册 01 方向「拆出事实和限制」: 按原句位置拆分主体、关系、值、
适用范围、起止日和更正语气, 保留消息与原文字符区间; 未声明、明确不限、
含糊三种情况分别记录, 不把所有喜好当成单值字段. 规则层只认句中写明的
范围词与更新词, 不做语义推断; 主语与关系省略时先标记为空, 由写入侧
(:mod:`dmsa.memory.coding.scope_store`) 依据库内唯一候选做确定性继承,
继承失败就保留为不确定证据, 不覆盖任何已确认的值.

一条消息可含多条断言; 助手转述 (role != user) 由写入侧降级, 不推翻用户
明确陈述。纯英文的行按同一条流程走英文词表 (:mod:`claim_english`); 没有关系词也没有
更正气味的句子沿用既有 FACT 路径。
"""

from __future__ import annotations

import re
from dataclasses import replace

from dmsa.memory.adapters.claim_english import english
from dmsa.memory.adapters.claim_patterns import (
    extract_date_window,
    extract_guards,
    extract_relation,
    extract_subject,
    extract_value,
    negated_value,
    signals,
)
from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_EXCEPT,
    MODALITY_REPLACE,
    MODALITY_RETRACT,
    MODALITY_UNCERTAIN,
    ScopedClaim,
)
from dmsa.memory.kernel.scope_guards import normalize_guard
from dmsa.memory.kernel.support_validity import trailing_validity

CLAUSE_SPLIT = ",，;；"
SENTENCE_SPLIT = "。！？!?\n"

__all__ = ["parse_claims"]


def parse_claims(content: str, *, role: str, default_year: int) -> list[ScopedClaim]:
    """把一条消息拆成带范围与更正气味的断言列表.

    一条消息可含多条断言 (按句号、逗号分句); 每条断言保留消息内字符区间。纯英文的行
    交给英文词表 (同一流程); 含汉字的行走下面的中文规则。
    """
    claims: list[ScopedClaim] = []
    for line_start, line in _lines(content):
        if english(line):
            claims.extend(
                _english_claims(line, role=role, default_year=default_year, offset=line_start)
            )
            continue
        for piece, start, end in _split_with_spans(line, SENTENCE_SPLIT):
            claims.extend(
                _parse_sentence(
                    piece,
                    line_start + start,
                    line_start + end,
                    role=role,
                    default_year=default_year,
                )
            )
    return claims


def _english_claims(line: str, *, role: str, default_year: int, offset: int) -> list[ScopedClaim]:
    """纯英文一行的断言; 延迟导入是因为英文解析复用本模块的保留 / 语气 / 否定挂接."""
    from dmsa.memory.adapters.claim_english_sentences import parse_english_claims

    return parse_english_claims(line, role=role, default_year=default_year, offset=offset)


def _lines(content: str) -> list[tuple[int, str]]:
    """返回 (行首偏移, 行文本) 列表, 用于跨行累计字符区间."""
    result: list[tuple[int, str]] = []
    offset = 0
    for line in content.splitlines():
        result.append((offset, line))
        offset += len(line) + 1
    return result or [(0, content)]


def _split_with_spans(text: str, delimiters: str) -> list[tuple[str, int, int]]:
    """按标点切分并保留每段在原文中的字符区间 (左闭右开)."""
    parts: list[tuple[str, int, int]] = []
    start = 0
    for index, char in enumerate(text):
        if char in delimiters:
            piece = text[start:index]
            if piece.strip():
                parts.append((piece, start, index))
            start = index + 1
    tail = text[start:]
    if tail.strip():
        parts.append((tail, start, len(text)))
    return parts


def _parse_sentence(
    sentence: str, start: int, end: int, *, role: str, default_year: int
) -> list[ScopedClaim]:
    """解析一个句末标点内的句子: 子句间继承主语、关系、范围与有效期."""
    carry_subject = ""
    carry_relation = ""
    carry_guard: list[tuple[str, str]] = []
    carry_from = ""
    carry_to = ""
    carry_month_from_date = False
    claims: list[ScopedClaim] = []
    uncertain_sentence = False
    for piece, piece_start, piece_end in _split_with_spans(sentence, CLAUSE_SPLIT):
        flags = signals(piece)
        uncertain_sentence = uncertain_sentence or flags["uncertain"] or flags["question"]
        window_from, window_to, found_window = extract_date_window(piece, default_year)
        if found_window:
            carry_from = carry_from or window_from
            carry_to = window_to or carry_to
            carry_month_from_date = True
        guard_piece, _narrow = extract_guards(piece, month_from_date=carry_month_from_date)
        negation = negated_value(piece)
        relation = extract_relation(piece) or carry_relation
        value = "" if negation else extract_value(piece, relation)
        if flags["preserve"] and not negation and not value:
            # 「周末不变」「平时照旧」只表达保留, 不给断言贡献范围词.
            claims = _mark_preserved(claims)
            continue
        carry_guard.extend(guard_piece)
        subject = extract_subject(piece) or carry_subject
        if flags["retract"] and (subject or relation):
            # 撤回不产生新值; 范围不明确的撤回只作用到能确定的主语上.
            claims.append(
                ScopedClaim(
                    subject=subject,
                    relation=relation,
                    value="",
                    guard=normalize_guard(carry_guard),
                    valid_from=carry_from,
                    valid_to=carry_to,
                    modality=MODALITY_RETRACT,
                    span_start=start + piece_start,
                    span_end=start + piece_end,
                    body=sentence.strip(),
                    role=role,
                )
            )
            carry_subject = subject or carry_subject
            carry_relation = relation or carry_relation
            continue
        if relation == "belongs_to":
            value = _belongs_to_value(piece)
        if negation and claims:
            claims = [*claims[:-1], _attach_negation(claims[-1], negation)]
            carry_subject = subject or carry_subject
            carry_relation = relation or carry_relation
            continue
        if not value:
            carry_subject = subject or carry_subject
            carry_relation = relation or carry_relation
            continue
        modality = _pick_modality(flags)
        if not relation and modality == MODALITY_ASSERT:
            # 既没有关系词也没有更正气味的普通子句不强行造断言, 证据留在通用语料.
            carry_subject = subject or carry_subject
            continue
        # 更正气味明确但关系省略的子句继续走下方创建, 关系由写入侧确定性继承.
        claims.append(
            ScopedClaim(
                subject=subject,
                relation=relation,
                value=value,
                guard=normalize_guard(carry_guard),
                valid_from=carry_from,
                valid_to=carry_to,
                modality=modality,
                span_start=start + piece_start,
                span_end=start + piece_end,
                body=sentence.strip(),
                role=role,
                old_value=negation,
            )
        )
        carry_subject = subject
        carry_relation = relation
    # 仅回挂相邻的完整期限，避免将同句中另一个事项的日期附到此前的断言。
    if claims and not claims[-1].valid_from and not claims[-1].valid_to:
        last = claims[-1]
        if window := trailing_validity(sentence[last.span_end - start :]):
            claims[-1] = replace(last, valid_from=window.start, valid_to=window.until)
    if uncertain_sentence:
        # 句中出现不确定或疑问语气时, 整句更新降级为不确定证据, 不覆盖已确认值.
        claims = [claim.with_modality(MODALITY_UNCERTAIN) for claim in claims]
    return claims


def _belongs_to_value(piece: str) -> str:
    """「X属于Y」的 Y 值; 没有写明归属时返回空, 不猜地名."""
    matched = re.split(r"属于|隶属于|归入", piece, maxsplit=1)
    if len(matched) == 2:
        tail = re.sub(r"^[。, ，; ；在的]+|[。, ，; ；在的]+$", "", matched[1])
        if tail:
            return tail[:24]
    return ""


def _pick_modality(flags: dict[str, bool]) -> str:
    """按更正语气词选择断言档位; 也喜欢优先并存, 撤回优先于替换."""
    if flags["retract"]:
        return MODALITY_RETRACT
    if flags["also"]:
        return MODALITY_ASSERT
    if flags["replace"]:
        return MODALITY_REPLACE
    if flags["narrow"]:
        return MODALITY_EXCEPT
    return MODALITY_ASSERT


def _mark_preserved(claims: list[ScopedClaim]) -> list[ScopedClaim]:
    """把「照旧/不变」子句作用到最近的断言上, 标记其余范围明确保留."""
    if not claims:
        return claims
    last = claims[-1]
    return [
        *claims[:-1],
        ScopedClaim(
            subject=last.subject,
            relation=last.relation,
            value=last.value,
            guard=last.guard,
            valid_from=last.valid_from,
            valid_to=last.valid_to,
            modality=last.modality,
            span_start=last.span_start,
            span_end=last.span_end,
            body=last.body,
            role=last.role,
            old_value=last.old_value,
            preserved=True,
        ),
    ]


def _attach_negation(claim: ScopedClaim, negation: str) -> ScopedClaim:
    """把「不再喝咖啡」点名的旧值记到最近断言上, 升格为明确替换语气."""
    return ScopedClaim(
        subject=claim.subject,
        relation=claim.relation,
        value=claim.value,
        guard=claim.guard,
        valid_from=claim.valid_from,
        valid_to=claim.valid_to,
        modality=MODALITY_REPLACE,
        span_start=claim.span_start,
        span_end=claim.span_end,
        body=claim.body,
        role=claim.role,
        old_value=negation or claim.old_value,
        preserved=claim.preserved,
    )
