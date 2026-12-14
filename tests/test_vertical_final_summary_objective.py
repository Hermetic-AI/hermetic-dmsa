"""六项目标审计的状态映射与缺失证据边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_definitions import metric_definitions
from benchmarks.vertical.final_summary_objective import objective_audit
from benchmarks.vertical.policy_defaults_audit import policy_default_audit


def _summary() -> dict[str, Any]:
    """构造可判定为完整的最小汇总."""
    return {
        "sequence_ab": {"significance_vs_sparse": {}, "f1_bootstrap_vs_sparse": {}},
        "gate_sweep": {"gate@0.5": {"abstain_rate": 0.3}},
        "judge_evaluation": {"verified": False},
        "preference_embedding_calibration": {"calibrated": False},
        "forced_model_pair_tests": [{"label": "14b"}],
        "prior_vs_memory_paired": [{"label": "4b-prior"}],
        "qa_v2": {"sparse": {}},
        "qwen3_tei": {
            "retrieval": {"hybrid": {}},
            "hybrid_qa": {"task_count": 500},
            "hybrid_vs_sparse_mcnemar": {},
        },
    }


def test_preference_definitions_version_and_disclaimers() -> None:
    """正常路径：汇总记录规则/路由版本，并禁止把词面覆盖解释成语义判定."""
    definitions = metric_definitions()
    assert definitions["preference_rule_version"] == "entities-v3-content-v4.1"
    assert definitions["preference_content_version"] == "content-unigrams-v4.1"
    assert definitions["preference_routing_version"] == "mention-only-is-uncertain-v4"
    assert "不是 ALIGNED" in definitions["preference_content_coverage"]
    assert "不能用于跳过 judge" in definitions["preference_content_coverage"]


def test_policy_default_audit_checks_seven_fields() -> None:
    """正常路径：七个策略默认值与快照一致时显式给出 false."""
    result = policy_default_audit()
    assert len(result["current"]) == 7
    assert result["changed_fields"] == []
    assert result["policy_defaults_changed"] is False


def test_objective_audit_has_six_items_and_honest_pending_states() -> None:
    """正常路径：六项齐全；已跑实验不等于目标全部达成."""
    audit = objective_audit(_summary())
    assert [item["id"] for item in audit] == [1, 2, 3, 4, 5, 6]
    assert audit[2]["status"] == "automated_levels_done_human_validation_pending"
    assert audit[5]["status"] == "deferred_as_instructed_after_baselines"
    policy = audit[5]["evidence"]["policy_default_audit"]
    assert policy["policy_defaults_changed"] is False
    assert len(policy["current"]) == 7
    assert audit[4]["status"] == "completed"


def test_preference_remaining_reports_real_labeling_progress() -> None:
    """正常路径：目标 3 显示实际已标数量，不把部分一致率当全集结果."""
    summary = _summary()
    summary["judge_evaluation"] = {
        "verified": False,
        "raw_agreement": None,
        "human_agreement_on_labeled_subset": 1.0,
        "annotation_coverage": {
            "expected_cases": 30,
            "left_labeled_cases": 10,
            "right_labeled_cases": 8,
            "complete": False,
        },
    }
    audit = objective_audit(summary)
    evidence = audit[2]["evidence"]
    assert evidence["judge_annotation_coverage"]["left_labeled_cases"] == 10
    assert evidence["agreement_on_labeled_subset"] == 1.0
    assert "left=10/30、right=8/30" in audit[2]["remaining"]
    assert "部分一致率只作诊断" in audit[2]["remaining"]


def test_objective_five_incomplete_without_qa() -> None:
    """边界：只有检索结果时目标 5 不能标为端到端完成."""
    summary = _summary()
    summary["qwen3_tei"]["hybrid_qa"] = {}
    audit = objective_audit(summary)
    assert audit[4]["status"] == "retrieval_or_qa_incomplete"


def test_objective_audit_empty_sources_does_not_invent_metrics() -> None:
    """异常边界：完全没有证据时仍输出六项，但不伪造数值或完成状态."""
    audit = objective_audit({})
    assert len(audit) == 6
    assert audit[0]["evidence"] == {}
    assert audit[1]["evidence"] == {}
    assert audit[0]["status"] == "missing"
    assert audit[1]["status"] == "missing"
    assert audit[3]["status"] == "missing"
    assert audit[4]["status"] == "missing"
    assert audit[2]["evidence"]["judge_verified"] is False
