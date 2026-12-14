"""最终汇总中的提示送达、自主弃答与模板溯源."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_evidence import (
    model_evidence_splits,
    sparse_recall_from_qa,
)
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.final_summary_models import forced_pair_comparisons
from benchmarks.vertical.qa_stats import paired_binary


def prompt_delivery_blocks(
    qa_v2: dict[str, Any],
    forced_compare: dict[str, Any],
    strict_report: dict[str, Any] | None,
    controls_report: dict[str, Any] | None,
    provenance: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """返回严格提示块与 embedded 控制块；无报告时保留空结构."""
    recall = sparse_recall_from_qa(qa_v2)
    strict_models = model_entries(strict_report) if strict_report else []
    strict_splits = (
        model_evidence_splits(strict_report, recall) if strict_report else []
    )
    first_baseline = {
        **forced_compare,
        "runs": forced_compare.get("runs", [])[:1],
    }
    strict_pairs = (
        forced_pair_comparisons(first_baseline, [strict_report]) if strict_report else []
    )
    strict = {
        "models": strict_models,
        "evidence_splits": strict_splits,
        "pair_vs_forced_4b": strict_pairs,
        "evidence_sha256": (strict_report or {}).get("run_metadata", {}).get(
            "evidence_sha256"
        ),
        "note": (
            "提示模式对照；与检索覆盖度规则门分开，不能把弃答率当准确率。"
            "pair_vs_forced_4b 是历史基线；若旧模板丢弃 system，不能当作纯提示效应，"
            "同送达方式比较见 embedded_prompt_controls_120.controls.pair_tests。"
        ),
    }
    reports = [report for report in (strict_report, controls_report) if report]
    runs = [
        run
        for report in reports
        for run in report.get("runs", [])
        if run.get("embed_system_in_prompt")
    ]
    embedded = {
        "models": model_entries({"runs": runs}) if runs else [],
        "evidence_splits": model_evidence_splits({"runs": runs}, recall) if runs else [],
        "pair_tests": embedded_pair_tests(strict_report, controls_report),
        "note": "system 并入 user 文本；仅在相同送达方式内比较，不与旧无 system 4B 混算。",
    }
    return strict, {"controls": embedded, "provenance": provenance or {}}


def prompt_delivery_notes(
    embedded_block: dict[str, Any], strict_500: dict[str, Any]
) -> list[str]:
    """生成模板溯源与 500 题提示门的简短结论."""
    notes: list[str] = []
    for name, info in (embedded_block.get("provenance", {}).get("models") or {}).items():
        if info.get("system_role_rendered") is False:
            notes.append(
                f"{name} 的 prompt-only 模板会丢弃 system role；其旧 4B 默认/强制/先验"
                "结果不能解释为指令遵循对照，embedded 控制臂单独报告。"
            )
    splits = {
        item.get("label"): item
        for item in strict_500.get("evidence_splits", [])
    }
    for model in strict_500.get("models", []):
        gate = (splits.get(model.get("label")) or {}).get("autonomous_abstention") or {}
        notes.append(
            f"500 题 strict-embedded：abstain={model.get('abstain_rate')}, "
            f"e2e={model.get('end_to_end_accuracy')}, "
            f"answer-on-miss={model.get('answer_rate_on_miss')}, "
            f"wrong-on-miss(proxy)={model.get('wrong_answer_rate_on_miss')}, "
            f"P/R={gate.get('abstain_precision')}/{gate.get('abstain_recall')}；"
            "未命中标签是 gold-session 代理，不是人工编造率。"
        )
    pair = strict_500.get("pair_vs_forced_embedded") or {}
    if pair:
        test = pair.get("substring") or {}
        notes.append(
            f"500 题 strict vs forced-embedded：baseline-only="
            f"{test.get('base_only_success')}, strict-only="
            f"{test.get('arm_only_success')}, p="
            f"{test.get('mcnemar_p_exact_two_sided')}, n={pair.get('paired_cases')}。"
        )
    return notes


def strict_unknown_section(summary: dict[str, Any]) -> list[str]:
    """渲染强化 UNKNOWN 提示的自主弃答 P/R 与同证据配对."""
    block = summary.get("strict_unknown_prompt_120") or {}
    if not block.get("models"):
        return []
    lines = [
        "",
        "### Strict UNKNOWN prompt (same 120 sparse-evidence tasks)",
        "",
        "| Label | answered | abstain | answer acc | e2e acc | mean F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for model in block["models"]:
        lines.append(
            f"| {model.get('label')} | {model.get('answered_rate')} | "
            f"{model.get('abstain_rate')} | {model.get('answer_accuracy')} | "
            f"{model.get('end_to_end_accuracy')} | {model.get('mean_f1')} |"
        )
    for item in block.get("evidence_splits", []):
        gate = item.get("autonomous_abstention") or {}
        lines.append(
            f"autonomous abstention: P={gate.get('abstain_precision')}, "
            f"R={gate.get('abstain_recall')}, correct-on-miss="
            f"{gate.get('correct_abstain_on_miss')}, false-on-hit="
            f"{gate.get('false_abstain_on_hit')}."
        )
    for pair in block.get("pair_vs_forced_4b", []):
        test = pair.get("substring") or {}
        lines.append(
            f"historical vs {pair.get('baseline')} (different system delivery; "
            "not a pure prompt effect): "
            f"accuracy Δ={pair.get('accuracy_delta')}, "
            f"p={test.get('mcnemar_p_exact_two_sided')}, "
            f"same-evidence-SHA={pair.get('same_evidence_sha256')}."
        )
    lines.append(
        "同送达方式的 strict vs forced-embedded 配对见下一节 Prompt delivery controls。"
    )
    return lines


def embedded_pair_tests(
    strict_report: dict[str, Any] | None,
    controls_report: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """在 embedded runs 内以 forced-embedded 为基线做同证据配对."""
    runs = [
        run
        for report in (strict_report, controls_report)
        if report
        for run in report.get("runs", [])
        if run.get("embed_system_in_prompt")
    ]
    baseline = next(
        (run for run in runs if run.get("prompt_mode") == "answer_anyway"), None
    )
    if baseline is None:
        return []
    baseline_arm = next(iter(baseline.get("metrics", {}).get("overall", {})), "")
    baseline_rows = {
        str(row["question_id"]): row for row in baseline.get("rows", [])
    }
    tests: list[dict[str, Any]] = []
    for run in runs:
        if run is baseline:
            continue
        arm = next(iter(run.get("metrics", {}).get("overall", {})), "")
        rows: list[dict[str, Any]] = []
        for row in run.get("rows", []):
            base = baseline_rows.get(str(row["question_id"]))
            if not base or arm not in row.get("arms", {}) or baseline_arm not in base["arms"]:
                continue
            rows.append(
                {
                    "arms": {
                        "baseline": base["arms"][baseline_arm],
                        "candidate": row["arms"][arm],
                    }
                }
            )
        test = paired_binary(rows, "baseline", "candidate", "substring")
        tests.append(
            {
                "label": run.get("spec", {}).get("label"),
                "baseline": baseline.get("spec", {}).get("label"),
                "paired_cases": len(rows),
                "substring": test,
                "same_delivery": True,
            }
        )
    return tests


def embedded_prompt_section(summary: dict[str, Any]) -> list[str]:
    """渲染 system 并入 user 的控制臂与模板溯源警告."""
    wrapper = summary.get("embedded_prompt_controls_120") or {}
    block = wrapper.get("controls") or {}
    models = block.get("models") or []
    provenance = wrapper.get("provenance") or {}
    if not models and not provenance:
        return []
    lines = [
        "",
        "### Prompt delivery controls (system embedded into user text)",
        "",
        "| Label | prompt | answered | abstain | answer acc | e2e acc | mean F1 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for model in models:
        lines.append(
            f"| {model.get('label')} | {model.get('prompt_mode')} | "
            f"{model.get('answered_rate')} | {model.get('abstain_rate')} | "
            f"{model.get('answer_accuracy')} | {model.get('end_to_end_accuracy')} | "
            f"{model.get('mean_f1')} |"
        )
    for item in block.get("evidence_splits", []):
        gate = item.get("autonomous_abstention") or {}
        lines.append(
            f"{item.get('label')} autonomous: P={gate.get('abstain_precision')}, "
            f"R={gate.get('abstain_recall')}, correct-on-miss="
            f"{gate.get('correct_abstain_on_miss')}, false-on-hit="
            f"{gate.get('false_abstain_on_hit')}."
        )
    for pair in block.get("pair_tests", []):
        test = pair.get("substring") or {}
        lines.append(
            f"embedded pair {pair.get('label')} vs {pair.get('baseline')}: "
            f"baseline-only={test.get('base_only_success')}, "
            f"candidate-only={test.get('arm_only_success')}, "
            f"p={test.get('mcnemar_p_exact_two_sided')}, n={pair.get('paired_cases')}."
        )
    for name, info in (provenance.get("models") or {}).items():
        if info.get("system_role_rendered") is False:
            lines.append(
                f"WARNING: `{name}` template_chars={info.get('template_chars')} "
                "does not reference .System/.Messages; old chat-role system prompts "
                "were dropped. Historical 4B default/forced/prior results cannot be "
                "interpreted as instruction-following comparisons."
            )
    return lines
