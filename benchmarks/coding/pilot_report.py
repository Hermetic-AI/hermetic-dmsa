"""机制预试验的读数（goal 提示词 P1-A）: 配对结果、停机条件、三条关键反证.

读数口径（研究议程 §3, 全部是本地代理指标, ``official_score`` 恒为 null）:
净救回 = 救回 − 带坏; 救回率的分母是无记忆基线做错的题; 带坏率的分母是无记忆
基线做对的题 —— **分母为 0 时记「不可估计」**, 不记 0, 也不换题扩样。

停机条件: 提示都相同 / 所有补丁无法应用 / 人工证据无法被使用 / 无记忆基线一题
都解不对。出现任何一条即停, 不继续花预算。12 题只判断实验是否可行, 不做显著性主张。
"""

from __future__ import annotations

from typing import Any

from benchmarks.coding.pilot_arms import NOMEM, arm_group

NOT_ESTIMABLE = "不可估计"
STOPS = (
    "prompts_identical",
    "patches_inapplicable",
    "human_evidence_unusable",
    "baseline_solves_nothing",
)


def _task(row: dict[str, Any]) -> tuple[str, str]:
    return str(row["repo"]), str(row["task"])


def paired(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """各臂相对无记忆基线的配对结果: 救回 / 带坏 / 净救回 / 两个比率。"""
    tasks = sorted({_task(row) for row in rows})
    baseline = {_task(row): bool(row["pass"]) for row in rows if row["arm"] == NOMEM}
    report: dict[str, Any] = {}
    for arm in sorted({str(row["arm"]) for row in rows}):
        mine = {_task(row): row for row in rows if row["arm"] == arm}
        pairs = [(baseline[key], mine[key]) for key in tasks if key in baseline and key in mine]
        if not pairs:
            continue
        rescued = sum(1 for base, row in pairs if not base and row["pass"])
        harmed = sum(1 for base, row in pairs if base and not row["pass"])
        base_pass = sum(1 for base, _ in pairs if base)
        base_fail = len(pairs) - base_pass
        report[arm] = {
            "group": arm_group(arm),
            "n_pairs": len(pairs),
            "passes": sum(1 for _, row in pairs if row["pass"]),
            "edited": sum(1 for _, row in pairs if row["judged"]),
            # 判分遇到环境异常的行: 计入配对但单列出来, 读的人要知道这一行不是「没解对」。
            "unscorable": sum(1 for _, row in pairs if row.get("unscorable")),
            "rescued": rescued,
            "harmed": harmed,
            "net_rescued": rescued - harmed,
            "rescue_rate": round(rescued / base_fail, 4) if base_fail else NOT_ESTIMABLE,
            "harm_rate": round(harmed / base_pass, 4) if base_pass else NOT_ESTIMABLE,
            "fresh_first_round": sum(1 for _, row in pairs if row.get("fresh_generations", 0) > 0),
            "cache_hit_rows": sum(1 for _, row in pairs if row.get("cache_hit")),
        }
    return report


def stop_conditions(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """四条停机条件的逐条判定; 没有对应材料的条件记 not_applicable, 不假装通过。"""

    def first(row: dict[str, Any]) -> str:
        return (row.get("prompt_hashes") or [""])[0]

    baseline = {_task(row): first(row) for row in rows if row["arm"] == NOMEM}
    arms = sorted({str(row["arm"]) for row in rows if row["arm"] != NOMEM})
    size = {arm: sum(1 for row in rows if row["arm"] == arm) for arm in arms}
    identical = {
        arm: sum(1 for row in rows if row["arm"] == arm and first(row) == baseline.get(_task(row)))
        for arm in arms
    }
    edited = {arm: sum(1 for row in rows if row["arm"] == arm and row["judged"]) for arm in arms}
    base = [row for row in rows if row["arm"] == NOMEM]
    base_passes = sum(1 for row in base if row["pass"])
    return {
        "prompts_identical": {
            "triggered": bool(arms) and all(identical[a] == size[a] for a in arms),
            "detail": {"tasks_identical_to_nomem": identical, "rows": size},
        },
        "patches_inapplicable": {
            "triggered": bool(arms) and all(edited[arm] == 0 for arm in arms),
            "detail": {"edited": edited, "rows": size},
        },
        "human_evidence_unusable": {
            "triggered": None,
            "status": "not_applicable",
            "detail": "本轮记忆材料全部来自真实提交历史与真实 pytest, 没有人工标注证据",
        },
        "baseline_solves_nothing": {
            "triggered": bool(base) and base_passes == 0,
            "detail": {"nomem_passes": base_passes, "nomem_rows": len(base)},
        },
    }


def triggered_stops(stops: dict[str, Any]) -> list[str]:
    """返回已触发的停机条件名（not_applicable 的不算）。"""
    return [name for name in STOPS if stops.get(name, {}).get("triggered") is True]


def falsifications(
    summary: dict[str, Any], stops: dict[str, Any], rules_vs_raw: int
) -> dict[str, Any]:
    """逐条回答研究议程的三条关键反证; 样本不足处如实写不可估计。"""
    verify = {arm: row for arm, row in summary.items() if arm.startswith("verify_")}
    return {
        "dedupe_only_matches_rules": {
            "claim": "只做字段规范化和去重能否得到相同收益",
            "rules_vs_raw_visible_differs": rules_vs_raw,
            "raw": {k: summary.get("raw", {}).get(k) for k in ("passes", "net_rescued")},
            "rules": {k: summary.get("rules", {}).get(k) for k in ("passes", "net_rescued")},
            "reading": (
                "供给侧两臂可见正文逐字相同, 所以收益上的差别无从产生"
                if rules_vs_raw == 0
                else "供给侧两臂可见正文有差别, 看配对结果"
            ),
        },
        "always_recheck_better": {
            "claim": "总是重跑所有检查是否在相同预算下更好",
            "n_verify_arms": len(verify),
            "net_rescued": {arm: row.get("net_rescued") for arm, row in verify.items()},
            "edited": {arm: row.get("edited") for arm, row in verify.items()},
            # 只跑了一个核验策略时没有「策略之间」的对照, 不能拿单臂数字回答这条反证。
            "reading": (
                "核验策略之间的对照不可估计: 本轮少于两个核验臂"
                if len(verify) < 2
                else "看各核验臂的净救回"
            ),
            "note": "五种策略的检查预算相同（每题最多 2 条）, 结论行占同一份证据预算",
        },
        "harm_reduction_only_by_refusing": {
            "claim": "降低误用是否只靠一律拒用",
            "harm_rate": {arm: row.get("harm_rate") for arm, row in verify.items()},
            "baseline_solves_nothing": stops["baseline_solves_nothing"]["triggered"],
            "note": (
                "核验臂不抑制任何记忆, 只标注结论; 带坏率分母为 0 时记不可估计 —— "
                "不靠拒用拿到的低带坏率才作数"
            ),
        },
    }
