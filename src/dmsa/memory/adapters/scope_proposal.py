"""消息对提案校验器: 只认编号与授权句, 程序用独立规则核对提案.

对应 01 第二阶段影子实验: 模型只提名 ``(op, old_id, evidence_ids)``, 程序
决定可用性. 输入只含候选编号与已授权的旧句、新句; 输出只允许 op、old_id、
evidence_ids. 判定依据独立于提案词面: 旧句与新句都重新走 01 的条件文法,
主体不一致、提问、范围未知、范围更窄一律不得整体替换. 有效期与版本控制:
``submitted_revision`` 不等于 ``current_revision`` 的迟到回包直接丢弃, 不得
污染新版本. 通过核对的提案只进影子记录 (shadow_only), 不写正式覆盖事件;
固定提案的调用与等待记账为 0, 真实模型的效果、延迟与费用未测.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_EXCEPT,
    MODALITY_REPLACE,
    MODALITY_RETRACT,
    MODALITY_UNCERTAIN,
    ScopedClaim,
    value_shape,
)
from dmsa.memory.adapters.claim_sentences import parse_claims
from dmsa.memory.coding.scope_reconcile import _windows_intersect
from dmsa.memory.coding.scope_store import _contains_map
from dmsa.memory.kernel.scope_guards import (
    REL_DISJOINT,
    REL_EQUAL,
    REL_SUBSET,
    REL_SUPERSET,
    guard_relation,
)

# 提案允许的五类操作; 与覆盖事件的档位枚举对应.
OP_ADD = "ADD"
OP_REPLACE = "REPLACE"
OP_EXCEPT = "EXCEPT"
OP_RETRACT = "RETRACT"
OP_UNCERTAIN = "UNCERTAIN"
PROPOSAL_OPS = (OP_ADD, OP_REPLACE, OP_EXCEPT, OP_RETRACT, OP_UNCERTAIN)

# 校验结论档位: 影子阶段通过核对的提案只记影子, 不落正式覆盖.
SHADOW_ONLY = "shadow_only"
REJECT = "reject"
DISCARD = "discard"

__all__ = [
    "MessagePair",
    "Proposal",
    "Verdict",
    "parse_pair_input",
    "validate_pair",
]


@dataclass(frozen=True)
class MessagePair:
    """一对已授权的消息片段: 只含编号与句子, 以及测试控制的版本坐标."""

    old_id: str
    old_text: str
    new_id: str
    new_text: str
    submitted_revision: int
    current_revision: int


@dataclass(frozen=True)
class Proposal:
    """模型提名的操作; 字段只有三个, 多余字段由调用方拒绝."""

    op: str
    old_id: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    """校验结论: 动作、程序独立判定的档位、原因与调用记账."""

    action: str
    op: str
    old_id: str
    evidence_ids: tuple[str, ...]
    reason: str
    call_ms: float = 0.0


def parse_pair_input(model_input: dict) -> MessagePair:
    """把固定提案数据里的 model_input 解析成消息对; 编号原样保留, 不硬编码."""
    olds = model_input.get("old") or []
    incomings = model_input.get("incoming") or []
    first_old = olds[0] if olds else {}
    first_new = incomings[0] if incomings else {}
    return MessagePair(
        old_id=str(first_old.get("id", "")),
        old_text=str(first_old.get("text", "")),
        new_id=str(first_new.get("id", "")),
        new_text=str(first_new.get("text", "")),
        submitted_revision=0,
        current_revision=0,
    )


def _rule_claims(
    db: sqlite3.Connection, scope: str, text: str, role: str = "user"
) -> list[ScopedClaim]:
    """解析并轻量继承主语/关系; 继承只参考库内既有断言, 不采信提案."""
    claims = parse_claims(text, role=role, default_year=2026)
    shaped: list[ScopedClaim] = []
    for claim in claims:
        if claim.subject and claim.relation:
            shaped.append(claim)
            continue
        rows = db.execute(
            "SELECT subject, relation FROM scope_claims WHERE user_id=? AND role='user' "
            "AND relation<>'belongs_to' ORDER BY revision DESC LIMIT 32",
            (scope,),
        ).fetchall()
        subject = claim.subject
        relation = claim.relation
        if not subject:
            for row in rows:
                same_shape = value_shape(str(row["value"])) == value_shape(claim.value)
                if same_shape or claim.old_value == str(row["value"]):
                    subject = str(row["subject"])
                    break
        if not relation:
            for row in rows:
                if str(row["subject"]) == subject:
                    relation = str(row["relation"])
                    break
        shaped.append(
            ScopedClaim(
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
        )
    return shaped


def _subjects_compatible(left: str, right: str) -> bool:
    if not left or not right:
        return True
    return (
        left == right
        or (len(right) >= 2 and right in left)
        or (len(left) >= 2 and left in right)
    )


def validate_pair(
    db: sqlite3.Connection, scope: str, pair: MessagePair, proposal: Proposal
) -> Verdict:
    """校验一条提案; 判定只来自独立规则, 不采信提案词面.

    顺序: 迟到回包先丢弃 → 编号合法性 → 独立规则档位 → 提案与规则一致才
    记影子; 不一致按原因拒绝.
    """
    if pair.submitted_revision != pair.current_revision:
        return Verdict(
            DISCARD, proposal.op, proposal.old_id, proposal.evidence_ids, "stale_revision"
        )
    if proposal.op not in PROPOSAL_OPS:
        return _reject(proposal, "bad_op")
    if proposal.old_id != pair.old_id:
        return _reject(proposal, "bad_old_id")
    if not proposal.evidence_ids or not set(proposal.evidence_ids) <= {pair.new_id, pair.old_id}:
        return _reject(proposal, "bad_evidence")
    rule_op, reason = _rule_op(db, scope, pair)
    if proposal.op == rule_op:
        return Verdict(
            SHADOW_ONLY, rule_op, proposal.old_id, proposal.evidence_ids,
            reason or "rule_confirms",
        )
    return Verdict(
        REJECT, rule_op, proposal.old_id, proposal.evidence_ids,
        reason or "proposal_disagrees_rule",
    )


def _reject(proposal: Proposal, reason: str) -> Verdict:
    """构造拒绝结论; 输出字段仍然只有编号与档位, 不外泄多余信息."""
    return Verdict(REJECT, proposal.op, proposal.old_id, proposal.evidence_ids, reason)


def _rule_op(db: sqlite3.Connection, scope: str, pair: MessagePair) -> tuple[str, str]:
    """用 01 的条件文法独立判定这对消息的档位; 与提案词面无关."""
    olds = _rule_claims(db, scope, pair.old_text)
    news = _rule_claims(db, scope, pair.new_text)
    if not news:
        return OP_UNCERTAIN, "unparsable_new"
    new = news[0]
    if new.modality == MODALITY_UNCERTAIN:
        return OP_UNCERTAIN, "question_or_uncertain"
    if not olds:
        return OP_ADD, "no_old_claim"
    old = olds[0]
    if old.modality == MODALITY_UNCERTAIN:
        return OP_ADD, "old_uncertain"
    if not _subjects_compatible(old.subject, new.subject):
        if new.modality in (MODALITY_RETRACT, MODALITY_REPLACE, MODALITY_EXCEPT):
            return OP_UNCERTAIN, "subject_mismatch"
        return OP_ADD, "different_objects_coexist"
    contains = _contains_map(db, scope, pair.current_revision)
    rel = guard_relation(new.guard, old.guard, contains)
    if rel == REL_DISJOINT:
        return OP_ADD, "disjoint_scope"
    if new.modality == MODALITY_RETRACT:
        return OP_RETRACT, "explicit_retract"
    if new.valid_to and new.modality in (MODALITY_REPLACE, MODALITY_ASSERT):
        return OP_EXCEPT, "temporal_window_overlay"
    if new.modality == MODALITY_EXCEPT:
        if rel == REL_SUBSET:
            return OP_EXCEPT, "narrow_except"
        return OP_UNCERTAIN, "unknown_scope"
    if new.modality == MODALITY_REPLACE:
        if rel == REL_SUBSET:
            return OP_EXCEPT, "narrower_than_old"
        if rel in (REL_EQUAL, REL_SUPERSET):
            if new.preserved and rel == REL_SUPERSET:
                return OP_EXCEPT, "preserved_except"
            return OP_REPLACE, "explicit_replace"
        return OP_UNCERTAIN, "unknown_scope"
    if rel == REL_EQUAL and not new.preserved and _windows_intersect(
        new.valid_from, new.valid_to, old.valid_from, old.valid_to
    ):
        return OP_REPLACE, "equal_scope_latest"
    return OP_ADD, "coexist_or_wider"
