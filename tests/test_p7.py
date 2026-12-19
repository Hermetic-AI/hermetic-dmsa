"""检验增量提取、作用域隔离、成员回放和评分。"""

import json

import pytest

from benchmarks.comparison.business_view import bind, view
from benchmarks.comparison.incremental import append, ingest
from benchmarks.p7.run import score
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def event(i: int, value: str, op: str = "join", team: str = "甲", role: str = "成员") -> Json:
    """造一条已核对来源的事件。"""
    return {
        "id": i,
        "object": team,
        "field": role,
        "op": op,
        "value": value,
        "when": [],
        "valid": True,
    }


def test_history() -> None:
    batches = []

    def extract(prompt: str, schema: Json) -> Json:
        data = json.loads(prompt[prompt.index("{") :])
        batch = data["新记录"]
        batches.append(list(batch))
        return {"events": [event(int(i), v) for i, v in batch.items()]}

    texts = {i: f"内容{i}" for i in range(1, 32)}
    assert [e["id"] for e in ingest(texts, extract)] == list(texts)
    assert [len(b) for b in batches] == [6, 6, 6, 6, 6, 1]


def test_invalid() -> None:
    def infer(prompt: str, schema: Json) -> Json:
        return {"events": [event(2, "幻觉")]}

    old = [event(1, "张")]
    with pytest.raises(ConsoleError):
        append(old, {1: "张"}, infer)
    result = append(old, {2: "李", 3: "吴"}, infer)
    assert len(old) == 1
    assert [e["valid"] for e in result] == [True, False, False]
    assert view({1: "张", 2: "李", 3: "吴"}, result, {"mode": "single", "sources": [1]}, True)[
        "keep"
    ] == [1, 2, 3]


def test_split() -> None:
    def fail(prompt: str, schema: Json) -> Json:
        raise ConsoleError("截断")

    events = ingest({1: "a", 2: "b"}, fail)
    assert [e["valid"] for e in events] == [False, False]
    assert bind("?", {1: "a", 2: "b"}, events, fail)["mode"] == "unknown"


def test_bad_source() -> None:
    assert (
        bind("?", {1: "a"}, [], lambda p, s: {"mode": "single", "sources": [2]})["mode"]
        == "unknown"
    )
    with pytest.raises(ConsoleError):
        view({1: "a"}, [], {}, False)


def select(
    events: list[Json], ids: list[int], mode: str = "members", objects: bool = True
) -> list[int]:
    texts = {e["id"]: e["value"] for e in events}
    result: list[int] = view(texts, events, {"sources": ids, "mode": mode}, objects)["keep"]
    return result


def test_transfer() -> None:
    events = [
        event(1, "张"),
        event(2, "吴"),
        event(3, "唐", team="乙"),
        event(4, "张", "leave"),
        event(4, "张", team="乙"),
    ]
    assert select(events, [1, 2, 4]) == [2]
    assert select(events, [3, 4]) == [3, 4]
    assert select(events, [1, 2, 4], objects=False) == [1, 2, 4]
    assert select(events, [1, 4], "history") == [1, 4]


def test_role_and_rejoin() -> None:
    events = [
        event(1, "A"),
        event(2, "B"),
        event(3, "A", "leave", role="批准"),
        event(4, "B", "leave"),
        event(5, "B"),
    ]
    assert select(events, [1, 2, 4, 5]) == [1, 5]
    assert select(events, [3], "history") == [3]
    assert select(events, [1, 2, 3, 4, 5]) == [1, 2, 3, 4, 5]


def test_scope() -> None:
    events = [event(1, "A"), event(2, "B"), event(3, "A", "leave")]
    events[-1]["when"] = ["明年"]
    assert select(events, [1, 2, 3]) == [1, 2, 3]
    events[-1]["when"] = []
    assert select(events, [1, 2]) == [1, 2]
    assert select(events, [1, 2, 3]) == [2]
    assert select(events, [1], "unknown") == [1, 2, 3]


def test_single() -> None:
    events = [event(1, "6", "set"), event(2, "7", "set"), event(3, "9", "pending")]
    assert select(events, [1, 2, 3], "single") == [2]
    events[1]["object"] = "乙"
    assert select(events, [1, 2, 3], "single") == [1, 2]
    result = score([1, 2], "B,A", {"keep": [1, 3], "gold": "a、b"})
    assert result["correct"]
    assert result["lost"]
    assert not result["exact"]
