"""从实测调用点推导互斥分支里的同一辅助调用，保留参数确实不同的原文。"""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping, Set

from dmsa.memory.coding.dispatch_read import dispatch_point
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.source_read import SourceRead


def _bound(fn: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call, method: str) -> bool:
    receiver = (*fn.args.posonlyargs, *fn.args.args)
    if not receiver:
        return False

    def matches(value: ast.expr) -> bool:
        return (
            isinstance(value, ast.Attribute)
            and value.attr == method
            and isinstance(value.value, ast.Name)
            and value.value.id == receiver[0].arg
        )

    if matches(call.func):
        return True
    if not isinstance(call.func, ast.Name):
        return False
    alias = call.func.id
    writes = [
        n
        for n in ast.walk(fn)
        if isinstance(n, ast.Name) and n.id == alias and isinstance(n.ctx, (ast.Store, ast.Del))
    ]
    if len(writes) != 1:
        return False
    for stmt in fn.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or stmt.lineno >= call.lineno:
            continue
        target = stmt.targets[0]
        if target is writes[0] and matches(stmt.value):
            return True
        if (
            isinstance(target, ast.Tuple)
            and isinstance(stmt.value, ast.Tuple)
            and len(target.elts) == len(stmt.value.elts)
        ) and any(
            a is writes[0] and matches(b) for a, b in zip(target.elts, stmt.value.elts, strict=True)
        ):
            return True
    return False


def _sites(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, line: int, method: str
) -> list[tuple[int, int, int]]:
    calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]
    anchors = [c for c in calls if c.lineno == line == c.end_lineno]
    if len(anchors) != 1 or not _bound(fn, anchors[0], method):
        return []
    anchor = anchors[0]
    sites = set()
    for guard in ast.walk(fn):
        if not isinstance(guard, ast.If) or not guard.lineno < line <= (guard.end_lineno or 0):
            continue
        # 展开 if/elif/else；候选与实测点必须落在互斥的两个分支体。
        branches = [guard.body]
        tail = guard.orelse
        while len(tail) == 1 and isinstance(tail[0], ast.If):
            branches.append(tail[0].body)
            tail = tail[0].orelse
        if tail:
            branches.append(tail)
        intervals = [(b[0].lineno, b[-1].end_lineno or b[-1].lineno) for b in branches]
        if not any(lo <= line <= hi for lo, hi in intervals):
            continue
        for lo, hi in intervals:
            if lo <= line <= hi:
                continue
            for other in calls:
                if (
                    lo <= other.lineno <= hi
                    and other.lineno == other.end_lineno
                    and ast.dump(other.func) == ast.dump(anchor.func)
                    and ast.dump(other) != ast.dump(anchor)
                ):
                    sites.add((other.lineno, lo, hi))
    return sorted(sites)


def read_dispatch_branches(
    evidence: str,
    revision: str,
    files: Mapping[str, str],
    shown: Mapping[str, Set[int]],
    *,
    token_count: Callable[[str], int],
    max_tokens: int = 256,
) -> tuple[SourceRead, ...]:
    """最多交付两个同一辅助函数的其他调用点，总预算含路径、行号和分隔符。"""
    if type(max_tokens) is not int or max_tokens < 1:
        raise CodingMemoryValidationError("max_tokens must be a positive integer")
    point = dispatch_point(evidence, revision, files, shown, True)
    if not point:
        return ()
    path, helper, _, caller, line = point
    try:
        tree = ast.parse(files[path])
    except (SyntaxError, ValueError, RecursionError):
        return ()
    functions = [
        fn
        for cls in tree.body
        if isinstance(cls, ast.ClassDef)
        for fn in cls.body
        if isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef))
        and cls.name + "." + fn.name == caller
    ]
    if len(functions) != 1:
        return ()
    sites = _sites(functions[0], line, helper.rsplit(".", 1)[-1])
    rows = files[path].splitlines()
    reads: list[SourceRead] = []
    seen = set(shown.get(path, ()))
    for idx, (center, lo, hi) in enumerate(sites):
        if center in seen or len(reads) == 2:
            continue
        left = right = center
        budget = max_tokens // 2 if not reads and idx + 1 < len(sites) else max_tokens

        def make(first: int, last: int) -> SourceRead:
            return SourceRead(
                path, first, tuple(rows[first - 1 : last]), "alternate_callsite", caller
            )

        selected = make(left, right)
        prefix = [r.text for r in reads]

        def fits(item: SourceRead, limit: int = budget, prior: list[str] = prefix) -> bool:
            return token_count("\n".join([*prior, item.text])) <= limit

        if not fits(selected):
            continue
        while True:
            previous = (left, right)
            if left > lo and left - 1 not in seen and fits(make(left - 1, right)):
                left -= 1
            if right < hi and right + 1 not in seen and fits(make(left, right + 1)):
                right += 1
            if previous == (left, right):
                break
        reads.append(make(left, right))
        seen.update(range(left, right + 1))
    return tuple(reads)
