"""oracle 汇总的不可部署标记、配对与空输入测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.oracle_summary import oracle_markdown, oracle_summary


def _report(arm: str, success: bool) -> dict[str, Any]:
    """构造单题模型报告。"""
    return {
        "run_metadata": {"evidence_sha256": "oracle-sha"},
        "runs": [
            {
                "spec": {"label": "4b-oracle"},
                "record_count": 1,
                "error_count": 0,
                "rows": [
                    {
                        "question_id": "q1",
                        "arms": {arm: {"substring": success, "f1": float(success)}},
                    }
                ],
                "metrics": {
                    "overall": {arm: {"task_count": 1, "end_to_end_accuracy": float(success)}}
                },
            }
        ],
    }


def test_oracle_summary_pairs_sparse_and_flags_not_deployable() -> None:
    """正常路径：oracle 标记保留，配对只比较同题同模型。"""
    result = oracle_summary(
        _report("oracle_gold_session_NOT_DEPLOYABLE", True),
        _report("sparse_evidence", False),
    )
    assert result["oracle"] is True
    assert result["deployable"] is False
    assert result["error_count"] == 0
    pair = result["vs_sparse_same_model"]
    assert pair["paired_cases"] == 1
    assert pair["substring"]["arm_only_success"] == 1
    text = "\n".join(oracle_markdown(result))
    assert "NOT DEPLOYABLE" in text
    assert "oracle-only=1" in text


def test_oracle_summary_without_report_is_empty() -> None:
    """边界：没有 oracle 结果时不输出伪上限。"""
    assert oracle_summary(None, {}) == {}
    assert oracle_markdown({}) == []


def test_oracle_summary_without_sparse_baseline_keeps_metrics() -> None:
    """边界：缺 sparse baseline 时保留 oracle 指标但不伪造配对。"""
    result = oracle_summary(_report("oracle", True), {"runs": []})
    assert result["models"][0]["end_to_end_accuracy"] == 1.0
    assert result["vs_sparse_same_model"] == {}


def test_chunk_oracle_records_candidate_pool_coverage() -> None:
    """正常路径：chunk oracle 记录候选池漏回，并与 session oracle 区分."""
    result = oracle_summary(
        _report("oracle_gold_chunk_NOT_DEPLOYABLE", True),
        _report("sparse_evidence", False),
        kind="chunk",
        evidence_rows=[
            {"gold_chits": 0, "candidate_k": 50},
            {"gold_chits": 2, "candidate_k": 50},
        ],
    )
    coverage = result["evidence_coverage"]
    assert result["kind"] == "chunk"
    assert coverage["rows_without_gold_chunk"] == 1
    assert coverage["gold_chit_total"] == 2
    assert coverage["gold_chit_distribution"] == {"0": 1, "2": 1}
    text = "\n".join(oracle_markdown(result))
    assert "Gold-filtered chunk oracle" in text
    assert "rows without gold chunk=1/2" in text


def test_oracle_pair_skipped_when_model_does_not_match() -> None:
    """异常边界：8B oracle 不能与 4B sparse 跨模型配对."""
    oracle = _report("oracle_gold_chunk_NOT_DEPLOYABLE", True)
    oracle["runs"][0]["spec"]["model"] = "qwen3:8b"
    result = oracle_summary(oracle, _report("sparse_evidence", False), kind="chunk")
    assert result["baseline_model"] == "qwen3:8b"
    assert result["vs_sparse_same_model"] == {}
