"""旧写入器历史数据的一次性迁移: 补建事实索引、订正结局并重放验证事件.

从 :mod:`dmsa.memory.kernel.provenance` 拆出（该文件超过 300 行的硬规范上限）.
迁移幂等: 以 ``metadata`` 里的标记键判断是否已执行, 重复打开旧库不会重复
补建或重放。
"""

from __future__ import annotations

import sqlite3

from dmsa.memory.adapters.text import index_fact
from dmsa.memory.adapters.verification import verdicts
from dmsa.memory.coding.extraction import ERROR_RE, NEGATED_PASS_RE, PASS_RE
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.kernel.provenance import _rows, apply_events


def migrate(db: sqlite3.Connection) -> None:
    """遍历有原文的会话，包含旧写入器没有生成任何卡的会话。"""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM metadata WHERE key='temporal_alias_v1'").fetchone():
            for row in db.execute(
                "SELECT m.user_id,m.id,r.revision,m.content,m.timestamp FROM "
                "messages m JOIN requests r USING(user_id,request_id) WHERE m.role='user' "
                "ORDER BY r.revision, m.ordinal"
            ):
                index_fact(db, row[0], row[1], row[2], SourceMessage("user", row[3], row[4]))
            db.execute("INSERT INTO metadata VALUES('temporal_alias_v1','1')")
        if db.execute("SELECT 1 FROM metadata WHERE key='field_provenance_v3'").fetchone():
            return
        db.execute(
            "UPDATE chunks SET outcome='legacy_unverified' WHERE role='episode' "
            "AND id NOT IN(SELECT card FROM episode_versions)"
        )
        for cid, body in db.execute(
            "SELECT id,text FROM chunks WHERE role<>'episode' AND outcome='reported_success'"
        ):
            if not PASS_RE.search(body) or NEGATED_PASS_RE.search(body):
                db.execute(
                    "UPDATE chunks SET outcome=? WHERE id=?",
                    ("observed_failure" if ERROR_RE.search(body) else "unknown", cid),
                )
        sessions = db.execute("SELECT DISTINCT user_id,session_id FROM messages").fetchall()
        for scope, session in sessions:
            rows = _rows(db, scope, session)
            msgs = tuple(SourceMessage(r["role"], r["content"], r["timestamp"]) for r in rows)
            created = dict(
                db.execute(
                    "SELECT c.request_id,MIN(s.created_at) FROM chunks c JOIN "
                    "memory_stats s ON s.chunk_id=c.id AND s.user_id=c.user_id "
                    "WHERE c.user_id=? AND c.session_id=? AND c.role<>'episode' "
                    "GROUP BY c.request_id",
                    (scope, session),
                )
            )
            apply_events(
                db,
                scope,
                session,
                rows,
                msgs,
                verdicts(msgs),
                created_for=lambda row, per_request=created: per_request.get(
                    row["request_id"], row["timestamp"]
                ),
            )
        if sessions:
            db.execute(
                "UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='corpus_generation'"
            )
        db.executemany(
            "INSERT OR IGNORE INTO metadata VALUES(?,'1')",
            [("field_provenance_v2",), ("field_provenance_v3",), ("temporal_alias_v1",)],
        )
