"""证据命中分层的正常、缺失标签与边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_evidence import (
    autonomous_abstention,
    evidence_split,
    model_evidence_splits,
    recall_from_retrieval,
    sparse_recall_from_qa,
)


def _item(*, abstained: bool = False, correct: bool = False, f1: float = 0.0) -> dict[str, Any]:
    """构造单条回答结果."""
    return {"abstained": abstained, "substring": correct, "f1": f1}


def _rows() -> list[dict[str, Any]]:
    """构造命中、未命中与缺标签三题."""
    return [
        {"question_id": "hit", "arms": {"a": _item(correct=True, f1=1.0)}},
        {"question_id": "miss", "arms": {"a": _item(correct=False)}},
        {
            "question_id": "abstain",
            "arms": {"a": _item(abstained=True, correct=False)},
        },
        {"question_id": "unknown", "arms": {"a": _item(correct=False)}},
    ]


def test_evidence_split_separates_hit_miss_and_unknown() -> None:
    """正常路径：命中率、未命中作答率与未知标签不混淆."""
    recall = {"hit": True, "miss": False, "abstain": False}
    result = evidence_split(_rows(), "a", recall)
    assert result["hit"]["cases"] == 1
    assert result["hit"]["answer_accuracy"] == 1.0
    assert result["miss"]["cases"] == 2
    # miss 组包含一个作答错误和一个弃答；作答准确率只在已作答样本上算。
    assert result["miss"]["answered"] == 1
    assert result["miss"]["answer_accuracy"] == 0.0
    assert result["miss"]["end_to_end_accuracy"] == 0.0
    assert result["unknown"]["cases"] == 1


def test_evidence_split_empty_group_has_none_rates() -> None:
    """边界：空组比例为 None，不能写成 0%."""
    result = evidence_split([], "a", {})
    assert result["hit"]["cases"] == 0
    assert result["hit"]["answer_accuracy"] is None
    assert result["miss"]["mean_f1"] is None


def test_recall_extractors_and_model_entries() -> None:
    """正常路径：QA 与检索报告都能提取逐题 R@5，并逐模型分层."""
    qa = {
        "rows": [
            {
                "question_id": "q1",
                "arms": {"sparse_evidence": {"evidence_recall": True}},
            },
            {"question_id": "q2", "arms": {"sparse_evidence": {}}},
        ]
    }
    assert sparse_recall_from_qa(qa) == {"q1": True}
    retrieval = {
        "rows": [
            {
                "question_id": "q1",
                "arms": {"hybrid": {"recall_any": {"5": False}}},
            }
        ]
    }
    assert recall_from_retrieval(retrieval) == {"q1": False}
    report = {
        "runs": [
            {
                "spec": {"label": "4b"},
                "prompt_mode": "answer_anyway",
                "metrics": {"overall": {"a": {}}},
                "rows": [{"question_id": "q1", "arms": {"a": _item(correct=True)}}],
            }
        ]
    }
    entries = model_evidence_splits(report, {"q1": True})
    assert entries[0]["label"] == "4b"
    assert entries[0]["evidence_split"]["hit"]["correct"] == 1


def test_autonomous_abstention_separates_miss_and_hit_errors() -> None:
    """正常路径：自主弃答 P/R 与误伤数按 gold-miss 标签计算."""
    rows = [
        {"question_id": "miss", "arms": {"a": _item(abstained=True)}},
        {"question_id": "hit", "arms": {"a": _item(abstained=True)}},
        {"question_id": "answered", "arms": {"a": _item()}},
    ]
    result = autonomous_abstention(rows, "a", {"miss": False, "hit": True, "answered": False})
    assert result["abstain_cases"] == 2
    assert result["correct_abstain_on_miss"] == 1
    assert result["false_abstain_on_hit"] == 1
    assert result["abstain_precision"] == 0.5
    assert result["abstain_recall"] == 0.5


def test_autonomous_abstention_without_labels_is_unavailable() -> None:
    """边界：缺召回标签或没有 miss 时不伪造 P/R."""
    result = autonomous_abstention(_rows(), "a", {})
    assert result["status"].startswith("unavailable")
    assert "abstain_precision" not in result


def test_model_evidence_splits_skips_run_without_arm() -> None:
    """异常边界：空 run 不产生伪造的分层条目."""
    assert model_evidence_splits({"runs": [{"metrics": {"overall": {}}}]}, {}) == []
