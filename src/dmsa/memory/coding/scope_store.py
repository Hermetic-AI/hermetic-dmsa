"""断言存储: scope_claims 与 scope_overrides 的建表、写入与按 scope 清理.

对应开发手册 01 方向「拆出事实和限制」「保存变更并供读取」: 一次写入提取
的多条断言落在 ``scope_claims`` (带来源消息、原文区间、known_rev), 覆盖
决定落在只追加的 ``scope_overrides``, 与原文同一事务提交. 覆盖决策与事件
写入在 :mod:`dmsa.memory.coding.scope_reconcile`.

建表、升级与清理函数由本模块自含, 供 05 统一接公共注册点; 本模块不改
公共检索入口. 助手或工具角色的断言只保留为不确定证据, 不能推翻用户
明确陈述. 同内容重写幂等跳过, 同 request_id 异载荷由既有幂等预检报错.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date
from typing import Any

from dmsa.memory.adapters.claim_rescue import has_substantive_correction
from dmsa.memory.adapters.claim_scope import MODALITY_UNCERTAIN, ScopedClaim, value_shape
from dmsa.memory.adapters.claim_sentences import parse_claims
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.coding.scope_reconcile import reconcile_claim, sync_temporal_facts
from dmsa.memory.kernel.scope_guards import (
    KEY_PARENTS,
    guard_conflicts,
    guard_from_json,
    guard_to_json,
)

SCOPE_CLAIMS_SCHEMA = """
            CREATE TABLE IF NOT EXISTS scope_claims(
              user_id TEXT NOT NULL, claim_id TEXT NOT NULL, mid TEXT NOT NULL,
              request_id TEXT NOT NULL, revision INTEGER NOT NULL,
              subject TEXT NOT NULL, relation TEXT NOT NULL, value TEXT NOT NULL,
              guard TEXT NOT NULL, valid_from TEXT NOT NULL, valid_to TEXT NOT NULL,
              modality TEXT NOT NULL, span_start INTEGER NOT NULL, span_end INTEGER NOT NULL,
              body TEXT NOT NULL, role TEXT NOT NULL, old_value TEXT NOT NULL,
              preserved INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY(user_id, claim_id));
            CREATE INDEX IF NOT EXISTS scope_claims_key
              ON scope_claims(user_id, relation, subject, revision);
"""
SCOPE_OVERRIDES_SCHEMA = """
            CREATE TABLE IF NOT EXISTS scope_overrides(
              user_id TEXT NOT NULL, event_id TEXT NOT NULL,
              revision INTEGER NOT NULL, event_seq INTEGER NOT NULL,
              op TEXT NOT NULL, old_claim_id TEXT NOT NULL, new_claim_id TEXT NOT NULL,
              reason TEXT NOT NULL,
              PRIMARY KEY(user_id, event_id));
            CREATE INDEX IF NOT EXISTS scope_overrides_rev
              ON scope_overrides(user_id, revision);
"""

__all__ = [
    "SCOPE_CLAIMS_SCHEMA",
    "SCOPE_OVERRIDES_SCHEMA",
    "claim_identity",
    "clear_scope_tables",
    "ensure_scope_tables",
    "has_substantive_correction",
    "index_claims",
    "inherit_subject_relation",
]


def ensure_scope_tables(db: sqlite3.Connection) -> None:
    """确保断言与覆盖事件表存在; 已存在时只读探测, 不破坏外层事务."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scope_claims'"
    ).fetchone():
        return
    db.executescript(SCOPE_CLAIMS_SCHEMA + SCOPE_OVERRIDES_SCHEMA)


def clear_scope_tables(db: sqlite3.Connection, scope: str) -> None:
    """按 scope 清理断言与覆盖事件; 供 05 接入按 scope 清理注册点."""
    ensure_scope_tables(db)
    db.execute("DELETE FROM scope_claims WHERE user_id=?", (scope,))
    db.execute("DELETE FROM scope_overrides WHERE user_id=?", (scope,))


def claim_identity(scope: str, mid: str, claim: ScopedClaim) -> str:
    """按来源消息、原文区间与断言语义稳定生成 ID, 不用正文哈希充当身份."""
    raw = "|".join(
        (
            scope,
            mid,
            str(claim.span_start),
            str(claim.span_end),
            claim.subject,
            claim.relation,
            claim.value,
            guard_to_json(claim.guard),
            claim.valid_from,
            claim.valid_to,
        )
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def index_claims(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    request_id: str,
    revision: int,
    message: SourceMessage,
) -> list[dict[str, Any]]:
    """提取消息中的断言并落库; 覆盖决定与原文同事务, 返回事件摘要.

    非用户角色的断言一律降级为不确定证据; 同内容重写幂等跳过; belongs_to
    只作包含声明, 不参与覆盖.
    """
    ensure_scope_tables(db)
    default_year = (
        date.fromtimestamp(message.timestamp).year if message.timestamp else date.today().year
    )
    events: list[dict[str, Any]] = []
    contains = _contains_map(db, scope, revision)
    for claim in parse_claims(message.content, role=message.role, default_year=default_year):
        if message.role != "user" and claim.modality != MODALITY_UNCERTAIN:
            claim = claim.with_modality(MODALITY_UNCERTAIN)
        claim = inherit_subject_relation(db, scope, claim, revision, contains)
        claim_id = claim_identity(scope, mid, claim)
        if _claim_exists(db, scope, claim_id) or _duplicate_value(db, scope, claim, revision):
            continue
        _insert_claim(db, scope, mid, request_id, revision, claim_id, claim)
        sync_temporal_facts(db, scope, mid, revision, claim)
        events.extend(reconcile_claim(db, scope, claim, claim_id, mid, revision, contains))
    return events


def _insert_claim(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    request_id: str,
    revision: int,
    claim_id: str,
    claim: ScopedClaim,
) -> None:
    db.execute(
        "INSERT OR IGNORE INTO scope_claims VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            scope,
            claim_id,
            mid,
            request_id,
            revision,
            claim.subject,
            claim.relation,
            claim.value,
            guard_to_json(claim.guard),
            claim.valid_from,
            claim.valid_to,
            claim.modality,
            claim.span_start,
            claim.span_end,
            claim.body,
            claim.role,
            claim.old_value,
            1 if claim.preserved else 0,
        ),
    )


def _claim_exists(db: sqlite3.Connection, scope: str, claim_id: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM scope_claims WHERE user_id=? AND claim_id=?", (scope, claim_id)
        ).fetchone()
        is not None
    )


def _duplicate_value(
    db: sqlite3.Connection, scope: str, claim: ScopedClaim, revision: int
) -> bool:
    """同主语/关系/值/范围/有效期的断言已存在时视为重复写入, 幂等跳过."""
    row = db.execute(
        "SELECT 1 FROM scope_claims WHERE user_id=? AND subject=? AND relation=? "
        "AND value=? AND guard=? AND valid_from=? AND valid_to=? AND revision<=? LIMIT 1",
        (
            scope,
            claim.subject,
            claim.relation,
            claim.value,
            guard_to_json(claim.guard),
            claim.valid_from,
            claim.valid_to,
            revision,
        ),
    ).fetchone()
    return row is not None


def _contains_map(
    db: sqlite3.Connection, scope: str, revision: int
) -> dict[tuple[str, str], tuple[tuple[str, str], ...]]:
    """从库内 belongs_to 断言整理包含映射; 只消费显式声明, 不做地名推断."""
    rows = db.execute(
        "SELECT subject, value FROM scope_claims WHERE user_id=? AND relation='belongs_to' "
        "AND revision<=? ORDER BY revision",
        (scope, revision),
    ).fetchall()
    contains: dict[tuple[str, str], list[tuple[str, str]]] = {}
    child_key = next((key for key, parent in KEY_PARENTS.items() if parent == "region"), "city")
    for row in rows:
        contains.setdefault((child_key, str(row["subject"])), []).append(
            ("region", str(row["value"]))
        )
    return {key: tuple(values) for key, values in contains.items()}


def inherit_subject_relation(
    db: sqlite3.Connection,
    scope: str,
    claim: ScopedClaim,
    revision: int,
    contains: dict[tuple[str, str], tuple[tuple[str, str], ...]] | None = None,
) -> ScopedClaim:
    """主语或关系省略时依据库内唯一候选做确定性继承; 不唯一则降级为不确定.

    继承只来自写入之前的用户断言; 否定子句点名的旧值优先用于锁定候选;
    候选的主语或关系仍不唯一时保留证据并降级, 不覆盖任何已确认的值.
    """
    del contains  # 预留: 包含消解暂不参与继承, 保留形参以稳定调用约定.
    if claim.subject and claim.relation:
        return claim
    rows = db.execute(
        "SELECT * FROM scope_claims WHERE user_id=? AND revision<? AND role='user' "
        "AND relation<>'belongs_to' ORDER BY revision DESC, rowid DESC LIMIT 64",
        (scope, revision),
    ).fetchall()
    shape = value_shape(claim.value) if claim.value else ""
    narrowed: list[sqlite3.Row] = []
    for row in rows:
        if not _subject_compatible(claim.subject, str(row["subject"])):
            continue
        if claim.relation and claim.relation != str(row["relation"]):
            continue
        if guard_conflicts(claim.guard, guard_from_json(str(row["guard"]))):
            continue
        if claim.old_value and str(row["value"]) == claim.old_value:
            narrowed = [row]
            break
        if shape and shape != value_shape(str(row["value"])):
            continue
        narrowed.append(row)
    subjects = {str(row["subject"]) for row in narrowed if row["subject"]}
    relations = {str(row["relation"]) for row in narrowed if row["relation"]}
    subject = claim.subject or (sorted(subjects)[0] if len(subjects) == 1 else "")
    relation = claim.relation or (sorted(relations)[0] if len(relations) == 1 else "")
    if (not subject or not relation) and claim.modality != MODALITY_UNCERTAIN:
        claim = claim.with_modality(MODALITY_UNCERTAIN)
    return ScopedClaim(
        subject=subject,
        relation=relation,
        value=claim.value,
        guard=claim.guard,
        valid_from=claim.valid_from,
        valid_to=claim.valid_to,
        modality=claim.modality,
        span_start=claim.span_start,
        span_end=claim.span_end,
        body=claim.body,
        role=claim.role,
        old_value=claim.old_value,
        preserved=claim.preserved,
    )


def _subject_compatible(left: str, right: str) -> bool:
    """主语相容: 相等、一方省略, 或短主语被另一方包含 (「图书馆」⊂「原图书馆安排」)."""
    if not left or not right:
        return True
    return (
        left == right
        or (len(right) >= 2 and right in left)
        or (len(left) >= 2 and left in right)
    )
