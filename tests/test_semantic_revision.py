"""P3 回退、来源边界及 P6 数据隔离测试。"""

from collections import Counter
from unittest.mock import Mock

import pytest

from benchmarks.comparison.field_search import select_hits
from benchmarks.comparison.semantic_revision import INTENTS, semantic_view
from benchmarks.p6 import control, run
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError
from dmsa.memory import SearchHit


def decision() -> Json:
    return {
        "intent": "replace",
        "condition": "改去",
        "items": [
            {"state": "superseded", "quote": "集合在滨江"},
            {"state": "keep", "quote": "改去西湖"},
        ],
    }


def test_order_and_evidence() -> None:
    log: Json = {}
    mock = Mock(return_value=decision())
    assert semantic_view("集合地点", {9: "改去西湖", 3: "集合在滨江"}, None, log, mock) == {3}
    assert log["semantic_revision"]["origins"] == [3, 9]
    assert log["semantic_revision"]["condition"] == "改去"
    assert mock.call_args.args[1]["properties"]["items"]["minItems"] == 2


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("condition", "模型编造"),
        ("intent", "delete"),
        ("items", []),
        ("items", [{"state": "keep", "quote": "改去西湖"}] * 2),
        (
            "items",
            [{"state": "outside", "quote": "滨江"}, {"state": "unconfirmed", "quote": "西湖"}],
        ),
        ("items", None),
        ("intent", "unknown"),
    ],
)
def test_reject(field: str, bad: object) -> None:
    log: Json = {}
    assert not semantic_view(
        "地点",
        {3: "集合在滨江", 9: "改去西湖"},
        None,
        log,
        Mock(return_value={**decision(), field: bad}),
    )
    assert log["semantic_revision"]["status"] == ("error" if bad is None else "invalid")


def test_failure_and_ambiguity() -> None:
    log: Json = {}
    assert not semantic_view(
        "地点", {1: "集合在滨江", 2: "改去西湖"}, None, log, Mock(side_effect=ConsoleError("bad"))
    )
    assert log["semantic_revision"]["status"] == "error"
    assert not semantic_view("地点", {1: "集合在滨江"}, None, log)
    assert log["semantic_revision"]["status"] == "skipped"
    hits = [SearchHit("x", "集合在滨江", 1), SearchHit("y", "改去西湖", 0)]
    assert select_hits("地点", hits, {"x": 1, "y": 1}, log, None, 2, None, semantic=True) == hits
    assert log["semantic_revision"]["status"] == "ambiguous_source"


def test_adapter_view(monkeypatch: pytest.MonkeyPatch) -> None:
    hits = [SearchHit("x", "集合在滨江", 1), SearchHit("y", "改去西湖", 0)]
    infer = Mock(return_value={3})
    monkeypatch.setattr("benchmarks.comparison.field_search.semantic_view", infer)
    assert select_hits("地点", hits, {"x": 3, "y": 9}, {}, None, 2, None, semantic=True) == hits[1:]
    assert infer.call_args.args[1] == {3: "集合在滨江", 9: "改去西湖"}


def test_dataset_contract() -> None:
    data = run.cases()
    assert len(data) == len({x["id"] for x in data}) == len({x["query"] for x in data}) == 60
    assert len({x["domain"] for x in data}) == 11
    assert set(Counter(x["intent"] for x in data)) == set(INTENTS) - {"unknown"}
    assert len({tuple(x["texts"].values()) for x in data}) == 60
    for x in data:
        assert set(x["keep"]) <= x["texts"].keys()
        assert all(m[0]["value"] in m[0]["quote"] for m in x["fields"].values())
    assert run.normalize("Y、X。") == run.normalize("x,y")
    assert run.normalize("X") != run.normalize("X,Y")


def test_no_gold_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    x = run.cases()[0]

    def fake(query: str, texts: dict[int, str], day: str | None, log: Json) -> set[int]:
        log["semantic_revision"] = {"status": "ok"}
        return set()

    f = Mock(side_effect=fake)
    a = Mock(return_value="短答")
    monkeypatch.setattr(run, "semantic_view", f)
    monkeypatch.setattr(run, "answer", a)
    run.evaluate({**x, "intent": "secret", "gold": "sentinel"})
    assert f.call_args.args[:3] == (x["query"], x["texts"], None)
    a.assert_called_once_with(x["query"], list(x["texts"].values()))


def test_full_control(monkeypatch: pytest.MonkeyPatch) -> None:
    x = run.cases()[0]
    generate = Mock(return_value=x["gold"])
    monkeypatch.setattr(control, "answer", generate)
    row: Json = {"P2": {"keep": [1]}, "P3": {"keep": [1, 2], "prediction": "unknown"}}
    assert control.control(x, row)["reused"] == "P3"
    generate.assert_not_called()
    row["P3"]["keep"] = [2]
    result = control.control(x, row)
    assert result["correct"]
    assert result["noise"]
    assert not result["exact"]
    generate.assert_called_once()
