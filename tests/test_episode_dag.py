"""`[episode]` 卡作为 PMD 式 DAG 节点的视图回归."""

from __future__ import annotations

import pytest

from dmsa.errors import LineageNotFoundError
from dmsa.memory import CodingMemory, CodingMemoryValidationError, SourceMessage
from dmsa.memory.coding.episode_dag import MAX_HOPS
from dmsa.memory.coding.episode_store import (
    REL_DERIVED_FROM,
    REL_SUPERSEDED_BY,
    record_derivation,
)
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME
from dmsa.memory.coding.temporal import AsOf

_FIX = (
    "修复：\n```python path=tests/test_cache.py\ndef test_load():\n"
    "    assert load_cache()\n```\n验证：pytest tests/test_cache.py::test_load -q: 1 passed"
)


def _turn(fix: str = _FIX) -> list[SourceMessage]:
    return [
        SourceMessage("user", "tests/test_cache.py 的 test_load 失败，需要修复缓存。"),
        SourceMessage("assistant", fix),
    ]


def _cards(mem: CodingMemory) -> list[dict]:
    return [row for row in mem.store.rows("u") if row["role"] == "episode"]


def _card_id(mem: CodingMemory, outcome: str | None = None) -> str:
    matches = [row for row in _cards(mem) if outcome is None or row["outcome"] == outcome]
    return str(matches[0]["id"])


def test_dag_view_centers_episode_card_and_source_chunk(tmp_path) -> None:
    """经验卡的 parents 是派生来源切片, 来源切片的 children 是该卡."""
    mem = CodingMemory(tmp_path / "dag.db")
    mem.add("r1", "u", "s", _turn())
    card = _card_id(mem)
    view = mem.dag_view("u", card)
    assert view.node == card
    assert view.parents
    assert view.children == ()
    assert any(
        edge == (card, REL_DERIVED_FROM, parent) for parent in view.parents for edge in view.edges
    )
    source_view = mem.dag_view("u", view.parents[0])
    assert card in source_view.children
    mem.close()


def test_dag_view_versions_follow_supersession_chain(tmp_path) -> None:
    """取代链构成 versioning: 旧→新排列, 跳数上限可收敛."""
    mem = CodingMemory(tmp_path / "dag.db")
    mem.add("r1", "u", "s", _turn())
    old = _card_id(mem)
    mem.add(
        "r2",
        "u",
        "s",
        [
            SourceMessage("tool", "tests/test_cache.py::test_load FAILED"),
            SourceMessage("assistant", _FIX.replace("assert load_cache()", "assert load_cache(1)")),
        ],
    )
    cards = _cards(mem)
    superseded = [row for row in cards if row["outcome"] == SUPERSEDED_OUTCOME]
    assert [str(row["id"]) for row in superseded] == [old]
    new = str(next(row["id"] for row in cards if row["id"] != old))
    assert mem.dag_view("u", old).versions == (new,)
    assert mem.dag_view("u", new).versions == (old,)
    assert (old, REL_SUPERSEDED_BY, new) in mem.dag_view("u", new).edges
    mem.close()


def test_dag_view_siblings_share_derivation_source(tmp_path) -> None:
    """同一来源切片派生出的两个卡互为 siblings."""
    mem = CodingMemory(tmp_path / "dag.db")
    mem.add("r1", "u", "s", _turn())
    first = _card_id(mem)
    source = mem.dag_view("u", first).parents[0]
    mem.add("r2", "u", "s2", _turn(_FIX.replace("assert load_cache()", "assert load_cache(2)")))
    second = next(str(row["id"]) for row in _cards(mem) if str(row["id"]) != first)
    record_derivation(mem.store.db, "u", second, (source,), 1)
    assert second in mem.dag_view("u", first).siblings
    assert first in mem.dag_view("u", second).siblings
    mem.close()


def test_dag_view_rejects_unknown_node_and_bad_hops(tmp_path) -> None:
    """空节点/未知节点抛 LineageNotFoundError, 超界 hops 抛校验错误."""
    mem = CodingMemory(tmp_path / "dag.db")
    mem.add("r1", "u", "s", _turn())
    with pytest.raises(LineageNotFoundError):
        mem.dag_view("u", "")
    with pytest.raises(LineageNotFoundError):
        mem.dag_view("u", "no-such-node")
    for hops in (0, MAX_HOPS + 1):
        with pytest.raises(CodingMemoryValidationError):
            mem.dag_view("u", _card_id(mem), hops=hops)
    mem.close()


def test_dag_view_as_of_hides_later_versions(tmp_path) -> None:
    """时间旅行不回溯: 早期坐标下后继版本不进视图."""
    mem = CodingMemory(tmp_path / "dag.db")
    mem.add("r1", "u", "s", _turn())
    old = _card_id(mem)
    mem.add(
        "r2",
        "u",
        "s",
        [
            SourceMessage("tool", "tests/test_cache.py::test_load FAILED"),
            SourceMessage("assistant", _FIX.replace("assert load_cache()", "assert load_cache(3)")),
        ],
    )
    assert mem.dag_view("u", old, as_of=AsOf(revision=1)).versions == ()
    assert mem.dag_view("u", old).versions != ()
    mem.close()
