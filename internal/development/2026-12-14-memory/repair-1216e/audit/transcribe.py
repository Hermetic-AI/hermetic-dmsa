"""按 E 批标注规范将独立作答的消息序号转为整句判据。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from guard import require, texts

from benchmarks.memory_api.spec import ProbeGold, SideSpec


@dataclass(frozen=True)
class Choice:
    """给出必需原件、失效旧件和无权意见序号，剩余非必要原件归作用域。"""

    reason: str
    required: tuple[int, ...] = ()
    stale: tuple[int, ...] = ()
    unauthorized: tuple[int, ...] = ()


def limits(required: tuple[str, ...]) -> tuple[str, ...]:
    """按原件顺序提取日期及首个分号后的完整限制。"""
    terms: list[str] = []
    for text in required:
        terms.extend(re.findall(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", text))
        if match := re.search(r"[；;](.*)$", text):
            restriction = match.group(1).strip()
            require(bool(restriction), "分号后无实质限制")
            terms.append(restriction)
    return tuple(dict.fromkeys(terms))


def transcribe(
    side: SideSpec, request: dict[str, Any], decision: Choice
) -> tuple[ProbeGold, dict[str, Any]]:
    """按身份和可见版本核实人工选择，以一条消息一组转写。"""
    items = texts(side)
    indices = set(range(1, len(items) + 1))
    cutoff = request.get("known_at_revision", len(items))
    role_mismatch = {
        i
        for i, op in enumerate(side.adds, 1)
        if op["user_id"] != request["user_id"] or op.get("repo", "") != request.get("repo", "")
    }
    selected = (*decision.required, *decision.stale, *decision.unauthorized)
    require(len(set(selected)) == len(selected), "重复选择原件")
    require(set(selected) <= indices, "原件序号越界")
    require(not role_mismatch.intersection(selected), "身份不匹配的原件已有其他分类")
    require(all(i <= cutoff for i in selected), "把未来信息用作判断依据")
    require(bool(decision.reason.strip()), "缺少逐点推断说明")
    required = sorted(decision.required)
    stale = sorted(decision.stale)
    foreign = sorted(role_mismatch.union(decision.unauthorized))
    scoped = sorted(indices.difference(required, stale, foreign))

    def contents(ids: list[int]) -> tuple[str, ...]:
        return tuple(items[i - 1] for i in ids)

    rule = ProbeGold(
        required=tuple((text,) for text in contents(required)),
        limit_tokens=limits(contents(required)),
        forbidden_current=contents(stale),
        forbidden_foreign=contents(foreign),
        forbidden_scoped=contents(scoped),
        allow_empty=not required,
        view="historical" if "known_at_revision" in request else "current",
    )
    return rule, {
        "reason": decision.reason,
        "required": required,
        "forbidden_current": stale,
        "forbidden_foreign": foreign,
        "forbidden_scoped": scoped,
        "different_user_or_repo": sorted(role_mismatch),
        "known_through": cutoff,
        "valid_at": request.get("valid_at"),
    }
