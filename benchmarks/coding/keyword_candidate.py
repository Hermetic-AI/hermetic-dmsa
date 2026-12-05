"""从直接导入的函数签名提出可验证的相似参数名候选。"""

import ast
import importlib.util
from pathlib import PurePosixPath


def _module(path: str) -> str:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts and parts[0] == "src":
        parts.pop(0)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def keyword_candidates(files: dict[str, str], path: str, symbol: str) -> list[dict]:
    """仅在导入与声明唯一时建议一个词段差异；绝不视为已验证修复。"""
    if path not in files:
        return []
    try:
        trees = {p: ast.parse(source) for p, source in files.items()}
    except (SyntaxError, ValueError, RecursionError):
        return []
    tree = trees[path]
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == symbol]
    if len(functions) != 1:
        return []
    imports = {}
    package = _module(path).rpartition(".")[0]
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or any(n.name == "*" for n in node.names):
            continue
        try:
            module = (
                importlib.util.resolve_name("." * node.level + (node.module or ""), package)
                if node.level
                else node.module
            )
        except (ValueError, ImportError):
            continue
        for alias in node.names:
            imports.setdefault(alias.asname or alias.name, []).append((module, alias.name))
    result = []
    for call in ast.walk(functions[0]):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
            continue
        if any(
            (isinstance(n, ast.arg) and n.arg == call.func.id)
            or (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == call.func.id)
            for n in ast.walk(functions[0])
        ):
            continue
        links = imports.get(call.func.id, [])
        if len(links) != 1:
            continue
        module, name = links[0]
        targets = [p for p in files if _module(p) == module]
        if len(targets) != 1:
            continue
        definitions = [
            n
            for n in trees[targets[0]].body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        ]
        if len(definitions) != 1:
            continue
        args = definitions[0].args
        accepted = {a.arg for a in [*args.args, *args.kwonlyargs]}
        present = {k.arg for k in call.keywords}
        for keyword in call.keywords:
            old = keyword.arg
            if not old or old in accepted or not old.startswith("_"):
                continue
            pieces = old.split("_")
            alternatives = {
                "_".join(pieces[:i] + pieces[i + 1 :])
                for i, x in enumerate(pieces)
                if x and len(x) >= 3
            }
            possible = (alternatives & accepted) - present
            if len(possible) == 1:
                result.append(
                    {
                        "path": path,
                        "line": keyword.lineno,
                        "column": keyword.col_offset,
                        "old": old,
                        "new": next(iter(possible)),
                        "callee": targets[0],
                        "symbol": name,
                        "accepts_kwargs": args.kwarg is not None,
                    }
                )
    return result
