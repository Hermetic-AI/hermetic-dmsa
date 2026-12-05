"""把一次模型编辑约束在执行记录指向的函数体内，保留原语句的基础缩进。"""

from __future__ import annotations

import ast
import io
import json
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from dmsa.memory import CodingMemoryValidationError, SourceRead

_Function = ast.FunctionDef | ast.AsyncFunctionDef


def _reindent(code: str, indent: str) -> str:
    """移动代码的基础缩进，保留多行字符串中的每个字符。"""
    if not code:
        return ""
    literals = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type == tokenize.STRING:
                literals.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError) as exc:
        raise CodingMemoryValidationError("invalid relative Python tokens") from exc
    lines = code.split("\n")
    margins = [
        line[: len(line) - len(line.lstrip(" \t"))]
        for i, line in enumerate(lines, 1)
        if i not in literals and line.strip()
    ]
    margin = min(margins, key=len, default="")
    return "\n".join(
        line if i in literals else indent + line.removeprefix(margin) if line.strip() else ""
        for i, line in enumerate(lines, 1)
    )


def _functions(node: ast.AST, prefix: str = "") -> Iterator[tuple[str, _Function]]:
    for child in ast.iter_child_nodes(node):
        name = prefix
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = (prefix + "." if prefix else "") + child.name
            if not isinstance(child, ast.ClassDef):
                yield name, child
        yield from _functions(child, name)


def _statements(node: ast.AST) -> Iterator[ast.stmt]:
    """只允许替换完整简单语句，跳过嵌套作用域、复合语句头及文档字符串。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, ast.stmt) and not any(
            isinstance(n, ast.stmt) for n in ast.walk(child) if n is not child
        ):
            if not (isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant)):
                yield child
        else:
            yield from _statements(child)


@dataclass(frozen=True)
class FunctionEdit:
    """将模型选择的行映射到当前函数中一条完整、已展示的语句。"""

    path: str
    symbol: str
    spans: dict[int, tuple[int, str]]
    original: dict[int, str]

    @property
    def instruction(self) -> str:
        """声明可编辑的位置以及相对缩进约定。"""
        return (
            f"\nEdit only {self.path}::{self.symbol}. Choose one labelled statement "
            f"from {sorted(self.spans)} and replace it with the minimal Python code needed. "
            "You may replace one statement with several lines. Change its behavior. "
            "Return {line, replacement}. Put the first line of replacement at column zero; "
            "indent nested blocks relative to it. The editor restores the statement's original "
            "indentation. To abstain return line 0 and an empty replacement.\n/no_think"
        )

    @property
    def schema(self) -> dict[str, Any]:
        """将合法首行编码进模型输出约束。"""
        return {
            "type": "object",
            "properties": {
                "line": {"type": "integer", "enum": [0, *sorted(self.spans)]},
                "replacement": {"type": "string"},
            },
            "required": ["line", "replacement"],
            "additionalProperties": False,
        }

    def expand(self, response: str) -> str:
        """绑定文件与结束行，把合法的相对代码展开为已有编辑器可编译的补丁。"""
        try:
            value = json.loads(response)
        except ValueError as exc:
            raise CodingMemoryValidationError("incomplete statement JSON") from exc
        if not isinstance(value, dict) or set(value) != {"line", "replacement"}:
            raise CodingMemoryValidationError("expected line and replacement only")
        first, replacement = value["line"], value["replacement"]
        if type(first) is not int or not isinstance(replacement, str):
            raise CodingMemoryValidationError("invalid line or replacement")
        if first == 0 and replacement == "":
            return '{"edits":[]}'
        if first not in self.spans:
            raise CodingMemoryValidationError("line is outside the selected function statements")
        last, indent = self.spans[first]
        code = replacement.strip("\n")
        if code:
            # 单独解析，防止字符串或续行越过窗口吞掉相邻源码。
            try:
                wrapper = ast.parse("async def _scope():\n" + _reindent(code, "    ") + "\n")
            except (SyntaxError, ValueError) as exc:
                raise CodingMemoryValidationError("invalid relative Python statement") from exc
            if len(wrapper.body) != 1:
                raise CodingMemoryValidationError("replacement escapes the selected function")
            body = wrapper.body[0].body
            if len(body) == 1 and ast.dump(body[0]) == self.original[first]:
                raise CodingMemoryValidationError(
                    "replacement repeats the existing statement; implement the requested "
                    "behavior or abstain"
                )
        text = _reindent(code, indent)
        return json.dumps(
            {"edits": [{"file": self.path, "first": first, "last": last, "replacement": text}]}
        )


def editable_function(read: SourceRead | None, files: dict[str, str]) -> FunctionEdit | None:
    """仅从可编辑清单里解析执行行窗口，要求符号唯一、原文一致、语句整行可见。"""
    if not read or read.reason != "executed_line" or read.path not in files:
        return None
    src = files[read.path]
    rows = src.splitlines()
    limit = read.first + len(read.lines) - 1
    if read.first < 1 or tuple(rows[read.first - 1 : limit]) != read.lines:
        return None
    try:
        functions = [fn for name, fn in _functions(ast.parse(src)) if name == read.symbol]
    except (SyntaxError, ValueError):
        return None
    if len(functions) != 1:
        return None
    return statement_choices(
        read.path, read.symbol, functions[0], rows, set(range(read.first, limit + 1))
    )


def statement_choices(
    path: str, symbol: str, function: _Function, rows: list[str], shown: set[int]
) -> FunctionEdit | None:
    """从完整可见的语句建立起止行和缩进映射。"""
    spans = {}
    original = {}
    for stmt in _statements(function):
        last = stmt.end_lineno
        if last is None or not all(n in shown for n in range(stmt.lineno, last + 1)):
            continue
        before = rows[stmt.lineno - 1].encode()[: stmt.col_offset].decode()
        after = rows[last - 1].encode()[stmt.end_col_offset :].decode().strip()
        if before.strip(" \t") or (after and not after.startswith("#")):
            continue
        spans[stmt.lineno] = (last, before)
        original[stmt.lineno] = ast.dump(stmt)
    return FunctionEdit(path, symbol, spans, original) if spans else None
