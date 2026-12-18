"""只读补查仅返回可追溯的切片，事实表提供定位键和状态。"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Mapping, Sequence

from dmsa.memory.coding.models import (
    CodingMemoryError,
    CodingMemoryValidationError,
    SearchHit,
    require_identifier,
)
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.kernel.recheck import (
    MAX_LOOKUP_TERMS,
    RecheckCandidate,
    RecheckRow,
    RecheckTarget,
)
from dmsa.memory.kernel.recheck_text import like_pattern
from dmsa.memory.kernel.recheck_types import MAX_TARGETS, ReadMeter
from dmsa.memory.kernel.support_state import SupportContext


class RecheckTimeout(CodingMemoryError):
    """请求的共享截止时间已过。"""


def _predicate(target: RecheckTarget, args: list[object]) -> str:
    """编号和条款只在授权切片内匹配，事实索引只负责定位原件。"""
    if target.kind == "clause" and target.subject and target.relation:
        args.extend((target.subject, target.relation))
        return "(f.subject=? AND f.relation=?)"
    if (
        target.kind != "clause"
        and target.terms in ((), (target.key,))
        and re.fullmatch(r"[A-Za-z]{1,3}-?\d{1,4}", target.key)
    ):
        # GLOB 的编号由白名单约束。两侧补空格，让起止位置和中文标点也能通过。
        args.append(f"*[^A-Z0-9_]{target.key.upper()}[^A-Z0-9_]*")
        return "(' ' || upper(c.text) || ' ') GLOB ?"
    terms = tuple(dict.fromkeys(target.terms or (target.key,)))[:MAX_LOOKUP_TERMS]
    for term in terms:
        args.append(like_pattern(term))
    return "(" + " AND ".join("c.text LIKE ? ESCAPE '\\'" for _ in terms) + ")"


def first_pass_rows(
    db: sqlite3.Connection, scope: str, ordered: Sequence[str], ctx: SupportContext
) -> sqlite3.Cursor:
    """同一快照下装配已召回的切片，按事实逐句核对有效期和撤销账本。"""
    return db.execute(
        """
        SELECT c.id,c.text,r.revision,f.subject,f.relation,f.body,
               (f.valid_from>? OR (f.valid_until<>'' AND f.valid_until<=?)
                OR f.revision>?) AS expired,
               (SELECT CASE WHEN e.actor_kind='system' AND e.state='revoked'
                            THEN 'replaced' ELSE e.state END FROM fact_status_events e
                WHERE e.user_id=c.user_id AND e.mid=c.message_id
                AND e.body=coalesce(f.body,c.text) AND e.decided_revision<=?
                ORDER BY e.event_seq DESC LIMIT 1) AS state
        FROM chunks c JOIN requests r ON r.user_id=c.user_id AND r.request_id=c.request_id
        LEFT JOIN temporal_facts f ON f.user_id=c.user_id AND f.mid=c.message_id
            AND instr(c.text,f.body)>0
        WHERE c.user_id=? AND c.id IN (SELECT value FROM json_each(?)) AND r.revision<=?
            AND c.outcome NOT IN ('superseded','legacy_unverified')
        """,
        (ctx.day, ctx.day, ctx.rev, ctx.rev, scope, json.dumps(list(ordered)), ctx.rev),
    )


class SqliteRecheckLookup:
    """一次请求一条 SELECT。多个目标共享去重、行数和截止时间。"""

    def __init__(
        self,
        store: CodingStore,
        scope: str,
        *,
        max_rows: int = 32,
        allowed_ids: frozenset[str] | None = None,
        epoch: int | None = None,
        seen_ids: Sequence[str] = (),
    ) -> None:
        """绑定授权范围与快照。"""
        require_identifier(scope, "scope")
        if type(max_rows) is not int or not 1 <= max_rows <= 200:
            raise CodingMemoryValidationError("max_rows must be in [1, 200]")
        self.store = store
        self.scope = scope
        self.max_rows = max_rows
        self.allowed_ids = allowed_ids
        self.epoch = epoch
        self.seen_ids = tuple(seen_ids)

    def __call__(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int = 8,
        known_rev: int | None = None,
        valid_at: str | None = None,
    ) -> tuple[RecheckRow, ...]:
        """兼容未传计量器的调用。"""
        return self.read_batch(
            targets,
            limit=limit,
            known_rev=known_rev,
            valid_at=valid_at,
            meter=ReadMeter(time.perf_counter() + 0.1),
        )

    def _statement(
        self,
        context: SupportContext,
        targets: Sequence[RecheckTarget],
        cap: int,
    ) -> tuple[str, list[object]]:
        """先按快照和权限过滤，再取同一原件的首个匹配目标，最后统一 LIMIT。"""
        args: list[object] = []
        cases = " ".join(f"WHEN {_predicate(t, args)} THEN {i}" for i, t in enumerate(targets))
        args.extend((context.rev, self.scope, context.rev))
        filters = ""
        if self.epoch is not None:
            filters += " AND (SELECT epoch FROM scope_epochs WHERE user_id=c.user_id)=?"
            args.append(self.epoch)
        if self.allowed_ids is not None:
            filters += " AND c.id IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(sorted(self.allowed_ids)))
        if self.seen_ids:
            filters += " AND c.id NOT IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(self.seen_ids))
        # 事实行与切片可仅相差标点。按原事实正文回放，不能因走切片分支绕过有效期。
        day = context.day
        args.extend((day, day, context.rev, cap))
        sql = f"""
            WITH matched AS (
              SELECT c.id,c.message_id,c.text,c.start,c.end,c.outcome,r.revision,
                     f.valid_from,f.valid_until,f.subject,f.relation,
                     CASE {cases} END AS priority,
                     (SELECT e.state FROM fact_status_events e
                      WHERE e.user_id=c.user_id AND e.mid=c.message_id
                      AND e.body=coalesce(f.body,c.text) AND e.decided_revision<=?
                      ORDER BY e.event_seq DESC LIMIT 1) AS state
              FROM chunks c JOIN requests r ON r.user_id=c.user_id AND r.request_id=c.request_id
              LEFT JOIN temporal_facts f ON f.user_id=c.user_id AND f.mid=c.message_id
                    AND instr(c.text,f.body)>0
              WHERE c.user_id=? AND r.revision<=? {filters}
                AND NOT EXISTS (SELECT 1 FROM temporal_facts x
                    WHERE x.user_id=c.user_id AND x.mid=c.message_id AND instr(c.text,x.body)>0
                    AND (x.valid_from>? OR (x.valid_until<>'' AND x.valid_until<=?)
                         OR x.revision>?))
            ), ranked AS (
              SELECT *,row_number() OVER (PARTITION BY id ORDER BY priority,subject,relation) n,
                     max(state IN ('revoked','stale')) OVER (PARTITION BY id) inactive
              FROM matched WHERE priority IS NOT NULL
            )
            SELECT * FROM ranked WHERE n=1 ORDER BY priority,revision DESC,id LIMIT ?
        """
        return sql, args

    def read_batch(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int,
        known_rev: int | None,
        valid_at: str | None,
        meter: ReadMeter,
    ) -> tuple[RecheckRow, ...]:
        """计量包含失败的语句与去重前实际取出的行；超时整批放弃。"""
        if type(limit) is not int or limit < 1:
            raise CodingMemoryValidationError("limit must be a positive integer")
        if known_rev is not None and (type(known_rev) is not int or known_rev < 0):
            raise CodingMemoryValidationError("known_rev must be a nonnegative integer")
        context = SupportContext(self.scope, valid_at, known_rev)
        batch = tuple(dict.fromkeys(targets))[:MAX_TARGETS]
        if not batch or self.allowed_ids == frozenset() or meter.sql:
            return ()
        sql, args = self._statement(context, batch, min(limit, self.max_rows))
        db = self.store.db
        rows = []

        def expired() -> bool:
            return time.perf_counter() >= meter.deadline

        if not self.store.lock.acquire(timeout=max(0.0, meter.deadline - time.perf_counter())):
            raise RecheckTimeout("recheck lock deadline")
        try:
            if expired():
                raise RecheckTimeout("recheck deadline")
            try:
                db.set_progress_handler(expired, 500)
                meter.sql += 1
                for raw in db.execute(sql, args):
                    meter.returned += 1
                    if expired():
                        raise RecheckTimeout("recheck deadline")
                    target = batch[raw["priority"]]
                    rows.append(self._to_row(raw, target))
            except sqlite3.Error as exc:
                if expired():
                    raise RecheckTimeout("recheck deadline") from exc
                raise CodingMemoryError("recheck lookup failed") from exc
            finally:
                db.set_progress_handler(None, 0)
        finally:
            self.store.lock.release()
        if expired():
            raise RecheckTimeout("recheck deadline")
        return tuple(rows)

    @staticmethod
    def _to_row(raw: sqlite3.Row, target: RecheckTarget) -> RecheckRow:
        return RecheckRow(
            source_id=raw["id"],
            message_id=raw["message_id"],
            text=raw["text"],
            revision=raw["revision"],
            kind=target.kind,
            key=target.key,
            clause=f"{raw['subject']}|{raw['relation']}" if raw["subject"] else "",
            valid_from=raw["valid_from"] or "",
            valid_until=raw["valid_until"] or "",
            start=raw["start"],
            end=raw["end"],
            revoked=bool(raw["inactive"]),
            superseded=raw["outcome"] in ("superseded", "legacy_unverified"),
        )


def candidates_from_hits(
    store: CodingStore,
    scope: str,
    hits: Sequence[SearchHit],
    *,
    clauses: Mapping[str, str] | None = None,
) -> tuple[RecheckCandidate, ...]:
    """把首轮命中转成复查候选, 附带写入版本与可选条款键.

    版本用于「同范围冲突能否靠版本排出先后」的判断; ``clauses`` 由 05 在完成
    状态核验后给出(``subject|relation``), 本函数不推断事实语义。
    """
    require_identifier(scope, "scope")
    ids = tuple(dict.fromkeys(hit.id for hit in hits))
    revisions: dict[str, int] = {}
    if ids:
        placeholders = ",".join("?" for _ in ids)
        with store.lock:
            rows = store.db.execute(
                "SELECT c.id,r.revision FROM chunks c JOIN requests r ON r.user_id=c.user_id "
                f"AND r.request_id=c.request_id WHERE c.user_id=? AND c.id IN ({placeholders})",
                (scope, *ids),
            ).fetchall()
        revisions = {str(row["id"]): int(row["revision"]) for row in rows}
    mapping = dict(clauses or {})
    return tuple(
        RecheckCandidate(
            source_id=hit.id,
            text=hit.content,
            score=hit.score,
            revision=revisions.get(hit.id, 0),
            clause=mapping.get(hit.id, ""),
        )
        for hit in hits
    )
