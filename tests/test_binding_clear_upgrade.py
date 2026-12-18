"""旧版清除后重新升级，只清理有清除证据的孤立来源绑定。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import CodingMemoryError
from dmsa.memory.coding.temporal import AsOf


def write(mem: CodingMemory, user: str, city: str, rid: str = "r") -> int:
    """用相同请求号验证不同分区和不同时代的写入。"""
    return mem.add(rid, user, "s", [SourceMessage("user", f"Nira lives in {city}.")])


def legacy_clear(mem: CodingMemory, user: str) -> None:
    """模拟旧程序执行清除、却不认识新增绑定表的最终状态。"""
    db = mem.store.db
    rows = db.execute("SELECT * FROM source_bindings WHERE user_id=?", (user,)).fetchall()
    mem.delete_scope(user)
    with db:
        db.executemany("INSERT INTO source_bindings VALUES(?,?,?,?,?,?)", rows)


def bindings(db: sqlite3.Connection) -> list[tuple[object, ...]]:
    """按完整行比较，连同摘要和版本一起保护。"""
    return [tuple(row) for row in db.execute("SELECT * FROM source_bindings ORDER BY 1,2")]


def test_reuse_after_clear(tmp_path: Path) -> None:
    """旧分区可复用请求号，其他用户历史、绑定与代次不变。"""
    path = tmp_path / "db"
    with closing(CodingMemory(path)) as m:
        write(m, "b", "Lima")
        write(m, "b", "Paris", "next")
        keep = bindings(m.store.db)
        write(m, "a", "Nice")
        legacy_clear(m, "a")
    with closing(CodingMemory(path)) as m:
        assert write(m, "a", "Delft") == 3
        assert write(m, "a", "Delft") == 3
    with closing(CodingMemory(path)) as m:
        db = m.store.db
        assert [r for r in bindings(db) if r[0] == "b"] == keep
        assert dict(db.execute("SELECT user_id,epoch FROM scope_epochs")) == {"a": 3, "b": 2}
        q = "Where does Nira live?"
        assert not m.temporal.search(q, "a", 5, as_of=AsOf(revision=1)).hits
        assert [h.content.split()[-1] for h in m.search(q, "a", 5)] == ["Delft."]
        old = m.temporal.search(q, "b", 5, as_of=AsOf(revision=1))
        assert [h.content.split()[-1] for h in old.hits] == ["Lima."]


@pytest.mark.parametrize(
    "case",
    ["missing", "equal", "future", "malformed", "corpus", "live", "partial", "message", "chunk"],
)
def test_unproven_clear(tmp_path: Path, case: str) -> None:
    """缺少明确清除证据、局部损坏或已经重新写入的分区都不能删。"""
    path = tmp_path / "db"
    with closing(CodingMemory(path)) as m:
        write(m, "a", "Nice")
        db = m.store.db
        message = db.execute("SELECT * FROM messages").fetchone()
        chunk = db.execute("SELECT * FROM chunks").fetchone()
        legacy_clear(m, "a")
        if case == "live":
            write(m, "a", "Paris", "next")
        with db:
            if case == "missing":
                db.execute("DELETE FROM scope_epochs")
            elif case == "equal":
                db.execute("UPDATE scope_epochs SET epoch=1")
            elif case == "future":
                db.execute("UPDATE source_bindings SET revision=3")
            elif case == "malformed":
                db.execute("UPDATE scope_epochs SET epoch='unknown'")
            elif case == "corpus":
                db.execute("INSERT INTO corpus VALUES('a',2)")
            elif case == "partial":
                db.execute("INSERT INTO requests VALUES('a','r','s','hash',1)")
            elif case == "message":
                db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)", message)
            elif case == "chunk":
                marks = ",".join("?" for _ in chunk)
                db.execute(f"INSERT INTO chunks VALUES({marks})", chunk)
        before = bindings(db)
    with closing(CodingMemory(path)) as m:
        assert bindings(m.store.db) == before


def test_cleanup_rollback(tmp_path: Path) -> None:
    """在第二次删除前注入失败，确认整批回滚，解除后再次开库可修复。"""
    path = tmp_path / "db"
    with closing(CodingMemory(path)) as m:
        for user in ("a", "b"):
            write(m, user, "Nice")
            legacy_clear(m, user)
        before = bindings(m.store.db)
        m.store.db.execute(
            "CREATE TRIGGER stop_cleanup BEFORE DELETE ON source_bindings "
            "WHEN (SELECT count(*) FROM source_bindings)=1 "
            "BEGIN SELECT RAISE(FAIL,'stop cleanup'); END"
        )
        m.store.db.commit()
    with pytest.raises(CodingMemoryError, match="initialize"), closing(CodingMemory(path)):
        pass
    with closing(sqlite3.connect(path)) as db:
        assert bindings(db) == before
        assert dict(db.execute("SELECT user_id,epoch FROM scope_epochs")) == {"a": 2, "b": 2}
        db.execute("DROP TRIGGER stop_cleanup")
    with closing(CodingMemory(path)) as m:
        assert not bindings(m.store.db)
        assert write(m, "a", "Delft") == 3
