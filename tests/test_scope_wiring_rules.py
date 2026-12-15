"""条件化更新开关接线的规则层: 01 的规则如何随有效日、版本与连接状态变化.

与 ``tests/test_scope_wiring.py`` 共用同一份中文语料; 这里验证闸门加的例外说明、
``claim_rules`` 对有效日与已知版本的反映, 以及只读连接、被锁的库、01 的读取接口
不在时的降级。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.support_gate import gate_chunks
from dmsa.memory.kernel.support_nodes import ClaimRules
from dmsa.memory.kernel.support_revision import claim_rules, query_context
from tests.support_state_support import add
from tests.test_scope_wiring import (
    ANY_REV,
    COFFEE,
    DAY,
    EXCEPTION,
    LIMIT,
    MILK,
    RULE,
    TEA,
    WEEKDAY,
    WEEKEND,
    chunk_of,
    drinks,
    mid_of,
    served_at,
)


def test_exception_note_is_added_to_the_source_header(tmp_path: Path) -> None:
    """边界: 闸门对带例外残余的现行断言只在来源头一侧加说明, 切片照常交付."""
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1, scope_revision=1))
    add(mem, "rule", RULE)
    add(mem, "except", EXCEPTION)
    gate = gate_chunks(
        mem.store.db, "u", [chunk_of(mem, "rule")], claims=True, query=LIMIT, valid_at="2026-04-10"
    )

    assert (gate.dropped, gate.rewrites) == (frozenset(), {})
    assert list(gate.notes.values()) == ["[exception]\n"]
    mem.close()


def test_claim_rules_reflect_day_and_known_revision(tmp_path: Path) -> None:
    """边界: 更正之前的版本上咖啡尚未被取代; 规则只认 01 登记过的断言."""
    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)
    db = mem.store.db
    coffee = (mid_of(mem, "coffee"), COFFEE.rstrip("。"))
    milk_node = f"fact\x1fu\x1f{mid_of(mem, 'milk')}\x1f{MILK.rstrip('。')}"

    before = claim_rules(db, "u", DAY, 2, ())
    after = claim_rules(db, "u", DAY, 3, query_context(WEEKEND))

    assert before.hidden_of(*coffee) is None
    assert after.hidden_of(*coffee) == ("superseded", (milk_node,))
    assert after.is_conditional(mid_of(mem, "tea"), TEA)
    assert not after.knows(mid_of(mem, "tea"), "没有登记过的句子")
    mem.close()


def test_read_only_connection_reads_the_rules_without_writing(tmp_path: Path) -> None:
    """异常路径: 只读连接上读取规则不报错 (表已在时不替 01 建表), 结果与可写连接一致."""
    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)
    expected = claim_rules(mem.store.db, "u", DAY, ANY_REV, ())
    path = mem.store.db.execute("PRAGMA database_list").fetchone()[2]
    mem.close()
    read_only = sqlite3.connect(f"file:{Path(str(path)).as_posix()}?mode=ro", uri=True)
    read_only.row_factory = sqlite3.Row

    assert claim_rules(read_only, "u", DAY, ANY_REV, ()) == expected
    read_only.close()


def test_locked_database_softens_to_no_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """异常路径: 连接被锁时退回空规则并照常检索; 其他数据库故障照常上抛."""
    import dmsa.memory.kernel.scope_revision as module

    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)

    def locked(*_: Any, **__: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(module, "visible_claims", locked)
    assert claim_rules(mem.store.db, "u", DAY, ANY_REV, ()) == ClaimRules()
    assert served_at(mem, WEEKDAY) == [MILK]

    def broken(*_: Any, **__: Any) -> None:
        raise sqlite3.OperationalError("no such table: scope_overrides")

    monkeypatch.setattr(module, "visible_claims", broken)
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        claim_rules(mem.store.db, "u", DAY, ANY_REV, ())
    mem.close()


def test_missing_claim_reader_is_tolerated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """异常路径: 01 的读取接口不在时返回空规则, 检索照常进行."""
    import dmsa.memory.kernel.scope_revision as module

    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)
    for name in ("visible_claims", "revision_changes"):
        monkeypatch.delattr(module, name)

    assert claim_rules(mem.store.db, "u", DAY, ANY_REV, ()) == ClaimRules()
    assert served_at(mem, WEEKDAY) == [MILK]
    mem.close()
