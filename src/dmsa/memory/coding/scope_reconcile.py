"""断言的局部覆盖决策: 并存 / 替换 / 例外 / 撤回 / 不确定的确定性判定.

对应设计稿「怎样做局部覆盖」: 设旧断言适用集合为 G、新条件为 H, 仅在
G∩H 非空且可确定时模拟覆盖; G−H 继续沿用旧依据; H 真包含 G 且有明确
更正证据才整体替换; 未知集合关系不自动当成包含. 决策表:

- 新断言不确定 (可能/疑问/助手转述) → 只保留证据, 不产生覆盖事件;
- 明确替换 (改为/不再) 且新范围等于旧范围或「照旧」仅指其余范围 →
  REPLACE (旧断言自新版本起被覆盖, 历史回看不受影响);
- 新范围严格更窄, 或明示「照旧/不变」保留其余 → EXCEPT (旧断言保留,
  残余范围由读取侧标注); 范围更窄时拒绝整体替换;
- 显式撤回 (作废) → RETRACT, 只作用到能确定的主语与相交范围;
- 无更正词且同范围不同值 → 沿用既有「同键最新表述取代」语义;
- 范围不相交或关系未知 → 并存, 不产生覆盖事件.

REPLACE 与 RETRACT 同步撤销 temporal_facts 里的同源事实行并沿既有支持
边传播 (复用 fact_supersede 机制), 使旧读路径的状态与断言层一致.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_EXCEPT,
    MODALITY_REPLACE,
    MODALITY_RETRACT,
    MODALITY_UNCERTAIN,
    ScopedClaim,
)
from dmsa.memory.adapters.fact_supersede import STATE_REVOKED, ensure_status_table
from dmsa.memory.adapters.fact_support import propagate, set_state
from dmsa.memory.kernel.scope_guards import (
    REL_DISJOINT,
    REL_EQUAL,
    REL_SUBSET,
    REL_SUPERSET,
    guard_conflicts,
    guard_from_json,
    guard_relation,
    guard_to_json,
    renamed_subjects,
)

# 覆盖事件档位; 与提案校验的 ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN 枚举对应.
OP_ADD = "ADD"
OP_REPLACE = "REPLACE"
OP_EXCEPT = "EXCEPT"
OP_RETRACT = "RETRACT"
OP_UNCERTAIN = "UNCERTAIN"

# 事件 reason 档位: 记录判定依据, 供审计与误覆盖归因.
REASON_EXPLICIT_REPLACE = "explicit_replace"
REASON_EQUAL_LATEST = "equal_scope_latest"
REASON_NARROW_EXCEPT = "narrow_except"
REASON_PRESERVED_EXCEPT = "preserved_except"
REASON_RETRACT = "explicit_retract"
REASON_PARTIAL_UNKNOWN = "partial_overlap_uncertain"
REASON_TEMPORAL_WINDOW = "temporal_window_overlay"

# 断言同步进 temporal_facts 的关系集合; belongs_to 只作包含声明不入事实层.
FACT_RELATIONS = frozenset({"preference", "home", "manager", "limit", "closing"})

__all__ = [
    "OP_ADD",
    "OP_EXCEPT",
    "OP_REPLACE",
    "OP_RETRACT",
    "OP_UNCERTAIN",
    "reconcile_claim",
    "sync_temporal_facts",
]


def reconcile_claim(
    db: sqlite3.Connection,
    scope: str,
    claim: ScopedClaim,
    claim_id: str,
    mid: str,
    revision: int,
    contains: dict[tuple[str, str], tuple[tuple[str, str], ...]],
) -> list[dict[str, Any]]:
    """对新断言做局部覆盖决策, 返回本次产生的覆盖事件摘要.

    只对 REPLACE 与 RETRACT 同步撤销 temporal_facts 中的同源行; 例外与
    并存不改旧状态, 残余范围交读取侧标注.
    """
    if claim.relation not in FACT_RELATIONS or claim.modality == MODALITY_UNCERTAIN:
        return []
    events: list[dict[str, Any]] = []
    seq = _next_event_seq(db, scope)
    for row in _prior_claims(db, scope, revision, claim):
        rel = guard_relation(claim.guard, guard_from_json(str(row["guard"])), contains)
        if rel == REL_DISJOINT:
            continue
        # 同版的枚举顺序不代表时间先后。只有明确更正或局部例外才改变同版事实。
        if (
            row["revision"] == revision
            and claim.modality == MODALITY_ASSERT
            and row["modality"] != MODALITY_UNCERTAIN
            and (claim.valid_from, claim.valid_to) == (row["valid_from"], row["valid_to"])
        ):
            continue
        op, reason = _decide_op(claim, rel)
        if row["modality"] == MODALITY_UNCERTAIN:
            if rel != REL_EQUAL or claim.value != row["value"]:
                continue
            if claim.valid_from or claim.valid_to:
                op, reason = OP_EXCEPT, "confirmed"
            else:
                op, reason = OP_REPLACE, "confirmed"
        if op == OP_ADD:
            continue
        events.append(
            _record_event(
                db, scope, seq + len(events), revision, op, str(row["claim_id"]), claim_id, reason
            )
        )
        if op in (OP_REPLACE, OP_RETRACT) and reason != "confirmed" and not claim.valid_from:
            _revoke_source_fact(db, scope, str(row["mid"]), str(row["body"]), revision, mid)
    return events


def sync_temporal_facts(
    db: sqlite3.Connection, scope: str, mid: str, revision: int, claim: ScopedClaim
) -> None:
    """把确定的新断言同步写进 temporal_facts (裸值 + guard 列), 幂等.

    只同步用户角色、关系受支持且语气确定的断言; 不调用 reconcile_on_insert,
    覆盖决定以断言层为准, 避免两层语义漂移.
    """
    if claim.role != "user" or claim.relation not in FACT_RELATIONS:
        return
    if claim.modality in (MODALITY_UNCERTAIN, MODALITY_RETRACT) or not claim.value:
        return
    db.execute(
        "INSERT OR IGNORE INTO temporal_facts(user_id, mid, subject, relation, value, "
        "valid_from, valid_until, revision, body, guard) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            scope,
            mid,
            claim.subject,
            claim.relation,
            claim.value,
            claim.valid_from,
            claim.valid_to,
            revision,
            claim.body,
            guard_to_json(claim.guard),
        ),
    )


def _record_event(
    db: sqlite3.Connection,
    scope: str,
    seq: int,
    revision: int,
    op: str,
    old_claim_id: str,
    new_claim_id: str,
    reason: str,
) -> dict[str, Any]:
    """追加一条覆盖事件; event_id 由参与方与依据决定, 重复写入幂等."""
    event_id = hashlib.sha1(
        "|".join((scope, old_claim_id, new_claim_id, op, reason, str(revision))).encode("utf-8")
    ).hexdigest()[:20]
    db.execute(
        "INSERT OR IGNORE INTO scope_overrides VALUES(?,?,?,?,?,?,?,?)",
        (scope, event_id, revision, seq, op, old_claim_id, new_claim_id, reason),
    )
    return {
        "event_id": event_id,
        "op": op,
        "old": old_claim_id,
        "new": new_claim_id,
        "reason": reason,
    }


def _next_event_seq(db: sqlite3.Connection, scope: str) -> int:
    row = db.execute(
        "SELECT COALESCE(MAX(event_seq), -1) FROM scope_overrides WHERE user_id=?", (scope,)
    ).fetchone()
    return int(row[0]) + 1


def current_candidates(db: sqlite3.Connection, scope: str, revision: int) -> list[sqlite3.Row]:
    """只排除已经整体失效的旧断言。窗口例外仍须参与后续交集计算。"""
    return list(
        db.execute(
            "SELECT * FROM scope_claims WHERE user_id=? AND revision<=? AND role='user' "
            "AND modality!='retract' AND relation!='belongs_to' AND claim_id NOT IN "
            "(SELECT o.old_claim_id FROM scope_overrides o JOIN scope_claims n ON "
            "n.user_id=o.user_id AND n.claim_id=o.new_claim_id WHERE o.user_id=? "
            "AND o.revision<=? AND n.valid_from='' AND n.valid_to='' "
            "AND op IN ('REPLACE','RETRACT')) ORDER BY revision, rowid",
            (scope, revision, scope, revision),
        )
    )


def _prior_claims(
    db: sqlite3.Connection, scope: str, revision: int, claim: ScopedClaim
) -> list[sqlite3.Row]:
    """同一实体与属性且有相交可能的当前来源。猜测只供同值确认。"""
    rows = current_candidates(db, scope, revision)
    names = renamed_subjects(rows)
    selected: list[sqlite3.Row] = []
    for row in rows:
        if not claim.subject or names.get(row["subject"], row["subject"]) != claim.subject:
            continue
        if row["relation"] != claim.relation or not row["value"]:
            continue
        if guard_conflicts(claim.guard, guard_from_json(row["guard"])):
            continue
        if row["modality"] != MODALITY_UNCERTAIN:
            if claim.old_value and row["value"] != claim.old_value:
                continue
            if row["value"] == claim.value:
                continue
        if _windows_intersect(claim.valid_from, claim.valid_to, row["valid_from"], row["valid_to"]):
            selected.append(row)
    return selected


def _windows_intersect(from_a: str, to_a: str, from_b: str, to_b: str) -> bool:
    """有效日区间左闭右开相交; 空串表示无界."""
    if to_a and from_b and from_b >= to_a:
        return False
    return not (to_b and from_a and from_a >= to_b)


def _decide_op(claim: ScopedClaim, rel: str) -> tuple[str, str]:
    """按语气档位与集合关系选择覆盖档位与依据; 不确定语气永不覆盖."""
    if claim.modality == MODALITY_UNCERTAIN:
        return OP_ADD, ""
    if rel not in (REL_EQUAL, REL_SUBSET, REL_SUPERSET):
        return OP_ADD, ""
    if claim.valid_to or (claim.valid_from and rel != REL_EQUAL):
        return OP_EXCEPT, REASON_TEMPORAL_WINDOW
    if claim.modality == MODALITY_RETRACT:
        if rel == REL_SUBSET:
            return OP_EXCEPT, REASON_NARROW_EXCEPT
        return OP_RETRACT, REASON_RETRACT
    if claim.modality == MODALITY_EXCEPT:
        if rel == REL_SUBSET:
            return OP_EXCEPT, REASON_NARROW_EXCEPT
        return OP_UNCERTAIN, REASON_PARTIAL_UNKNOWN
    if claim.modality == MODALITY_REPLACE:
        if rel == REL_SUBSET:
            # 范围比旧断言更窄时拒绝整体替换, 降级为例外 (含「照旧」明示保留).
            return OP_EXCEPT, REASON_NARROW_EXCEPT
        if rel in (REL_EQUAL, REL_SUPERSET):
            if claim.preserved and rel == REL_SUPERSET:
                return OP_EXCEPT, REASON_PRESERVED_EXCEPT
            return OP_REPLACE, REASON_EXPLICIT_REPLACE
        return OP_UNCERTAIN, REASON_PARTIAL_UNKNOWN
    # 无更正词的普通断言: 同范围最新表述取代 (沿用既有同键语义); 更宽或
    # 未知关系一律并存.
    if rel == REL_EQUAL and not claim.preserved:
        return OP_REPLACE, REASON_EQUAL_LATEST
    return OP_ADD, ""


def _revoke_source_fact(
    db: sqlite3.Connection, scope: str, old_mid: str, old_body: str, revision: int, decided_by: str
) -> None:
    """同步撤销 temporal_facts 中的同源事实行并沿支持边传播, 原文保留."""
    row = db.execute(
        "SELECT 1 FROM temporal_facts WHERE user_id=? AND mid=? AND body=?",
        (scope, old_mid, old_body),
    ).fetchone()
    if row is None:
        return
    ensure_status_table(db)
    # 共享事实写入可能已为相同来源登记本次撤销并传播。
    if db.execute(
        "SELECT 1 FROM fact_status WHERE user_id=? AND mid=? AND body=? "
        "AND state=? AND decided_revision=? AND decided_by=?",
        (scope, old_mid, old_body, STATE_REVOKED, revision, decided_by),
    ).fetchone():
        return
    set_state(db, scope, old_mid, old_body, STATE_REVOKED, revision, decided_by)
    propagate(db, scope, old_mid, old_body, revision)
