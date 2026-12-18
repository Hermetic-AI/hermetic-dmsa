"""首轮已有编号条款时，用同一组主题与适用范围检查决定指针是否让位。"""

from __future__ import annotations

from collections.abc import Sequence

from dmsa.memory.kernel.recheck_signals import fits_link, is_pointer, scope_of
from dmsa.memory.kernel.recheck_text import bare_ids, evidence_body, numeric_values
from dmsa.memory.kernel.recheck_types import RecheckCandidate, RecheckRow
from dmsa.memory.kernel.scope_guards import guard_conflicts
from dmsa.memory.kernel.support_revision import query_context


def prefer_definition(
    candidates: Sequence[RecheckCandidate],
    query: str,
    ranks: dict[str, float],
    excluded: set[str],
    top_k: int,
) -> None:
    """只处理首位纯指针。已有定义继承分数，绝不补造来源或跳过装包。"""
    if not candidates:
        return
    lead = candidates[0]
    body = evidence_body(lead.text)
    keys = bare_ids(body)
    if len(keys) != 1 or lead.source_id not in ranks or lead.superseded or lead.disputed:
        return
    key = next(iter(keys))
    if not is_pointer(body, key) or numeric_values(body):
        return
    context = query_context(query)
    scope = tuple(scope_of(body))
    if guard_conflicts(context, scope):
        return

    valid: dict[str, str] = {}
    for item in candidates[1:]:
        cid = item.source_id
        if cid not in ranks or key not in bare_ids(item.text) or not numeric_values(item.text):
            continue
        # 此处 superseded 表示闸门已收窄切片，保留可见行的原排名，不沿它追查。
        if item.superseded or is_pointer(evidence_body(item.text), key):
            continue
        conditions = tuple(scope_of(item.text))
        if (
            item.disputed
            or item.revoked
            or item.unsupported
            or guard_conflicts(scope, conditions)
            or guard_conflicts(context, conditions)
            or not fits_link(body, query, RecheckRow(cid, item.text, key=key))
        ):
            excluded.add(cid)
            ranks.pop(cid)
        else:
            valid[cid] = item.text.strip()
    if len(set(valid.values())) > 1:
        excluded.update(valid)
        for cid in valid:
            ranks.pop(cid)
    elif valid:
        winner = next(iter(valid))
        ranks[winner] += ranks[lead.source_id]
        if top_k == 1:
            ranks.pop(lead.source_id)
