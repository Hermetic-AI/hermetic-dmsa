"""按历史触发条件筛选修法，保留可追溯的区分检查。"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping

from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.kernel.observations import DENIED, PAIR, parse_observations
from dmsa.memory.kernel.selector import CHECK

Candidate = tuple[str, float, Mapping[str, object]]

_COMPONENT = re.compile(r"\bcach(?:e|ing)\b|缓存", re.I)
_SHARED = re.compile(
    r"\b(?:two|different|multiple) tenants?\b.*\b(?:same|shar\w*)\b.*\bsku\b"
    r"|跨租户.{0,18}(?:同一|相同).{0,10}(?:sku|商品编号)",
    re.I,
)
_EXPIRY = re.compile(r"\b(?:ttl|expired?|expiration|expiry|backoff)\b|过期|退避", re.I)
_SINGLE = re.compile(r"\b(?:same|single|one) tenant\b|同一租户|单租户", re.I)


def _passing_checks(group: list[Candidate]) -> list[tuple[Candidate, str]]:
    """以同一命名检查最后可见的工具结果为准。"""
    latest: dict[str, tuple[Candidate, str]] = {}
    for entry in sorted(group, key=_source_order):
        if entry[2]["role"] != "tool":
            continue
        for line in str(entry[2]["text"]).splitlines():
            names = CHECK.findall(line)
            verdict = line_verdict(line)
            if len(names) == 1 and verdict and not DENIED.search(line):
                latest[names[0]] = (entry, verdict)
    return [(entry, name) for name, (entry, verdict) in latest.items() if verdict == "PASSED"]


def _source_order(entry: Candidate) -> tuple[int, int]:
    """同一请求中按消息及切片位置检查先失败后通过。"""
    return int(str(entry[2]["message_index"])), int(str(entry[2]["start"]))


def _assessment(query: str, group: list[Candidate]) -> tuple[bool, Candidate | None, str] | None:
    """结构化观测按组件和键值核对，兼容自然语言的缓存隔离案例。"""
    facts = [
        (entry, observation)
        for entry in sorted(group, key=_source_order)
        if entry[2]["role"] == "tool"
        for line in str(entry[2]["text"]).splitlines()
        for observation in parse_observations(line)
        if observation.expected is not None
    ]
    query_fields = dict(PAIR.findall(query))
    metric = query_fields.pop("metric", None)
    expected = query_fields.pop("expected", None)
    actual = query_fields.pop("actual", None)
    declared_metrics = {observation.metric for _, observation in facts}
    if metric is not None and declared_metrics:
        relevant = [(entry, obs) for entry, obs in facts if obs.metric == metric]
        if not relevant:
            return False, None, "Insufficient evidence: historical component differs."
        matching = [
            (entry, obs)
            for entry, obs in relevant
            if dict(obs.conditions) == query_fields
            and (expected is None or expected == obs.expected)
        ]
        latest_by_expected = {obs.expected: obs for _, obs in matching}
        if any(
            not obs.passed
            and (actual is None or actual == obs.actual)
            and latest_by_expected[obs.expected].passed
            for _, obs in matching
        ):
            return True, None, ""
        return (
            False,
            relevant[0][0],
            "Insufficient evidence: reproduce with the current conditions and compare "
            "expected with actual.",
        )

    if not _COMPONENT.search(query):
        return None
    reported = any(
        entry[2]["role"] in ("user", "tool")
        and any(
            _SHARED.search(line) and not DENIED.search(line)
            for line in str(entry[2]["text"]).splitlines()
        )
        for entry in group
    )
    if not reported:
        return None
    checks = [
        (entry, name)
        for entry, name in _passing_checks(group)
        if "tenant" in name.lower() and "isolat" in name.lower()
    ]
    if _EXPIRY.search(query) or _SINGLE.search(query):
        return (
            False,
            None,
            "Insufficient evidence: tenant isolation does not establish expiry or "
            "same-tenant behavior.",
        )
    if _SHARED.search(query) and not DENIED.search(query) and checks:
        return True, None, ""
    check = checks[0][0] if checks else None
    return (
        False,
        check,
        "Insufficient evidence: write the same SKU under two tenants and read both back. "
        "Then repeat within one tenant with an expired entry to isolate an expiry issue.",
    )


def qualify(query: str, ranked: list[Candidate]) -> list[Candidate]:
    """按写入请求关联观测与检查，拒答时只交付有来源的诊断说明。"""
    groups: dict[str, list[Candidate]] = defaultdict(list)
    for entry in ranked:
        groups[str(entry[2]["request_id"])].append(entry)
    accepted: dict[str, Candidate] = {}
    diagnostics: dict[str, Candidate] = {}
    for group in groups.values():
        assessment = _assessment(query, group)
        if assessment is None or assessment[0]:
            accepted.update((entry[0], entry) for entry in group)
            continue
        _, check, note = assessment
        cid, score, source = check or group[0]
        diagnostics[cid] = (cid, score, {**source, "text": note, "diagnostic_only": True})
    return [
        accepted[entry[0]] if entry[0] in accepted else diagnostics[entry[0]]
        for entry in ranked
        if entry[0] in accepted or entry[0] in diagnostics
    ]
