"""实验库显式安装的双字倒排。纯 SQL 触发器兼容未加载实验代码的写入连接。"""

import re
import sqlite3
from collections.abc import Iterable

from dmsa.errors import ConfigError
from dmsa.memory.coding.tokenize import _CJK_RANGES

_PATTERN = f"[{_CJK_RANGES}][{_CJK_RANGES}]"
_INSERT = f"""
INSERT OR IGNORE INTO trial_pairs(scope,term,cid)
WITH RECURSIVE offsets(n) AS (
    SELECT 1 UNION ALL SELECT n+1 FROM offsets WHERE n+1<length(new.text)
)
SELECT new.user_id,substr(new.text,n,2),new.id FROM offsets
WHERE substr(new.text,n,2) GLOB '{_PATTERN}';
"""
_DELETE = "DELETE FROM trial_pairs WHERE scope=old.user_id AND cid=old.id;"


def install(db: sqlite3.Connection) -> None:
    """在独立实验库上持写锁回填，原子发布就绪标记。"""
    if db.in_transaction:
        raise ConfigError("双字回填需要独立写事务")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS trial_pairs(scope TEXT,term TEXT,cid TEXT,"
            "PRIMARY KEY(scope,term,cid)) WITHOUT ROWID"
        )
        db.execute("CREATE INDEX IF NOT EXISTS trial_pair_delete ON trial_pairs(scope,cid)")
        db.execute("CREATE TABLE IF NOT EXISTS trial_pair_state(version INTEGER PRIMARY KEY)")
        db.execute("DELETE FROM trial_pair_state")
        db.execute("DELETE FROM trial_pairs")
        for name, action, body in (
            ("ai", "INSERT", _INSERT),
            ("ad", "DELETE", _DELETE),
            ("au", "UPDATE OF text,user_id,id", _DELETE + _INSERT),
        ):
            db.execute(f"DROP TRIGGER IF EXISTS trial_pair_{name}")
            db.execute(
                f"CREATE TRIGGER trial_pair_{name} AFTER {action} ON chunks BEGIN {body} END"
            )

        pattern = re.compile(f"(?=({_PATTERN}))")
        for scope, cid, text in db.execute("SELECT user_id,id,text FROM chunks"):
            db.executemany(
                "INSERT INTO trial_pairs VALUES(?,?,?)",
                ((scope, term, cid) for term in set(pattern.findall(text))),
            )
        db.execute("INSERT INTO trial_pair_state VALUES(1)")


def postings(
    db: sqlite3.Connection, scope: str, keys: Iterable[str]
) -> dict[str, list[str]] | None:
    """未安装、回填不完整或维护触发器缺失时交给旧路径。"""
    count = db.execute("""SELECT count(*) FROM sqlite_master WHERE
        (type='table' AND name IN ('trial_pairs','trial_pair_state')) OR
        (type='trigger' AND name IN ('trial_pair_ai','trial_pair_ad','trial_pair_au'))
        """).fetchone()[0]
    if count != 5 or not db.execute("SELECT 1 FROM trial_pair_state WHERE version=1").fetchone():
        return None
    result = {}
    for term in keys:
        rows = [
            r[0]
            for r in db.execute(
                "SELECT cid FROM trial_pairs WHERE scope=? AND term=? ORDER BY cid", (scope, term)
            )
        ]
        if rows:
            result[term] = rows
    return result
