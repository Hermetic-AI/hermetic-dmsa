"""条件化局部更新写入路径的行为测试: 断言落库、局部覆盖与同事务一致性.

覆盖开发提示词 01 的必须用例: 两条偏好交换写入顺序、工作日改喝牛奶、
国内标准+北京四月例外、「可能改成」不得覆盖; 另含金额修订去重救援、
包含声明、助手转述、跨用户隔离、重复写入幂等、回滚与按 scope 清理.
"""

from __future__ import annotations

import pytest

from dmsa.memory.coding import (
    CodingMemory,
    CodingMemoryConflictError,
    SearchPolicy,
    SourceMessage,
)
from dmsa.memory.coding.scope_reconcile import OP_EXCEPT, OP_REPLACE
from dmsa.memory.coding.scope_store import clear_scope_tables, ensure_scope_tables
from dmsa.memory.kernel.scope_revision import revision_changes, visible_claims

CTX_WORK = (("day_class", "workday"),)
CTX_WEEKEND = (("day_class", "weekend"),)


def user(text: str) -> SourceMessage:
    """构造带固定时间戳的用户消息."""
    return SourceMessage("user", text, 1_700_000_000)


def values(claims) -> list[str]:
    """提取可见断言的值列表."""
    return [claim.value for claim in claims]


def test_preference_coexist_both_orders() -> None:
    """必须用例: 两条偏好无论先写哪条, 工作日咖啡与周末茶都能查到."""
    for order in (0, 1):
        mem = CodingMemory(":memory:")
        pair = [user("我喜欢在工作日喝咖啡。"), user("我喜欢在周末喝茶。")]
        if order:
            pair.reverse()
        mem.add("0", "test", "s", [pair[0]])
        mem.add("1", "test", "s", [pair[1]])
        claims = visible_claims(mem.store.db, "test", subject="我", relation="preference")
        assert sorted(values(claims)) == ["咖啡", "茶"]
        assert values(visible_claims(mem.store.db, "test", context=CTX_WORK)) == ["咖啡"]
        assert values(visible_claims(mem.store.db, "test", context=CTX_WEEKEND)) == ["茶"]


def test_workday_replacement_keeps_weekend() -> None:
    """必须用例: 工作日改喝牛奶后, 工作日是牛奶、周末仍是茶, 旧咖啡退场."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "test", "s", [user("我喜欢在周末喝茶。")])
    mem.add("2", "test", "s", [user("工作日改喝牛奶，不再喝咖啡，周末不变。")])
    db = mem.store.db
    assert values(visible_claims(db, "test", context=CTX_WORK)) == ["牛奶"]
    assert values(visible_claims(db, "test", context=CTX_WEEKEND)) == ["茶"]
    all_claims = visible_claims(db, "test", subject="我", relation="preference")
    assert "咖啡" not in values(all_claims)
    events = revision_changes(db, "test")
    assert [(e["op"], e["old"]["value"], e["new"]["value"]) for e in events] == [
        (OP_REPLACE, "咖啡", "牛奶")
    ]
    # 同源事实行同步撤销, 原文保留.
    row = db.execute(
        "SELECT s.state FROM temporal_facts f JOIN fact_status s "
        "ON s.user_id=f.user_id AND s.mid=f.mid AND s.body=f.body "
        "WHERE f.value='咖啡'"
    ).fetchone()
    assert row is not None
    assert row["state"] == "revoked"


def test_amount_revision_temporal_serial() -> None:
    """必须用例: 2025 年起国内改 600, 2024 仍 500, 海外不受影响."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内出差，住宿上限为500元。")])
    mem.add("1", "test", "s", [user("海外出差，住宿上限为900元。")])
    mem.add("2", "test", "s", [user("从2025年起，国内出差住宿上限改为600元。")])
    db = mem.store.db
    domestic = lambda day: values(  # noqa: E731
        visible_claims(db, "test", valid_at=day, relation="limit", context=(("region", "国内"),))
    )
    assert domestic("2025-06-01") == ["600元"]
    assert domestic("2024-06-01") == ["500元"]
    assert values(
        visible_claims(db, "test", relation="limit", context=(("region", "海外"),))
    ) == ["900元"]


def test_region_exception_needs_declared_containment() -> None:
    """必须用例: 声明北京属于国内后, 4月北京用例外, 异地与5月北京用一般标准."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add("1", "test", "s", [user("北京属于国内。")])
    mem.add("2", "test", "s", [user("国内标准500元，仅北京4月为650元。")])
    db = mem.store.db
    beijing_april = values(
        visible_claims(db, "test", context=(("city", "北京"), ("month", "04")))
    )
    assert "650元" in beijing_april
    restricted = {
        c.value: c.restricted_by
        for c in visible_claims(db, "test", relation="limit")
    }
    assert restricted["500元"], "旧标准应带例外残余标注"
    assert values(
        visible_claims(db, "test", context=(("city", "北京"), ("month", "05")))
    ) == ["500元"]
    assert values(
        visible_claims(db, "test", context=(("city", "上海"), ("month", "04")))
    ) == ["500元"]


def test_undeclared_containment_stays_coexist() -> None:
    """反例 (去掉显式条件): 没有归属声明时不做局部覆盖, 双方并存保留证据."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add("1", "test", "s", [user("国内标准500元，北京4月为650元。")])
    events = revision_changes(mem.store.db, "test")
    assert events == []
    claims = visible_claims(mem.store.db, "test", relation="limit")
    assert "650元" in values(claims)


def test_uncertain_never_overrides() -> None:
    """必须用例: 「可能改成650元」不覆盖已确认的 500 元."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add("1", "test", "s", [user("可能改成650元。")])
    events = revision_changes(mem.store.db, "test")
    assert events == []
    claims = {
        c.value: c.modality for c in visible_claims(mem.store.db, "test", relation="limit")
    }
    assert claims == {"500元": "assert", "650元": "uncertain"}


def test_correction_survives_similarity_dedup() -> None:
    """更正保护: 只差一个金额的修订消息不被相似去重丢弃."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内出差，住宿上限为500元。")])
    result = mem.add_guarded("1", "test", "s", [user("国内出差，住宿上限改为600元。")])
    assert result.decision.admitted
    claims = visible_claims(mem.store.db, "test", relation="limit", context=(("region", "国内"),))
    assert values(claims) == ["600元"]


def test_identical_rewrite_is_idempotent() -> None:
    """重复写入: 同内容换 request_id 重写不产生重复断言与覆盖事件."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    db = mem.store.db
    claims = visible_claims(db, "test", subject="我", relation="preference")
    assert len(claims) == 1
    assert revision_changes(db, "test") == []


def test_same_request_id_payload_conflict() -> None:
    """同 ID 异载荷: 沿用既有幂等预检, 冲突显式报错."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    with pytest.raises(CodingMemoryConflictError, match="payload conflict"):
        mem.add("0", "test", "s", [user("我喜欢在周末喝茶。")])


def test_assistant_restatement_cannot_override() -> None:
    """助手转述: 非用户角色的断言降级为不确定证据, 不能推翻用户陈述."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add(
        "1",
        "test",
        "s",
        [SourceMessage("assistant", "国内标准改为650元。", 1_700_000_100)],
    )
    db = mem.store.db
    assert revision_changes(db, "test") == []
    claims = {c.value: c.role for c in visible_claims(db, "test", relation="limit")}
    assert claims["650元"] == "assistant"
    assert claims["500元"] == "user"


def test_scope_isolation_same_subject() -> None:
    """跨用户同名: 同名主体在不同 scope 下互不影响."""
    mem = CodingMemory(":memory:")
    mem.add("0", "alice", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "bob", "s", [user("我喜欢在工作日喝茶。")])
    assert values(visible_claims(mem.store.db, "alice", context=CTX_WORK)) == ["咖啡"]
    assert values(visible_claims(mem.store.db, "bob", context=CTX_WORK)) == ["茶"]


def test_persistence_across_reopen(tmp_path) -> None:
    """持久化: 关闭后重开同一库文件, 断言与覆盖事件保持一致."""
    path = tmp_path / "scope.db"
    mem = CodingMemory(path)
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "test", "s", [user("工作日改喝牛奶，不再喝咖啡。")])
    mem.close()
    reopened = CodingMemory(path)
    claims = visible_claims(reopened.store.db, "test", context=CTX_WORK)
    assert values(claims) == ["牛奶"]
    assert len(revision_changes(reopened.store.db, "test")) == 1
    reopened.close()


def test_delete_scope_clears_claims(tmp_path) -> None:
    """按 scope 清理: 删除作用域后断言与事件清空, 其他 scope 不受影响."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "other", "s", [user("我喜欢在工作日喝茶。")])
    mem.delete_scope("test")
    assert visible_claims(mem.store.db, "test") == []
    assert values(visible_claims(mem.store.db, "other", context=CTX_WORK)) == ["茶"]


def test_exception_during_write_rolls_back(monkeypatch) -> None:
    """异常回滚: 覆盖决策抛错时整条写入回滚, 不留半份断言与状态."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    import dmsa.memory.coding.scope_store as store_module

    def boom(*args: object, **kwargs: object) -> list[dict[str, str]]:
        raise RuntimeError("decision failed")

    monkeypatch.setattr(store_module, "reconcile_claim", boom)
    with pytest.raises(RuntimeError):
        mem.store.add("1", "test", "s", [user("工作日改喝牛奶。")], [], [], None)
    db = mem.store.db
    # 失败写入的断言不落库, 之前已提交的断言不受影响, 也不产生覆盖事件.
    assert "牛奶" not in values(visible_claims(db, "test", relation="preference"))
    assert values(visible_claims(db, "test", context=CTX_WORK)) == ["咖啡"]
    assert db.execute("SELECT COUNT(*) FROM scope_overrides").fetchone()[0] == 0


def test_ensure_scope_tables_idempotent() -> None:
    """建表升级: 重复调用幂等; 清理后表仍存在."""
    mem = CodingMemory(":memory:")
    db = mem.store.db
    ensure_scope_tables(db)
    ensure_scope_tables(db)
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    clear_scope_tables(db, "test")
    assert db.execute("SELECT COUNT(*) FROM scope_claims").fetchone()[0] == 0
    ensure_scope_tables(db)


def test_old_library_backfills_guard_column() -> None:
    """旧库升级: 缺 guard 列的库在初始化时补齐, 原有数据保留."""
    import sqlite3

    from dmsa.memory.coding.schema import initialize

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE temporal_facts(user_id TEXT, mid TEXT, subject TEXT, relation TEXT, "
        "value TEXT, valid_from TEXT, valid_until TEXT, revision INTEGER, body TEXT, "
        "PRIMARY KEY(user_id, mid, body))"
    )
    db.execute(
        "INSERT INTO temporal_facts VALUES('u1','m1','alice','home','paris',"
        "'','',1,'Alice lives in Paris.')"
    )
    initialize(db)
    columns = {str(row[1]) for row in db.execute("PRAGMA table_info(temporal_facts)")}
    assert "guard" in columns
    row = db.execute("SELECT * FROM temporal_facts").fetchone()
    assert row["value"] == "paris"


def test_exam_week_exception_via_write_path() -> None:
    """开发样例: 考试周例外写入后, 平时与旧版本保持八点."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("图书馆每天晚上八点闭馆。")])
    mem.add("1", "test", "s", [user("图书馆在四月的考试周延到九点，平时照旧。")])
    db = mem.store.db
    exam = visible_claims(db, "test", context=(("month", "04"), ("exam_week", "1")))
    assert values(exam) == ["九点"]
    ordinary = visible_claims(db, "test", context=(("month", "05"),))
    assert values(ordinary) == ["晚上八点"]
    events = revision_changes(db, "test")
    assert events
    assert events[0]["op"] == OP_EXCEPT
    assert events[0]["old"]["value"] == "晚上八点"


def test_uncertain_message_keeps_general_admission_intact() -> None:
    """不确定消息仍然入库为通用语料, 不影响既有检索通道."""
    mem = CodingMemory(":memory:")
    result = mem.add_guarded("0", "test", "s", [user("可能改成650元。")], policy=SearchPolicy())
    assert result.decision.admitted
