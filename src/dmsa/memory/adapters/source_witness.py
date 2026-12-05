"""把同一历史版本中可核实的 Python 静态调用压成带行号的工具观测。"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from dmsa.memory.adapters.source_bindings import bindings, bound_calls, import_targets

PREFIX = "[python-source-call/v1]\n"
_DEFINITION = re.compile(r"^(?:async )?def ([A-Za-z_]\w*)\(")
_REVISION = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


@dataclass(frozen=True)
class SourceWitness:
    """一条可回原提交核对的导入、调用点和目标定义。"""

    revision: str
    caller: str
    target: str
    call_line: int
    target_line: int


def _path(value: str) -> bool:
    path = PurePosixPath(value)
    return (
        bool(re.fullmatch(r"[\w./-]+\.py", value))
        and path.as_posix() == value
        and not path.is_absolute()
        and ".." not in path.parts
    )


def parse_witness(text: str) -> SourceWitness | None:
    """只接收完整单条记录，重新核对路径、行号、导入绑定和直接调用。"""
    if len(text) > 1800 or not text.startswith(PREFIX):
        return None
    try:
        rev, src, dst, binding, owner, call, definition = json.loads(text[len(PREFIX) :])
        if not _REVISION.fullmatch(rev) or not _path(src) or not _path(dst) or src == dst:
            return None
        for line, quote in (binding, owner, call, definition):
            if type(line) is not int or line < 1 or not isinstance(quote, str):
                return None
        if call[0] < owner[0]:
            return None
        imp = ast.parse(binding[1]).body
        func = ast.parse(call[1], mode="eval").body
        lhs, rhs = _DEFINITION.match(owner[1]), _DEFINITION.match(definition[1])
        if (
            len(imp) != 1
            or not isinstance(imp[0], ast.ImportFrom)
            or not isinstance(func, ast.Call)
            or not isinstance(func.func, ast.Name)
            or not lhs
            or not rhs
        ):
            return None
        target = f"{dst}::{rhs[1]}"
        if import_targets(imp[0], PurePosixPath(src)).get(func.func.id) != target:
            return None
        return SourceWitness(rev, f"{src}::{lhs[1]}", target, call[0], definition[0])
    except (TypeError, ValueError, SyntaxError, IndexError, KeyError, RecursionError):
        return None


def snapshot_witnesses(revision: str, files: Mapping[str, str]) -> list[str]:
    """由持有同一提交原文的工具生成记录，无需向检索服务开放仓库。"""
    if not _REVISION.fullmatch(revision):
        return []
    definitions = {}
    candidates = []
    for path, source in sorted(files.items()):
        if not _path(path):
            continue
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        counts = bindings(tree)
        if counts["*"]:
            continue
        links = bound_calls(PurePosixPath(path), tree, counts)
        lines = source.splitlines()
        for fn in tree.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            label = f"{path}::{fn.name}"
            head = _DEFINITION.match(lines[fn.lineno - 1])
            if head is None or counts[fn.name] != 1:
                continue
            owner = (fn.lineno, head[0])
            definitions[label] = (path, owner)
            for dest, imp, call in links.get(label, []):
                if (call.end_lineno or call.lineno) - call.lineno > 6:
                    continue
                imp_text = ast.get_source_segment(source, imp)
                call_text = ast.get_source_segment(source, call)
                if imp_text and call_text:
                    candidates.append(
                        (label, dest, (imp.lineno, imp_text), owner, (call.lineno, call_text))
                    )
    witnesses: dict[tuple[str, str], str] = {}
    for label, dest, binding, owner, callsite in candidates:
        endpoint = definitions.get(dest)
        if not endpoint or not definitions.get(label):
            continue
        payload = [
            revision,
            label.partition("::")[0],
            endpoint[0],
            binding,
            owner,
            callsite,
            endpoint[1],
        ]
        text = PREFIX + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        previous = witnesses.get((label, dest))
        if parse_witness(text) and (previous is None or len(text) < len(previous)):
            witnesses[label, dest] = text
    return [witnesses[key] for key in sorted(witnesses)]
