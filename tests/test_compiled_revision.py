"""条件表达式、覆盖关系和隔离回放测试。"""

import pytest

from benchmarks.comparison.condition_program import compile_clause
from benchmarks.comparison.revision_graph import Edge, validate, verified_view
from dmsa.console.comparison.store import Json


@pytest.mark.parametrize(
    ("source", "query", "match"),
    [
        ("至少5人", "5人", True),
        ("超过5人", "5人", False),
        ("不超过10元", "9元", True),
        ("低于20GB", "10MB", None),
        ("至少5人", "5人或7人", None),
        ("生产环境", "测试环境", False),
        ("纸质版", "纸质版", True),
        ("2026-02-01至2026-02-28", "2026-02-28", True),
        ("2026-02-01至2026-02-28", "2026-03-01", False),
        ("2026-02-30至2026-03-15", "2026-03-01", None),
        ("2026-05-01起", "2026-04-30", False),
        ("有效至2026-05-01", "未注明", None),
    ],
)
def test_compare(source: str, query: str, match: bool | None) -> None:
    assert compile_clause(source)[0].evaluate(query, None) is match


@pytest.mark.parametrize(
    ("edges", "error"),
    [
        ([(1, 2), (2, 3)], None),
        ([(1, 2), (2, 1)], "cycle"),
        ([(1, 1)], "cycle"),
        ([(1, 2), (1, 3)], "fork"),
        ([(2, 1)], "reverse"),
        ([(1, 4)], "missing"),
    ],
)
def test_graph(edges: list[tuple[int, int]], error: str | None) -> None:
    assert validate({1, 2, 3}, [Edge(a, b, "replace") for a, b in edges]) == error


def run(query: str, old: str, new: str, intent: str = "replace", verify: bool = True) -> set[int]:
    audit: Json = {
        "hidden": [],
        "status": "ok",
        "intent": intent,
        "origins": [2, 7],
        "items": [{"state": "keep"}, {"state": "superseded"}],
    }
    return verified_view(query, {7: new, 2: old}, None, audit, {}, verify)


def test_direction_and_protected_scopes() -> None:
    assert run("现在", "配置为甲", "配置切到乙") == {2}
    assert not run("现在", "配置为甲", "配置切到乙", verify=False)
    assert not run("最初", "配置为甲", "配置切到乙")
    assert not run("现在", "配置为甲", "建议配置切到乙")
    assert not run("现在", "配置为甲", "配置新增乙", "add")
    assert not run("现在", "测试环境甲", "生产环境乙")
    assert run("生产环境", "测试环境甲", "生产环境乙") == {2}
    assert not run("现在", "配置为甲", "回到没有依据的版本", "rollback")
    assert run("现在", "配置为 v1", "恢复 v1", "rollback") == {2}


@pytest.mark.parametrize("verify", [False, True])
def test_window(verify: bool) -> None:
    change = "临时通知 2026-05-01至2026-05-31 使用短号"
    assert run("2026-06-01", "默认长号", change, "override", verify) == {7}
    assert run("2026-05-01", "默认长号", change, "override", verify) == {2}
    assert not run("未知", "默认长号", change, "override", verify)
    assert not run("2026-05-02", "默认长号", change + "，至少4人", "override", verify)


def test_missing_semantics() -> None:
    assert (
        verified_view(
            "测试环境", {1: "生产环境", 2: "测试环境"}, None, {"status": "invalid"}, {}, True
        )
        == set()
    )
