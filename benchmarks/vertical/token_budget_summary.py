"""4B 128 vs 512 token 诊断：同题同证据的配对比较与截断统计."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from benchmarks.vertical.answer_replay import load_evidence
from benchmarks.vertical.qa_stats import paired_binary, paired_f1_bootstrap


def _select_matching_run(baseline: dict[str, Any], diagnostic: dict[str, Any]) -> dict[str, Any]:
    """按 model 名选择对应 baseline，避免多模型 run 相互覆盖."""
    runs_value = baseline.get("runs", [])
    runs = (
        [run for run in runs_value if isinstance(run, dict)] if isinstance(runs_value, list) else []
    )
    if not runs:
        return {}
    diagnostic_runs_value = diagnostic.get("runs", [])
    diagnostic_runs = (
        [run for run in diagnostic_runs_value if isinstance(run, dict)]
        if isinstance(diagnostic_runs_value, list)
        else []
    )
    model_name = diagnostic_runs[0].get("spec", {}).get("model") if diagnostic_runs else None
    for run in runs:
        if run.get("spec", {}).get("model") == model_name:
            return run
    return runs[0]


def _index_by_arm(run: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """建立 question_id -> arm -> result 索引。"""
    index: dict[str, dict[str, dict[str, Any]]] = {}
    for row in run.get("rows", []):
        for arm, values in row.get("arms", {}).items():
            index.setdefault(str(row["question_id"]), {})[arm] = values
    return index


def token_budget_markdown(block: dict[str, Any]) -> list[str]:
    """渲染 512-token 诊断表；无结果时为空。"""
    if not block:
        return []
    label = block.get("evidence_arm") or "sparse_evidence"
    lines = [
        "",
        f"### 4B answer-budget diagnostic: {label} (512 tokens, not the main 128-token runs)",
        "",
        "| Arm | n | e2e acc | mean F1 | truncated@512 | Δacc p | F1 Δ [95% CI] |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, values in block.get("arms", {}).items():
        test = values.get("substring_128_vs_512", {})
        f1 = values.get("f1_bootstrap_128_vs_512", {})
        paired = bool(values.get("same_evidence_pair"))
        p_value = test.get("mcnemar_p_exact_two_sided") if paired else "no pair"
        f1_delta = (
            f"{f1.get('mean_f1_delta')} [{f1.get('ci95_low')}, {f1.get('ci95_high')}]"
            if paired
            else "no pair"
        )
        lines.append(
            f"| {arm} | {values.get('paired_cases')} | "
            f"{values.get('end_to_end_accuracy')} | {values.get('mean_f1')} | "
            f"{values.get('truncated_at_512')} | {p_value} | {f1_delta} |"
        )
    subset = block.get("evidence_subset") or block.get("sparse_evidence_subset", {})
    lines.append(
        f"\n> {block.get('evidence_arm', 'sparse_evidence')} evidence subset: "
        f"{subset.get('status')} {subset.get('exact_matches')}/{subset.get('compared')} "
        f"exact text matches. {block.get('comparison_note')}"
    )
    return lines


def evidence_subset_match(
    baseline_128: dict[str, Any], diagnostic_512: dict[str, Any], arm: str
) -> dict[str, Any]:
    """读取报告指向的 JSONL，逐题比较指定 arm 的证据是否逐字相同."""
    left_path = baseline_128.get("run_metadata", {}).get("evidence")
    right_path = diagnostic_512.get("run_metadata", {}).get("evidence")
    if not left_path or not right_path:
        return {"status": "unavailable", "compared": 0, "exact_matches": 0}
    if not Path(left_path).is_file() or not Path(right_path).is_file():
        return {
            "status": "evidence_file_missing",
            "compared": 0,
            "exact_matches": 0,
            "baseline_path": left_path,
            "diagnostic_path": right_path,
        }

    def index(path: str) -> dict[str, str]:
        return {
            str(line["question_id"]): str(line["evidence"])
            for line in load_evidence(path)
            if line.get("arm") == arm
        }

    left = index(str(left_path))
    right = index(str(right_path))
    shared = sorted(set(left) & set(right))
    matches = sum(left[key] == right[key] for key in shared)
    return {
        "arm": arm,
        "status": "verified" if shared and matches == len(shared) else "mismatch",
        "compared": len(shared),
        "exact_matches": matches,
    }


def sparse_evidence_subset_match(
    baseline_128: dict[str, Any], diagnostic_512: dict[str, Any]
) -> dict[str, Any]:
    """兼容旧调用：只比较 sparse_evidence 子集."""
    return evidence_subset_match(baseline_128, diagnostic_512, "sparse_evidence")


def token_budget_summary(
    baseline_128: dict[str, Any] | None,
    diagnostic_512: dict[str, Any] | None,
    *,
    evidence_arm: str = "sparse_evidence",
) -> dict[str, Any]:
    """逐臂比较 128/512；证据 SHA 不同则明确标记不可直接配对."""
    if not baseline_128 or not diagnostic_512:
        return {}
    baseline_run = _select_matching_run(baseline_128, diagnostic_512)
    diagnostic_runs = diagnostic_512.get("runs", [])
    diagnostic_run = diagnostic_runs[0] if diagnostic_runs else {}
    left = _index_by_arm(baseline_run)
    right = _index_by_arm(diagnostic_run)
    baseline_sha = baseline_128.get("run_metadata", {}).get("evidence_sha256")
    diagnostic_sha = diagnostic_512.get("run_metadata", {}).get("evidence_sha256")
    result: dict[str, Any] = {
        "baseline_evidence_sha256": baseline_sha,
        "diagnostic_evidence_sha256": diagnostic_sha,
        "same_full_evidence_file_sha256": bool(
            baseline_sha and diagnostic_sha and baseline_sha == diagnostic_sha
        ),
        "evidence_arm": evidence_arm,
        "evidence_subset": evidence_subset_match(baseline_128, diagnostic_512, evidence_arm),
        "comparison_note": (
            "只有 paired_cases>0 且 evidence_subset.status=verified 才可称同证据配对；"
            "整文件 SHA 不同不代表指定 arm 的证据不同。"
        ),
        "arms": {},
    }
    for arm in sorted({name for values in right.values() for name in values}):
        paired_rows: list[dict[str, Any]] = []
        for question_id, values in right.items():
            base = left.get(question_id, {}).get(arm)
            candidate = values.get(arm)
            if base is not None and candidate is not None:
                paired_rows.append({"arms": {"128": base, "512": candidate}})
        candidate_values = diagnostic_run.get("metrics", {}).get("overall", {}).get(arm, {})
        subset_status = result["evidence_subset"].get("status")
        evidence_verified = subset_status == "verified" or (
            not result["evidence_subset"].get("compared")
            and result["same_full_evidence_file_sha256"]
        )
        expected_count = int(
            candidate_values.get("task_count") or len(diagnostic_run.get("rows", []))
        )
        same_evidence = (
            arm == evidence_arm
            and evidence_verified
            and len(paired_rows) == expected_count
            and bool(paired_rows)
        )
        result["arms"][arm] = {
            "paired_cases": len(paired_rows),
            "same_evidence_pair": same_evidence,
            "max_tokens": diagnostic_run.get("max_tokens"),
            "end_to_end_accuracy": candidate_values.get("end_to_end_accuracy"),
            "mean_f1": candidate_values.get("mean_f1"),
            "truncated_at_512": sum(
                1
                for row in diagnostic_run.get("rows", [])
                if row.get("arms", {}).get(arm, {}).get("eval_tokens") == 512
            ),
            "substring_128_vs_512": (
                paired_binary(paired_rows, "128", "512", "substring") if same_evidence else {}
            ),
            "f1_bootstrap_128_vs_512": (
                paired_f1_bootstrap(paired_rows, "128", "512") if same_evidence else {}
            ),
        }
    return result
