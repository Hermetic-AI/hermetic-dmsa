"""AST 确定性推断代码结构关系：调用图、数据流与跨文件依赖。

第 17 项剩余半程：``code_anchors`` 的锚点只描述原文显式出现的符号；本模块在同一段代码
文本上做语法层推断——调用图（函数 → 被调符号）、数据流（返回值来源符号 → 函数）、
跨文件依赖（模块导入目标）。只做静态语法推断，不追踪 getattr/反射等动态目标；代码视图
无法解析时回退为空（与 ``code_anchors`` 的 AST 失败回退同思路）。关系经
``anchor_store.insert_structure`` 写入 ``code_relations``，与既有 defines/test/touches
关系一起被 ``relation_neighbors`` 图扩展消费。
"""

from __future__ import annotations

import ast
import builtins
import re
from dataclasses import dataclass

from dmsa.memory.coding.code_anchors import _code_view

KIND_CALLS = "calls"
KIND_FLOWS = "flows"
KIND_IMPORTS = "imports"

# kind → code_relations 的 rel_type：调用目标 / 返回值来源 / 导入模块。
REL_TYPES = {
    KIND_CALLS: "calls_symbol",
    KIND_FLOWS: "returns_from",
    KIND_IMPORTS: "imports_module",
}

# 单段文本最多产出的结构关系数，防止长日志放大索引体积。
MAX_EDGES_PER_TEXT = 32

_BUILTIN_NAMES = frozenset(dir(builtins))


@dataclass(frozen=True)
class StructureEdge:
    """一条语法层结构关系：source 经 kind 关联 target。"""

    source: str
    kind: str
    target: str


def _parse(text: str) -> ast.Module | None:
    """解析代码视图；diff 截断、非 Python 文本返回 None。"""
    try:
        return ast.parse(_code_view(text))
    except (SyntaxError, ValueError, RecursionError):
        return None


_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)

_DEF_RE = re.compile(r"^(?:async\s+def|def|class)\s+\w", re.M)


def _views(text: str) -> tuple[str, ...]:
    """围栏代码块逐块成视图；无围栏时回退 diff 还原的整段视图。

    对话式切片是正文与围栏代码混排，整段 ast.parse 必失败；正则锚点早已
    按围栏取代码，结构推断对齐同一代码面。
    """
    blocks = tuple(match.group(1) for match in _FENCE_RE.finditer(text))
    return blocks if blocks else (_code_view(text),)


def _def_slices(view: str) -> tuple[str, ...]:
    """整体解析失败时按顶层 def/class 切块，diff 还原碎片逐块独立解析。

    统一 diff 还原出的代码常是从函数中部截断的片段，整段 ast.parse 必失败；
    只有携带完整 def/class 头的块才可能成边，纯中部碎片保持无边（诚实空回退）。
    """
    starts = [match.start() for match in _DEF_RE.finditer(view)]
    return tuple(
        view[start : starts[index + 1] if index + 1 < len(starts) else len(view)]
        for index, start in enumerate(starts)
    )


def _dotted(node: ast.expr) -> str:
    """把 Name/Attribute 链还原成点分名；其它表达式返回空串。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _call_target(node: ast.expr) -> str:
    """调用目标取名字链原文，去掉 self./cls. 前缀。"""
    dotted = _dotted(node)
    for prefix in ("self.", "cls."):
        if dotted.startswith(prefix):
            return dotted[len(prefix) :]
    return dotted


def _scopes(
    tree: ast.Module,
) -> tuple[dict[str, ast.AST], dict[str, list[ast.AST]]]:
    """按作用域归集节点：函数/类另起限定名，不把嵌套函数体算进外层。"""
    funcs: dict[str, ast.AST] = {}
    nodes: dict[str, list[ast.AST]] = {"": []}

    def join(qualified: str, name: str) -> str:
        return f"{qualified}.{name}" if qualified else name

    def scan(node: ast.AST, qualified: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                scan(child, join(qualified, child.name))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = join(qualified, child.name)
                funcs[inner] = child
                nodes.setdefault(inner, [])
                scan(child, inner)
            else:
                nodes.setdefault(qualified, []).append(child)
                scan(child, qualified)

    scan(tree, "")
    return funcs, nodes


def _call_edges(nodes: dict[str, list[ast.AST]]) -> list[StructureEdge]:
    """调用图：每个作用域指向其调用的名字链目标（嵌套函数各归各）。"""
    edges: list[StructureEdge] = []
    for qualified, items in nodes.items():
        for item in items:
            for call in (
                child for child in ast.walk(item) if isinstance(child, ast.Call)
            ):
                target = _call_target(call.func)
                if target:
                    edges.append(StructureEdge(qualified, KIND_CALLS, target))
    return edges


def _local_names(func: ast.AST, items: list[ast.AST]) -> set[str]:
    """函数内被赋值/绑定的名字（参数、赋值目标、循环变量等）。"""
    names: set[str] = set()
    if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = func.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            names.add(arg.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
    for item in items:
        for child in ast.walk(item):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names.add(child.id)
    return names


def _loads(expr: ast.AST) -> set[str]:
    """表达式里被读取的裸名字集合。"""
    return {
        child.id
        for child in ast.walk(expr)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
    }


def _flow_edges(
    funcs: dict[str, ast.AST], nodes: dict[str, list[ast.AST]]
) -> list[StructureEdge]:
    """数据流：返回值（含本地赋值回溯）来源的外部符号 → 该函数。"""
    edges: list[StructureEdge] = []
    for qualified, func in funcs.items():
        items = nodes.get(qualified, [])
        local = _local_names(func, items)
        assigned: dict[str, list[ast.AST]] = {}
        for item in items:
            targets: list[ast.expr] = []
            if isinstance(item, ast.Assign):
                targets = list(item.targets)
                values = [item.value]
            elif isinstance(item, ast.AnnAssign) and item.value is not None:
                targets = [item.target]
                values = [item.value]
            else:
                values = []
            for target in targets:
                names = _loads(target)
                if isinstance(target, ast.Name):
                    names = names | {target.id}
                for name in names:
                    assigned.setdefault(name, []).extend(values)
        for item in items:
            if not isinstance(item, ast.Return) or item.value is None:
                continue
            pending: list[ast.AST] = [item.value]
            seen: set[int] = set()
            sources: set[str] = set()
            while pending:
                expr = pending.pop()
                if id(expr) in seen:
                    continue
                seen.add(id(expr))
                for name in _loads(expr):
                    if name in local:
                        pending.extend(assigned.get(name, ()))
                    elif name not in _BUILTIN_NAMES:
                        sources.add(name)
            for name in sorted(sources):
                edges.append(StructureEdge(qualified, KIND_FLOWS, name))
    return edges


def _import_edges(nodes: dict[str, list[ast.AST]]) -> list[StructureEdge]:
    """跨文件依赖：import/from 导入目标模块（相对导入保留点前缀）。"""
    edges: list[StructureEdge] = []
    for qualified, items in nodes.items():
        for item in items:
            if isinstance(item, ast.Import):
                for alias in item.names:
                    edges.append(StructureEdge(qualified, KIND_IMPORTS, alias.name))
            elif isinstance(item, ast.ImportFrom):
                target = "." * item.level + (item.module or "")
                if target:
                    edges.append(StructureEdge(qualified, KIND_IMPORTS, target))
    return edges


def extract_structure(text: str) -> tuple[StructureEdge, ...]:
    """从代码文本确定性抽取调用图 / 数据流 / 跨文件依赖关系，解析失败为空。"""
    edges: list[StructureEdge] = []
    for view in _views(text):
        candidates: tuple[str, ...] = (view,)
        if _parse(view) is None:
            candidates = _def_slices(view)
        for candidate in candidates:
            tree = _parse(candidate)
            if tree is None:
                continue
            funcs, nodes = _scopes(tree)
            edges.extend(_call_edges(nodes) + _flow_edges(funcs, nodes) + _import_edges(nodes))
    return tuple(list(dict.fromkeys(edges))[:MAX_EDGES_PER_TEXT])
