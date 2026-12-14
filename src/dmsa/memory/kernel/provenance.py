"""在写事务内将每个验证事件绑定到补丁，保留可回放的有效期。"""

import hashlib
import json
import sqlite3
from dataclasses import replace
from typing import Any

from dmsa.memory.adapters.verification import Verdict, _scope_related, verdicts
from dmsa.memory.coding.conditional_branch import event_conditions
from dmsa.memory.coding.episode_store import insert_episode, record_derivation
from dmsa.memory.coding.episodes import FAILED_ATTEMPT_OUTCOME, from_verdict
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.coding.trust_store import ensure_stats
from dmsa.memory.kernel.observation_lifecycle import cond_key


def _key(*parts: str | int) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _attach_extra_validation(
    db: sqlite3.Connection,
    scope: str,
    card_id: str,
    rows: list[sqlite3.Row],
    event: Verdict,
) -> None:
    """把同一补丁的第 n 条具名验证并入已开卡（方案 §4.1 的多对多关系）.

    同一 (patch_key, cond) 的开卡已存在时, 后续通过的具名验证不再静默丢弃,
    而是作为新的 ``validation`` 证据区间挂到该卡上. 附加验证必须与补丁正文
    词元相关（「对应改动」）: 无关用例（如同文件里的 ttl 用例之于租户补丁）
    不能为了覆盖率挂到补丁上, 留待确认. 同一验证行不重复挂.
    """
    test = event.span
    line_text = str(rows[test.index]["content"])[test.start : test.end].strip()
    if not _scope_related(line_text, event.patch.body, ""):
        return
    for row in db.execute(
        "SELECT e.start, e.end, c.start AS cstart, c.text FROM evidence_fields e "
        "JOIN chunks c ON c.user_id=e.user_id AND c.id=e.chunk "
        "WHERE e.user_id=? AND e.card=? AND e.field='validation'",
        (scope, card_id),
    ).fetchall():
        attached = str(row["text"])[
            int(row["start"]) - int(row["cstart"]) : int(row["end"]) - int(row["cstart"])
        ]
        if attached.strip() == line_text:
            return
    db.execute(
        "INSERT OR IGNORE INTO evidence_fields SELECT ?,?,'validation',id,"
        "max(start,?),min(end,?) FROM chunks WHERE user_id=? AND message_id=? "
        "AND start<? AND end>?",
        (
            scope,
            card_id,
            test.start,
            test.end,
            scope,
            rows[test.index]["id"],
            test.end,
            test.start,
        ),
    )


def _apply(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    rows: list[sqlite3.Row],
    messages: tuple[SourceMessage, ...],
    event: Verdict,
    created: int | None,
    *,
    suppress_failed_card: bool = False,
) -> None:
    patch, test = event.patch.span, event.span
    request, revision = rows[test.index]["request_id"], rows[test.index]["revision"]
    topic = rows[event.turn]["id"]
    key = _key(rows[patch.index]["id"], patch.start, patch.end)
    # 同条件互斥才冲突: 失败判定只失效同条件的有效版本, 不同条件并存为分支.
    ckey = cond_key(event_conditions(messages[event.span.index].content))
    active = db.execute(
        "SELECT card FROM episode_versions WHERE user_id=? AND patch_key=? "
        "AND cond=? AND closed IS NULL",
        (scope, key, ckey),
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
        # 同一补丁 + 同一条件的第二条具名验证: 并入开卡的多对多证据, 不再丢弃.
        _attach_extra_validation(db, scope, active[0], rows, event)
        return
    if not event.passed:
        if not active and not suppress_failed_card:
            # 全失败会话: 保留有出处的失败尝试卡, 不再因缺少成功修复而丢失排错经验
            # (方案 §4.1). 卡不登记 episode_versions, 永不进入已验证修法列表.
            _record_failed_attempt(db, scope, session, rows, messages, event, created)
        return
    card = from_verdict(messages, event)
    cid = _key(key, rows[test.index]["id"], test.start, test.end)
    insert_episode(db, scope, request, session, rows[test.index]["ordinal"], card, cid)
    # Only attach an explicitly invalidated predecessor, once, on the same topic, path, conditions.
    prior = db.execute(
        "SELECT v.card FROM episode_versions v WHERE v.user_id=? AND v.topic=? "
        "AND v.path=? AND v.cond=? AND v.closed IS NOT NULL AND NOT EXISTS(SELECT 1 "
        "FROM memory_lineage l WHERE l.user_id=v.user_id AND l.source_id=v.card "
        "AND l.relation='SUPERSEDED_BY') ORDER BY v.closed DESC,v.rowid DESC LIMIT 1",
        (scope, topic, card.patch_path, ckey),
    ).fetchone()
    if prior:
        db.execute(
            "INSERT INTO memory_lineage VALUES(?,?,?,'SUPERSEDED_BY',?)",
            (scope, prior[0], cid, created or 0),
        )
    db.execute(
        "INSERT INTO episode_versions(user_id,card,patch_key,topic,path,opened,cond) "
        "VALUES(?,?,?,?,?,?,?)",
        (scope, cid, key, topic, card.patch_path, revision, ckey),
    )
    if created is not None:
        ensure_stats(db, scope, cid, revision=revision, created_at=created)
    _attach_card_evidence(db, scope, cid, rows, card, created)


def _attach_card_evidence(
    db: sqlite3.Connection,
    scope: str,
    cid: str,
    rows: list[sqlite3.Row],
    card: Any,
    created: int | None,
) -> None:
    """把卡的来源区间登记成字段级证据并记派生边."""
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


def _record_failed_attempt(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    rows: list[sqlite3.Row],
    messages: tuple[SourceMessage, ...],
    event: Verdict,
    created: int | None,
) -> None:
    """全部尝试失败时保留有出处的失败尝试卡（方案 §4.1）.

    outcome 是 ``failed_attempt`` 而非 ``reported_success``: 永不进入已验证
    修法列表, 不登记 ``episode_versions``（不参与取代/失效传播）, 仅可检索
    用于提醒复核。同一失败尝试幂等。
    """
    patch, test = event.patch.span, event.span
    key = _key(rows[patch.index]["id"], patch.start, patch.end)
    cid = _key(key, rows[test.index]["id"], test.start, test.end)
    if db.execute("SELECT 1 FROM chunks WHERE user_id=? AND id=?", (scope, cid)).fetchone():
        return
    card = replace(from_verdict(messages, event), outcome=FAILED_ATTEMPT_OUTCOME)
    insert_episode(
        db,
        scope,
        str(rows[test.index]["request_id"]),
        session,
        int(rows[test.index]["ordinal"]),
        card,
        cid,
    )
    if created is not None:
        revision = int(rows[test.index]["revision"])
        ensure_stats(db, scope, cid, revision=revision, created_at=created)
    _attach_card_evidence(db, scope, cid, rows, card, created)


def _rows(db: sqlite3.Connection, scope: str, session: str) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT m.*,r.revision FROM messages m JOIN requests r USING(user_id,request_id) "
        "WHERE m.user_id=? AND m.session_id=? ORDER BY r.revision,m.ordinal",
        (scope, session),
    ).fetchall()


def apply_events(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    rows: list[sqlite3.Row],
    msgs: tuple[SourceMessage, ...],
    events: Any,
    *,
    created_for: Any,
    only_request: str | None = None,
) -> None:
    """按会话序应用验证事件; 失败尝试卡只在「全部尝试失败」时记.

    会话内该补丁存在任一通过事件时不记失败尝试卡（§4.1 的触发条件是全部
    尝试失败）, 会话内最终成功的排错过程由失败尝试计数与成功卡承载。
    """
    materialized = list(events)
    passed = {event.patch.path for event in materialized if event.passed}
    for event in materialized:
        row = rows[event.span.index]
        if only_request is not None and row["request_id"] != only_request:
            continue
        _apply(
            db,
            scope,
            session,
            rows,
            msgs,
            event,
            created_for(row),
            suppress_failed_card=event.patch.path in passed,
        )


def publish_episode(
    db: sqlite3.Connection, scope: str, request: str, session: str, created: int
) -> None:
    """仅发布本次写入中的验证事件，无关的补充消息不会复制已有卡。"""
    rows = _rows(db, scope, session)
    msgs = tuple(SourceMessage(r["role"], r["content"], r["timestamp"]) for r in rows)
    apply_events(
        db,
        scope,
        session,
        rows,
        msgs,
        verdicts(msgs),
        created_for=lambda _row: created,
        only_request=request,
    )
