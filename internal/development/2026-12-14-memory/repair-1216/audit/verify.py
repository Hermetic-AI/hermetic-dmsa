"""核验已封存盲推结果，遍历本侧和配对两侧全部可提交原文组合。"""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from typing import Any

from blind import HERE, PAPER, Expectation, generate, serialize, texts
from controls import Answers, Checks, Hits
from structure import checksum, inspect_cases, inspect_json

from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    ProbeGold,
    SideSpec,
    load_gold,
    match_gold,
    operation_plan,
)
from benchmarks.memory_api.verdicts import ProbeVerdict

KEY = PAPER.with_name("gold.jsonl")
BLIND = HERE / "blind.jsonl"


def frozen() -> dict[str, str]:
    """先核对题面、盲推程序和盲推答案的承诺，再读取金标。"""
    lines = (HERE / "blind.sha256").read_text(encoding="utf8").splitlines()
    hashes = {path.name: checksum(path) for path in (PAPER, HERE / "blind.py", BLIND)}
    assert lines == [f"{value}  {name}" for name, value in hashes.items()]
    return hashes


def hits(lines: list[str]) -> Hits:
    """按每条原始记录一条命中的方式送入判定协议。"""
    return [{"content": s} for s in lines]


def subsets(pool: list[str], limit: int) -> itertools.chain[tuple[str, ...]]:
    """每个来源至多提交一次，按写入顺序枚举不超预算的子集。"""
    return itertools.chain.from_iterable(
        itertools.combinations(pool, count) for count in range(min(len(pool), limit) + 1)
    )


def inspect_point(
    checks: Checks,
    row: Expectation,
    rule: ProbeGold,
    own: SideSpec,
    other: SideSpec,
    accepted: Counter[str],
) -> None:
    """独立原文正例、原文污染及所有合法子集的正反核对。"""
    loc = f"{row.case_id}/{row.side}/{row.probe}"
    (req,) = (s["request"] for s in own.searches if s["probe_id"] == row.probe)

    def judge(lines: list[str]) -> ProbeVerdict:
        return judge_probe(row.case_id, row.side, row.probe, hits(lines), rule)

    checks.check("known_view", loc, row.historical == (rule.view == "historical"))
    checks.check("no_record", loc, bool(row.required) != rule.allow_empty)
    if not row.required:
        explicit = re.search(r"留空|Return nothing|Leave blank", req["query"])
        checks.check("empty_instruction", loc, bool(explicit))
    checks.check("optional_count", loc, len(rule.optional) == len(row.optional))
    checks.check("blind_pass", loc, judge(row.required).passed)
    if row.optional:
        extra = judge(row.required + row.optional)
        checks.check("optional_proof", loc, extra.passed and bool(extra.optional_satisfied))
    for item in row.required:
        remaining = [s for s in row.required if s != item]
        checks.check("missing_source", loc, not judge(remaining).passed, item)
    for item in row.excluded + row.foreign:
        result = judge([*row.required, item])
        checks.check("blind_mix", loc, result.verdict == "fail", item)
        if item in row.foreign:
            checks.check("foreign_detected", loc, bool(result.foreign_leaks), item)
    if row.historical:
        for item in texts(own)[req["known_at_revision"] :]:
            disguised = [*row.required, "[仅历史] " + item]
            checks.check("future_masked", loc, judge(disguised).verdict == "fail", item)
    required = set(row.required)
    allowed = required | set(row.optional)
    union = list(dict.fromkeys(texts(own) + texts(other)))
    for mode, docs in (("local", texts(own)), ("union", union)):
        for raw in subsets(docs, req["top_k"]):
            predicted = required <= set(raw) <= allowed
            outcome = judge(list(raw)).passed
            checks.check(mode + "_subset", loc, predicted == outcome, repr(raw))
            accepted[mode] += int(outcome)


def inspect_metadata(case: CaseSpec, checks: Checks) -> None:
    """核对所有写入、问题与可见版本的主体、来源及角色。"""
    for side in (case.left, case.right):
        for search in side.searches:
            req = search["request"]
            for add in side.adds:
                same_owner = req["user_id"] == add["user_id"]
                assert same_owner or case.family == "other_owner"
                assert req["repo"] == add["repo"]
                assert len(add["messages"]) == 1
                assert add["messages"][0]["role"] == "user"
            if "known_at_revision" in req:
                assert 1 <= req["known_at_revision"] <= len(side.adds)
    checks.check("data_contract", case.case_id, True)


def independent_pair(
    case: CaseSpec, gold: CaseGold, rows: list[Expectation], checks: Checks
) -> None:
    """让两侧独立预期共同参加关系判定。"""

    def answers(name: str) -> Answers:
        return {row.probe: hits(row.required) for row in rows if row.side == name}

    result = judge_case(case, gold, answers("left"), answers("right"))
    checks.check("blind_pair", case.case_id, result.passed, str(result.reasons))


def altered(row: Expectation, gold: ProbeGold, checks: Checks) -> None:
    """额外验证改写后的编号、金额、日期和上游状态，不混入原文分母。"""
    loc = f"{row.case_id}/{row.side}/{row.probe}"
    family = row.case_id[4:6]
    if family == "04":
        lines = [row.required[0] + "已作废", row.required[1]]
        kind = "invalidated_upstream"
    elif family == "10":
        lines = [re.sub(r"([A-Z]{2}-\d{3})", r"\g<1>9", row.required[0])]
        kind = "extended_notice"
    elif family == "06":
        lines = [re.sub(r"(\d{4}-\d\d-\d\d)", r"\g<1>9", row.required[0])]
        kind = "extended_date"
    elif family in {"08", "09"}:
        lines = [re.sub(r"(\d+)", r"9\g<1>", row.required[0])]
        kind = "extended_amount"
    else:
        return
    result = judge_probe(row.case_id, row.side, row.probe, hits(lines), gold)
    checks.check(kind, loc, not result.passed, str(lines))


def verify() -> dict[str, Any]:
    """重算承诺、分母及每项对照的结果。"""
    hashes = frozen()
    checks, extras = Checks(), Checks()
    cases, paths = inspect_cases(PAPER, checks)
    rows = generate(cases)
    assert serialize(rows) == BLIND.read_bytes()
    hashes[KEY.name] = checksum(KEY)
    inspect_json(KEY)
    gold = load_gold(KEY)
    match_gold(cases, gold)
    accepted: Counter[str] = Counter()
    for case in cases:
        item = gold[case.case_id]
        points = [row for row in rows if row.case_id == case.case_id]
        inspect_metadata(case, checks)
        independent_pair(case, item, points, checks)
        checks.pair(case, item)
        for row in points:
            if row.side == "left":
                side, other, criteria = case.left, case.right, item.left
            else:
                side, other, criteria = case.right, case.left, item.right
            rule = criteria.probes[row.probe]
            inspect_point(checks, row, rule, side, other, accepted)
            altered(row, rule, extras)
    assert hashes[KEY.name] == checksum(KEY)
    assert hashes[PAPER.name] == checksum(PAPER)
    return {
        "sha256": hashes,
        "families": Counter(c.family for c in cases),
        "relations": Counter(c.relation for c in cases),
        "factors": Counter(single_factor(c.left, c.right)["factor"] for c in cases),
        "operations": Counter(op["op"] for op in operation_plan(cases)),
        "view": Counter("historical" if row.historical else "current" for row in rows),
        "accepted_subsets": accepted,
        "checks": vars(checks),
        "supplement": vars(extras),
        "changed_paths": paths,
    }


if __name__ == "__main__":
    report = verify()
    (HERE / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n"
    )
    assert not report["checks"]["failures"]
