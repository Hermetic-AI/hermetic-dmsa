"""只核对冻结文本和正式裁判，不发起检索，不写入结果。"""

import hashlib
from collections import Counter
from itertools import combinations
from typing import Any

from build import generate
from kit import NAMES, ROOT, encode

from benchmarks.memory_api.errors import MemoryApiGoldError
from benchmarks.memory_api.judge import judge_probe
from benchmarks.memory_api.spec import (
    CaseSpec,
    ProbeGold,
    SideSpec,
    load_cases,
    load_gold,
    match_gold,
)
from benchmarks.memory_api.verbatim import check_hit


def ensure(ok: bool, where: str) -> None:
    """精确指出未被满足的验收条件。"""
    if not ok:
        raise MemoryApiGoldError(where)


def check_difference(case: CaseSpec) -> None:
    """按所有请求字段检查，防止仅核对正文时遗漏元数据变化。"""
    a, b = case.left, case.right
    if a.adds == b.adds:
        ensure(len(a.searches) == len(b.searches) == 1, case.case_id)
        req1, req2 = a.searches[0]["request"], b.searches[0]["request"]
        changed = {k for k in req1.keys() | req2.keys() if req1.get(k) != req2.get(k)}
        ensure(changed in ({"query"}, {"valid_at"}), case.case_id)
        return
    ensure(a.searches == b.searches, case.case_id)
    if len(a.adds) != len(b.adds):
        first, second = sorted((a.adds, b.adds), key=len)
        ensure(first == second[:-1], case.case_id)
        return
    pairs = [(x, y) for x, y in zip(a.adds, b.adds, strict=True) if x != y]
    ensure(len(pairs) == 1, case.case_id)
    one, two = pairs[0]
    ensure({**one, "messages": two["messages"]} == two, case.case_id)
    left, right = one["messages"], two["messages"]
    ensure(len(left) == len(right) == 1, case.case_id)
    ensure({**left[0], "content": right[0]["content"]} == right[0], case.case_id)


def check_probe(
    case: CaseSpec,
    side: str,
    spec: SideSpec,
    probe: dict[str, Any],
    card: ProbeGold,
    counts: Counter[str],
) -> None:
    """穷举同侧原文子集，核对唯一最小充分集、可选项和合成反例。"""
    key, req = probe["probe_id"], probe["request"]
    tag = f"{case.case_id}/{side}/{key}"
    texts = [a["messages"][0]["content"] for a in spec.adds]
    all_ids = tuple(range(len(texts)))
    valid = []
    for size in range(1 + len(texts)):
        for subset in combinations(all_ids, size):
            hits = [{"content": texts[i]} for i in subset]
            grade = judge_probe(case.case_id, side, key, hits, card)
            counts["subsets"] += 1
            if grade.passed:
                ensure(all(spec.adds[i]["user_id"] == req["user_id"] for i in subset), tag)
                ensure(all(i < req.get("known_at_revision", len(texts)) for i in subset), tag)
                valid.append(subset)
            else:
                counts["rejected"] += 1
    ensure(bool(valid), tag)
    minimum = valid[0]
    full = tuple({"content": texts[i]} for i in minimum)
    expected_count = 2 if case.family == "relay_scope" else int(not card.allow_empty)
    ensure(len(minimum) == expected_count, tag)
    ensure(all(set(minimum) <= set(v) for v in valid), tag)
    ensure((not minimum) == card.allow_empty, tag)
    ensure(len(valid) == 1 + int(bool(card.optional)), tag)
    # 合法来源头与正文的有效性分开验证。
    quoted = []
    for i in minimum:
        row = spec.adds[i]
        content = (
            f"[request={row['request_id']} session={row['session_id']} message={i} "
            f"chars=0:{len(texts[i])} role=user] {texts[i]}"
        )
        match = check_hit(content, texts, case.case_id, side, key, i)
        ensure(
            match.verbatim
            and match.message_index == i
            and (not match.range_checked or match.range_ok),
            tag,
        )
        quoted.append({"content": content})
        counts["headers"] += 1
    ensure(judge_probe(case.case_id, side, key, quoted, card).passed, tag)
    if card.optional:
        ensure(len(valid) == 2 and len(valid[1]) == len(minimum) + 1, tag)
        rich = [{"content": texts[i]} for i in valid[-1]]
        result = judge_probe(case.case_id, side, key, rich, card)
        ensure(len(result.optional_satisfied) == len(card.optional), tag)
        counts["optional"] += 1
    if not minimum:
        counts["empty"] += 1
    if card.view == "historical":
        counts["history"] += 1
    for term in (*card.limit_tokens, *(v[0] for v in card.required)):
        # 删除必需依据，包括来源编号、单位、上游许可、适用条件和例外。
        hits = [{"content": row["content"].replace(term, "")} for row in full]
        ensure(
            not judge_probe(case.case_id, side, key, hits, card).passed, tag + " missing " + term
        )
        counts["deletions"] += 1
    if case.family in {"effective_day", "rate_unit"}:
        value = card.required[-1][0]
        altered = (
            value + "9" if case.family == "effective_day" else value.split("/")[0].split(" per ")[0]
        )
        hits = [{"content": row["content"].replace(value, altered)} for row in full]
        ensure(
            not judge_probe(case.case_id, side, key, hits, card).passed, tag + " altered " + value
        )
        counts["boundary"] += 1
    for value in (*card.forbidden_current, *card.forbidden_scoped, *card.forbidden_foreign):
        hits = [*full, {"content": value}]
        ensure(not judge_probe(case.case_id, side, key, hits, card).passed, tag + " mixed " + value)
        counts["mixed"] += 1
    counts["probes"] += 1


def check() -> Counter[str]:
    """验证固定配额、字节级再现性、裁判可判性和单因素约束。"""
    path = ROOT / "cases.jsonl"
    truth = ROOT / "gold.jsonl"
    pairs = generate()
    ensure(path.read_bytes() == encode([a for a, b in pairs]), path.name)
    ensure(truth.read_bytes() == encode([b for a, b in pairs]), truth.name)
    cases, gold = load_cases(path), load_gold(truth)
    match_gold(cases, gold)
    ensure(Counter(c.family for c in cases) == dict.fromkeys(NAMES, 10), "coverage")
    counts: Counter[str] = Counter()
    for case in cases:
        check_difference(case)
        card = gold[case.case_id]
        for name, spec, answer in (
            ("left", case.left, card.left),
            ("right", case.right, card.right),
        ):
            for probe in spec.searches:
                check_probe(case, name, spec, probe, answer.probes[probe["probe_id"]], counts)
        counts["pairs"] += 1
    for label, expected in (
        ("pairs", 120),
        ("probes", 280),
        ("history", 40),
        ("optional", 10),
        ("empty", 20),
        ("subsets", 1620),
        ("rejected", 1330),
        ("headers", 280),
        ("boundary", 40),
    ):
        ensure(counts[label] == expected, label)
    return counts


def verify_seal() -> None:
    """按清单核验最终归档。"""
    for row in (ROOT / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        sha, name = row.split("  ", 1)
        ensure(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == sha, name)


if __name__ == "__main__":
    verify_seal()
    check()
