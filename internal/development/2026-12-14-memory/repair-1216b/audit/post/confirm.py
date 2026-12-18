"""封存后用正式裁判确认单位边界，保留盲推和初筛结果。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

from exercise import exercise, hits, witnesses
from panel import CASES, FRESH, checked, emit, ensure, raw_rows, sha, texts
from sign import RECEIPT, REPORT, SEALED, compare, provenance, stamp

from benchmarks.memory_api.judge import judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, load_gold, match_gold

GOLD = FRESH / "gold.jsonl"
EXPECTED = {
    CASES.name: "308103cc5eb4cddc5bae58ac620aad446eaa1aede4d4aaeb8dbfc0400878b5a9",
    GOLD.name: "1302bbf96fac6418287f97930e7d264b453215518c5eaa5fb1a9cb37b154579a",
    SEALED.name: "dca89e3defdd21f9713e5be3a6d67dc8aa07b2b759c6c185d83199230eb14825",
    RECEIPT.name: "e9b66a0b249d5d8e0f5c39963c227f1d5dd3ff032d8640efd426e79f792f053c",
}


def integrity() -> None:
    """同时校验封存前脚本和双方各自确认的文件。"""
    ensure({p.name: sha(p) for p in (CASES, GOLD, SEALED, RECEIPT)} == EXPECTED, "hash mismatch")
    seal = json.loads(RECEIPT.read_text(encoding="utf-8"))
    ensure(seal["sha256"] == {**provenance(), SEALED.name: sha(SEALED)}, "seal mismatch")


def original_ids(
    key: tuple[str, str, str],
    rows: list[str],
    terms: tuple[str, ...],
    gold: ProbeGold,
) -> list[int]:
    """单独判这一个组，不利用限制词、禁值或其他组阻止误匹配。"""
    solo = ProbeGold(
        required=(terms,),
        view=gold.view,
        history_markers=gold.history_markers,
        ambiguity_markers=gold.ambiguity_markers,
    )
    return [i for i, row in enumerate(rows) if judge_probe(*key, hits([row]), solo).passed]


def validate_groups(
    cases: list[CaseSpec], blind: dict[str, CaseGold], truth: dict[str, CaseGold]
) -> dict[str, int]:
    """全量核对每组原文归属，逐个删除作者标注的限制词和必要组。"""
    counts: Counter[str] = Counter()
    for case in cases:
        for label in ("left", "right"):
            rows = texts(getattr(case, label))
            expected = getattr(blind[case.case_id], label).probes
            for pid, actual in getattr(truth[case.case_id], label).probes.items():
                key = case.case_id, label, pid
                prior = expected[pid]
                selected = [group[0] for group in prior.required]
                needed = sorted(sorted(witnesses(rows, group)) for group in prior.required)
                found = sorted(original_ids(key, rows, group, actual) for group in actual.required)
                ensure(needed == found, str(key))
                counts["matched_sources"] += len(found)
                for token in actual.limit_tokens:
                    altered = hits([text.replace(token, "") for text in selected])
                    verdict = judge_probe(*key, altered, actual)
                    ensure(not verdict.passed and token in verdict.limit_missing, str(key))
                    counts["gold_limit_removed"] += 1
                for group in actual.required:
                    modified = [text for text in selected if not witnesses([text], group)]
                    verdict = judge_probe(*key, hits(modified), actual)
                    ensure(not verdict.passed and bool(verdict.missing_groups), str(key))
                    counts["gold_required_removed"] += 1
                for field in ("forbidden_current", "forbidden_foreign", "forbidden_scoped"):
                    for token in getattr(actual, field):
                        verdict = judge_probe(*key, hits([*selected, token]), actual)
                        ensure(not verdict.passed, str(key))
                        counts["gold_banned_token_inserted"] += 1
                if prior.required:
                    stripped = replace(actual, limit_tokens=())
                    ensure(judge_probe(*key, hits(selected), stripped).passed, str(key))
    return dict(counts)


def confirm() -> None:
    """独立结论按原始证据和正式词边界核对，人工复核的分类差异单列。"""
    integrity()
    cases = checked()
    raw_rows(GOLD)
    blind, truth = load_gold(SEALED), load_gold(GOLD)
    match_gold(cases, truth)
    initial = compare(cases, blind, truth)
    ensure(initial == {"encoding_required": 140, "encoding_limit": 80, "required": 1}, str(initial))
    checks = exercise(cases, blind, truth)
    checks.update(validate_groups(cases, blind, truth))
    ensure(checks.get("category_scope_to_stale") == 70, "unexpected category change")
    integrity()
    emit(
        REPORT,
        {
            "official_score": None,
            "stage": "approved",
            "utc": stamp(),
            "sha256": {
                **EXPECTED,
                **provenance(),
                "post/confirm.py": sha(REPORT.parent / "post" / "confirm.py"),
            },
            "blind_raw_substring_screen": initial,
            "checks": checks,
            "review": [
                "封存后按正式裁判逐组隔离核对，全部必要组与推断的原文一一对应。",
                "初筛有一处单位是另一单位的前缀。用正式裁判单独判断该组后排除了较长单位。",
                "70 条盲推按范围排除的消息在金标中按非现行值排除。"
                "60 条已过期，10 条保底方案未启用，接受金标归类。",
                "混入测试中的分类采用盲推标签。原文要求、短语与限制词标注可不同，原文归属及删组测试均须通过。",
                "只验题面、金标和裁判，不对产品行为、历史题重合率或真实模型作结论。",
            ],
        },
    )


if __name__ == "__main__":
    confirm()
