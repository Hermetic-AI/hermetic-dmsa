"""P2 只在有来源的单字段明确替换时收窄查询视图。"""

import pytest

from benchmarks.comparison.field_search import select_hits
from dmsa.console.comparison.store import Json
from dmsa.memory import SearchHit


def run(
    query: str = "当前节点",
    old: str = "甲项目节点为上海",
    new: str = "甲项目节点改为北京",
    day: str | None = None,
    subject: str = "甲项目",
    multi: bool = False,
    state: str = "bound",
    enabled: bool = True,
) -> tuple[list[str], Json]:
    # 交付次序与事件顺序相反，防止误用排名决定新旧。
    hits = [SearchHit("new", new, 1), SearchHit("old", old, 0)]

    def item(pos: int, quote: str, value: str, who: str) -> Json:
        return {
            "origin": pos,
            "fields": [
                {
                    "name": "节点",
                    "kind": "enum",
                    "state": state,
                    "subject": who,
                    "value": value,
                    "quote": quote,
                }
            ],
        }

    log: Json = {"messages": [item(1, old, "上海", subject), item(2, new, "北京", subject)]}
    if multi:
        log["messages"][0]["fields"] *= 2
    chosen = select_hits(query, hits, {"new": 2, "old": 1}, log, day, 5, None, revision=enabled)
    return [h.id for h in chosen], log


def test_current_and_history() -> None:
    ids, log = run()
    assert ids == ["new"]
    assert log["revisions"] == [
        {"field": "节点", "old": 1, "new": 2, "hidden": 1, "reason": "replaced"}
    ]
    assert len(run("原先节点")[0]) == 2
    assert len(run("2025-01-01 的节点")[0]) == 2
    assert len(run(enabled=False)[0]) == 2
    assert len(run(multi=True)[0]) == 2
    assert len(run(state="unknown")[0]) == 2


@pytest.mark.parametrize(
    "new",
    [
        "乙项目节点改为北京",
        "甲项目节点新增北京",
        "甲项目节点建议改为北京",
        "甲项目节点是否改为北京？",
        "甲项目节点临时改为北京",
        "甲项目节点没有改为北京",
        "甲项目测试环境节点改为北京",
        "甲项目节点改为广州",
        "甲项目节点改为北京也可用上海",
    ],
)
def test_no_implicit_overwrite(new: str) -> None:
    assert len(run(new=new)[0]) == 2


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2026-03-31", ["old"]),
        ("2026-04-01", ["new"]),
        ("2026-04-30", ["new"]),
        ("2026-05-01", ["old"]),
        (None, ["new", "old"]),
        ("invalid", ["new", "old"]),
    ],
)
def test_window(day: str | None, expected: list[str]) -> None:
    change = "甲项目节点2026-04-01至2026-04-30临时改为北京"
    assert run(new=change, day=day)[0] == expected
    assert run("2026-05-01 的节点", new=change, day=day)[0] == ["old"]


def test_implicit_subject_needs_original_and_change() -> None:
    assert run(old="原定上海", new="节点变更为北京", subject="节点")[0] == ["new"]
    assert len(run(old="上海", new="节点变更为北京", subject="节点")[0]) == 2
    assert len(run(old="项目A原定上海", new="项目B节点改为北京", subject="节点")[0]) == 2
