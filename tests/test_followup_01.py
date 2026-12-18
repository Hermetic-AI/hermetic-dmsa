"""B 轮修订聚焦：限定主体、历史前缀和不能按顺序消解的冲突。"""

import pytest

from dmsa.memory.kernel.revision_focus import decide, wants


@pytest.mark.parametrize(
    "query",
    [
        "请帮我查询一下北区的排练室。",
        "北区的排练室以哪个为准？",
        "北区排练室确定的是哪间？",
        "北区排练室最终是哪里？",
        "查找北区排练室",
    ],
)
def test_qualified_zh(query: str) -> None:
    """相同属性的其他分区与同一分区的相邻属性都不入选。"""
    rows = {"other": "南区排练室定为三号楼。", "base": "北区排练室定为新楼。"}
    assert wants(query)
    assert decide(query, rows) == ("base",)
    rows.update(change="北区排练室改为钟楼。", noise="北区排练室管理员改为周老师。")
    assert decide(query, rows) == ("change",)
    rows.update(next="北区排练室又改为东楼。")
    assert decide(query, rows) == ("next",)
    rows.update(final="北区排练室最后确认为小楼。", extra="南区排练室最终定为体育馆。")
    assert decide(query, rows) == ("final",)


@pytest.mark.parametrize(
    "query",
    [
        "Please find the regional office’s coordinator.",
        "Look up the regional office coordinator.",
        "Which coordinator applies to the regional office?",
        "What coordinator is for the regional office?",
        "Who is the regional office coordinator?",
    ],
)
def test_qualified_en(query: str) -> None:
    """所属关系与语序归一后，仍需精确保留组织限定语。"""
    rows = {"a": "Regional office coordinator is Kai.", "x": "Local office coordinator is Ray."}
    assert wants(query)
    assert decide(query, rows) == ("a",)
    rows["b"] = "Regional office coordinator changed to Kim."
    assert decide(query, rows) == ("b",)
    rows["c"] = "Regional office coordinator subsequently changed to Fran."
    assert decide(query, rows) == ("c",)
    rows["d"] = "Regional office coordinator is currently Alex."
    rows["e"] = "Regional office coordinator email is now blocked."
    assert decide(query, rows) == ("d",)


@pytest.mark.parametrize(
    ("q", "a", "b"),
    [
        ("查一下试验组负责人。", "试验组负责人改为甲。", "试验组负责人改为乙。"),
        ("试验组负责人是谁？", "试验组负责人最终定为甲。", "试验组负责人最后确定为乙。"),
        ("试验组负责人是谁？", "试验组负责人最终定为甲。", "试验组负责人改为乙。"),
        ("试验组负责人是谁？", "试验组负责人是甲。", "试验组负责人是乙。"),
        ("Find the review lead.", "Review lead changed to Jan.", "Review lead changed to Max."),
        ("Find the review lead.", "Review lead is now Jan.", "Review lead is currently Max."),
        ("Find the review lead.", "Review lead is now Jan.", "Review lead changed to Max."),
        ("Find the review lead.", "Review lead is Jan.", "Review lead is Max."),
        ("Find the review lead.", "Review lead is Jan.", "Review lead is now suspended."),
        ("试验组负责人是谁？", "试验组负责人是甲。", "试验组负责人最终确定为乙，仅限本周。"),
    ],
)
def test_conflicts(q: str, a: str, b: str) -> None:
    """相同阶段冲突、逆序、带条件或状态变更均应回退。"""
    assert decide(q, {"a": a, "b": b}) is None


@pytest.mark.parametrize(
    ("q", "other"),
    [
        ("Find the west branch manager.", "New west branch manager is now Alex."),
        ("Who is Evan's tutor?", "Evans' tutor is now Kim."),
        ("查询南校区教务主任。", "南校区教务主任助理最终确定为严老师。"),
        ("查询北校区教务主任。", "南校区教务主任最终确定为严老师。"),
    ],
)
def test_no_partial_key(q: str, other: str) -> None:
    """不得把主体的修饰词、姓名尾字或相邻字段抹去。"""
    assert decide(q, {"x": other}) is None


def test_final_requires_effective_date() -> None:
    """终态也必须先通过生效日期判断。"""
    q = "查询北馆值班员。"
    rows = {"a": "北馆值班员定为小夏。", "b": "2028年9月1日起北馆值班员最终定为小吴。"}
    assert decide(q, rows, day="2028-08-31") == ("a",)
    assert decide(q, rows, day="2028-09-01") == ("b",)
    assert decide(q, rows) is None
    assert decide(q, {"b": rows["b"]}, day="2028-08-31") == ()
