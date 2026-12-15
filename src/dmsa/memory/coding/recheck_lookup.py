"""库内复查的只读 SQLite 适配器: 一次批量取证, 过滤全部在 SQL 层完成.

映射关系:

- ``scope`` 复用项目的用户与仓库隔离键(``scope_key``), 查询始终带 ``user_id=?``,
  不做「先把别的用户取回来再过滤」;
- ``known_rev`` 走 :func:`as_of_filter`, 只看到不晚于该写入版本的证据, 历史查询
  不会读到之后才出现的更正;
- ``valid_at`` 只作用于 ``temporal_facts`` 的有效日期区间, 因为切片没有事实
  有效日; 左闭右开与原文字符区间口径一致;
- 失效状态由 :func:`fact_state_at` 按版本回放判定, 已撤销或 stale 的条目仍返回
  但带 ``revoked`` 标记, 由 :func:`merge_evidence` 决定是否进入交付。

本模块只读, 不写回、不重建索引、不调用公开 Search; 失败包装成
:class:`CodingMemoryError` 交给 ``lookup_once`` 记成「已使用但无新增」。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence

from dmsa.memory.adapters.fact_events import INACTIVE_STATES, fact_state_at
from dmsa.memory.adapters.fact_supersede import active_filter
from dmsa.memory.adapters.text import valid_date
from dmsa.memory.coding.models import (
    CodingMemoryError,
    CodingMemoryValidationError,
    SearchHit,
    require_identifier,
)
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.kernel.recheck import (
    MAX_LOOKUP_TERMS,
    RecheckCandidate,
    RecheckRow,
    RecheckTarget,
)
from dmsa.memory.kernel.recheck_text import like_pattern


class SqliteRecheckLookup:
    """在给定 scope 上执行一次有界只读取证的适配器.

    实例可复用, 但每次 ``__call__`` 只针对 ``plan_recheck`` 给出的一批目标
    读取一次; 条数由 ``limit`` 与 ``max_rows`` 双重收敛。
    """

    def __init__(self, store: CodingStore, scope: str, *, max_rows: int = 32) -> None:
        """绑定存储与已派生的 scope; 拒绝空 scope 与越界上限."""
        require_identifier(scope, "scope")
        if type(max_rows) is not int or not 1 <= max_rows <= 200:
            raise CodingMemoryValidationError("max_rows must be in [1, 200]")
        self.store = store
        self.scope = scope
        self.max_rows = max_rows

    def __call__(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int = 8,
        known_rev: int | None = None,
        valid_at: str | None = None,
    ) -> tuple[RecheckRow, ...]:
        """按目标读取同 scope 的来源; 所有约束在 SQL 层生效."""
        if type(limit) is not int or limit < 1:
            raise CodingMemoryValidationError("limit must be a positive integer")
        if known_rev is not None and (
            isinstance(known_rev, bool) or type(known_rev) is not int or known_rev < 0
        ):
            raise CodingMemoryValidationError("known_rev must be a nonnegative integer")
        day = valid_date(valid_at) if valid_at else ""
        as_of = AsOf(revision=known_rev) if known_rev is not None else None
        cap = min(limit, self.max_rows)
        rows: list[RecheckRow] = []
        seen: set[tuple[str, int]] = set()
        with self.store.lock:
            try:
                for target in targets:
                    for raw in self._raw_rows(target, cap, as_of, known_rev, day):
                        row = self._to_row(raw, target, known_rev)
                        marker = (row.source_id, row.revision)
                        if marker in seen:
                            continue
                        seen.add(marker)
                        rows.append(row)
                        if len(rows) >= self.max_rows:
                            return tuple(rows)
            except sqlite3.Error as exc:
                raise CodingMemoryError("recheck lookup failed") from exc
        return tuple(rows)

    def _raw_rows(
        self,
        target: RecheckTarget,
        limit: int,
        as_of: AsOf | None,
        known_rev: int | None,
        day: str,
    ) -> list[sqlite3.Row]:
        """一个目标的读取: 有事实键时先读事实表, 再按检索词读切片."""
        rows: list[sqlite3.Row] = []
        if target.kind == "clause" and target.subject and target.relation:
            rows.extend(self._fact_rows(target, limit, known_rev, day))
        rows.extend(self._text_rows(target, limit, as_of))
        return rows[:limit]

    def _fact_rows(
        self, target: RecheckTarget, limit: int, known_rev: int | None, day: str
    ) -> list[sqlite3.Row]:
        """按 subject/relation 读取同键事实, 版本与有效日都进 WHERE."""
        clause, params = active_filter("t", known_rev)
        where = ["t.user_id=?", "t.subject=?", "t.relation=?"]
        values: list[object] = [self.scope, target.subject, target.relation]
        if known_rev is not None:
            where.append("t.revision<=?")
            values.append(known_rev)
        if day:
            where.extend(["t.valid_from<=?", "(t.valid_until='' OR t.valid_until>?)"])
            values.extend([day, day])
        sql = (
            "SELECT t.mid AS id,t.mid AS message_id,t.body AS text,t.revision,t.valid_from,"
            "t.valid_until,0 AS start,0 AS end,'' AS outcome FROM temporal_facts t WHERE "
            + " AND ".join(where)
            + clause
            + " ORDER BY t.revision DESC,t.mid LIMIT ?"
        )
        return list(self.store.db.execute(sql, (*values, *params, limit)).fetchall())

    def _text_rows(
        self, target: RecheckTarget, limit: int, as_of: AsOf | None
    ) -> list[sqlite3.Row]:
        """按检索词在 scope 内读取切片; 词数受 ``MAX_LOOKUP_TERMS`` 限制."""
        needles = tuple(dict.fromkeys(target.terms))[:MAX_LOOKUP_TERMS]
        if not needles and target.key:
            needles = (target.key,)
        if not needles:
            return []
        clause, params = as_of_filter("c", as_of)
        where = " AND ".join(
            "(c.text LIKE ? ESCAPE '\\' OR c.paths LIKE ? ESCAPE '\\' "
            "OR c.symbols LIKE ? ESCAPE '\\')"
            for _ in needles
        )
        values: list[object] = [self.scope]
        for term in needles:
            values.extend((like_pattern(term),) * 3)
        sql = (
            "SELECT c.id,c.message_id,c.text,c.start,c.end,c.outcome,r.revision,"
            "'' AS valid_from,'' AS valid_until FROM chunks c JOIN requests r ON "
            "r.user_id=c.user_id AND r.request_id=c.request_id WHERE c.user_id=? AND "
            + where
            + clause
            + " ORDER BY r.revision DESC,c.id LIMIT ?"
        )
        return list(self.store.db.execute(sql, (*values, *params, limit)).fetchall())

    def _to_row(self, raw: sqlite3.Row, target: RecheckTarget, known_rev: int | None) -> RecheckRow:
        """把 SQL 行转成复查来源, 失效状态按版本回放判定."""
        state = fact_state_at(
            self.store.db,
            self.scope,
            str(raw["message_id"]),
            str(raw["text"]),
            known_rev,
        )
        return RecheckRow(
            source_id=str(raw["id"]),
            text=str(raw["text"]),
            revision=int(raw["revision"]),
            kind=target.kind,
            key=target.key,
            valid_from=str(raw["valid_from"] or ""),
            valid_until=str(raw["valid_until"] or ""),
            superseded=str(raw["outcome"] or "") == "superseded",
            revoked=state in INACTIVE_STATES,
            message_id=str(raw["message_id"] or ""),
            start=int(raw["start"] or 0),
            end=int(raw["end"] or 0),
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
