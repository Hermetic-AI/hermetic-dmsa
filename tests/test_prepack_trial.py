"""精排实验只能重排同一快照中已授权的组。"""

import pytest

from dmsa.errors import ConfigError
from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.prepack_trial import Entry, Window, reorder, window


def _rows() -> list[Entry]:
    return [(str(i), 1.0, {"message_id": str(i), "text": f"原件{i}"}) for i in range(14)]


def test_sixth() -> None:
    """第六条可进入前五，窗口外次序不动。"""
    rows = _rows()
    plan = Window(12)
    with window(plan):
        assert reorder("u", "q", rows) == rows
    assert len(plan.groups) == 12
    plan.state = "ready"
    plan.permutation = (5, 0, 1, 2, 3, 4, *range(6, 12))
    with window(plan):
        result = reorder("u", "q", rows)
    assert result[0] == rows[5]
    assert result[12:] == rows[12:]
    assert reorder("u", "q", rows) == rows


@pytest.mark.parametrize("kind", ["order", "scope", "body", "deleted"])
def test_changed(kind: str) -> None:
    """原件、权限、文本或模型输出不符则回退。"""
    plan = Window(20)
    rows = _rows()
    with window(plan):
        reorder("u", "q", rows)
    plan.state = "ready"
    plan.permutation = tuple(reversed(range(len(rows)))) if kind != "order" else (0, 0)
    if kind == "body":
        rows[3] = ("3", 1.0, {"message_id": "3", "text": "已变更"})
    if kind == "deleted":
        rows.pop()
    with window(plan):
        assert reorder("v" if kind == "scope" else "u", "q", rows) == rows
    assert plan.state == "discarded"


def test_visible() -> None:
    """实际搜索只捕获指定用户、指定修订内的记录。"""
    memory = CodingMemory(":memory:", policy=SearchPolicy(scope_revision=1, support_state=1))
    try:
        for i in range(8):
            memory.add(str(i), "u", str(i), [SourceMessage("user", f"酒店服务项目编号 {i}")])
        memory.add("v", "v", "v", [SourceMessage("user", "酒店服务项目编号 私有")])
        plan = Window(12)
        with window(plan):
            memory.search_as_of("酒店服务项目", "u", 5, AsOf(revision=6))
        assert plan.state == "captured"
        assert len(plan.texts) == 6
        assert all("私有" not in t and "编号 6" not in t and "编号 7" not in t for t in plan.texts)
    finally:
        memory.close()


def test_limits() -> None:
    """大分差不捕获；窗口大小必须合法。"""
    rows = _rows()
    rows[0] = ("0", 2.0, rows[0][2])
    plan = Window(12)
    with window(plan):
        reorder("u", "q", rows)
    assert not plan.texts
    with pytest.raises(ConfigError), window(Window(5)):
        pass
