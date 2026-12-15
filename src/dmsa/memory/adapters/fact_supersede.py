"""事实层的同键有效性替换: 新状态撤销旧状态, 原文保留并支持 re-promote.

参照 TEPA（2608.07429）与 ``docs/note/innovation-and-backlog-summary-1205.md`` E2:
同键新证据与活跃先例冲突时**撤销**旧先例, 而不是 append-only 并列或查询时
last-write-wins——在完全反转场景下后两者都低于无记忆基线. 这里把替换扩展到
``temporal_facts`` 事实层:

- 键 = ``(subject, relation)``; 只有无界状态断言（``valid_until`` 为空）参与撤销,
  有界时间窗是覆盖层, 不撤销长期事实;
- 冲突 = 同键、不同 value; 新断言不带起始日期时撤销全部冲突旧断言（含未来计划态,
  有意简化）, 带起始日期时只撤销不早于它的旧断言, 时间串行的计划迁移由查询期
  有效期排序处理;
- 撤销不删原文, 只写 ``fact_status`` 状态行, :func:`fact_history` 供审计,
  :func:`repromote` 是后悔/纠错通道;
- 撤销与 re-promote 沿 ``fact_support`` 支持边传播到派生事实(stale/重算/uncertain),
  stale 派生事实由查询剔除, 见 :mod:`dmsa.memory.adapters.fact_support`;
- 撤销决定带 revision, 只对决定序号之后的查询生效, 时序回看不受影响: 每次决定
  同时追加到 ``fact_status_events`` 只追加事件表, 历史查询回放不晚于指定版本的
  最后一个事件, re-promote 等后续纠错不会改写过去的回看结果
  (见 :mod:`dmsa.memory.adapters.fact_events`).

同 revision 的并列矛盾仍然都保留（沿用「并列矛盾保留出处」语义）.
"""

from __future__ import annotations

import sqlite3
from typing import Any, cast

from dmsa.memory.adapters.fact_events import (
    ACTOR_EXPLICIT as ACTOR_EXPLICIT,
)
from dmsa.memory.adapters.fact_events import active_filter_at, ensure_event_table
from dmsa.memory.adapters.fact_support import (
    STATE_ACTIVE as STATE_ACTIVE,
)
from dmsa.memory.adapters.fact_support import (
    STATE_REVOKED as STATE_REVOKED,
)
from dmsa.memory.adapters.fact_support import (
    STATE_STALE,
    propagate,
    set_state,
)
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.schema import FACT_STATUS_SCHEMA
from dmsa.memory.kernel.scope_guards import guard_conflicts, guard_from_json


def ensure_status_table(db: sqlite3.Connection) -> None:
    """确保同键撤销状态表与事件表存在; 旧库在首次读写时补齐, 不覆盖既有状态."""
    db.executescript(FACT_STATUS_SCHEMA)
    ensure_event_table(db)


def active_filter(alias: str, revision: int | None) -> tuple[str, tuple[object, ...]]:
    """返回排除已撤销与 stale 派生事实的 SQL 片段.

    按版本回看: 选择不晚于指定版本的最后一个状态事件决定有效性, 之后发生的
    纠错(re-promote / 新撤销)不改变过去的回看结果; 没有事件的事实视为活跃.
    """
    return active_filter_at(alias, revision, inactive_states=(STATE_REVOKED, STATE_STALE))


def _fact_row(
    db: sqlite3.Connection, scope: str, mid: str, body: str
) -> sqlite3.Row | None:
    row = db.execute(
        "SELECT subject, relation, value, revision FROM temporal_facts "
        "WHERE user_id=? AND mid=? AND body=?",
        (scope, mid, body),
    ).fetchone()
    return cast("sqlite3.Row | None", row)


def reconcile_on_insert(
    db: sqlite3.Connection,
    scope: str,
    *,
    mid: str,
    body: str,
    revision: int,
    subject: str,
    relation: str,
    value: str,
    valid_from: str,
    guard: str = "",
) -> int:
    """一条无界新状态入库后归位同键: 撤销冲突旧状态, 或被更新状态撤销自己.

    冲突判定（两条都是无界断言、value 不同、写入序号严格先后、适用范围
    相交）:

    - 适用范围不相交（如同一条键下的工作日与周末偏好）→ 并存, 不互相撤销;
      只有范围可证相斥时才跳过, 范围未知仍按相交处理（保守）;
    - 新断言不带起始日期 → 按「最新表述」撤销全部冲突旧断言（含未来计划态,
      这是有意简化: 未来计划只在新断言自带更晚起始日期时保留）;
    - 新断言带起始日期 → 只撤销不早于它的旧断言; 旧断言起始更早的是时间串行
      （计划迁移）, 交由查询期的有效期排序处理, 不撤销.

    双向判定让终态与写入顺序无关（旧库回填的行序不保证）: 最新的有效断言
    最终保持活跃, 其余冲突断言进撤销历史. 同 revision 的并列矛盾保留出处,
    不互相撤销. 返回本次被撤销的条数.
    """
    ensure_status_table(db)
    count = 0
    older = db.execute(
        "SELECT f.mid, f.body, f.guard AS guard FROM temporal_facts f WHERE f.user_id=? "
        "AND f.subject=? AND f.relation=? AND f.value<>? AND f.revision<? AND f.valid_until='' "
        "AND (?='' OR (f.valid_from<>'' AND f.valid_from>=?)) AND NOT EXISTS "
        "(SELECT 1 FROM fact_status s WHERE s.user_id=f.user_id AND s.mid=f.mid "
        "AND s.body=f.body AND s.state=?)",
        (
            scope,
            subject,
            relation,
            value,
            revision,
            valid_from,
            valid_from,
            STATE_REVOKED,
        ),
    ).fetchall()
    for row in older:
        if guard_conflicts(guard_from_json(guard), guard_from_json(str(row["guard"]))):
            continue
        set_state(db, scope, str(row["mid"]), str(row["body"]), STATE_REVOKED, revision, mid)
        propagate(db, scope, str(row["mid"]), str(row["body"]), revision)
        count += 1
    newer = db.execute(
        "SELECT f.mid, f.guard AS guard FROM temporal_facts f WHERE f.user_id=? "
        "AND f.subject=? AND f.relation=? AND f.value<>? AND f.revision>? AND f.valid_until='' "
        "AND (f.valid_from='' OR (?<>'' AND ?>=f.valid_from)) AND NOT EXISTS "
        "(SELECT 1 FROM fact_status s WHERE s.user_id=f.user_id AND s.mid=f.mid "
        "AND s.body=f.body AND s.state=?)",
        (
            scope,
            subject,
            relation,
            value,
            revision,
            valid_from,
            valid_from,
            STATE_REVOKED,
        ),
    ).fetchone()
    newer_guard = guard_from_json(str(newer["guard"])) if newer is not None else ()
    if newer is not None and not guard_conflicts(guard_from_json(guard), newer_guard):
        set_state(db, scope, mid, body, STATE_REVOKED, revision, str(newer["mid"]))
        propagate(db, scope, mid, body, revision)
        count += 1
    return count


def revoke(
    db: sqlite3.Connection, scope: str, mid: str, body: str, *, decided_by: str, revision: int
) -> None:
    """显式撤销一条事实; 事实不存在属于调用方错误."""
    ensure_status_table(db)
    if _fact_row(db, scope, mid, body) is None:
        raise CodingMemoryValidationError("fact to revoke not found")
    set_state(db, scope, mid, body, STATE_REVOKED, revision, decided_by, actor_kind=ACTOR_EXPLICIT)
    propagate(db, scope, mid, body, revision)


def repromote(
    db: sqlite3.Connection, scope: str, mid: str, body: str, *, decided_by: str, revision: int
) -> None:
    """把一条已撤销事实重新置为活跃; 事实不存在属于调用方错误."""
    ensure_status_table(db)
    if _fact_row(db, scope, mid, body) is None:
        raise CodingMemoryValidationError("fact to repromote not found")
    set_state(db, scope, mid, body, STATE_ACTIVE, revision, decided_by, actor_kind=ACTOR_EXPLICIT)
    propagate(db, scope, mid, body, revision)


def fact_history(
    db: sqlite3.Connection, scope: str, subject: str, relation: str
) -> list[dict[str, Any]]:
    """按写入序号返回同键事实全集, 含已撤销行与其状态, 供审计与 re-promote 决策."""
    ensure_status_table(db)
    rows = db.execute(
        "SELECT f.mid, f.value, f.valid_from, f.valid_until, f.revision, f.body, "
        "COALESCE(s.state, ?) AS state, s.decided_revision, s.decided_by "
        "FROM temporal_facts f LEFT JOIN fact_status s "
        "ON s.user_id=f.user_id AND s.mid=f.mid AND s.body=f.body "
        "WHERE f.user_id=? AND f.subject=? AND f.relation=? ORDER BY f.revision, f.mid",
        (STATE_ACTIVE, scope, subject, relation),
    ).fetchall()
    return [dict(row) for row in rows]
