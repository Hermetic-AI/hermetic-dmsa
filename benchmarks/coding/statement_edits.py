"""把补丁压成若干个已展示语句的位置和替换内容，防止区间重叠。"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from benchmarks.coding.function_edit import FunctionEdit, _functions, statement_choices
from dmsa.memory import CodingMemoryValidationError

# 兼容旧回放的原始 JSON 结构及键序，保持旧请求哈希。
SCHEMA = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "first": {"type": "integer"},
                    "last": {"type": "integer"},
                    "replacement": {"type": "string"},
                },
                "required": ["file", "first", "last", "replacement"],
            },
        }
    },
    "required": ["edits"],
}


class StatementEdits:
    """只授权当前原文中已经完整展示的简单语句，可跨文件。"""

    instruction = (
        "Choose complete shown Python statements by file:line. Return edits with "
        "at and replacement, using each location once. Put replacement at column zero; "
        "the editor restores its indentation. Multiple files are allowed. "
        "Return an empty edits list to abstain.\n"
    )

    def __init__(self, files: dict[str, str], sources: dict[str, str]) -> None:
        """核对展示行内容，复用单函数编辑器的缩进、语法和原样替换检查。"""
        self.choices: dict[str, tuple[FunctionEdit, int]] = {}
        for path, excerpt in sources.items():
            if path not in files:
                continue
            rows = files[path].splitlines()
            shown = set()
            for row in excerpt.splitlines():
                number, sep, text = row.partition("|")
                if sep and re.fullmatch(r"[1-9][0-9]{0,8}", number):
                    n = int(number)
                    if n <= len(rows) and rows[n - 1] == text:
                        shown.add(n)
            try:
                tree = ast.parse(files[path])
            except (SyntaxError, ValueError, RecursionError):
                continue
            for symbol, fn in _functions(tree):
                edit = statement_choices(path, symbol, fn, rows, shown)
                if edit:
                    for n in edit.spans:
                        self.choices[f"{path}:{n}"] = edit, n

    @property
    def schema(self) -> dict[str, Any]:
        """输出架构把文件和首行合在同一枚举中，结束行由 AST 决定。"""
        entry = {
            "type": "object",
            "properties": {
                "at": {"type": "string", "enum": list(self.choices)},
                "replacement": {"type": "string"},
            },
            "required": ["at", "replacement"],
            "additionalProperties": False,
        }
        array = (
            {"type": "array", "items": entry} if self.choices else {"type": "array", "maxItems": 0}
        )
        return {
            "type": "object",
            "properties": {"edits": array},
            "required": ["edits"],
            "additionalProperties": False,
        }

    def expand(self, response: str) -> str:
        """先检查每条修改的归属，再交给原有原子编辑器。"""
        try:
            data = json.loads(response)
        except ValueError as exc:
            raise CodingMemoryValidationError("incomplete statement edits") from exc
        if (
            not isinstance(data, dict)
            or set(data) != {"edits"}
            or not isinstance(data["edits"], list)
        ):
            raise CodingMemoryValidationError("expected a list of statement edits")
        result = []
        seen = set()
        for row in data["edits"]:
            if (
                not isinstance(row, dict)
                or set(row) != {"at", "replacement"}
                or not isinstance(row["at"], str)
            ):
                raise CodingMemoryValidationError("expected at and replacement")
            pos = row["at"]
            if pos not in self.choices or pos in seen:
                raise CodingMemoryValidationError("unknown or repeated statement")
            seen.add(pos)
            choice, n = self.choices[pos]
            expanded = choice.expand(json.dumps({"line": n, "replacement": row["replacement"]}))
            result.extend(json.loads(expanded)["edits"])
        return json.dumps({"edits": result})
