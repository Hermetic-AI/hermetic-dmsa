"""将同一父版各绿色参数样本的实测调用边压成可引用的分派记录。"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence

from dmsa.memory.adapters.dispatch import Dispatch, DispatchHop, DispatchTarget, parse_dispatch

Edge = tuple[str, int, str, str]


def dispatch_receipts(
    revision: str,
    source_message: str,
    node: str,
    files: Mapping[str, str],
    calls: Mapping[str, Sequence[Edge]],
    hits: Mapping[str, Mapping[str, Sequence[int]]],
) -> list[str]:
    """只接收调用方确认全绿的同一参数化测试，按同一行同一方法的动态目的地分组。"""
    if (
        calls.keys() != hits.keys()
        or len(calls) < 2
        or any(not (key.startswith(node + "[") and key.endswith("]")) for key in calls)
    ):
        return []
    sites: dict[tuple[str, int], dict[tuple[str, str], set[str]]] = {}
    for case, edges in calls.items():
        for caller, line, path, symbol in edges:
            sites.setdefault((caller, line), defaultdict(set))[path, symbol].add(case)
    functions: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    sites_by_line: dict[tuple[str, int], list[str]] = defaultdict(list)
    for path, code in files.items():
        try:
            tree = ast.parse(code)
        except (ValueError, SyntaxError, RecursionError):
            continue
        for call in ast.walk(tree):
            if isinstance(call, ast.Call):
                name = call.func.attr if isinstance(call.func, ast.Attribute) else ""
                for n in range(call.lineno, (call.end_lineno or call.lineno) + 1):
                    sites_by_line[path, n].append(
                        name if n == call.lineno == call.end_lineno else ""
                    )
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.body:
                    if any(
                        isinstance(
                            n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
                        )
                        for n in ast.walk(fn)
                        if n is not fn
                    ):
                        continue
                    functions[path, cls.name + "." + fn.name].append(
                        (fn.body[0].lineno, fn.end_lineno or fn.lineno)
                    )

    def target_for(path: str, symbol: str, key: str) -> DispatchTarget | None:
        spans = functions.get((path, symbol), [])
        if len(spans) != 1:
            return None
        start, end = spans[0]
        loc = next((n for n in sorted(hits[key].get(path, ())) if start <= n <= end), None)
        if loc is None:
            return None
        return DispatchTarget(
            path, symbol, key[len(node) + 1 : -1], loc, files[path].splitlines()[loc - 1].strip()
        )

    receipts = []
    for (caller, line), routes in sorted(sites.items()):
        if len(routes) != 2:
            continue
        first, second = sorted(routes)
        method = first[1].rsplit(".", 1)[-1]
        if (
            first[0] == second[0]
            or second[1].rsplit(".", 1)[-1] != method
            or sites_by_line.get((caller, line)) != [method]
        ):
            continue
        # 要求存在一个只走其中一条边的参数；有些子类随后还会间接调用基类。
        if routes[first] == routes[second]:
            continue
        pair = next(
            (
                (a, b)
                for a in sorted(routes[first], key=lambda k: (k in routes[second], k))
                for b in sorted(routes[second], key=lambda k: (k in routes[first], k))
                if a != b
            ),
            None,
        )
        if pair is None:
            continue
        targets = []
        helpers = []
        for (path, symbol), key in zip((first, second), pair, strict=True):
            target = target_for(path, symbol, key)
            if target is None:
                break
            targets.append(target)
            start, end = functions[path, symbol][0]
            children = {
                (n, dest)
                for p, n, q, dest in calls[key]
                if p == q == path
                and start <= n <= end
                and symbol != dest
                and symbol.rpartition(".")[0] == dest.rpartition(".")[0]
                and len(sites_by_line.get((p, n), [])) == 1
            }
            if len(children) == 1:
                n, dest = children.pop()
                sub = target_for(path, dest, key)
                if sub and sub.valid():
                    helpers.append(DispatchHop(symbol, n, sub))
        if len(targets) == 2:
            event = Dispatch(
                source_message,
                revision,
                node,
                caller,
                line,
                (targets[0], targets[1]),
                tuple(helpers),
            ).encode()
            if parse_dispatch(event):
                receipts.append(event)
    return receipts
