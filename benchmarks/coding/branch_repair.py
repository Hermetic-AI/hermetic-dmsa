"""在模型已选中的单条 return 内构造至多两个可重放的分支候选。"""

from __future__ import annotations

import ast
import json
import textwrap
from pathlib import Path


def _returns(body: list[ast.stmt]) -> tuple[ast.expr, ast.expr, ast.expr] | None:
    if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.IfExp):
        test = body[0].value
        return test.test, test.body, test.orelse
    if not body or not isinstance(body[0], ast.If) or len(body[0].body) != 1:
        return None
    branch = body[0]
    other = branch.orelse if len(body) == 1 else body[1:] if not branch.orelse else []
    first = branch.body[0]
    if (
        len(other) == 1
        and isinstance(first, ast.Return)
        and first.value is not None
        and isinstance(other[0], ast.Return)
        and other[0].value is not None
    ):
        return branch.test, first.value, other[0].value
    return None


def _simple_guard(guard: ast.expr) -> bool:
    """只接纳名称或简单的类型判断，避免改写带赋值或任意调用的条件。"""
    if isinstance(guard, ast.Name):
        return True
    if not (
        isinstance(guard, ast.Call)
        and isinstance(guard.func, ast.Name)
        and guard.func.id == "isinstance"
        and len(guard.args) == 2
        and not guard.keywords
        and isinstance(guard.args[0], ast.Name)
    ):
        return False
    kind = guard.args[1]
    names = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    return bool(names) and all(isinstance(node, ast.Name) for node in names)


def branch_variants(root: Path, response: str) -> tuple[str, dict[str, str]]:
    """仅在已经校验过的单行编辑上，分别将一侧的一元调用替换为其现有入参。"""
    edits = json.loads(response)["edits"]
    if len(edits) != 1 or edits[0]["first"] != edits[0]["last"]:
        return "", {}
    edit = edits[0]
    source = (root / edit["file"]).read_text("utf8").splitlines()[edit["first"] - 1]
    try:
        old = ast.parse(source.lstrip()).body
        branches = _returns(ast.parse(textwrap.dedent(edit["replacement"])).body)
    except (SyntaxError, ValueError, RecursionError):
        return "", {}
    if branches is None or len(old) != 1 or not isinstance(old[0], ast.Return):
        return "", {}
    guard, left, right = branches
    original = old[0].value
    if original is None or not (ast.dump(original) == ast.dump(left) == ast.dump(right)):
        return "", {}
    explanation = f"Both branches return the original expression {ast.unparse(left)}."
    if not (
        _simple_guard(guard)
        and isinstance(left, ast.Call)
        and isinstance(left.func, ast.Name)
        and len(left.args) == 1
        and isinstance(left.args[0], ast.Name)
        and not left.keywords
    ):
        return explanation, {}
    # 保留原条件，只选择哪一侧沿用原调用。
    variants = {}
    indent = source[: len(source) - len(source.lstrip())]
    for label, positive, negative in (("true", left.args[0], right), ("false", left, left.args[0])):
        candidate = dict(edit)
        expr = ast.IfExp(test=guard, body=positive, orelse=negative)
        candidate["replacement"] = indent + "return " + ast.unparse(expr)
        variants[label] = json.dumps({"edits": [candidate]}, ensure_ascii=False)
    return explanation, variants
