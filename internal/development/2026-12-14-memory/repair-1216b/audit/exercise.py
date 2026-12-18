"""基于盲推证据的裁判正反对照，不调用产品或模型。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any

from panel import ensure, texts

from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, SideSpec, match_gold

Hits = list[dict[str, Any]]


def hits(rows: Iterable[str]) -> Hits:
    """保留每条原文完整内容和原始顺序。"""
    return [{"content": row} for row in rows]


def witnesses(rows: list[str], group: tuple[str, ...]) -> set[int]:
    """找出所有包含某组原值的消息。"""
    return {
        i
        for i, row in enumerate(rows)
        if any(token.casefold() in row.casefold() for token in group)
    }


def check_probe(
    key: tuple[str, str, str],
    side: SideSpec,
    anticipated: ProbeGold,
    target: ProbeGold,
    tally: Counter[str],
) -> Hits:
    """检验原文可解性，再逐一混入错误原文、删去必要组或限制语。"""
    rows = texts(side)
    required = [witnesses(rows, group) for group in anticipated.required]
    ensure(all(required), f"missing support {key}")
    sources = set().union(*required) if required else set()
    positive = [row for i, row in enumerate(rows) if i in sources]
    tally["probes"] += 1
    if anticipated.view == "historical":
        tally["historical"] += 1
    if anticipated.allow_empty:
        tally["no_answer"] += 1
    actual = judge_probe(*key, hits(positive), target)
    ensure(actual.passed, f"positive {key} {actual.reasons}")
    if required:
        ensure(not judge_probe(*key, [], target).passed, f"empty {key}")
        tally["empty_rejected"] += 1
    for indexes in required:
        reduced = [row for i, row in enumerate(rows) if i in sources - indexes]
        ensure(not judge_probe(*key, hits(reduced), target).passed, f"missing {key}")
        tally["group_dropped"] += 1
    for token in anticipated.limit_tokens:
        removed = [row.replace(token, "") for row in positive]
        ensure(removed != positive, f"limit not present {key}")
        ensure(not judge_probe(*key, hits(removed), target).passed, f"limit {key}")
        tally["limit_dropped"] += 1
    wrong: set[int] = set()
    for label, tokens in (
        ("stale", anticipated.forbidden_current),
        ("scope", anticipated.forbidden_scoped),
        ("foreign", anticipated.forbidden_foreign),
    ):
        for token in tokens:
            banned = witnesses(rows, (token,))
            ensure(bool(banned), f"absent ban {key} {token}")
            wrong.update(banned)
            for i in banned:
                mixed = hits([*positive, rows[i]])
                observed = judge_probe(*key, mixed, target)
                flags = {
                    "stale": observed.stale_leaks,
                    "scope": observed.scope_violations,
                    "foreign": observed.foreign_leaks,
                }
                flagged = [marker for marker, terms in flags.items() if terms]
                ensure(not observed.passed and len(flagged) == 1, f"mixed {key} {label} {i}")
                if label != flagged[0]:
                    ensure("foreign" not in (label, flagged[0]), f"wrong ownership {key}")
                    tally[f"category_{label}_to_{flagged[0]}"] += 1
                tally[f"mixed_{label}"] += 1
    for i in set(range(len(rows))) - sources:
        ensure(not judge_probe(*key, hits([rows[i]]), target).passed, f"wrong {key} {i}")
        tally["single_wrong_rejected"] += 1
        if i not in wrong:
            tally["unclassified_other"] += 1
    return hits(positive)


def exercise(
    cases: list[CaseSpec],
    inferred: dict[str, CaseGold],
    target: dict[str, CaseGold],
) -> dict[str, int]:
    """逐对、逐点同时核对双侧关系和错误拒绝。"""
    match_gold(cases, inferred)
    match_gold(cases, target)
    tally: Counter[str] = Counter()
    for case in cases:
        key = case.case_id
        expected, answer = inferred[key], target[key]
        responses: list[dict[str, Hits]] = []
        for name, side, prior, truth in (
            ("left", case.left, expected.left, answer.left),
            ("right", case.right, expected.right, answer.right),
        ):
            answers = {}
            for pid, assumed in prior.probes.items():
                answers[pid] = check_probe(
                    (key, name, pid), side, assumed, truth.probes[pid], tally
                )
            responses.append(answers)
        verdict = judge_case(case, answer, responses[0], responses[1])
        ensure(verdict.passed, f"pair {key} {verdict.reasons}")
        tally["pairs"] += 1
    return dict(tally)
