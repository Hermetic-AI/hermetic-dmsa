"""在写事务内将每个验证事件绑定到补丁，保留可回放的有效期。"""

import hashlib
import json
import sqlite3

from dmsa.memory.adapters.text import index_fact
from dmsa.memory.adapters.verification import Verdict, verdicts
from dmsa.memory.coding.episode_store import insert_episode, record_derivation
from dmsa.memory.coding.episodes import from_verdict
from dmsa.memory.coding.extraction import ERROR_RE, NEGATED_PASS_RE, PASS_RE
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.coding.trust_store import ensure_stats


def _key(*parts: str | int) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _apply(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    rows: list[sqlite3.Row],
    messages: tuple[SourceMessage, ...],
    event: Verdict,
    created: int | None,
) -> None:
    patch, test = event.patch.span, event.span
    request, revision = rows[test.index]["request_id"], rows[test.index]["revision"]
    topic = rows[event.turn]["id"]
    key = _key(rows[patch.index]["id"], patch.start, patch.end)
    active = db.execute(
        "SELECT card FROM episode_versions WHERE user_id=? AND patch_key=? AND closed IS NULL",
        (scope, key),
    ).fetchone()
    if active:
        if not event.passed:
            db.execute(
                "UPDATE episode_versions SET closed=?,closed_at=? WHERE user_id=? AND card=?",
                (revision, created, scope, active[0]),
            )
            db.execute(
                "UPDATE chunks SET outcome='superseded' WHERE user_id=? AND id=?",
                (scope, active[0]),
            )
            db.execute(
                "INSERT OR IGNORE INTO evidence_fields SELECT ?,?,'invalidation',id,"
                "max(start,?),min(end,?) FROM chunks WHERE user_id=? AND message_id=? "
                "AND start<? AND end>?",
                (
                    scope,
                    active[0],
                    test.start,
                    test.end,
                    scope,
                    rows[test.index]["id"],
                    test.end,
                    test.start,
                ),
            )
        return
    if not event.passed:
        return
    card = from_verdict(messages, event)
    cid = _key(key, rows[test.index]["id"], test.start, test.end)
    insert_episode(db, scope, request, session, rows[test.index]["ordinal"], card, cid)
    # Only attach an explicitly invalidated predecessor, once, on the same topic and path.
    prior = db.execute(
        "SELECT v.card FROM episode_versions v WHERE v.user_id=? AND v.topic=? "
        "AND v.path=? AND v.closed IS NOT NULL AND NOT EXISTS(SELECT 1 "
        "FROM memory_lineage l WHERE l.user_id=v.user_id AND l.source_id=v.card "
        "AND l.relation='SUPERSEDED_BY') ORDER BY v.closed DESC,v.rowid DESC LIMIT 1",
        (scope, topic, card.patch_path),
    ).fetchone()
    if prior:
        db.execute(
            "INSERT INTO memory_lineage VALUES(?,?,?,'SUPERSEDED_BY',?)",
            (scope, prior[0], cid, created or 0),
        )
    db.execute(
        "INSERT INTO episode_versions VALUES(?,?,?,?,?,?,NULL,NULL)",
        (scope, cid, key, topic, card.patch_path, revision),
    )
    if created is not None:
        ensure_stats(db, scope, cid, revision=revision, created_at=created)
    sources: set[str] = set()
    for span in card.spans:
        for source, start, end in db.execute(
            "SELECT id,start,end FROM chunks WHERE user_id=? "
            "AND message_id=? AND start<? AND end>?",
            (scope, rows[span.index]["id"], span.end, span.start),
        ):
            db.execute(
                "INSERT OR IGNORE INTO evidence_fields VALUES(?,?,?,?,?,?)",
                (scope, cid, span.field, source, max(start, span.start), min(end, span.end)),
            )
            sources.add(source)
    record_derivation(db, scope, cid, tuple(sorted(sources)), created or 0)


def _rows(db: sqlite3.Connection, scope: str, session: str) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT m.*,r.revision FROM messages m JOIN requests r USING(user_id,request_id) "
        "WHERE m.user_id=? AND m.session_id=? ORDER BY r.revision,m.ordinal",
        (scope, session),
    ).fetchall()


def publish_episode(
    db: sqlite3.Connection, scope: str, request: str, session: str, created: int
) -> None:
    """仅发布本次写入中的验证事件，无关的补充消息不会复制已有卡。"""
    rows = _rows(db, scope, session)
    msgs = tuple(SourceMessage(r["role"], r["content"], r["timestamp"]) for r in rows)
    for event in verdicts(msgs):
        if rows[event.span.index]["request_id"] == request:
            _apply(db, scope, session, rows, msgs, event, created)


def migrate(db: sqlite3.Connection) -> None:
    """遍历有原文的会话，包含旧写入器没有生成任何卡的会话。"""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM metadata WHERE key='temporal_alias_v1'").fetchone():
            for row in db.execute(
                "SELECT m.user_id,m.id,r.revision,m.content,m.timestamp FROM "
                "messages m JOIN requests r USING(user_id,request_id) WHERE m.role='user'"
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
            for event in verdicts(msgs):
                row = rows[event.span.index]
                _apply(
                    db,
                    scope,
                    session,
                    rows,
                    msgs,
                    event,
                    created.get(row["request_id"], row["timestamp"]),
                )
        if sessions:
            db.execute(
                "UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='corpus_generation'"
            )
        db.executemany(
            "INSERT OR IGNORE INTO metadata VALUES(?,'1')",
            [("field_provenance_v2",), ("field_provenance_v3",), ("temporal_alias_v1",)],
        )
