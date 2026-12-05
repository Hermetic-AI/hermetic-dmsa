"""从工具展示的测试源码提取有出处的预期，并区分独立的 pytest 观测。"""

from __future__ import annotations

import ast
import re
import sqlite3
from collections.abc import Iterator, Mapping
from itertools import chain
from pathlib import PurePosixPath

from dmsa.memory.adapters.code import FENCE
from dmsa.memory.adapters.ordered_equality import ordered_query, ordered_quotes
from dmsa.memory.adapters.sequence_examples import (
    preservation_note,
    sequence_families,
    sequence_quotes,
)
from dmsa.memory.coding.dispatch_store import backfill_dispatch, dispatch_note, invariant_note
from dmsa.memory.coding.temporal import AsOf

_COPY = re.compile(r"\b(copy|copies|copied|deepcopy|shallow|clone)\b|拷贝|副本|复制", re.I)
_ID = re.compile(r"\b(identity|identical|equal|equality|distinct)\b|地址|等值|相等", re.I)
_MUTATE = {"append", "extend", "add", "update", "remove", "discard", "clear", "pop", "insert"}
_FAILED = re.compile(r"^FAILED ([\w./\\-]+\.py::[\w.:-]+(?:\[[^\]\r\n]+\])?)(?: - .*|\s*)$", re.M)
_FRAME = re.compile(r"^([\w./\\-]+\.py):(\d+): AssertionError\s*$", re.M)


def _pytest_failure(text: str) -> Iterator[tuple[int, str, str, str]]:
    """核对单例 pytest 的节点、报错路径与展开值；多处断言不猜归属。"""
    nodes, frames = _FAILED.findall(text), _FRAME.findall(text)
    expressions = list(
        re.finditer(r"^>\s+(assert [^\r\n]{1,180})\r?\nE\s+(assert [^\r\n]{1,180})\s*$", text, re.M)
    )
    if len(nodes) != 1 or len(frames) != 1 or len(expressions) != 1:
        return
    node = nodes[0].replace("\\", "/")
    path = PurePosixPath(frames[0][0].replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or str(path) != node.partition("::")[0]:
        return
    expression = expressions[0]
    if _COPY.search(nodes[0].replace("_", " ")) or _COPY.search(expression[1]):
        family = "copy"
    elif re.search(r"\bis(?: not)?\b", expression[1]) or _ID.search(nodes[0].replace("_", " ")):
        family = "identity"
    else:
        return
    quote = f"pytest_failure {path}:{frames[0][1]}\n{expression[1]}\n{expression[2]}"
    yield expression.start(), family, node, quote


def _name(node: ast.AST) -> str:
    """只解析简单变量与属性链，调用及下标不作为对象名。"""
    fields = []
    while isinstance(node, ast.Attribute):
        fields.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(fields)]) if isinstance(node, ast.Name) else ""


def _copy(stmt: ast.Assign) -> tuple[str, str, ast.stmt] | None:
    call = stmt.value
    if not (
        isinstance(stmt.targets[0], ast.Name)
        and isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"copy", "deepcopy"}
        and not call.keywords
    ):
        return None
    obj = _name(call.func.value)
    if call.args:
        obj = _name(call.args[0]) if obj == "copy" and len(call.args) == 1 else ""
    clone = stmt.targets[0].id
    return (clone, obj, stmt) if obj and obj != clone else None


def _identity(check: ast.expr) -> tuple[str, str, str] | None:
    if isinstance(check, ast.Compare) and len(check.ops) == 1:
        args = [check.left, check.comparators[0]]
        op = type(check.ops[0]).__name__
    elif isinstance(check, ast.Call) and len(check.args) == 2:
        args = check.args
        op = {"self.assertEqual": "Eq", "self.assertIsNot": "IsNot"}.get(_name(check.func), "")
    else:
        return None
    if (
        op in ("Eq", "IsNot")
        and isinstance(args[0], ast.Name)
        and isinstance(args[1], ast.Name)
        and args[0].id != args[1].id
    ):
        return args[0].id, args[1].id, op
    return None


def _pairs(fn: ast.FunctionDef) -> Iterator[tuple[str, list[ast.stmt]]]:
    """只引用同一直线语句段内的一次复制和一次修改；重新赋值或分支终止绑定。"""
    copied = None
    mutation = None
    comparisons: dict[tuple[str, str], tuple[str, ast.stmt]] = {}
    for stmt in fn.body:
        target = ""
        check = stmt.test if isinstance(stmt, ast.Assert) else None
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Subscript)
        ):
            target = _name(stmt.targets[0].value)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            fn_expr = stmt.value.func
            if isinstance(fn_expr, ast.Attribute) and fn_expr.attr in _MUTATE:
                target = _name(fn_expr.value)
            elif _name(fn_expr).startswith("self.assert"):
                check = stmt.value
        if target and copied and target in copied[:2] and mutation is None:
            mutation = (target, stmt)
            comparisons.clear()
            continue
        if check is None:
            copied = (
                _copy(stmt) if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else None
            )
            mutation = None
            comparisons.clear()
            continue
        pair = _identity(check)
        if pair:
            a, b, op = pair
            previous = comparisons.get((a, b))
            if previous and previous[0] != op:
                yield "identity", [previous[1], stmt]
            comparisons[a, b] = op, stmt
        if copied and mutation:
            clone, original, created = copied
            other = original if mutation[0] == clone else clone
            if any(_name(n) == other for n in ast.walk(check)):
                family = "copy.modified_copy" if mutation[0] == clone else "copy.modified_original"
                yield family, [created, mutation[1], stmt]


def _contracts(text: str) -> Iterator[tuple[int, str, str, str]]:
    if "FAILED " in text and "short test summary info" in text and chr(96) * 3 not in text:
        yield from _pytest_failure(text)
    for fence in FENCE.finditer(text):
        path = PurePosixPath(fence[1])
        if (
            path.is_absolute()
            or ".." in path.parts
            or not path.parts
            or ":" in fence[1]
            or "\\" in fence[1]
            or path.suffix != ".py"
            or not (
                path.name.startswith("test_")
                or path.name.endswith("_test.py")
                or path.parts[0] in ("test", "tests")
            )
        ):
            continue
        source = fence[2]
        if len(source) > 200_000:
            continue
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        lines = source.splitlines(keepends=True)
        starts = [fence.start(2)]
        for line in lines:
            starts.append(starts[-1] + len(line))
        for top in tree.body:
            functions = top.body if isinstance(top, ast.ClassDef) else [top]
            for fn in functions:
                if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("test_"):
                    continue
                node = (
                    f"{path}::"
                    + (top.name + "::" if isinstance(top, ast.ClassDef) else "")
                    + fn.name
                )
                for family, numbers in chain(ordered_quotes(fn, lines), sequence_quotes(fn, lines)):
                    body = "\n".join(
                        f"chars={starts[n - 1]} {lines[n - 1].strip()}" for n in numbers
                    )
                    yield starts[numbers[0] - 1], family, node, body
                for family, stmts in _pairs(fn):
                    if any(s.lineno != s.end_lineno for s in stmts):
                        continue
                    quotes = [lines[s.lineno - 1].strip() for s in stmts]
                    if any(len(q) > 180 for q in quotes):
                        continue
                    body = "\n".join(
                        f"chars={starts[s.lineno - 1]} {q}"
                        for s, q in zip(stmts, quotes, strict=True)
                    )
                    yield starts[stmts[-1].lineno - 1], family, node, body


def index_contracts(db: sqlite3.Connection, scope: str, mid: str, text: str) -> None:
    """索引连接复制、修改、断言的来源行；完整文字始终保存在原消息中。"""
    if "assert" not in text or ("path=" not in text and "FAILED " not in text):
        return
    for offset, family, node, body in _contracts(text):
        db.execute(
            "INSERT OR IGNORE INTO test_contracts SELECT user_id,id,message_id,?,?,? FROM chunks "
            "WHERE user_id=? AND message_id=? AND start<=? AND end>? ORDER BY start DESC LIMIT 1",
            (family, node, body, scope, mid, offset, offset),
        )


def backfill_contracts(db: sqlite3.Connection) -> None:
    """旧库按原消息和现存切片一次补建，与迁移标记同事务。"""
    backfill_dispatch(db)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM metadata WHERE key='test_contracts_v3'").fetchone():
            return
        for row in db.execute(
            "SELECT user_id,id,content FROM messages WHERE role='tool' "
            "AND (content LIKE '%path=%' OR content LIKE '%FAILED %') AND content LIKE '%assert%'"
        ):
            index_contracts(db, *row)
        db.execute("INSERT INTO metadata VALUES('test_contracts_v3','1')")


def contract_note(
    db: sqlite3.Connection,
    scope: str,
    ranked: list[tuple[str, float, Mapping[str, object]]],
    query: str,
    as_of: AsOf | None = None,
) -> str:
    """只有当前可见候选中的原消息可以交付；源码断言仅作为历史预期。"""
    families = {"identity"} if _ID.search(query) else set()
    if ordered_query(query):
        families = {"ordered.assert", "ordered.doc"}
    if _COPY.search(query):
        directions = []
        for name, noun, chinese in (
            ("copy", "copy|clone", "副本|拷贝"),
            ("original", "original|source", "原件|原对象"),
        ):
            match = re.search(
                rf"\b(?:{noun})\s+(?:changes?|mutates?|is (?:changed|modified))\b"
                rf"|\b(?:mutat(?:e|ing)|modify(?:ing)?|chang(?:e|ing)) (?:the )?(?:{noun})\b"
                rf"|(?:修改|改变)(?:{chinese})|(?:{chinese})(?:被修改|改变后)",
                query,
                re.I,
            )
            if match:
                directions.append((match.start(), name))
        if directions:
            families.add("copy.modified_" + min(directions)[1])
        else:
            families.update(("copy.modified_copy", "copy.modified_original", "copy"))
    sequence = sequence_families(query)
    if not (families or sequence) or not ranked:
        return ""
    ids = [cid for cid, _, row in ranked[:32] if row["role"] == "tool"]
    if not ids:
        return ""
    marks = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT cid,mid,family,node,body FROM test_contracts WHERE user_id=? AND cid IN ({marks})",
        (scope, *ids),
    ).fetchall()
    words = set(re.findall(r"[a-z]+", query.lower()))
    classes = {w.lower() for w in re.findall(r"\b[A-Z][a-z]+(?:[A-Z][a-zA-Z]*)+\b", query)}
    origins = {(mid, node) for _, mid, family, node, _ in rows if family in sequence}
    matches = [
        (
            -(len(words & set(re.findall(r"[a-z]+", (node + " " + body).lower())))),
            ids.index(cid),
            node,
            body,
            mid,
            family,
        )
        for cid, mid, family, node, body in rows
        if (family in sequence and len(origins) == 1)
        or (
            family in families
            and classes <= set(re.findall(r"[a-z]+", (node + " " + body).lower()))
        )
    ]
    if not matches:
        return ""
    _, _, node, body, mid, family = min(matches)
    kind = "historical_failure" if body.startswith("pytest_failure ") else "historical_expectation"
    if family == "ordered.doc":
        kind = "historical_test_doc"
    observation = invariant_note(db, scope, mid, node, as_of)
    context = f"{kind}={node} source_message={mid}\n{body}\n"
    if family in sequence:
        quotes = (q for _, src, f, n, q in rows if (src, f, n) == (mid, family, node))
        context += preservation_note(body, quotes, observation)
    return context + observation + dispatch_note(db, scope, mid, node, as_of)
