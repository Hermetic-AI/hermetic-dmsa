"""在同一授权和历史坐标内，用完整的短原件核对修订、业务日期和委派。"""

from __future__ import annotations

import re
from typing import Protocol

from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.kernel import (
    delegation_focus,
    effective_focus,
    quote_focus,
    rate_focus,
    revision_focus,
    revision_prefix,
    scoped_answer,
    section_focus,
    section_location,
)
from dmsa.memory.kernel.search_trace import mark
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_recheck import CandidateSet
from dmsa.memory.kernel.verbatim_intent import clean_query

_MAX_ROWS = 240
_MAX_LENGTH = 600


class _Rule(Protocol):
    """只挑选当前请求可见的证据，不持有数据库连接。"""

    def decide(
        self, query: str, rows: dict[str, str], *, day: str | None = None
    ) -> tuple[str, ...] | None: ...


def rules(policy: SearchPolicy, query: str, day: str | None) -> tuple[_Rule, ...]:
    """仅在 01 和 05 共同启用时预筛，保留显式业务日期与系统默认日期的区别。"""
    if not (policy.scope_revision and policy.support_state) or len(query) > 512:
        return ()
    query = clean_query(query)
    return tuple(
        rule
        for rule in (
            delegation_focus,
            section_location,
            section_focus,
            revision_prefix,
            revision_focus,
            quote_focus,
            rate_focus,
            scoped_answer,
            effective_focus,
        )
        if rule.wants(query, day=day)
    )


def _window(store: CodingStore, scope: str, as_of: AsOf | None, limit: int) -> list[str]:
    """先按坐标限制分区大小。超过上限时不拿一个任意截断的窗口推断最后一次变更。"""
    clause, params = as_of_filter("c", as_of)
    rows = store.db.execute(
        "SELECT c.id FROM chunks c WHERE c.user_id=?" + clause + " LIMIT ?",
        (scope, *params, limit + 1),
    ).fetchall()
    return [] if len(rows) > limit else [str(row[0]) for row in rows]


def _signed_window(frame: ReadFrame, limit: int) -> list[str] | None:
    """明确中文事项的签署核对只计入本事项及可能的撤权，超限仍拒绝截断。"""
    match = re.match(
        r"^(?:请|我要|我想)?(?:查验|查找|查询|查|关于|针对|核对|给出|提供)"
        r"([一-鿿]{2,64}的[一-鿿]{1,32})[，,]",
        clean_query(frame.query),
    )
    if not match or not re.search("签字|签署|签批", frame.query):
        return None
    clause, params = as_of_filter("c", frame.as_of)
    # 按完整消息筛选，跨块的事项名、末行撤销、未指明事项的全局失权均不能漏掉。
    cursor = frame.store.db.execute(
        "SELECT c.id,m.content FROM chunks c JOIN messages m ON c.message_id=m.id "
        "AND c.user_id=m.user_id AND c.request_id=m.request_id AND c.session_id=m.session_id "
        "WHERE c.user_id=? AND c.role='user'" + clause,
        (frame.scope, *params),
    )
    ids = []
    for cid, raw in cursor:
        line = re.sub(r'[\s“”"]+', "", raw)
        if match[1] in line or re.search(
            r"撤|无权|签字权|不再|移交|转交|作废|失效|禁止|取消|收回|no.?longer|cannot.?sign|lost.?all",
            line,
            re.I,
        ):
            ids.append(str(cid))
            if len(ids) > limit:
                return []
    return ids


def _complete(store: CodingStore, scope: str, ids: list[str]) -> dict[str, str]:
    """只读用户完整短句，按写入顺序排列，排除切分、错绑、跨请求和多行消息。"""
    if not ids:
        return {}
    slots = ",".join("?" for _ in ids)
    rows = store.db.execute(
        "SELECT c.id,c.text FROM chunks c "
        "JOIN requests r USING(user_id,request_id,session_id) "
        "JOIN messages m ON m.user_id=c.user_id AND m.id=c.message_id "
        "AND m.request_id=c.request_id AND m.session_id=c.session_id "
        f"WHERE c.user_id=? AND c.id IN ({slots}) AND c.role='user' AND m.role='user' "
        "AND c.start=0 AND c.end=length(m.content) AND c.end<=? AND c.text=m.content "
        "ORDER BY r.revision,m.ordinal,c.ordinal,c.id",
        (scope, *ids, _MAX_LENGTH),
    )
    return {str(k): str(v) for k, v in rows if str(v).splitlines() == [v]}


def _incomplete(frame: ReadFrame, visible: list[str], rows: dict[str, str]) -> bool:
    """缺行可能正是撤回或调岗通知，不用剩下的旧授权作肯定回答。"""
    if not visible:
        return True
    slots = ",".join("?" for _ in visible)
    user_ids = frame.store.db.execute(
        f"SELECT id FROM chunks WHERE user_id=? AND id IN ({slots}) AND role='user'",
        (frame.scope, *visible),
    )
    return any(cid not in rows for (cid,) in user_ids)


def apply_focus(
    frame: ReadFrame, candidates: CandidateSet, active: tuple[_Rule, ...], day: str | None
) -> None:
    """收紧 02 之后的候选域；返回的整组还需在常规装包后逐字复核。"""
    if not active:
        return
    limit = min(_MAX_ROWS, frame.policy.candidate_limit)
    ids = _signed_window(frame, limit) if delegation_focus in active else None
    if ids is None:
        ids = _window(frame.store, frame.scope, frame.as_of, limit)
    frame.verify(ids)
    visible = [cid for cid in ids if cid in frame]
    # 分区窗口不完整时仍须走空集裁决，普通排序可能带回邻区或已撤销的旧值。
    if not visible and not any(
        r in active for r in (delegation_focus, section_focus, section_location, revision_prefix)
    ):
        return
    gate = policy_gate(
        frame.store.db,
        frame.scope,
        visible,
        policy=frame.policy,
        query=frame.query,
        valid_at=frame.day,
        known_rev=frame.known,
    )
    blocked = gate.dropped.union(gate.rewrites, gate.notes)
    rows = _complete(frame.store, frame.scope, [i for i in visible if i not in blocked])
    query = clean_query(frame.query)
    for rule in active:
        # 没有日期的当前值问题沿用查询上下文的当天。正文中的月日不补机器年份。
        when = frame.day if rule is revision_focus and effective_focus not in active else day
        if rule is revision_prefix:
            rev = frame.as_of.revision if frame.as_of else None
            selected = revision_prefix.decide(query, rows, day=when, revision=rev)
        else:
            selected = rule.decide(query, rows, day=when)
        if (
            rule in (delegation_focus, revision_prefix, section_location)
            or (rule in (section_focus, quote_focus) and selected)
        ) and _incomplete(frame, visible, rows):
            selected = ()
        if selected is None:
            continue
        capacity = min(frame.top_k, frame.policy.evidence_limit)
        if len(selected) > capacity:
            mark("focus", selected, "item_limit")
        if len(selected) > capacity or not rows.keys() >= set(selected):
            selected = ()
        frame.focus = {cid: rows[cid] for cid in selected}
        frame.allowed_ids = frozenset(frame.focus)
        candidates.ranks.clear()
        candidates.ranks.update({cid: 1 / (60 + i) for i, cid in enumerate(frame.focus, 1)})
        return


# FTS5 三字索引覆盖不到的中文主题。只有首轮完全无命中时才用，避免弱匹配挤掉首轮。
_INSTRUCTIONS = (
    "什么 哪个 哪些 怎么 如何 多少 请问 使用 可以 是否 需要 只取 仅取 只给 给出 适用 "
    "只查 提供 请查 只要 记录 场景 查询 摘录 摘出 查找 要求 说明 相关 原文 完整 "
    "条件 限制 信息 方式 依据 例外 目前 当前 地点 时间 哪里 默认 只列 我的"
)
_COMMON = frozenset(_INSTRUCTIONS.split())


def short_matches(
    store: CodingStore, scope: str, query: str, policy: SearchPolicy, as_of: AsOf | None
) -> tuple[str, ...]:
    """对小分区内的短消息做一次中文双字匹配；命中仍须走完整的首轮筛选。"""
    if not (policy.scope_revision and policy.support_state) or len(query) > 180:
        return ()
    terms = {
        word[i : i + 2] for word in re.findall(r"[一-鿿]{2,}", query) for i in range(len(word) - 1)
    } - _COMMON
    if not terms:
        return ()
    ids = _window(store, scope, as_of, min(_MAX_ROWS, policy.candidate_limit))
    rows = _complete(store, scope, ids)
    scores = {cid: sum(t in text for t in terms) for cid, text in rows.items()}
    best = max(scores.values(), default=0)
    # 明确允许无证留空时，只有一个孤立短词不能区分同类的相邻字段。
    if best < 2 and re.search(r"留空|返回空|无则不答", query):
        return ()
    return tuple(cid for cid in rows if best and scores[cid] == best)
