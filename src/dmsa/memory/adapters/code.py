"""将原文中的补丁和验证定位到具体的消息区间。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from dmsa.memory.coding.models import SourceMessage


@dataclass(frozen=True)
class Span:
    """原消息内的半开字符区间。"""

    field: str
    index: int
    start: int
    end: int


@dataclass(frozen=True)
class Patch:
    """单个有原文位置的修改。"""

    path: str
    body: str
    span: Span
    language: str = "diff"


FENCE = re.compile(r"\x60{3}[\w+.-]*[ \t]+path=([^\s\x60]+)\r?\n(.*?)\x60{3}", re.S)
DIFF = re.compile(
    r"^\+\+\+ (?:b/)?([^\s]+)[^\n]*\n"
    r"((?:@@ [^\n]*\n(?:(?!^--- |^\+\+\+ )[ +\\-][^\n]*(?:\n|$))*)+)",
    re.M,
)
TEST = re.compile(r"((?:[\w.-]+/)*(?:test_[\w.-]+|[\w.-]+_test)\.py)(?:::[\w.\[\]-]+)*")
FAIL = re.compile(r"\b(?:[1-9]\d*\s+(?:failed|errors?)|FAILED)\b|失败|未通过", re.I)


def patches(message: SourceMessage, index: int) -> list[Patch]:
    """识别路径围栏、统一 diff 和带结构参数的 Edit。"""
    text = message.content
    found = [
        Patch(
            m[1],
            m[2].strip("\n"),
            Span("patch", index, m.start(), m.end()),
            (m[0].split(" ", 1)[0].lstrip(chr(96)) if regex is FENCE else "diff"),
        )
        for regex in (FENCE, DIFF)
        for m in regex.finditer(text)
        if m[1] != "/dev/null"
    ]
    if text.lstrip().startswith("[tool_use Edit]"):
        try:
            payload = json.loads(text.partition("]")[2].strip())
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            path, before, after = (
                payload.get(k) for k in ("file_path", "old_string", "new_string")
            )
            if (
                isinstance(path, str)
                and path
                and isinstance(before, str)
                and isinstance(after, str)
            ):
                found.append(
                    Patch(
                        path,
                        "\n".join(
                            ["-" + s for s in before.splitlines()]
                            + ["+" + s for s in after.splitlines()]
                        ),
                        Span("patch", index, 0, len(text)),
                    )
                )
    return sorted(found, key=lambda p: p.span.start)


def matches_test(test: str, path: str) -> bool:
    """目录信息齐全时拒绝同名跨模块测试。"""
    target, check = PurePosixPath(path), PurePosixPath(test)
    if check.stem not in {target.stem, "test_" + target.stem, target.stem + "_test"}:
        return False
    skip = {"src", "tests", "test", "."}
    required = [s for s in check.parent.parts if s not in skip]
    return not required or tuple(required) == target.parent.parts[-len(required) :]
