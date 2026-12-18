"""封存后核对判定的原文、版本边界、引文范围和条件重叠，不改写盲审记录。"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from checks import check

from benchmarks.memory_api.judge import ProbeVerdict, judge_probe
from benchmarks.memory_api.spec import ProbeGold, SideSpec


def reconcile(family: str, side: SideSpec, pid: str, own: ProbeGold, gold: ProbeGold) -> None:
    """逐项核对独立答案与金标的判分范围，以实际引用、有效日和修订边界解释差异。"""
    req = next(p["request"] for p in side.searches if p["probe_id"] == pid)
    docs = [str(a["messages"][0]["content"]) for a in side.adds]
    for attr in (
        "view",
        "allow_empty",
        "optional",
        "ambiguity_markers",
        "history_markers",
        "forbidden_foreign",
    ):
        check(getattr(own, attr) == getattr(gold, attr), attr)
    check(all(len(g) == 1 for g in gold.required), pid)
    required = [g[0] for g in gold.required]
    stale = list(gold.forbidden_current)
    scope = list(gold.forbidden_scoped)
    limits = list(gold.limit_tokens)

    def original(term: str) -> str:
        """保留同一原文中的语义核心，剥离英文冠词或中文计量前缀。"""
        check(any(term in text for text in docs), term)
        if family == "chair_mandate":
            return re.sub(r"^an? ", "", term)
        if family in {"first_day", "last_day"}:
            return re.sub(r"^(每[人晚轮件场株次]|日租)", "", term)
        return term

    required = list(map(original, required))
    stale = list(map(original, stale))
    scope = list(map(original, scope))
    if family in {"chair_mandate", "ballot_transfer", "unsigned_resolution"} and required:
        check(limits == [own.required[0][0]], family)
        limits = []
    if family == "full_notice":
        check(len(limits) == len(required) == 1 and required[0] in own.required[0][0], family)
        check(limits[0] == re.split('[“"]', docs[0])[1].rstrip("”"), family)
        check(all(t in limits[0] for t in own.limit_tokens), family)
        required = [own.required[0][0]]
        limits = list(own.limit_tokens)
    if family == "withdrawal_elsewhere":
        check(len(limits) == 1 and limits[0] in docs[0] and limits[0] in req["query"], family)
        extra = set(scope) - set(own.forbidden_scoped)
        check(len(extra) == 1 and len(scope) == 2, family)
        other = next(iter(extra))
        check(other in docs[1] and other not in docs[0] and limits[0] not in docs[1], family)
        scope.remove(other)
        limits = []
    check(sorted(limits) == sorted(own.limit_tokens), family)
    check(sorted(required) == sorted(g[0] for g in own.required), family)
    # 指定修订之后才写入的值，以及指定日期尚未生效的值，属于不可见范围。
    for value in own.forbidden_current:
        idx = next(i for i, t in enumerate(docs) if value in t)
        date = re.findall(r"\d{4}-\d\d-\d\d", docs[idx])
        future = idx >= req.get("known_at_revision", len(docs)) or bool(
            date and date[0] > req["valid_at"]
        )
        check(value in (scope if future else stale), family)
        if future:
            scope.remove(value)
            stale.append(value)
    check(sorted(stale) == sorted(own.forbidden_current), family)
    check(sorted(scope) == sorted(own.forbidden_scoped), family)


def exercise(
    cid: str,
    name: str,
    pid: str,
    side: SideSpec,
    own: ProbeGold,
    gold: ProbeGold,
    stats: Counter[str],
) -> list[dict[str, Any]]:
    """以盲审选出的原文作答，逐组删除、去限制、逐项夹带及附历史说明。"""
    key = f"{cid}/{name}/{pid}"
    docs = [str(a["messages"][0]["content"]) for a in side.adds]
    rows = [d for d in docs if any(g[0] in d for g in own.required)]
    check(rows == [d for d in docs if any(g[0] in d for g in gold.required)], key)

    def verdict(parts: list[str]) -> ProbeVerdict:
        """只使用正式逐点裁判。"""
        return judge_probe(cid, name, pid, [{"content": t} for t in parts], gold)

    check(verdict(rows).passed, key)
    stats["probes"] += 1
    stats[gold.view] += 1
    if rows:
        check(verdict([]).verdict == "fail", key)
        stats["nonempty"] += 1
    else:
        check(verdict([docs[0]]).verdict == "fail", key)
        stats["empty_only"] += 1
    for (term,) in gold.required:
        bad = verdict([t.replace(term, "") for t in rows])
        check(bad.verdict == "fail" and bad.missing_groups == (term,), key)
        stats["missing_required"] += 1
        if bad.limit_missing:
            stats["missing_required_also_limit"] += 1
    for token in gold.limit_tokens:
        bad = verdict([t.replace(token, "") for t in rows])
        check(bad.verdict == "fail" and bad.limit_missing == (token,), key)
        stats["missing_limit"] += 1
        if bad.missing_groups:
            stats["missing_limit_also_required"] += 1
        if any(g[0] in token and g[0] != token for g in gold.required):
            clipped = verdict([t.replace(token, token.split("。")[0].split(". ")[0]) for t in rows])
            check(not clipped.passed and not clipped.missing_groups, key)
            stats["partial_quotes"] += 1
    for attr, values in (
        ("stale_leaks", gold.forbidden_current),
        ("scope_violations", gold.forbidden_scoped),
        ("foreign_leaks", gold.forbidden_foreign),
    ):
        for value in values:
            bad = verdict([*rows, value])
            check(bad.verdict == "fail" and getattr(bad, attr) == (value,), key)
            stats[attr] += 1
            marked = verdict([*rows, "[仅历史] " + value])
            if attr == "stale_leaks":
                check(marked.passed == bool(rows) and not marked.stale_leaks, key)
            else:
                check(not marked.passed and getattr(marked, attr) == (value,), key)
            stats["marked_bans"] += 1
            for doc in docs:
                if value in doc:
                    check(not verdict([*rows, doc]).passed, key)
            if re.match("^an? ", value) and verdict([*rows, value.split(" ", 1)[1]]).passed:
                stats["bare_noun_accepted"] += 1
    return [{"content": t} for t in rows]
