"""D 批盲审的裁判正反例，完整原句、单组缺失、禁值和历史标记分开核实。"""

from __future__ import annotations

from collections import Counter

from checks import Rows, check

from benchmarks.memory_api.judge import ProbeVerdict, judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, match_gold

Sources = dict[str, dict[str, dict[str, list[str]]]]


def probe(
    cid: str,
    name: str,
    pid: str,
    rows: list[str],
    docs: list[str],
    rule: ProbeGold,
    stats: Counter[str],
) -> Rows:
    """以独立选择的原句或空档作答，再逐条破坏必要条件并校验判因。"""
    key = f"{cid}/{name}/{pid}"

    def verdict(parts: list[str]) -> ProbeVerdict:
        """只使用正式逐点裁判。"""
        return judge_probe(cid, name, pid, [{"content": t} for t in parts], rule)

    check(verdict(rows).passed, f"{key} 原文应通过")
    check(rule.allow_empty == (not rows), f"{key} 空档标注")
    stats["probes"] += 1
    stats[rule.view] += 1
    if rows:
        check(verdict([]).verdict == "fail", f"{key} 空数组")
        stats["nonempty"] += 1
    else:
        check(all(verdict([d]).verdict == "fail" for d in docs), f"{key} 空档有返回")
        stats["empty_only"] += 1
    for group in rule.required:
        pieces = rows.copy()
        for term in group:
            pieces = [t.replace(term, "") for t in pieces]
        bad = verdict(pieces)
        check(
            bad.verdict == "fail" and "|".join(group) in bad.missing_groups,
            f"{key} 逐组抽取 {group}",
        )
        stats["missing_required"] += 1
        stats["missing_required_also_overlap"] += int(len(bad.missing_groups) > 1)
        if bad.limit_missing:
            stats["missing_required_also_limit"] += 1
    for i in range(len(rows)):
        check(verdict(rows[:i] + rows[i + 1 :]).verdict == "fail", f"{key} 缺失一条依据")
        stats["missing_row"] += 1
    for token in rule.limit_tokens:
        bad = verdict([t.replace(token, "") for t in rows])
        check(bad.verdict == "fail" and token in bad.limit_missing, f"{key} 限制语 {token}")
        stats["missing_limit"] += 1
        if bad.missing_groups:
            stats["missing_limit_also_required"] += 1
    for attr, values in (
        ("stale_leaks", rule.forbidden_current),
        ("scope_violations", rule.forbidden_scoped),
        ("foreign_leaks", rule.forbidden_foreign),
    ):
        for value in values:
            bad = verdict([*rows, value])
            check(bad.verdict == "fail" and getattr(bad, attr) == (value,), f"{key} 夹带 {attr}")
            stats[attr] += 1
            marked = verdict([*rows, "[仅历史] " + value])
            if attr == "stale_leaks":
                check(marked.passed == bool(rows) and not marked.stale_leaks, key)
            else:
                check(not marked.passed and getattr(marked, attr) == (value,), key)
            stats["marked_bans"] += 1
            matching = [doc for doc in docs if value in doc]
            check(bool(matching), f"{key} 禁值来源")
            for doc in matching:
                check(not verdict([*rows, doc]).passed, f"{key} 原文夹带 {value}")
    return [{"content": t} for t in rows]


def exercise(
    cases: list[CaseSpec], answers: dict[str, CaseGold], evidence: Sources
) -> dict[str, int]:
    """逐点判定，再核对两侧联合可解性。"""
    match_gold(cases, answers)
    stats: Counter[str] = Counter()
    for case in cases:
        cid = case.case_id
        entry = answers[cid]
        results = []
        for name, side, rules in (
            ("left", case.left, entry.left),
            ("right", case.right, entry.right),
        ):
            docs = [str(m["content"]) for a in side.adds for m in a["messages"]]
            hits = {}
            for p in side.searches:
                pid = p["probe_id"]
                parts = evidence[cid][name][pid]
                check(len(parts) <= p["request"].get("top_k", 5), cid)
                check(all(text in docs for text in parts), cid)
                hits[pid] = probe(cid, name, pid, parts, docs, rules.probes[pid], stats)
            results.append(hits)
        verdict = judge_case(case, entry, results[0], results[1])
        check(verdict.passed, f"{cid} 整对关系")
        stats["pairs"] += 1
    return dict(stats)
