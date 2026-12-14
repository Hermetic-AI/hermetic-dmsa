"""强制作答模型配对比较的正常、缺失与边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_models import forced_pair_comparisons


def _run(label: str, successes: dict[str, bool], f1: float) -> dict[str, Any]:
    """构造只含必要字段的模型 run."""
    rows = []
    for question_id, success in successes.items():
        rows.append(
            {
                "question_id": question_id,
                "question_type": "temporal-reasoning",
                "arms": {"sparse_evidence": {"substring": success, "f1": f1}},
            }
        )
    accuracy = sum(successes.values()) / len(successes)
    return {
        "spec": {"label": label},
        "rows": rows,
        "metrics": {
            "overall": {
                "sparse_evidence": {
                    "end_to_end_accuracy": accuracy,
                    "mean_f1": f1,
                }
            }
        },
    }


def test_forced_pair_computes_mcnemar_and_deltas() -> None:
    """正常路径：逐题对齐，报告 accuracy/F1 差值与 McNemar."""
    baseline = _run("4b", {"q1": False, "q2": True, "q3": False}, 0.2)
    candidate = _run("14b", {"q1": True, "q2": True, "q3": False}, 0.3)
    result = forced_pair_comparisons({"runs": [baseline]}, [{"runs": [candidate]}])
    assert len(result) == 1
    item = result[0]
    assert item["label"] == "14b"
    assert item["baseline"] == "4b"
    assert item["paired_cases"] == 3
    assert item["accuracy_delta"] == round(2 / 3 - 1 / 3, 4)
    assert item["mean_f1_delta"] == 0.1
    assert item["substring"]["arm_only_success"] == 1
    assert item["substring"]["base_only_success"] == 0
    assert "temporal-reasoning" in item["by_question_type"]


def test_pair_reports_evidence_sha_and_flags_mismatch() -> None:
    """边界：证据哈希不同必须显式标记，不能称受控同证据对照."""
    baseline_run = _run("4b", {"q1": True}, 0.2)
    candidate_run = _run("8b", {"q1": False}, 0.1)
    baseline = {"run_metadata": {"evidence_sha256": "aaa"}, "runs": [baseline_run]}
    candidate = {"run_metadata": {"evidence_sha256": "bbb"}, "runs": [candidate_run]}
    result = forced_pair_comparisons(baseline, [candidate])
    assert result[0]["same_evidence_sha256"] is False
    assert result[0]["baseline_evidence_sha256"] == "aaa"
    assert result[0]["candidate_evidence_sha256"] == "bbb"


def test_forced_pair_with_one_run_returns_empty() -> None:
    """边界：只有基线时不制造比较."""
    baseline = _run("4b", {"q1": True}, 0.2)
    assert forced_pair_comparisons({"runs": [baseline]}) == []


def test_forced_pair_skips_unshared_questions() -> None:
    """边界：两模型没有共同 question_id 时不输出空检验."""
    baseline = _run("4b", {"q1": True}, 0.2)
    candidate = _run("14b", {"q2": False}, 0.1)
    assert forced_pair_comparisons({"runs": [baseline]}, [{"runs": [candidate]}]) == []
