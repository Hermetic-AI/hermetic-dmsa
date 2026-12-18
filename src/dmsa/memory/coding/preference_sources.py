"""按可见的偏好声明补回同主体来源。"""

import sqlite3

from dmsa.memory.adapters.claim_patterns import extract_relation, extract_subject
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.kernel.support_revision import query_context, visible_claims_for
from dmsa.memory.kernel.support_state import SupportContext


def _preference_sources(
    db: sqlite3.Connection,
    scope: str,
    query: str,
    day: str | None,
    as_of: AsOf | None,
    limit: int,
) -> tuple[str, ...]:
    """带条件的偏好提问可能只命中例外。补回同主体可见原件，统一走后续闸门。"""
    guard = query_context(query)
    if not guard or extract_relation(query) != "preference":
        return ()
    subject = extract_subject(query).casefold()
    if not subject:
        return ()
    context = SupportContext(scope, day, as_of.revision if as_of else None)
    claims = visible_claims_for(db, scope, context.day, context.rev, guard)
    claim_ids = sorted(
        {
            v.claim_id
            for v in claims
            if v.subject == subject and v.relation == "preference" and v.role == "user"
        }
    )[: min(limit, 500)]
    if not claim_ids:
        return ()
    clause, params = as_of_filter("c", as_of)
    slots = ",".join("?" for _ in claim_ids)
    rows = db.execute(
        "SELECT DISTINCT c.id FROM chunks c JOIN scope_claims s "
        "ON s.user_id=c.user_id AND s.mid=c.message_id "
        "AND c.start<s.span_end AND c.end>s.span_start "
        f"WHERE c.user_id=? AND s.claim_id IN ({slots})"
        + clause
        + " ORDER BY c.message_id,c.ordinal LIMIT ?",
        (scope, *claim_ids, *params, limit),
    )
    return tuple(str(row[0]) for row in rows)
