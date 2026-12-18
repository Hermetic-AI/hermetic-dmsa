"""断言存储: scope_claims 与 scope_overrides 的建表、写入与按 scope 清理.

对应开发手册 01 方向「拆出事实和限制」「保存变更并供读取」: 一次写入提取
的多条断言落在 ``scope_claims`` (带来源消息、原文区间、known_rev), 覆盖
决定落在只追加的 ``scope_overrides``, 与原文同一事务提交. 覆盖决策与事件
写入在 :mod:`dmsa.memory.coding.scope_reconcile`.

建表、升级与清理函数由本模块自含, 供 05 统一接公共注册点; 本模块不改
公共检索入口. 助手或工具角色的断言只保留为不确定证据, 不能推翻用户
明确陈述. 同来源重投幂等跳过, 同 request_id 异载荷由既有幂等预检报错.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import replace
from datetime import date
from typing import Any

from dmsa.memory.adapters.claim_rescue import has_substantive_correction
from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_REPLACE,
    MODALITY_UNCERTAIN,
    ScopedClaim,
    value_shape,
)
from dmsa.memory.adapters.claim_sentences import parse_claims
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.coding.scope_reconcile import (
    current_candidates,
    reconcile_claim,
    sync_temporal_facts,
)
from dmsa.memory.kernel.scope_guards import (
    KEY_PARENTS,
    calendar_window,
    guard_conflicts,
    guard_from_json,
    guard_to_json,
    renamed_subjects,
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
    """同事务追加断言和覆盖事件，按来源幂等，非用户消息仅保留待决证据。"""
    ensure_scope_tables(db)
    anchor = (
        date.fromtimestamp(message.timestamp) if message.timestamp is not None else date.today()
    )
    events: list[dict[str, Any]] = []
    contains = _contains_map(db, scope, revision)
    for claim in _claims(message, anchor):
        if message.role != "user" and claim.modality != MODALITY_UNCERTAIN:
            claim = claim.with_modality(MODALITY_UNCERTAIN)
        claim = inherit_subject_relation(db, scope, claim, revision, contains)
        claim_id = claim_identity(scope, mid, claim)
        if not _insert_claim(db, scope, mid, request_id, revision, claim_id, claim):
            continue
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
) -> bool:
    result = db.execute(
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
    return result.rowcount == 1


def _claims(message: SourceMessage, anchor: date) -> list[ScopedClaim]:
    """保留原文与偏移，只在解析时去掉时间修饰语。"""
    text = message.content
    rename = re.fullmatch(r"\s*(\w+?)\s*(?:更名为|改名为)\s*(\w+)[。.]?\s*", text)
    if rename:
        old, new = rename[1].casefold(), rename[2].casefold()
        return [
            ScopedClaim(old, "rename", new, (), body=text, role=message.role, span_end=len(text))
        ]
    result = []
    for claim in parse_claims(text, role=message.role, default_year=anchor.year):
        if len(dict(claim.guard)) != len(claim.guard):
            part = text[claim.span_start : claim.span_end]
            local = parse_claims(part, role=message.role, default_year=anchor.year)
            if len(local) != 1 or len(dict(local[0].guard)) != len(local[0].guard):
                result.append(claim.with_modality(MODALITY_UNCERTAIN))
                continue
            claim = replace(claim, guard=local[0].guard)
        body, start, end = calendar_window(claim.body, anchor)
        if start and not claim.valid_from and not claim.valid_to:
            parsed = parse_claims(body.strip("， ,"), role=message.role, default_year=anchor.year)
            matches = [item for item in parsed if item.value == claim.value]
            if len(matches) != 1:
                result.append(claim.with_modality(MODALITY_UNCERTAIN))
                continue
            claim = replace(
                matches[0],
                valid_from=start,
                valid_to=end,
                body=claim.body,
                span_start=claim.span_start,
                span_end=claim.span_end,
            )
        if (
            claim.relation == "home"
            and claim.modality == MODALITY_ASSERT
            and re.match(r"^\s*\S+\s+(?:moved|relocated)\s+to\b", claim.body, re.I)
        ):
            claim = claim.with_modality(MODALITY_REPLACE)
        if claim.subject in ("正式", "确认", "正式确认"):
            claim = replace(claim, subject="")
        if (
            text[claim.span_end : claim.span_end + 1] in ("?", "？")
            or claim.body.rstrip().endswith(("吗", "么", "是否", "?", "？"))
            or claim.subject.casefold() in {"他", "她", "它", "他们", "he", "she", "they", "it"}
        ):
            claim = claim.with_modality(MODALITY_UNCERTAIN)
        result.append(claim)
    return result


def _contains_map(
    db: sqlite3.Connection, scope: str, revision: int
) -> dict[tuple[str, str], tuple[tuple[str, str], ...]]:
    """从库内 belongs_to 断言整理包含映射; 只消费显式声明, 不做地名推断."""
    rows = db.execute(
        "SELECT subject, value FROM scope_claims WHERE user_id=? AND relation='belongs_to' "
        "AND modality='assert' AND role='user' AND revision<=? ORDER BY revision",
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
    """只从唯一的已确认候选继承省略项，歧义保留待决。"""
    if claim.relation == "belongs_to":
        return claim
    rows = current_candidates(db, scope, revision)
    names = renamed_subjects(rows)
    subject = names.get(claim.subject, claim.subject)
    if claim.relation == "rename":
        if (
            subject in {"他", "她", "它", "他们", "he", "she", "they", "it"}
            or subject == claim.value
            or subject != claim.subject
            or any(row["subject"] == claim.value for row in rows)
            or claim.value in names
        ):
            return claim.with_modality(MODALITY_UNCERTAIN)
        return claim
    if subject and claim.relation:
        return replace(claim, subject=subject)
    shape = value_shape(claim.value) if claim.value else ""
    candidates = set()
    for row in rows:
        if row["modality"] == MODALITY_UNCERTAIN or row["relation"] == "rename":
            continue
        name = names.get(row["subject"], row["subject"])
        if subject and subject != name:
            continue
        if claim.relation and claim.relation != row["relation"]:
            continue
        if claim.old_value and row["value"] != claim.old_value:
            continue
        if shape and shape != value_shape(row["value"]):
            continue
        guard = guard_from_json(row["guard"])
        if guard_conflicts(claim.guard, guard):
            continue
        if claim.valid_from and row["valid_to"] and row["valid_to"] <= claim.valid_from:
            continue
        if claim.valid_to and row["valid_from"] and claim.valid_to <= row["valid_from"]:
            continue
        candidates.add((name, row["relation"], claim.guard or guard))
    if len(candidates) != 1:
        return claim.with_modality(MODALITY_UNCERTAIN)
    subject, relation, guard = candidates.pop()
    return replace(claim, subject=subject, relation=relation, guard=guard)
