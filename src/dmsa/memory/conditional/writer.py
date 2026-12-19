"""复用 01.1 双路抽取，引文和结构一致时才提议新定义。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from dmsa.memory.adapters.semantic_conditions import extract
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import require_identifier
from dmsa.memory.conditional.ranges import Registry, compile_scope
from dmsa.memory.conditional.types import Change, DomainField, Interval, Where

PROMPT = """把这一个事实编译为 JSON 对象。subject、attribute、value、unit 均为原文引文，
无单位填空串。fact 为事实的完整连续原文。intent 只允许 add、replace、retract，
intent_quote 是对应动作的原文，撤回的 value 为空。多义、假设、缺失或无法确定则返回 {}。
conditions 是数组，逐条填 quote（原文）、name（字段名）、value（单值字符串，
或含 start 和 stop 的左闭右开区间，日期用 ISO）、kind（enum/number/version/date）、
meaning（含义）、role（如 applies 或 verified）、unit（无单位填空串）。
kind 选型：类别、对象、名称、环境、身份、场合等文本一律 enum。只有形如 3.12
的点分数字版本才用 version。number 只允许十进制数字。date 必须能定位具体年月日。
优先复用给出的已核准字段定义，不能把测试环境当作适用要求。不得创建授权或指定旧记录。
已核准字段："""


def _quote(text: str, s: Any) -> str:
    require_identifier(s, "quote")
    if text.count(s) != 1:
        raise Invalid("missing or ambiguous evidence")
    return str(s)


def interpret(
    text: str, source: str, fields: Registry, complete: Callable[[str, str], str]
) -> tuple[Change, tuple[DomainField, ...]]:
    """保守支持单事实肯定限制，排除和未决关系交给复核。"""
    require_identifier(text, "text")
    require_identifier(source, "source")
    if not callable(complete):
        raise Invalid("expected a completion callback")
    result = extract(text, complete)
    if result.issues or len(result.facts) != 1 or any(x.role != "限制" for x in result.links):
        raise Invalid("unresolved evidence or unsupported binding")
    quotes = {x.condition.text for x in result.links}
    definitions = {name: asdict(f) for name, f in fields.items()}
    evidence = {"fact": result.facts[0].text, "quotes": sorted(quotes)}
    raw = complete(
        PROMPT
        + json.dumps(definitions, ensure_ascii=False)
        + " 逐字复用 fact 和每个 quote，无法判断时 intent 填 unknown。"
        + "每个 quote 只提名一个限制。字段名描述限制维度，枚举值照抄条件中的取值。\n"
        + json.dumps(evidence, ensure_ascii=False),
        text,
    )
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data["fact"] != result.facts[0].text:
            raise Invalid("fact mismatch")
        intent = data["intent"]
        if intent not in ("add", "replace", "retract"):
            raise Invalid("unsupported model action")
        _quote(text, data["intent_quote"])
        value = "" if intent == "retract" else _quote(data["fact"], data["value"])
        unit = _quote(text, data["unit"]) if data["unit"] != "" else ""
        pending = []
        where: Where = {}
        proposed = dict(fields)
        for item in data["conditions"]:
            quotes.remove(item["quote"])
            name = item["name"]
            f = DomainField(name, item["kind"], item["meaning"], item["role"], item["unit"])
            if name in where:
                raise Invalid("duplicate field")
            if name not in fields:
                pending.append(f)
                proposed[name] = f
            elif {**asdict(f), "name": fields[name].name} != asdict(fields[name]):
                raise Invalid("existing field reinterpreted")
            v = item["value"]
            if f.kind != "date" and (not isinstance(v, str) or v not in item["quote"]):
                raise Invalid("condition value not grounded")
            where[name] = Interval(**v) if isinstance(v, dict) else v
        if quotes or not where:
            raise Invalid("incomplete condition mapping")
        compile_scope(proposed, where)
        return Change(
            _quote(text, data["subject"]),
            _quote(text, data["attribute"]),
            value,
            source,
            where,
            intent,
            unit=unit,
        ), tuple(pending)
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise Invalid("invalid or inconsistent model proposal") from exc
