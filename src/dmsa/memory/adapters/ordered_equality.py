"""从同一测试中引用交换操作数的比较，不把文档说明当作实测返回值。"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from itertools import pairwise

_PAIR = re.compile(r"(?<![\w.])([a-zA-Z_]\w*)\s*==\s*([a-zA-Z_]\w*)(?![\w.])")
_INTENT = re.compile(r"\basymmetr(?:ic(?:al(?:ly)?)?|y)\b|非对称|不对称|交换操作数", re.I)


def ordered_query(query: str) -> bool:
    """识别显式的比较方向问题，普通不相等的查询保持原路由。"""
    pairs = set(_PAIR.findall(query))
    return bool(
        (_INTENT.search(query) and re.search(r"equal|compar|__eq__|相等|比较|操作数", query, re.I))
        or any(a != b and (b, a) in pairs for a, b in pairs)
    )


def _assertion(stmt: ast.stmt) -> tuple[str, str, bool] | None:
    if not isinstance(stmt, ast.Assert):
        return None
    expr = stmt.test
    positive = not (isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not))
    if isinstance(expr, ast.UnaryOp) and not positive:
        expr = expr.operand
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], ast.Eq)
        and isinstance(expr.left, ast.Name)
        and isinstance(expr.comparators[0], ast.Name)
    ):
        return expr.left.id, expr.comparators[0].id, positive
    return None


def ordered_quotes(fn: ast.FunctionDef, lines: list[str]) -> Iterator[tuple[str, list[int]]]:
    """返回原文件行号；两条断言须相邻，文档两种写法须出自同一完整段落。"""
    for a, b in pairwise(fn.body):
        first, second = _assertion(a), _assertion(b)
        if (
            first
            and first[0] != first[1]
            and second == (first[1], first[0], not first[2])
            and a.lineno == a.end_lineno
            and b.lineno == b.end_lineno
            and a.lineno < b.lineno
        ):
            yield "ordered.assert", [a.lineno, b.lineno]
    if (ast.get_docstring(fn, clean=False) or "").count("==") < 2:
        return
    doc = fn.body[0]
    statements = fn.body[1:]
    bound = {arg.arg for arg in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}
    bound.update(
        n.id
        for stmt in statements
        if isinstance(stmt, ast.Assign)
        for target in stmt.targets
        for n in ast.walk(target)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    )
    asserted = {
        n.id
        for stmt in statements
        if isinstance(stmt, ast.Assert)
        for n in ast.walk(stmt)
        if isinstance(n, ast.Name)
    }
    start = doc.lineno
    for lineno in range(start, (doc.end_lineno or start) + 2):
        if lineno <= (doc.end_lineno or start) and lines[lineno - 1].strip():
            continue
        nums = list(range(start, lineno))
        start = lineno + 1
        paragraph = " ".join(lines[n - 1].strip() for n in nums)
        pairs = set(_PAIR.findall(paragraph))
        if not any(
            a != b and (b, a) in pairs and {a, b} <= bound and {a, b} & asserted for a, b in pairs
        ):
            continue
        if len(nums) <= 4 and len(paragraph) <= 400:
            yield "ordered.doc", nums
