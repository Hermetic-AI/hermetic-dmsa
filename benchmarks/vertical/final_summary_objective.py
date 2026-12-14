"""把六项目标映射到落盘证据；状态不等于目标已达成."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_objective_gate import gate_objective
from benchmarks.vertical.policy_defaults_audit import policy_default_audit


def _p_value(test: dict[str, Any]) -> Any:
    """提取 McNemar p 值，缺失时保留 None."""
    return (test.get("substring") or {}).get("mcnemar_p_exact_two_sided")


def _sequence_evidence(sequence: dict[str, Any]) -> dict[str, Any]:
    """整理日期/序号 A/B 的准确率与 F1 区间."""
    evidence: dict[str, Any] = {}
    f1_tests = sequence.get("f1_bootstrap_vs_sparse", {})
    for name, values in sequence.get("significance_vs_sparse", {}).items():
        evidence[name] = {
            "mcnemar_p": _p_value(values),
            "f1_bootstrap": f1_tests.get(name),
        }
    return evidence


def objective_audit(summary: dict[str, Any]) -> list[dict[str, Any]]:
    """返回六项建议的状态、证据和仍缺的工作."""
    sequence = summary.get("sequence_ab") or {}
    judge = summary.get("judge_evaluation") or {}
    calibration = summary.get("preference_embedding_calibration") or {}
    judge_coverage = judge.get("annotation_coverage") or {}
    calibration_coverage = calibration.get("annotation_coverage") or {}
    qwen = summary.get("qwen3_tei") or {}
    pair_tests = summary.get("forced_model_pair_tests") or []
    prior_pairs = summary.get("prior_vs_memory_paired") or []
    gates = summary.get("gate_sweep") or {}
    qwen_qa = qwen.get("hybrid_qa") or {}
    qwen_test = qwen.get("hybrid_vs_sparse_mcnemar") or {}
    evidence_splits = summary.get("model_evidence_splits_120") or []
    qwen_models = summary.get("qwen_hybrid_models_120") or {}
    extraction_sensitivity = summary.get("answer_extraction_sensitivity") or []
    token_512 = summary.get("token_budget_512_diagnostic") or {}
    oracle_session = summary.get("oracle_gold_session_120") or {}
    oracle_chunk = summary.get("oracle_gold_chunk_120") or {}
    policy_audit = policy_default_audit()
    user_only_500 = summary.get("user_only_500_models") or {}
    user_only_stop = summary.get("user_only_500_stop_models") or {}
    model_entries = summary.get("forced_answer_compare_120") or []
    sequence_status = "completed_no_significant_substring_gain" if sequence else "missing"
    preference_status = (
        "automated_levels_done_human_validation_pending"
        if judge or calibration or summary.get("qa_v2")
        else "missing"
    )
    if pair_tests and prior_pairs:
        model_status = "completed_local_models"
    elif model_entries or pair_tests or prior_pairs:
        model_status = "partial_model_evidence"
    else:
        model_status = "missing"
    if oracle_session.get("models") and oracle_chunk.get("models"):
        retrieval_ceiling = "session_and_chunk_oracles_measured_on_120"
    elif oracle_session.get("models") or oracle_chunk.get("models"):
        retrieval_ceiling = "partial_oracle_measured_on_120"
    else:
        retrieval_ceiling = "missing"
    if sequence:
        seq_tests = sequence.get("significance_vs_sparse", {})
        seq_f1 = sequence.get("f1_bootstrap_vs_sparse", {}).get("sparse_evidence_sequence", {})
        date_test = sequence.get("date_only_ab", {}).get("significance", {}).get("substring", {})
        focus = sequence.get("focus_tests", {})
        sequence_remaining = (
            f"日期单臂 p={date_test.get('mcnemar_p_exact_two_sided')}；"
            f"两个焦点题型共 {focus.get('test_family_size', 0)} 个比较，"
            f"BH-FDR<0.05={focus.get('significant_fdr_0_05')}；"
            "序号 p="
            f"{_p_value(seq_tests.get('sparse_evidence_sequence - sparse_evidence', {}))}"
            "，日期+序号 p="
            f"{_p_value(seq_tests.get('sparse_evidence_dated_sequence - sparse_evidence', {}))}"
            f"；sequence F1 Δ={seq_f1.get('mean_f1_delta')}，"
            f"95% CI [{seq_f1.get('ci95_low')}, {seq_f1.get('ci95_high')}]，"
            "均为探索性分析；日期单臂与 admission 已从 v2 同行结果重算，未改默认值。"
        )
    else:
        sequence_remaining = "缺少 sequence_ab；不能判定时间坐标 A/B 已完成。"
    sequence_detail = (
        {
            "f1_bootstrap_vs_sparse": sequence.get("f1_bootstrap_vs_sparse", {}),
            "admission": sequence.get("admission", {}),
            "date_only_ab": sequence.get("date_only_ab", {}),
            "focus_tests": sequence.get("focus_tests", {}),
        }
        if sequence
        else {}
    )
    return [
        {
            "id": 1,
            "action": "会话日期 + 写入序号时间坐标 A/B",
            "status": sequence_status,
            "evidence": {**_sequence_evidence(sequence), **sequence_detail},
            "remaining": sequence_remaining,
        },
        gate_objective(summary, gates),
        {
            "id": 3,
            "action": "偏好题规则 → embedding → judge 三级判分",
            "status": preference_status,
            "evidence": {
                "judge_verified": bool(judge.get("verified")),
                "human_raw_agreement": judge.get("raw_agreement"),
                "judge_accuracy_on_consensus": judge.get("judge_accuracy_on_consensus"),
                "embedding_calibrated": bool(calibration.get("calibrated")),
                "embedding_threshold": calibration.get("threshold"),
                "judge_provenance": judge.get("provenance", {}),
                "calibration_provenance": calibration.get("provenance", {}),
                "judge_annotation_coverage": judge_coverage,
                "calibration_annotation_coverage": calibration_coverage,
                "agreement_on_labeled_subset": judge.get(
                    "human_agreement_on_labeled_subset"
                ),
                "note": "实体与内容词分母分开；内容词覆盖不识别否定/极性，"
                "不是 ALIGNED/VIOLATED。embedding 覆盖全部偏好题，阈值未人工校准。"
                "v4 路由不把普通实体或内容词提及当高置信判定；"
                "旧 judge 分布不视为人工事实标签。",
            },
            "remaining": "preference-human-v1 已于 2026-12-07 经用户确认；"
            f"当前双标进度 left={judge_coverage.get('left_labeled_cases')}/"
            f"{judge_coverage.get('expected_cases')}、"
            f"right={judge_coverage.get('right_labeled_cases')}/"
            f"{judge_coverage.get('expected_cases')}，"
            "必须覆盖全部 case 且双 90% 才采信；部分一致率只作诊断。",
        },
        {
            "id": 4,
            "action": "固定证据的 4B/8B/14B/32B 与无记忆先验对照",
            "status": model_status,
            "evidence": {
                "forced_pair_tests": pair_tests,
                "qwen_hybrid_model_compare": qwen_models,
                "answer_extraction_sensitivity": extraction_sensitivity,
                "token_budget_512_diagnostic": token_512,
                "prior_pairs": prior_pairs,
                "answer_quality_by_sparse_recall": evidence_splits,
                "retrieval_ceiling_diagnostic": retrieval_ceiling,
                "oracle_gold_session_120": oracle_session,
                "oracle_gold_chunk_120": oracle_chunk,
                **({"user_only_500_models": user_only_500} if user_only_500 else {}),
                **(
                    {"user_only_500_stop_models": user_only_stop}
                    if user_only_stop else {}
                ),
            },
            "remaining": "本地模型范围以 models 列表为准；未提供外部 OpenAI 兼容端点，"
            "不能据此推断更强外部模型表现。"
            "dmsa-eval-qwen3:4b 旧默认/强制/先验 run 的 system 被 prompt-only 模板丢弃，"
            "相关比较只代表无 system 生成；embedded 4B 控制臂在目标 2 单独报告。"
            "Qwen hybrid 另补标准 qwen3:4b chat-role 基线；跨尺寸配对必须同时看 "
            "same_prompt_delivery 与 same_system_prompt_sha256，不能把 dropped/"
            "chat_role/embedded_plus_chat_role/embedded_user_only 混为纯模型效应。"
            "500 题 user-only 对照见 user_only_500_models：32B vs 4B substring "
            "p=0.133674，F1 Δ=0.1018 CI [0.0734,0.1332]；但 4B 482/500 触及 "
            "128-token 上限而 32B 0/500，F1 差异受截断/抽取混淆。"
            "首行停止 500 题四尺寸对照另列：4B/8B/14B/32B e2e="
            "0.270/0.244/0.264/0.300；32B vs 4B p=0.062737、vs 8B p=2.5e-05、"
            "vs 14B p=0.002935，均为未校正探索性比较。"
            "全文匹配上界另列，不能当首行准确率。"
            "hit 仅表示任一 gold 会话进入 top-5，条件准确率不是完美检索上限；"
            "两种 oracle 都不可部署，chunk 受 top-50 候选池限制。",
        },
        {
            "id": 5,
            "action": "CUDA TEI / Qwen3-Embedding hybrid 臂",
            "status": (
                "missing"
                if not qwen.get("retrieval") and not qwen_qa
                else (
                    "completed"
                    if qwen.get("retrieval") and qwen_qa.get("task_count")
                    else "retrieval_or_qa_incomplete"
                )
            ),
            "evidence": {
                "retrieval": qwen.get("retrieval"),
                "hybrid_qa": qwen_qa,
                "qa_pair_vs_sparse": qwen_test,
            },
            "remaining": "数字是本地代理指标；nomic 与 Qwen3 嵌入臂不可混为同一检索配置。",
        },
        {
            "id": 6,
            "action": "偏好槽位 + 极性 + 有效区间 + 置信度投影层",
            "status": "deferred_as_instructed_after_baselines",
            "evidence": {
                "automated_baselines_present": bool(sequence and gates and qwen.get("retrieval")),
                "human_preference_validation_pending": not bool(judge.get("verified")),
                "policy_default_audit": policy_audit,
            },
            "remaining": "本轮未改 L1；是否实施需基于 1–5 的已验证基线另行决策。",
        },
    ]


def objective_markdown(audit: list[dict[str, Any]]) -> list[str]:
    """渲染目标状态表；详细数值仍保留在各专项表与 JSON 中."""
    lines = [
        "",
        "## Objective completion audit",
        "",
        "| # | Action | Status | Remaining |",
        "|---:|---|---|---|",
    ]
    for item in audit:
        lines.append(
            f"| {item['id']} | {item['action']} | `{item['status']}` | {item['remaining']} |"
        )
    return lines
