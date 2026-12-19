"""使用未出现在 P6 中的字段和事件验证领域编译及覆盖图。"""

from unittest.mock import Mock

import pytest

from benchmarks.comparison.domain_extract import extract_events
from benchmarks.comparison.domain_program import compile_term, domain_view, infer
from benchmarks.comparison.field_search import select_hits
from benchmarks.p6 import domain_replay
from dmsa.console.comparison.store import Json
from dmsa.memory import SearchHit


@pytest.mark.parametrize(
    ("key", "rule", "actual", "result"),
    [
        ("构建版本", ">=3.9", "3.10", True),
        ("构建版本", "<v3.9", "v3.10", False),
        ("浓度", "不超过3.5ppm", "3.5ppm", True),
        ("距离", "低于500m", "2km", None),
        ("等级", "蓝、红", "绿", False),
        ("档案编号", "003", "3", False),
        ("出库期", "2024-02-01至2024-02-29", "2024-02-29", True),
        ("发布期", "2025-02-01至2025-02-29", "2025-02-22", None),
        ("电压", ">=3V", "", None),
    ],
)
def test_term(key: str, rule: str, actual: str, result: bool | None) -> None:
    assert compile_term(key, rule, actual, actual, None).match is result


def test_provenance() -> None:
    event = {
        "slot": "车次",
        "op": "set",
        "value": "R5",
        "conditions": [{"key": "座位", "rule": "商务座", "actual": "二等座"}],
    }
    bundle = extract_events(
        "二等座", {1: "R5 商务座", 2: "R6"}, Mock(return_value={"events": [event, event]})
    )
    assert [e["valid"] for e in bundle["events"]] == [True, False]
    assert infer("物料编码", "007") == ("identifier", "")
    assert (
        extract_events("", {1: "x", 2: "y"}, Mock(return_value={"events": []}))["status"]
        == "invalid"
    )


def project(
    events: list[tuple[str, str, list[tuple[str, str, str]]]],
    query: str = "当前",
    layered: bool = True,
) -> tuple[set[int], Json]:
    texts = {}
    items = []
    for i, (op, value, terms) in enumerate(events, 1):
        texts[i] = (
            {"proposal": "提议", "remove": "撤回"}.get(op, "")
            + value
            + " "
            + " ".join(t[1] for t in terms)
        )
        items.append(
            {
                "origin": i,
                "op": op,
                "value": value,
                "slot": "光谱仪.波段",
                "valid": True,
                "conditions": [{"key": k, "rule": v, "actual": a} for k, v, a in terms],
            }
        )
    log: Json = {}
    hidden = domain_view(
        query, texts, None, {"status": "invalid"}, {"events": items, "status": "ok"}, log, layered
    )
    return set(texts) - hidden, log


def test_nested_scope() -> None:
    a = ("材料", "玻璃", "玻璃")
    b = ("厚度", ">=3mm", "4mm")
    events = [("set", "紫", []), ("set", "蓝", [a]), ("set", "红", [a, b])]
    keep, log = project(events, "玻璃4mm")
    assert keep == {3}
    assert [e["depth"] for e in log["layers"]["edges"]] == [1, 2]
    assert project(events, "历史记录")[0] == {1, 2, 3}
    assert project(events, "玻璃4mm", False)[0] == {1, 2, 3}


def test_date_stack() -> None:
    a = ("窗口", "2026-01-01至2026-12-31", "")
    b = ("窗口", "2026-03-01至2026-03-31", "")
    events = [("set", "紫", []), ("set", "蓝", [a]), ("set", "红", [b])]
    assert project(events, "2026-03-31")[0] == {3}
    assert project(events, "2026-04-01")[0] == {2}
    assert project(events, "2027-01-01")[0] == {1}
    assert project(events)[0] == {1, 2, 3}


def test_remove_restore_conflict() -> None:
    assert project([("add", "甲", []), ("add", "乙", []), ("remove", "甲", []), ("add", "丙", [])])[
        0
    ] == {2, 4}
    assert project([("set", "甲", []), ("set", "乙", []), ("restore", "甲", [])])[0] == {3}
    assert project([("set", "甲", []), ("restore", "乙", [])])[0] == {1, 2}
    assert project([("set", "甲", []), ("proposal", "乙", [])])[0] == {1}
    assert project([("set", "甲", []), ("remove", "甲", [])])[0] == {2}
    assert project(
        [
            ("set", "甲", []),
            ("set", "乙", [("量", ">5m", "12m")]),
            ("set", "丙", [("量", ">10m", "12m")]),
        ]
    )[0] == {3}
    keep, log = project(
        [("set", "甲", [("规格", "圆", "圆")]), ("set", "乙", [("颜色", "绿", "绿")])]
    )
    assert keep == {1, 2}
    assert log["layers"]["conflicts"]


@pytest.mark.parametrize(("mode", "want"), [("domain", ["x", "y"]), ("layers", ["y"])])
def test_adapter(monkeypatch: pytest.MonkeyPatch, mode: str, want: list[str]) -> None:
    hits = [SearchHit("x", "默认甲", 1), SearchHit("y", "切换乙", 0)]

    def semantic(query: str, texts: dict[int, str], day: str | None, log: Json) -> set[int]:
        log["semantic_revision"] = {"status": "invalid"}
        return set()

    events = [
        {"op": "set", "slot": "设备.路径", "value": v, "origin": i, "conditions": [], "valid": True}
        for i, v in [(1, "甲"), (2, "乙")]
    ]
    monkeypatch.setattr("benchmarks.comparison.field_search.semantic_view", semantic)
    monkeypatch.setattr(
        "benchmarks.comparison.field_search.extract_events",
        Mock(return_value={"status": "ok", "events": events}),
    )
    log: Json = {}
    result = select_hits("当前", hits, {"x": 1, "y": 2}, log, None, 5, None, refinement=mode)
    assert [h.id for h in result] == want
    assert "registry" in log


def test_unknown_and_collision() -> None:
    assert project([("set", "红", [("压力", ">5kPa", "3Pa")]), ("set", "蓝", [])])[0] == {1, 2}
    keep, log = project([("set", "20ms", []), ("set", "30s", [])])
    assert keep == {1, 2}
    assert log["layers"]["conflicts"]
    assert project([("set", "甲", []), ("set", "乙", [("组别", "甲、乙", "丙")])])[0] == {1}
    assert project([("set", "甲", []), ("restore", "丙", [])])[0] == {1, 2}


def test_replay_blind_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    case: Json = {"query": "举例", "texts": {1: "从前", 2: "现在"}, "keep": [2], "gold": "参考"}
    source: Json = {
        g: {"keep": [1, 2], "prediction": "旧答案"} for g in ("all", *domain_replay.BASE)
    }
    source["audit"] = {"status": "invalid"}
    select = Mock(return_value={1})
    answer = Mock(return_value="新答案")
    monkeypatch.setattr(domain_replay, "domain_view", select)
    monkeypatch.setattr(domain_replay, "answer", answer)
    row = domain_replay.replay(case, source, {})
    assert row["P3.5"]["reused"] == "P3.4"
    assert "P3.5" not in source
    answer.assert_called_once_with("举例", ["现在"])
    assert select.call_count == 2
    for call in select.call_args_list:
        assert "参考" not in str(call)
        assert "旧答案" not in str(call)


def test_inferred_membership_and_scalar() -> None:
    events: list[tuple[str, str, list[tuple[str, str, str]]]] = [
        ("set", "绿", []),
        ("set", "紫", []),
        ("remove", "绿", []),
        ("add", "红", []),
    ]
    assert project(events)[0] == {2, 4}
    events[2] = ("remove", "紫", [])
    assert project(events)[0] == {1, 4}
    assert project(events[:2])[0] == {2}


@pytest.mark.parametrize("bad", ["deny", "remove", "proposal"])
def test_action_requires_grounded_intent(bad: str) -> None:
    log: Json = {}
    event = {"origin": 2, "op": bad, "slot": "等级", "value": "优", "valid": True, "conditions": []}
    bundle = {"status": "ok", "events": [{**event, "op": "set", "origin": 1, "value": "中"}, event]}
    assert not domain_view("等级", {1: "中", 2: "确认采用优"}, None, {}, bundle, log, True)
    assert log["unverified_actions"] == [2]
