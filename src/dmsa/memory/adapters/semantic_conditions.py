"""01.1 中文短段条件抽取。模型由离线调用方注入，候选永不直接写入记忆。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from dmsa.memory.coding.models import CodingMemoryValidationError

ROLES = ("限制", "排除", "未决")
SCAN = """逐字摘出所有限定条件的最小完整原文，逐项放在 items 字符串数组中。
包含生效时间、地域、岗位、环境版本、对象、例外、审批和未验证项。不要摘事实值、
发文日或连接词。一个条件一个短语，保留否定。无条件返回空数组。
示例：华南配送费改为20元。仅六月的会员可用。 输出 {"items":["华南","六月","会员"]}
示例：仅在 Ubuntu 22 下运行正常。 输出 {"items":["Ubuntu 22"]}
示例：延迟到20点，等待确认。 输出 {"items":["等待确认"]}
禁止把整句当条件。逐项检查句首和句尾。"""
BIND = """列出每条事实（结果、数值或动作的逐字引文）到 facts 数组。
逐条提取限制到 links，每项含 fact（对应的 facts 原文）、condition（单个条件原文）、
role（限制、排除、未决）。时间、地域、岗位、环境版本等各一项，跨句也要绑定。
排除用于明确不适用。未批准、未验证、猜测、缺附件或归属不清一律用未决。
不要把发文日当生效日。每项都必须逐字连续复制原文，不能补字。
事实只摘最短结果，事实与条件不能重叠。示例：
华南配送费改为20元。仅六月的会员可用。
{"facts":["20元"],"links":[{"fact":"20元","condition":"华南","role":"限制"},
{"fact":"20元","condition":"六月","role":"限制"},{"fact":"20元","condition":"会员","role":"限制"}]}
仅在 Ubuntu 22 下运行正常。
{"facts":["运行正常"],"links":[{"fact":"运行正常","condition":"Ubuntu 22","role":"限制"}]}
延迟到20点，等待确认。
{"facts":["20点"],"links":[{"fact":"20点","condition":"等待确认","role":"未决"}]}"""


@dataclass(frozen=True)
class Span:
    """相对于整段输入的左闭右开字符位置。"""

    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Link:
    """一条候选绑定。"""

    fact: Span
    condition: Span
    role: str


@dataclass(frozen=True)
class Candidate:
    """保留未解释的条件和拒绝原因。无告警也不表示完整或获准。"""

    facts: tuple[Span, ...]
    links: tuple[Link, ...]
    scanned: tuple[Span, ...]
    issues: tuple[str, ...]


def _read(raw: str, key: str) -> list[object]:
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CodingMemoryValidationError("invalid model JSON") from exc
    rows = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(rows, list) or len(rows) > 64:
        raise CodingMemoryValidationError(f"invalid {key}")
    return list(rows)


def _span(text: str, quote: object) -> Span | None:
    if not isinstance(quote, str) or not quote.strip():
        return None
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        return None
    return Span(quote, start, start + len(quote))


def extract(text: str, complete: Callable[[str, str], str]) -> Candidate:
    """扫描与归属独立推理，不截断、猜位置或自动扩大范围。"""
    if not text.strip() or len(text) > 1200:
        raise CodingMemoryValidationError("expected 1..1200 characters")
    scan = complete(SCAN, text)
    bound = complete(BIND, text)
    issues: list[str] = []

    def spans(raw: str, key: str) -> tuple[Span, ...]:
        found = []
        for value in _read(raw, key):
            hit = _span(text, value)
            if hit is None:
                issues.append(f"{key} 引文缺失或重复")
            else:
                found.append(hit)
        return tuple(dict.fromkeys(found))

    conditions = spans(scan, "items")
    facts = spans(bound, "facts")
    links: list[Link] = []
    for row in _read(bound, "links"):
        if not isinstance(row, dict):
            issues.append("关联格式错误")
            continue
        fact = _span(text, row.get("fact"))
        cond = _span(text, row.get("condition"))
        role = row.get("role")
        if fact is None or fact not in facts or cond is None or role not in ROLES:
            issues.append("绑定依据无效")
            continue
        if fact.start < cond.end and cond.start < fact.end:
            issues.append("事实与条件重叠：" + cond.text)
            continue
        if role == "未决":
            issues.append("未决条件：" + cond.text)
        elif role == "排除":
            issues.append("核实排除与未验证的区别：" + cond.text)
        link = Link(fact, cond, role)
        if link not in links:
            if any(x.fact == fact and x.condition == cond for x in links):
                issues.append("关系冲突：" + cond.text)
            links.append(link)
    if not facts:
        issues.append("未定位事实")
    if not conditions and not links:
        issues.append("未发现条件，范围未知")
    for item in conditions:
        if not any(x.condition == item for x in links):
            issues.append("扫描项未绑定：" + item.text)
    for cond in dict.fromkeys(x.condition for x in links):
        if len({x.fact for x in links if x.condition == cond}) > 1:
            issues.append("核实同一条件的多个目标：" + cond.text)
    for link in links:
        if link.condition not in conditions:
            issues.append("扫描未确认：" + link.condition.text)
    return Candidate(facts, tuple(links), conditions, tuple(issues))
