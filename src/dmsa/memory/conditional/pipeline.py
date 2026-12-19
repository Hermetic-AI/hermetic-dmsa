"""把语义提案与预先签发的权限分开处理。"""

from __future__ import annotations

from dataclasses import replace

from dmsa.memory.adapters.scope_frame import Frame
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.conditional.types import Change, Grant


def from_frame(frame: Frame, source: str) -> Change:
    """紧凑模式只接收原文等值条件，单位随结果原样保存。"""
    return Change(
        frame.subject.text,
        frame.attribute.text,
        frame.value.text if frame.value else "",
        source,
        {name: span.text for name, span in frame.terms.items()},
        frame.intent,
    )


def authorize(change: Change, grants: tuple[Grant, ...]) -> tuple[Change, Grant]:
    """按主体、属性、操作和单位唯一匹配。目标编号仅来自授权方。"""
    matches = [
        g
        for g in grants
        if (change.subject, change.attribute, change.intent, change.unit)
        == (g.subject, g.attribute, g.intent, g.unit)
    ]
    if len(matches) != 1:
        raise Invalid("missing or ambiguous approval")
    grant = matches[0]
    return replace(change, target=grant.target), grant
