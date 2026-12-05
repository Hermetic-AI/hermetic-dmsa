"""从 Python 源码解析确定的跨模块绑定。"""

import ast
from collections import Counter
from collections.abc import Iterator
from pathlib import PurePosixPath


def _module_nodes(node: ast.AST) -> Iterator[ast.AST]:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if not isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            stack.extend(ast.iter_child_nodes(current))


def bindings(tree: ast.Module) -> Counter[str]:
    """统计当前模块中可见的显式绑定，包括条件导入和重命名。"""
    names: Counter[str] = Counter()
    for node in _module_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] += 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names[node.id] += 1
        elif isinstance(node, ast.alias):
            names[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            names[node.name] += 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names[node.rest] += 1
    return names


def import_targets(node: ast.ImportFrom, path: PurePosixPath) -> dict[str, str]:
    """将一个明确的 from 导入解析到仓内 Python 文件。"""
    if not node.module or node.level >= len(path.parts):
        return {}
    base = path.parts[: -node.level] if node.level else (("src",) if path.parts[0] == "src" else ())
    dest = "/".join((*base, *node.module.split("."))) + ".py"
    return {a.asname or a.name: f"{dest}::{a.name}" for a in node.names}


def bound_calls(
    path: PurePosixPath, tree: ast.Module, counts: Counter[str]
) -> dict[str, list[tuple[str, ast.ImportFrom, ast.Call]]]:
    """保留能找到唯一显式绑定的函数体调用及对应 AST 位置。"""
    found: dict[str, list[tuple[str, ast.ImportFrom, ast.Call]]] = {}
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for name, target in import_targets(node, path).items():
                if counts[name] == 1 and "*" not in counts:
                    imports[name] = (target, node)
    for func in tree.body:
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = found.setdefault(f"{path}::{func.name}", [])
        nodes = list(ast.walk(func))
        shadows = {n.arg for n in nodes if isinstance(n, ast.arg)}
        shadows.update(
            n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        )
        shadows.update(
            n.name
            for n in nodes
            if isinstance(n, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and n.name
        )
        shadows.update(n.rest for n in nodes if isinstance(n, ast.MatchMapping) and n.rest)
        if any(
            isinstance(
                n,
                (
                    ast.Import,
                    ast.ImportFrom,
                    ast.Lambda,
                    ast.ClassDef,
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                ),
            )
            and n is not func
            for n in nodes
        ):
            continue
        for stmt in func.body:
            for n in ast.walk(stmt):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                    imported = imports.get(n.func.id)
                    if (
                        imported
                        and n.func.id not in shadows
                        and imported[0].partition("::")[0] != str(path)
                    ):
                        calls.append((*imported, n))
    return found


def source_locations(path: PurePosixPath, source: str) -> dict[str, set[str]]:
    """从实际可解析的 Python 片段找出显式导入、同名直接调用与定义。"""
    try:
        tree = ast.parse(source)
    except (ValueError, SyntaxError, RecursionError):
        return {}
    return {
        owner: {dest for dest, _, _ in calls}
        for owner, calls in bound_calls(path, tree, bindings(tree)).items()
    }
