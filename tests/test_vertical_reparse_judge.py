"""judge 离线重解析的正常、异常与边界行为."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.reparse_judge import reparse


def _report() -> dict[str, Any]:
    return {
        "run_metadata": {"arms": ("sparse_evidence",)},
        "rows": [
            {
                "question_type": "t",
                "arms": {
                    "sparse_evidence": {
                        "abstained": False,
                        "substring": False,
                        "f1": 0.0,
                        "evidence_recall": True,
                        "seconds": 1.0,
                        "prompt_tokens": 10,
                        "judge": {"verdict": "UNPARSED", "raw": "正确", "verified": False},
                    }
                },
            },
            {
                "question_type": "t",
                "arms": {
                    "sparse_evidence": {
                        "abstained": False,
                        "substring": False,
                        "f1": 0.0,
                        "evidence_recall": None,
                        "seconds": 1.0,
                        "prompt_tokens": 10,
                        "judge": {"verdict": "CORRECT", "raw": "CORRECT", "verified": False},
                    }
                },
            },
        ],
    }


def test_reparse_updates_changed_verdict_and_metrics() -> None:
    """正常路径：UNPARSED 改成 CORRECT，保留旧判定并重算指标."""
    report, updated = reparse(_report())
    assert updated == 1
    judge = report["rows"][0]["arms"]["sparse_evidence"]["judge"]
    assert judge["verdict"] == "CORRECT"
    assert judge["previous_verdict"] == "UNPARSED"
    summary = report["metrics"]["overall"]["sparse_evidence"]
    assert summary["judge_accuracy_unverified"] == 1.0
    assert report["run_metadata"]["judge_reparsed"] is True


def test_reparse_is_idempotent_and_keeps_other_fields() -> None:
    """边界：重复重判不再产生变更，且不动答案等字段."""
    first, _ = reparse(_report())
    second, updated = reparse(first)
    assert updated == 0
    assert second["rows"][0]["arms"]["sparse_evidence"]["f1"] == 0.0
    assert second["rows"][0]["arms"]["sparse_evidence"]["judge"]["raw"] == "正确"


def test_reparse_ignores_rows_without_judge() -> None:
    """边界：没有 judge 的臂不受影响，空 rows 也能汇总."""
    report = _report()
    report["rows"][0]["arms"]["sparse_evidence"].pop("judge")
    new_report, updated = reparse(report)
    assert updated == 0
    assert "judge" not in new_report["rows"][0]["arms"]["sparse_evidence"]
    empty = {"run_metadata": {"arms": ()}, "rows": []}
    result, count = reparse(empty)
    assert count == 0
    assert result["metrics"]["overall"] == {}
