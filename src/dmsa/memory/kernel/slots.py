"""给一张可见维修卡的原文分配触发条件、修改位置和验证槽位。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.coding.trust_store import evicted_ids

SLOTS = {
    "before_test": "trigger",
    "failure": "trigger",
    "symptom": "trigger",
    "patch": "location",
    "validation": "validation",
}


def evidence_slots(
    store: CodingStore,
    scope: str,
    ranked: Sequence[tuple[str, float, Mapping[str, object]]],
    as_of: AsOf | None,
) -> dict[str, frozenset[str]]:
    """只补齐排名靠前且有原文支持的一张卡，防止把不同修复拼成一条链。"""
    ids = tuple(cid for cid, _, _ in ranked[:24])
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    fields = store.db.execute(
        "SELECT card,chunk,field FROM evidence_fields WHERE user_id=? "
        f"AND chunk IN ({placeholders}) ORDER BY card,chunk,field",
        (scope, *ids),
    ).fetchall()
    by_card: dict[str, dict[str, set[str]]] = {}
    for card, chunk, field in fields:
        if field in SLOTS:
            by_card.setdefault(card, {}).setdefault(chunk, set()).add(SLOTS[field])
    visible = store.rows_by_ids(scope, tuple(by_card), as_of)
    blocked = evicted_ids(store.db, scope, tuple(by_card))
    cards = [
        r["id"] for r in visible if r["outcome"] == "reported_success" and r["id"] not in blocked
    ]
    if not cards:
        return {}
    winner = min(cards, key=lambda c: (min(ids.index(cid) for cid in by_card[c]), c))
    return {cid: frozenset(slots) for cid, slots in by_card[winner].items()}
