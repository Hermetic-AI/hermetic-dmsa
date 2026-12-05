"""从同名历史测试中提取可引用的序列输入输出样例，只保存原文。"""

import ast
import re
from collections.abc import Iterable, Iterator


def sequence_families(query: str) -> set[str]:
    """使用题面中完整的 Python 标识符匹配测试操作。"""
    return {"sequence." + word for word in re.findall(r"\b[a-z_]\w*\b", query)}


def sequence_quotes(fn: ast.FunctionDef, lines: list[str]) -> Iterator[tuple[str, list[int]]]:
    """匹配直线代码中的 list(操作(...)) == 字面量，拒绝后续重赋值的推断。"""
    operation = fn.name.removeprefix("test_")
    for stmt in fn.body:
        if not isinstance(stmt, ast.Assert) or stmt.lineno != stmt.end_lineno:
            continue
        expr = stmt.test
        if not (
            isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], ast.Eq)
        ):
            continue
        call, expected = expr.left, expr.comparators[0]
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "list"
            and len(call.args) == 1
            and not call.keywords
            and isinstance(expected, ast.List)
            and all(isinstance(v, ast.Constant) for v in expected.elts)
        ):
            continue
        op = call.args[0]
        if (
            isinstance(op, ast.Call)
            and isinstance(op.func, ast.Name)
            and op.func.id == operation
            and len(lines[stmt.lineno - 1].strip()) <= 180
        ):
            yield "sequence." + operation, [stmt.lineno]


def preservation_note(primary: str, quotes: Iterable[str], observation: str) -> str:
    """引用同一测试里带显式命名选项的额外调用，优先补齐主样例未覆盖的调用形式。"""
    if "\nparent_failure_example=" not in observation:
        return ""
    options: list[tuple[int, int, str]] = []
    for quote in dict.fromkeys(quotes):
        statements = ast.parse(quote.partition(" ")[2]).body
        if len(statements) != 1:
            continue
        stmt = statements[0]
        # 输入来自已验证的 sequence_quotes；断言结构和偏移仍与原文一致。
        if not isinstance(stmt, ast.Assert) or not isinstance(stmt.test, ast.Compare):
            continue
        outer = stmt.test.left
        if not isinstance(outer, ast.Call) or not outer.args:
            continue
        call = outer.args[0]
        if not isinstance(call, ast.Call):
            continue
        extra = sum(isinstance(arg, ast.Name) for arg in call.args[1:]) + sum(
            kw.arg is not None and isinstance(kw.value, ast.Name) for kw in call.keywords
        )
        options.append((len(call.args) + len(call.keywords), extra, quote))
    if not options:
        return ""
    minimum = min(arity for arity, _, _ in options)
    eligible = [
        (-extra, arity, quote)
        for arity, extra, quote in options
        if arity > minimum and extra and quote != primary
    ]
    return f"historical_preserve={min(eligible)[2]}\n" if eligible else ""
