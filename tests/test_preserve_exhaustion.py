"""验证迭代耗尽候选保留已有条件和非空结果。"""

import ast

from benchmarks.coding.preserve_exhaustion import exhaustion_replacement


def test_only_empty_iterator_changes_and_equality_still_applies():
    code = "result = next(seq) if marker == default else marker"
    patch = exhaustion_replacement(code)
    assert patch is not None
    scope = {}
    exec(
        "def run(seq, marker, default):\n"
        + "\n".join("    " + x for x in patch.splitlines())
        + "\n    yield result\n",
        scope,
    )
    marker, default = [1], [1]
    assert list(scope["run"](iter([]), marker, default)) == []
    assert list(scope["run"](iter([3]), marker, default)) == [3]
    assert list(scope["run"](iter([]), 2, default)) == [2]
    assert ast.unparse(ast.parse(patch).body[0].test) == "marker == default"


def test_declines_unrelated_calls_and_compound_statements():
    for src in (
        "result = other(seq) if marker == default else marker",
        "result = next(seq, 0) if marker == default else marker",
        "result = next(seq) if marker == default else marker; log()",
        "result = next(seq) if check() else marker",
    ):
        assert exhaustion_replacement(src) is None
