"""按字符位置匹配修改与测试；每个文件独立保留最后一次修改。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from dmsa.memory.adapters.code import FAIL, TEST, Patch, Span, match_rank, patches
from dmsa.memory.coding.extraction import NEGATED_PASS_RE, PASS_RE
from dmsa.memory.coding.models import SourceMessage

PREDICTION = re.compile(r"\b(?:might|should|would|maybe|could|will)\b|预计|应该", re.I)


@dataclass(frozen=True)
class Verdict:
    """测试的来源位置和所验证的补丁。"""

    patch: Patch
    line: str
    span: Span
    passed: bool
    turn: int


def _outside(text: str, start: int, end: int) -> Iterator[tuple[int, str]]:
    for line in text[start:end].splitlines(keepends=True):
        yield start, line.rstrip("\r\n")
        start += len(line)


def verdicts(messages: tuple[SourceMessage, ...]) -> Iterator[Verdict]:
    """未命名的同消息测试只能验证唯一待测修改；重写同一路径替换待测版本。"""
    pending: dict[str, Patch] = {}
    turn = 0
    for index, msg in enumerate(messages):
        if msg.role == "user":
            pending.clear()
            turn = index
            continue
        parts = patches(msg, index)
        pos = 0
        for patch in [*parts, None]:
            end = patch.span.start if patch else len(msg.content)
            target: str | None = None
            named_scope = False
            for offset, line in _outside(msg.content, pos, end):
                named = TEST.findall(line)
                explicit = [
                    p
                    for p in pending
                    if re.search(r"(?<![\w./-])" + re.escape(p) + r"(?![\w./-])", line)
                ]
                if named:
                    named_scope = True
                    ranks = {
                        p: max((match_rank(t, p) for t in named), default=0) for p in pending
                    }
                    best = max(ranks.values(), default=0)
                    matches = [p for p, rank in ranks.items() if rank == best and rank > 0]
                    target = matches[0] if len(matches) == 1 and len(set(named)) == 1 else None
                elif explicit:
                    named_scope = True
                    target = explicit[0] if len(explicit) == 1 else None
                elif not named_scope:
                    target = next(iter(pending)) if len(pending) == 1 else None
                    if target and pending[target].span.index != index:
                        target = None
                if not target or PREDICTION.search(line):
                    continue
                status = re.sub(r"\b0\s+(?:failed|errors?)\b", "", line, flags=re.I)
                failed = bool(FAIL.search(status) or NEGATED_PASS_RE.search(status))
                passed = bool(PASS_RE.search(line) and not re.search(r"\b0\s+passed\b", line, re.I))
                if failed or passed:
                    yield Verdict(
                        pending[target],
                        line.strip()[:200],
                        Span("validation", index, offset, offset + len(line)),
                        not failed,
                        turn,
                    )
            if patch:
                pending[patch.path] = patch
                pos = patch.span.end
