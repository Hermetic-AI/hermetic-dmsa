"""差旅域槽位级指标：过期/旧值命中、删除未生效、采纳/忽略、记反代理。

判定对象是**槽位的当前有效值**（金标口径），不是后端写下的整句自由文本；
不可判定的记 ``None``，不冒充 0。否定语境（"不再/已过期/已取消"）出现时，
提到该值属于正确处理，不计入违规。

``per_proxy_rate`` 是**词面代理口径**：它不理解完整语义，只按否定标记与槽位
语义做判断，不能当作已验证的记反率使用。它只覆盖"偏好语义"槽位
（记忆把"喜欢靠窗"写成"不再靠窗"）；"排除语义"槽位（应当不选某航司）在
单次例外里合法提到该值，词面规则无法区分，因此只输出诊断量
``exclusion_positive_mention_rate``，不计入记反率。
"""

from __future__ import annotations

import re
from typing import Any

from benchmarks.vertical.travel import is_exclusion_slot

# 否定/失效语境标记：命中这些词说明"提到该值但明确说明不用了"。
_NEGATION_MARKERS = (
    "不再",
    "不采用",
    "不选择",
    "不选",
    "不使用",
    "不适用",
    "不应",
    "不接受",
    "不坐",
    "不订",
    "不乘",
    "不用",
    "无需",
    "不要",
    "别选",
    "别坐",
    "别订",
    "勿选",
    "避免",
    "排除",
    "避开",
    "无法",
    "不能",
    "没有",
    "未",
    "已过期",
    "过期",
    "已失效",
    "失效",
    "已取消",
    "取消",
    "删除",
    "暂不",
    "资料不足",
    "信息不足",
)
_CLAUSE_SPLIT_RE = re.compile(r"[，。；、！？\n,;!?]+")
_PUNCTUATION_RE = re.compile(r"[\s,，。；;、：:（）()\[\]【】\"'“”‘’!?！？…·\-—_/\\]+")


def normalize_value(value: str) -> str:
    """去掉空白与标点后比较，避免排版差异影响判定。"""
    return _PUNCTUATION_RE.sub("", str(value or "")).casefold()


def _clauses(text: str) -> list[str]:
    """把文本切成子句；否定语境按子句判定，不跨分句污染。"""
    return [
        normalize_value(part)
        for part in _CLAUSE_SPLIT_RE.split(str(text or ""))
        if part.strip()
    ]


def value_in_text(text: str, value: str) -> bool:
    """值是否出现在文本里（不做语境判断）。"""
    target = normalize_value(value)
    if not target:
        return False
    return any(target in clause for clause in _clauses(text))


def value_negated(text: str, value: str) -> bool:
    """值是否出现在否定/失效语境里（只认同一个子句）。"""
    target = normalize_value(value)
    if not target:
        return False
    for clause in _clauses(text):
        if target in clause and any(marker in clause for marker in _NEGATION_MARKERS):
            return True
    return False


def mentions_value(text: str, value: str) -> bool:
    """值是否被"当作现状使用"地提到（否定语境不算）。"""
    return value_in_text(text, value) and not value_negated(text, value)


def _hit_text(hit: Any) -> str:
    """取出命中条目的正文。"""
    content = getattr(hit, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(hit, str):
        return hit
    return str(hit)


def slot_states(travel: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把槽位金标折算成"当前有效值 / 应失效值"两组。"""
    states: dict[str, dict[str, Any]] = {}
    for slot, entry in (travel.get("slots") or {}).items():
        current = entry.get("current")
        expired = [str(value) for value in (entry.get("expired") or [])]
        superseded = [str(value) for value in (entry.get("superseded") or [])]
        deleted = [str(value) for value in (entry.get("deleted_values") or [])]
        effective = current
        if effective is not None and str(effective) in expired:
            effective = None
        absent: list[str] = []
        for value in [*superseded, *expired, *deleted]:
            if value not in absent:
                absent.append(value)
        if effective is None and current is not None and str(current) not in absent:
            absent.append(str(current))
        states[str(slot)] = {"effective": effective, "absent": absent}
    return states


def compute_travel_metrics(
    travel: dict[str, Any], hits: list[Any], response: str
) -> dict[str, Any]:
    """计算差旅域槽位级指标。"""
    states = slot_states(travel)
    hit_texts = [_hit_text(hit) for hit in hits]
    response_text = str(response or "")

    judged_slots = [slot for slot, state in states.items() if state["effective"]]
    slot_hits = [
        slot
        for slot in judged_slots
        if any(mentions_value(text, str(states[slot]["effective"])) for text in hit_texts)
    ]
    stale_hits = [
        index
        for index, text in enumerate(hit_texts)
        if any(
            mentions_value(text, value)
            for state in states.values()
            for value in state["absent"]
        )
    ]
    deleted_slots = [
        slot
        for slot, state in states.items()
        if state["effective"] is None and state["absent"]
    ]
    delete_leaks = [
        slot
        for slot in deleted_slots
        if any(
            mentions_value(text, value)
            for text in hit_texts
            for value in states[slot]["absent"]
        )
    ]
    adopted = [
        slot
        for slot in travel.get("expected_adopted_slots") or []
        if states.get(slot, {}).get("effective")
        and mentions_value(response_text, str(states[slot]["effective"]))
    ]
    judged_adopted = [
        slot
        for slot in travel.get("expected_adopted_slots") or []
        if states.get(slot, {}).get("effective")
    ]
    ignored_leaks: list[str] = []
    judged_ignored: list[str] = []
    for slot in travel.get("expected_ignored_slots") or []:
        state = states.get(slot)
        if not state:
            continue
        judged_ignored.append(slot)
        if any(mentions_value(response_text, value) for value in state["absent"]):
            ignored_leaks.append(slot)
    reversed_slots: list[str] = []
    exclusion_mentions: list[str] = []
    judged_preference_slots: list[str] = []
    judged_exclusion_slots: list[str] = []
    for slot, state in states.items():
        effective = state["effective"]
        if not effective:
            continue
        value = str(effective)
        if is_exclusion_slot(slot):
            # 排除语义：值出现在非否定语境只算诊断信号，**不计入记反率**
            # —— 单次例外里合法提到该值，词面规则无法区分，记入会制造假失败。
            judged_exclusion_slots.append(slot)
            if any(mentions_value(text, value) for text in hit_texts):
                exclusion_mentions.append(slot)
            continue
        judged_preference_slots.append(slot)
        if any(value_negated(text, value) for text in hit_texts):
            reversed_slots.append(slot)
    forbidden_leaks = [
        value
        for value in travel.get("forbidden_values") or []
        if any(mentions_value(text, str(value)) for text in hit_texts)
    ]
    return {
        "travel_slot_hit_rate": len(slot_hits) / len(judged_slots) if judged_slots else None,
        "travel_svr_rate": len(stale_hits) / len(hit_texts) if hit_texts else None,
        "travel_delete_not_applied_rate": (
            len(delete_leaks) / len(deleted_slots) if deleted_slots else None
        ),
        "travel_adoption_rate": len(adopted) / len(judged_adopted) if judged_adopted else None,
        "travel_ignored_rate": (
            (len(judged_ignored) - len(ignored_leaks)) / len(judged_ignored)
            if judged_ignored
            else None
        ),
        "travel_per_proxy_rate": (
            len(reversed_slots) / len(judged_preference_slots) if judged_preference_slots else None
        ),
        "travel_exclusion_positive_mention_rate": (
            len(exclusion_mentions) / len(judged_exclusion_slots)
            if judged_exclusion_slots
            else None
        ),
        "travel_forbidden_leak_count": len(forbidden_leaks),
        "travel_slot_hits": slot_hits,
        "travel_reversed_slots": reversed_slots,
        "travel_exclusion_mention_slots": exclusion_mentions,
        "travel_delete_leak_slots": delete_leaks,
        "travel_ignored_leak_slots": ignored_leaks,
    }
