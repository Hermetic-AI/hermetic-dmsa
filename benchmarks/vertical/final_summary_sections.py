"""最终汇总中的模型对照、偏好、门扫描与序号 A/B 附属表.

拆出以遵守单文件 300 行上限；输入是 ``final_summary.summarize`` 生成的字典。
"""

from __future__ import annotations

from typing import Any


def build_notes(
    sequence: dict[str, Any],
    judge_evaluation: dict[str, Any] | None,
    prior_models: list[dict[str, Any]],
    qa: dict[str, Any] | None = None,
) -> list[str]:
    """按实际结果生成结论，避免序号/judge 更新后沿用旧结论."""
    notes = [
        "日期坐标 A/B 未带来显著 substring 准确率提升（v2 McNemar p=0.349）。",
        "覆盖度门降低未命中作答与 substring 错误代理，但 e2e 下降；"
        "safe outcome（答对 + 未命中正确弃答）单列，不与准确率或人工事实性编造审计混称。",
        "偏好规则/embedding 用完整 answer_raw；旧首行值保留在 *_first_line。",
    ]
    if sequence:
        tests = sequence.get("significance_vs_sparse", {})
        for name, values in tests.items():
            test = values.get("substring", {})
            notes.append(
                f"序号 A/B {name}: p={test.get('mcnemar_p_exact_two_sided')}, "
                f"sparse-only={test.get('base_only_success')}, "
                f"arm-only={test.get('arm_only_success')}；按题型结果见 sequence_ab。"
            )
        for arm, values in sequence.get("f1_bootstrap_vs_sparse", {}).items():
            notes.append(
                f"序号 F1 效应 {arm}: Δ={values.get('mean_f1_delta')}, "
                f"95% CI [{values.get('ci95_low')}, {values.get('ci95_high')}]；"
                "区间为探索性分析。"
            )
    if qa:
        for arm, values in qa.items():
            preference = values.get("preference") or {}
            if preference:
                notes.append(
                    f"{arm} 偏好判分覆盖：实体规则 "
                    f"{preference.get('prefer_scorable_tasks')}/30，"
                    f"内容词规则 {preference.get('prefer_content_scorable_tasks')}/30，"
                    f"embedding {preference.get('embedding_scorable_tasks')}/30；"
                    "三种分母分别报告，内容词覆盖不是语义遵循率。"
                )
                break
    if judge_evaluation and judge_evaluation.get("verified"):
        notes.append("judge 已通过双 90% 门槛，但仍只作辅助指标，不用于反向调检索。")
    else:
        notes.append("judge 未取得双人标注双 90% 一致率，不采信、不进主指标。")
    for item in prior_models:
        notes.append(
            f"{item.get('label')} 无证据先验 e2e={item.get('end_to_end_accuracy')}；"
            "用于分离模型先验与记忆贡献，不能与记忆臂的检索召回直接等同。"
        )
    notes.append("official_score 恒为 null。")
    return notes


def model_sections(summary: dict[str, Any]) -> list[str]:
    """渲染默认提示与强制作答的模型对照."""
    lines = [
        "",
        "## Model comparison (same 120 stratified tasks)",
        "",
        "| Label | mode | answered | answer acc | e2e acc |",
        "|---|---|---:|---:|---:|",
    ]
    for item in summary["model_compare_120"]:
        lines.append(
            f"| {item['label']} | {item.get('prompt_mode') or 'memory'} | "
            f"{item.get('answered_rate')} | "
            f"{item.get('answer_accuracy')} | {item.get('end_to_end_accuracy')} |"
        )
    lines.extend(
        [
            "",
            "### Forced answer (no abstention credit)",
            "",
            "| Label | answer/e2e acc | mean F1 |",
            "|---|---:|---:|",
        ]
    )
    for item in summary["forced_answer_compare_120"]:
        lines.append(
            f"| {item['label']} | {item.get('end_to_end_accuracy')} | {item.get('mean_f1')} |"
        )
    for item in summary.get("forced_model_pair_tests", []):
        test = item["substring"]
        lines.append(
            f"\n{item['label']} vs {item['baseline']}: "
            f"accuracy Δ={item.get('accuracy_delta')}, F1 Δ={item.get('mean_f1_delta')}, "
            f"baseline-only={test['base_only_success']}, "
            f"candidate-only={test['arm_only_success']}, "
            f"p={test['mcnemar_p_exact_two_sided']}, "
            f"same-evidence-SHA={item.get('same_evidence_sha256')}."
        )
    lines.extend(["", "### Preference signals in model comparison (20 tasks)", ""])
    lines.append("| Label | rule hit | mean emb sim | emb n |")
    lines.append("|---|---:|---:|---:|")
    for item in summary["model_compare_120"] + summary["forced_answer_compare_120"]:
        pref = item.get("preference") or {}
        if not pref:
            continue
        lines.append(
            f"| {item['label']} | {pref.get('prefer_hit_rate')} | "
            f"{pref.get('mean_embedding_similarity')} | "
            f"{pref.get('embedding_scorable_tasks', 0)} |"
        )
    prior = summary.get("prior_compare_120", [])
    if prior:
        lines.extend(
            [
                "",
                "### No-evidence prior (general knowledge only)",
                "",
                "| Label | answered | e2e acc | mean F1 |",
                "|---|---:|---:|---:|",
            ]
        )
        for item in prior:
            lines.append(
                f"| {item['label']} | {item.get('answered_rate')} | "
                f"{item.get('end_to_end_accuracy')} | {item.get('mean_f1')} |"
            )
        for paired_prior in summary.get("prior_vs_memory_paired", []):
            overall = paired_prior.get("overall") or {}
            lines.append(
                f"\n{paired_prior.get('label')} vs {paired_prior.get('baseline')} "
                f"(forced answer, n={paired_prior.get('paired_cases')}): "
                f"memory-only={overall.get('base_only_success')}, "
                f"prior-only={overall.get('arm_only_success')}, "
                f"p={overall.get('mcnemar_p_exact_two_sided')}."
            )
            for question_type, test in paired_prior.get("by_question_type", {}).items():
                lines.append(
                    f"- {question_type}: memory-only={test['base_only_success']}, "
                    f"prior-only={test['arm_only_success']}, "
                    f"p={test['mcnemar_p_exact_two_sided']}."
                )
    return lines


def sequence_and_judge_sections(summary: dict[str, Any]) -> list[str]:
    """渲染写入序号 A/B 与可选的人工双标验证结论."""
    lines = ["", "## Sequence / prior A/B", ""]
    if summary["sequence_ab"]:
        seq_arms = summary["sequence_ab"]["arms"]
        lines.append("| Run | answered | answer/e2e acc | evidence recall |")
        lines.append("|---|---:|---:|---:|")
        for arm, values in seq_arms.items():
            lines.append(
                f"| {arm} | {values.get('answered_rate')} | "
                f"{values.get('end_to_end_accuracy')} | {values.get('evidence_recall')} |"
            )
        for name, values in summary["sequence_ab"]["significance_vs_sparse"].items():
            test = values["substring"]
            lines.append(
                f"\n{name}: sparse-only={test['base_only_success']}, "
                f"arm-only={test['arm_only_success']}, p={test['mcnemar_p_exact_two_sided']}."
            )
        for arm, values in summary["sequence_ab"].get("f1_bootstrap_vs_sparse", {}).items():
            lines.append(
                f"F1 Δ {arm}: {values.get('mean_f1_delta')} "
                f"95% CI [{values.get('ci95_low')}, {values.get('ci95_high')}] "
                f"(paired bootstrap, exploratory)."
            )
        focus_f1 = summary["sequence_ab"].get("f1_bootstrap_by_focus_type", {})
        for question_type, by_arm in focus_f1.items():
            for name, values in by_arm.items():
                lines.append(
                    f"F1 Δ {question_type} {name}: "
                    f"{values.get('mean_f1_delta')} "
                    f"95% CI [{values.get('ci95_low')}, {values.get('ci95_high')}]."
                )
        by_type = summary["sequence_ab"].get("by_question_type", {})
        if by_type:
            seq_arm_names = list(seq_arms)
            lines.extend(
                [
                    "",
                    "### By question type (e2e acc / evidence recall)",
                    "",
                    "| Type | " + " | ".join(seq_arm_names) + " |",
                    "|---|" + "---:|" * len(seq_arm_names),
                ]
            )
            for question_type, values_by_arm in by_type.items():
                cells = [
                    f"{values_by_arm.get(arm, {}).get('end_to_end_accuracy')} / "
                    f"{values_by_arm.get(arm, {}).get('evidence_recall')}"
                    for arm in seq_arm_names
                ]
                lines.append(f"| {question_type} | " + " | ".join(cells) + " |")
            focus = ("temporal-reasoning", "knowledge-update")
            for question_type in focus:
                tests = (
                    summary["sequence_ab"].get("significance_by_type", {}).get(question_type, {})
                )
                for name, values in tests.items():
                    test = values["substring"]
                    lines.append(
                        f"{question_type} {name}: "
                        f"sparse-only={test['base_only_success']}, "
                        f"arm-only={test['arm_only_success']}, "
                        f"p={test['mcnemar_p_exact_two_sided']}."
                    )
        focus_block = summary["sequence_ab"].get("focus_tests") or {}
        if focus_block.get("tests"):
            lines.append(
                "Focus McNemar tests (temporal + knowledge-update; BH-FDR family):"
            )
            for test in focus_block["tests"]:
                lines.append(
                    f"- {test['question_type']} / {test['comparison']}: "
                    f"n={test['paired_cases']}, "
                    f"baseline-only={test['baseline_only_success']}, "
                    f"candidate-only={test['candidate_only_success']}, "
                    f"p={test['p_value']}, BH-q={test['p_value_bh_fdr']}."
                )
            lines.append(str(focus_block.get("note") or ""))
        date_ab = summary["sequence_ab"].get("date_only_ab") or {}
        date_test = date_ab.get("significance", {}).get("substring", {})
        if date_test:
            lines.append(
                f"date-only A/B: sparse-only={date_test.get('base_only_success')}, "
                f"dated-only={date_test.get('arm_only_success')}, "
                f"p={date_test.get('mcnemar_p_exact_two_sided')}."
            )
        for admission_name, admission in (
            ("sequence", summary["sequence_ab"].get("admission", {})),
            ("date-v2", date_ab.get("admission", {})),
        ):
            if not admission:
                continue
            lines.append("")
            for variant, info in admission.items():
                lines.append(
                    f"admission {admission_name}/{variant}: admitted={info.get('admitted')}/"
                    f"{info.get('sessions')}, sequenced="
                    f"{info.get('sequenced_sessions')}, reasons={info.get('reasons')}."
                )
    else:
        lines.append("未提供 --qa-sequence。")
    judge = summary.get("judge_evaluation")
    calibration = summary.get("preference_embedding_calibration")
    if calibration:
        lines.extend(
            [
                "",
                "## Preference embedding calibration",
                "",
                f"calibrated={calibration.get('calibrated')} · "
                f"threshold={calibration.get('threshold')} · "
                f"consensus={calibration.get('consensus_cases')} · "
                f"positive={calibration.get('positive_cases')} · "
                f"negative={calibration.get('negative_cases')}.",
                str(calibration.get("note") or ""),
            ]
        )
    if judge:
        lines.extend(
            [
                "",
                "## Judge human agreement",
                "",
                f"human agreement={judge.get('raw_agreement')} · "
                f"judge on consensus={judge.get('judge_accuracy_on_consensus')} · "
                f"verified={judge.get('verified')}.",
            ]
        )
    return lines
