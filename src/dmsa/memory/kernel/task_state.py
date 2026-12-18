"""从同一项目的可见原句按字段恢复状态，只有显式更正能覆盖并列值。"""

from __future__ import annotations

import re
from typing import Any

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import (
    CodingMemoryValidationError,
    SearchPolicy,
    require_identifier,
    require_optional_identifier,
)
from dmsa.memory.coding.read_frame import authorized
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_store import history_floor
from dmsa.memory.kernel.task_lineage import ProjectionCache, Supported

_PROJECT = re.compile(r"[\w-]{1,40}?项目")
_PREFIX = re.compile(r"^(?:请|帮我|按最新约定|准备|查询|查看|列出|核对|查|给出|关于|请问|一下)+")


def _empty(reason: str) -> dict[str, Any]:
    return {"data": [], "state": {"status": reason, "check": []}}


def _render(
    groups: dict[str, list[Supported]], subject: str, query: str, k: int, policy: SearchPolicy
) -> dict[str, Any]:
    fields = list(groups)
    # “其他要求不变”没有可继承的前提时不能标成完整清单。
    if re.search("发布清单|上线清单|发布安排|上线安排", query):
        fields.extend(key for key in ("日期", "要求") if key not in groups)
    if "清单" not in query and "安排" not in query and "状态" not in query:
        tail = query.partition(subject)[2]
        asked = {key for key in (*fields, "地点", "负责人", "预算", "时间") if key in tail}
        if re.search(r"哪天|周几|何时|星期几|日期|发布日|上线日", query):
            asked.add("日期")
        if re.search(r"测试|要求|前提|条件", query):
            asked.add("要求")
        if asked:
            fields = sorted(asked)
    check = []
    missing = []
    hits: list[dict[str, Any]] = []
    for key in fields:
        options = groups.get(key, [])
        if len(options) != 1:
            check.append(key)
            if not options:
                missing.append(key)
            continue
        support = options[0]
        item = support.fact
        hits.append(
            {
                "id": item.source,
                "score": 1.0,
                **support.metadata(),
                "field": key,
                "value": item.value,
                "content": item.quote,
                "start": item.start,
                "end": item.start + len(item.quote),
            }
        )
    body = "\n".join(h["content"] for h in hits)
    if (
        len(hits) > min(k, policy.evidence_limit)
        or len(body) > policy.max_chars
        or estimate_tokens(body) > policy.max_tokens
    ):
        return _empty("insufficient_budget")
    return {
        "data": hits,
        "state": {
            "subject": subject,
            "check": sorted(check),
            "missing": sorted(missing),
            "status": ("partial" if hits else "uncertain") if check else "certain",
        },
    }


def task_state(
    store: CodingStore,
    policy: SearchPolicy,
    query: str,
    user: str,
    repo: str,
    k: int,
    revision: int | None,
    day: str | None,
    cache: ProjectionCache,
) -> dict[str, Any]:
    """只查明示项目的完整用户消息。分区、历史、撤销、预算任一不满足即拒绝。"""
    require_identifier(user, "user_id")
    require_optional_identifier(repo, "repo")
    if len(query) > 512 or k < 1:
        raise CodingMemoryValidationError("invalid task query or budget")
    names = _PROJECT.findall(_PREFIX.sub("", query.strip()))
    if len(names) != 1:
        raise CodingMemoryValidationError("one explicit project required")
    subject = names[0]
    scope = scope_key(user, repo)
    as_of = AsOf(revision=revision) if revision is not None else None
    clause, params = as_of_filter("c", as_of)
    with store.lock:
        epoch = store.revision(scope)
        known = epoch if revision is None else revision
        if known < history_floor(store.db, scope) or known > epoch:
            return _empty("unavailable")
        limit = min(240, policy.candidate_limit)
        rows = store.db.execute(
            "SELECT c.id,c.text,c.start,c.end,length(m.content) FROM chunks c "
            "JOIN requests r USING(user_id,request_id,session_id) "
            "JOIN messages m ON m.user_id=c.user_id AND m.id=c.message_id "
            "AND m.request_id=c.request_id AND m.session_id=c.session_id "
            "WHERE c.user_id=? AND c.role='user' AND m.role='user' "
            "AND instr(m.content,?)>0"
            + clause
            + " ORDER BY r.revision,m.ordinal,c.ordinal,c.id LIMIT ?",
            (scope, subject, *params, limit + 1),
        ).fetchall()
        if not rows or len(rows) > limit:
            return _empty("unavailable")
        ids = [str(r[0]) for r in rows]
        if not set(ids) <= authorized(store, scope, as_of, known, ids):
            return _empty("unavailable")
        gate = policy_gate(
            store.db, scope, ids, policy=policy, query=query, valid_at=day, known_rev=known
        )
        if gate.dropped or gate.rewrites or gate.notes:
            return _empty("unavailable")
        records: list[tuple[str, str]] = []
        for cid, text, start, end, size in rows:
            if start != 0 or end != size or len(text) != size:
                return _empty("incomplete")
            records.append((cid, text))
        groups = cache.project(scope, subject, records, historical=revision is not None)
        if groups is None:
            return _empty("unparsed")
        result = _render(groups, subject, query, k, policy)
        if store.revision(scope) != epoch or not set(ids) <= authorized(
            store, scope, as_of, known, ids
        ):
            return _empty("unavailable")
        return result
