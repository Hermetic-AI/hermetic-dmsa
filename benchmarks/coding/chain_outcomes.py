"""在同题同噪声内统计格式纠错和独立测试成败。"""

from collections import Counter, defaultdict


def summarize(receipts: list[dict]) -> dict:
    """独立报告修正补丁与修好题目，保存发生翻转的题号。"""
    by_arm = defaultdict(Counter)
    paired = defaultdict(dict)
    for r in receipts:
        labels = by_arm[r["arm"]]
        labels["executions"] += 1
        labels["valid_first_edits"] += r["initial_status"] == "edited"
        labels["valid_final_edits"] += r["edit_status"] == "edited"
        labels["retries"] += len(r["prompt_hashes"]) > 1
        labels["fixed_invalid_edit"] += (
            r["initial_status"] == "invalid_edit" and r["edit_status"] == "edited"
        )
        labels["passed_first"] += r["initial_exit"] == 0
        labels["passed_final"] += r["test_exit"] == 0
        labels["passed_after_retry"] += r["initial_exit"] != 0 and r["test_exit"] == 0
        labels["two_source_reads"] += r["two_reads"]
        paired[(r["repo"], r["task"], r["noise"])][r["arm"]] = r["test_exit"]
    comparisons = {}
    for baseline in ("fixed", "entry"):
        counts = {"rescued": 0, "harmed": 0, "unchanged": 0}
        flips = []
        for (repo, task, noise), group in paired.items():
            delta = group[baseline] - group["pair"]
            outcome = {1: "rescued", 0: "unchanged", -1: "harmed"}[delta]
            counts[outcome] += 1
            if delta:
                flips.append({"repo": repo, "task": task, "noise": noise, "outcome": outcome})
        comparisons[baseline + "_to_pair"] = {**counts, "flips": flips}
    return {"arms": dict(by_arm), "pairwise": comparisons}


def ablation_outcomes(records: list[dict], factorial: set[str]) -> dict:
    """分别统计各组的格式、可运行补丁、独立测试及交付变化。"""
    groups = {}
    for arm in (
        "fixed",
        "named",
        "observed",
        "pair_text",
        "pair_read",
        "pair_both",
        "first256",
        "first384",
        "first512",
    ):
        rows = [
            r
            for r in records
            if r["arm"] == arm
            or (arm == "first256" and r["arm"] == "fixed" and r["task"][:7] in factorial)
        ]
        groups[arm] = {
            "executions": len(rows),
            "first_json": sum(r["first_complete"] for r in rows),
            "final_json": sum(r["final_complete"] for r in rows),
            "applicable": sum(r["edit_status"] == "edited" for r in rows),
            "passed": sum(r["pass"] for r in rows),
            "visible_changed": sum(r["visible_changed"] for r in rows),
            "source_changed": sum(r["source_changed"] for r in rows),
            "triggered": sum(any(v["triggered"] for v in r["trace"].values()) for r in rows),
            "notes": sum(sum(v["notes"] for v in r["trace"].values()) for r in rows),
            "rescued": sum(r["outcome"] == "rescued" for r in rows),
            "harmed": sum(r["outcome"] == "harmed" for r in rows),
        }
    return groups
