"""机制预试验读数的测试（goal 提示词 P1-A）: 配对结果、停机条件、三条关键反证.

重点验收「分母为 0 记不可估计」: 基线全错时带坏率不可估计, 基线全对时救回率
不可估计 —— 不记 0, 也不因为样本不足而报错。
"""

from __future__ import annotations

from benchmarks.coding.pilot_report import (
    NOT_ESTIMABLE,
    falsifications,
    paired,
    stop_conditions,
    triggered_stops,
)


def row(
    repo: str, task: str, arm: str, passed: bool, *, prompt: str = "p", judged: bool = True
) -> dict:
    """一条最小回执。"""
    return {
        "repo": repo,
        "task": task,
        "arm": arm,
        "pass": passed,
        "judged": judged,
        "prompt_hashes": [prompt],
        "fresh_generations": 1,
        "cache_hit": False,
    }


def test_paired_counts_rescued_and_harmed_against_nomem() -> None:
    """正常路径: 基线一对一错, 候选把错的救回、把对的带坏 → 净救回 0。"""
    rows = [
        row("r", "t1", "nomem", True),
        row("r", "t2", "nomem", False),
        row("r", "t1", "raw", False),
        row("r", "t2", "raw", True),
    ]
    report = paired(rows)
    assert report["raw"]["rescued"] == 1
    assert report["raw"]["harmed"] == 1
    assert report["raw"]["net_rescued"] == 0
    assert report["raw"]["harm_rate"] == 1.0
    assert report["raw"]["rescue_rate"] == 1.0


def test_paired_lists_unscorable_rows_without_dropping_them() -> None:
    """边界条件: 判分遇到环境异常的行仍计入配对, 但单独计数, 不被当成普通失败吞掉。"""
    rows = [
        {**row("r", "t1", "nomem", True), "unscorable": False},
        {**row("r", "t1", "raw", False), "unscorable": True},
    ]
    report = paired(rows)["raw"]
    assert report["n_pairs"] == 1
    assert report["unscorable"] == 1
    assert report["harmed"] == 1  # 口径不变: 环境异常的行按未通过计入, 读数里另列出来


def test_paired_reports_not_estimable_when_denominator_is_zero() -> None:
    """边界条件: 基线全错 → 带坏率不可估计; 基线全对 → 救回率不可估计。"""
    all_wrong = [
        row("r", "t1", "nomem", False),
        row("r", "t1", "raw", True),
    ]
    assert paired(all_wrong)["raw"]["harm_rate"] == NOT_ESTIMABLE
    all_right = [
        row("r", "t1", "nomem", True),
        row("r", "t1", "raw", True),
    ]
    assert paired(all_right)["raw"]["rescue_rate"] == NOT_ESTIMABLE


def test_paired_ignores_tasks_missing_one_side() -> None:
    """边界条件: 只有一臂有回执的题不进配对; 完全没有配对的臂不出现。"""
    assert paired([row("r", "t1", "raw", True)]) == {}
    one_sided = paired([row("r", "t1", "nomem", True), row("r", "t2", "raw", True)])
    assert "raw" not in one_sided
    assert one_sided["nomem"]["n_pairs"] == 1


def test_stop_when_every_memory_arm_shares_the_baseline_prompt() -> None:
    """正常路径: 所有带记忆的臂提示都与基线相同 → 「提示都相同」触发。"""
    rows = [
        row("r", "t1", "nomem", False),
        row("r", "t1", "raw", False),
        row("r", "t1", "rules", False),
    ]
    stops = stop_conditions(rows)
    assert stops["prompts_identical"]["triggered"]
    assert "prompts_identical" in triggered_stops(stops)


def test_stop_when_no_patch_applies_and_when_baseline_solves_nothing() -> None:
    """正常路径: 带记忆的臂一个补丁都没应用、基线一题未解 → 两条停机条件触发。"""
    rows = [
        row("r", "t1", "nomem", False, judged=False, prompt="a"),
        row("r", "t1", "raw", False, judged=False, prompt="b"),
    ]
    stops = stop_conditions(rows)
    assert stops["patches_inapplicable"]["triggered"]
    assert stops["baseline_solves_nothing"]["triggered"]
    assert stops["prompts_identical"]["triggered"] is False


def test_stop_not_triggered_when_prompts_differ_and_baseline_solves_something() -> None:
    """边界条件: 提示不同且有补丁应用、基线有解对 → 不停机。"""
    rows = [
        row("r", "t1", "nomem", True, prompt="a"),
        row("r", "t1", "raw", False, prompt="b"),
    ]
    stops = stop_conditions(rows)
    assert triggered_stops(stops) == []
    assert stops["human_evidence_unusable"]["triggered"] is None
    assert stops["human_evidence_unusable"]["status"] == "not_applicable"


def test_falsifications_answer_the_three_claims_without_overclaiming() -> None:
    """正常路径: 三条反证都给出对应证据; 供给侧无差别时读数如实写「差别无从产生」。"""
    rows = [
        row("r", "t1", "nomem", False, prompt="a"),
        row("r", "t1", "raw", True, prompt="b"),
        row("r", "t1", "verify_always", True, prompt="c"),
    ]
    stops = stop_conditions(rows)
    report = falsifications(paired(rows), stops, rules_vs_raw=0)
    assert "差别无从产生" in report["dedupe_only_matches_rules"]["reading"]
    assert report["always_recheck_better"]["net_rescued"] == {"verify_always": 1}
    assert report["harm_reduction_only_by_refusing"]["harm_rate"] == {
        "verify_always": NOT_ESTIMABLE
    }
    assert (
        "差别"
        in falsifications(paired(rows), stops, rules_vs_raw=3)["dedupe_only_matches_rules"][
            "reading"
        ]
    )


def test_falsification_on_check_policies_needs_two_verify_arms() -> None:
    """边界条件: 只有一个核验臂时, 策略之间的对照如实写不可估计; 两个臂才给读数。"""
    one = [
        row("r", "t1", "nomem", False, prompt="a"),
        row("r", "t1", "verify_active", True, prompt="b"),
    ]
    single = falsifications(paired(one), stop_conditions(one), rules_vs_raw=0)
    assert single["always_recheck_better"]["n_verify_arms"] == 1
    assert "不可估计" in single["always_recheck_better"]["reading"]
    two = [
        *one,
        row("r", "t2", "nomem", False, prompt="a"),
        row("r", "t2", "verify_always", True, prompt="c"),
    ]
    both = falsifications(paired(two), stop_conditions(two), rules_vs_raw=0)
    assert both["always_recheck_better"]["n_verify_arms"] == 2
    assert both["always_recheck_better"]["reading"] == "看各核验臂的净救回"
    assert both["always_recheck_better"]["net_rescued"] == {
        "verify_active": 1,
        "verify_always": 1,
    }
