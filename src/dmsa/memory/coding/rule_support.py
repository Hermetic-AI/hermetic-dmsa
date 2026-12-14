"""经验规则的独立支持记账与目标仓验证状态（方案 §4.1 泛化/迁移验收）.

多次成功拟提炼为通用规则时, 最大的陷阱是把同源重复的转载当成多次独立支持.
本模块按内容摘要给来源记账, 并给迁移到目标仓的规则维护验证生命周期:

- 支持记账: :func:`classify_support` 按规范化正文的 SHA-256 去重,
  ``independent_successes`` 只数摘要互不相同的成功来源;
- 目标仓验证: 迁移后的规则从 ``unverified`` 起步, 显式确认转 ``verified``,
  目标仓条件相反（反例）转 ``contradicted`` 并阻断晋升;
- 晋升门: :func:`promotion_status` 只有「≥2 条独立支持 + 目标仓已验证」才放行,
  单次成功或纯转载（碰巧成功形态）一律 ``insufficient_independent_support``.

规则可携带适用前提与反例清单, 供上层决定一条规则在当前任务是否适用;
本模块只负责记账与状态, 不做任何自动晋升.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dmsa.memory.coding.generalize import SourceSlice
from dmsa.memory.coding.models import CodingMemoryValidationError

# 目标仓验证生命周期状态.
STATUS_UNVERIFIED = "unverified"
STATUS_VERIFIED = "verified"
STATUS_CONTRADICTED = "contradicted"

# 晋升所需的最少独立成功支持数.
MIN_INDEPENDENT_SUPPORTS = 2

_WHITESPACE_RE = re.compile(r"\s+")


def content_digest(text: str) -> str:
    """来源正文的规范化内容摘要; 相同摘要视为同源转载."""
    return hashlib.sha256(_WHITESPACE_RE.sub(" ", text).strip().encode("utf8")).hexdigest()


@dataclass(frozen=True)
class SupportLedger:
    """一条规则的来源支持记账."""

    rule_key: str
    independent_successes: int
    duplicate_repeats: int
    non_success_sources: int
    source_revisions: tuple[int, ...]

    @property
    def classification(self) -> str:
        """支持分类: 无支持 / 单一来源 / 多独立支持."""
        if self.independent_successes >= MIN_INDEPENDENT_SUPPORTS:
            return "multi_independent"
        if self.independent_successes == 1:
            return "single_source"
        return "no_support"

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的记账视图."""
        return {
            "rule_key": self.rule_key,
            "independent_successes": self.independent_successes,
            "duplicate_repeats": self.duplicate_repeats,
            "non_success_sources": self.non_success_sources,
            "source_revisions": list(self.source_revisions),
            "classification": self.classification,
        }


def classify_support(slices: Sequence[SourceSlice], *, rule_key: str = "") -> SupportLedger:
    """按内容摘要把来源切片分成独立成功与转载重复.

    成功来源里摘要首次出现的计独立支持, 重复出现的计转载重复;
    非成功来源只计数, 不参与支持。修订号取来源里能提供的最大值。
    """
    seen: set[str] = set()
    independent = 0
    duplicates = 0
    non_success = 0
    revisions: list[int] = []
    for item in slices:
        if item.revision is not None:
            revisions.append(item.revision)
        if item.outcome != "reported_success":
            non_success += 1
            continue
        digest = content_digest(item.text)
        if digest in seen:
            duplicates += 1
        else:
            seen.add(digest)
            independent += 1
    return SupportLedger(
        rule_key=rule_key,
        independent_successes=independent,
        duplicate_repeats=duplicates,
        non_success_sources=non_success,
        source_revisions=tuple(sorted(set(revisions))),
    )


SCHEMA = """
            CREATE TABLE IF NOT EXISTS rule_verification(
              user_id TEXT NOT NULL, scope TEXT NOT NULL, rule_key TEXT NOT NULL,
              status TEXT NOT NULL, preconditions TEXT NOT NULL DEFAULT '',
              counterexamples TEXT NOT NULL DEFAULT '',
              independent_supports INTEGER NOT NULL DEFAULT 0,
              duplicate_repeats INTEGER NOT NULL DEFAULT 0,
              counterexample_id TEXT, updated_revision INTEGER NOT NULL,
              updated_by TEXT NOT NULL,
              PRIMARY KEY(user_id, scope, rule_key));
"""


def ensure_table(db: sqlite3.Connection) -> None:
    """确保规则验证表存在; 已存在时只读探测, 避免隐式 COMMIT."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rule_verification'"
    ).fetchone():
        return
    db.executescript(SCHEMA)


def record_rule_support(
    db: sqlite3.Connection,
    scope: str,
    ledger: SupportLedger,
    *,
    revision: int,
    updated_by: str,
    preconditions: str = "",
) -> None:
    """登记一条规则在目标仓的支持记账; 新规则从 unverified 起步.

    已存在 contradict 状态的规则不被支持记账覆盖（反例是更强的人工信号）;
    独立支持数按历史最大值保留, 后续的转载重复不会把它刷高或刷低。
    """
    if not ledger.rule_key:
        raise CodingMemoryValidationError("support ledger requires a rule key")
    ensure_table(db)
    row = db.execute(
        "SELECT status, independent_supports, counterexamples, preconditions "
        "FROM rule_verification WHERE user_id=? AND scope=? AND rule_key=?",
        (scope, scope, ledger.rule_key),
    ).fetchone()
    if row is not None and str(row["status"]) == STATUS_CONTRADICTED:
        return
    independent = (
        max(int(row["independent_supports"]), ledger.independent_successes) if row else 0
    )
    counterexamples = str(row["counterexamples"]) if row else "[]"
    status = str(row["status"]) if row else STATUS_UNVERIFIED
    pre = preconditions or (str(row["preconditions"]) if row else "")
    db.execute(
        "INSERT INTO rule_verification("
        "user_id, scope, rule_key, status, preconditions, counterexamples, "
        "independent_supports, duplicate_repeats, counterexample_id, "
        "updated_revision, updated_by) VALUES(?,?,?,?,?,?,?,?,NULL,?,?) "
        "ON CONFLICT(user_id, scope, rule_key) DO UPDATE SET "
        "independent_supports=excluded.independent_supports, "
        "duplicate_repeats=excluded.duplicate_repeats, "
        "preconditions=excluded.preconditions, "
        "updated_revision=excluded.updated_revision, updated_by=excluded.updated_by",
        (
            scope,
            scope,
            ledger.rule_key,
            status,
            pre,
            counterexamples,
            independent,
            ledger.duplicate_repeats,
            revision,
            updated_by,
        ),
    )


def verify_rule(
    db: sqlite3.Connection, scope: str, rule_key: str, *, revision: int, updated_by: str
) -> str:
    """显式确认一条规则在目标仓验证通过; 不存在或反例在案时拒绝.

    反例在案的规则必须先处理反例（修订规则或以更强依据推翻反例）才能转
    verified, 不允许静默翻案。
    """
    ensure_table(db)
    row = db.execute(
        "SELECT status FROM rule_verification WHERE user_id=? AND scope=? AND rule_key=?",
        (scope, scope, rule_key),
    ).fetchone()
    if row is not None and str(row["status"]) == STATUS_CONTRADICTED:
        raise CodingMemoryValidationError("contradicted rule must resolve counterexample first")
    return _decide(db, scope, rule_key, STATUS_VERIFIED, revision, updated_by, "verify")


def record_counterexample(
    db: sqlite3.Connection,
    scope: str,
    rule_key: str,
    evidence_id: str,
    *,
    revision: int,
    updated_by: str,
) -> str:
    """登记目标仓条件相反的反例; 规则转 contradicted 并阻断晋升."""
    ensure_table(db)
    row = db.execute(
        "SELECT counterexamples FROM rule_verification "
        "WHERE user_id=? AND scope=? AND rule_key=?",
        (scope, scope, rule_key),
    ).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO rule_verification("
            "user_id, scope, rule_key, status, preconditions, counterexamples, "
            "independent_supports, duplicate_repeats, counterexample_id, "
            "updated_revision, updated_by) VALUES(?,?,?,?,?,?,'0','0',?,?,?)",
            (scope, scope, rule_key, STATUS_CONTRADICTED, "", json.dumps([evidence_id]),
             evidence_id, revision, updated_by),
        )
        return STATUS_CONTRADICTED
    known = json.loads(str(row["counterexamples"]))
    if evidence_id not in known:
        known.append(evidence_id)
    db.execute(
        "UPDATE rule_verification SET status=?, counterexamples=?, counterexample_id=?, "
        "updated_revision=?, updated_by=? WHERE user_id=? AND scope=? AND rule_key=?",
        (STATUS_CONTRADICTED, json.dumps(known), evidence_id, revision, updated_by,
         scope, scope, rule_key),
    )
    return STATUS_CONTRADICTED


def _decide(
    db: sqlite3.Connection,
    scope: str,
    rule_key: str,
    status: str,
    revision: int,
    updated_by: str,
    action: str,
) -> str:
    ensure_table(db)
    cursor = db.execute(
        "UPDATE rule_verification SET status=?, updated_revision=?, updated_by=? "
        "WHERE user_id=? AND scope=? AND rule_key=?",
        (status, revision, updated_by, scope, scope, rule_key),
    )
    if cursor.rowcount == 0:
        raise CodingMemoryValidationError(f"rule to {action} not found")
    return status


def verification_of(
    db: sqlite3.Connection, scope: str, rule_key: str
) -> dict[str, Any] | None:
    """读取一条规则在目标仓的验证状态; 未登记返回 None."""
    row = db.execute(
        "SELECT status, preconditions, counterexamples, independent_supports, "
        "duplicate_repeats, counterexample_id, updated_revision, updated_by "
        "FROM rule_verification WHERE user_id=? AND scope=? AND rule_key=?",
        (scope, scope, rule_key),
    ).fetchone()
    if row is None:
        return None
    return {
        "status": str(row["status"]),
        "preconditions": str(row["preconditions"]),
        "counterexamples": json.loads(str(row["counterexamples"])),
        "independent_supports": int(row["independent_supports"]),
        "duplicate_repeats": int(row["duplicate_repeats"]),
        "counterexample_id": row["counterexample_id"],
        "updated_revision": int(row["updated_revision"]),
        "updated_by": str(row["updated_by"]),
    }


def promotion_status(ledger: SupportLedger, verification_status: str) -> str:
    """晋升门: 只有「足够独立支持 + 目标仓已验证」的规则才可提炼为通用规则.

    反例在案 → ``blocked_contradicted``; 独立支持不足（含纯转载/碰巧成功的
    重复形态）→ ``insufficient_independent_support``; 未验证 → ``awaiting_target_verification``.
    """
    if verification_status == STATUS_CONTRADICTED:
        return "blocked_contradicted"
    if ledger.independent_successes < MIN_INDEPENDENT_SUPPORTS:
        return "insufficient_independent_support"
    if verification_status != STATUS_VERIFIED:
        return "awaiting_target_verification"
    return "ready"
