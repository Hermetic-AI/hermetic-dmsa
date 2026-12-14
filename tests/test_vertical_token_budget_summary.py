"""128/512 token 诊断的配对、截断计数与缺失输入测试."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.token_budget_summary import (
    sparse_evidence_subset_match,
    token_budget_markdown,
    token_budget_summary,
)


def _report(label: str, arm: str, answer: bool, tokens: int) -> dict[str, Any]:
    """构造单题报告。"""
    return {
        "run_metadata": {"evidence_sha256": "same"},
        "runs": [
            {
                "spec": {"label": label},
                "max_tokens": tokens,
                "rows": [
                    {
                        "question_id": "q1",
                        "arms": {
                            arm: {
                                "substring": answer,
                                "f1": float(answer),
                                "eval_tokens": tokens,
                            }
                        },
                    }
                ],
                "metrics": {
                    "overall": {arm: {"end_to_end_accuracy": float(answer), "mean_f1": 0.5}}
                },
            }
        ],
    }


def test_token_budget_pairs_same_question_and_counts_truncation() -> None:
    """正常路径：同题两档输出配对，512 截断数来自诊断 run."""
    baseline = _report("128", "sparse_evidence", False, 128)
    diagnostic = _report("512", "sparse_evidence", True, 512)
    result = token_budget_summary(baseline, diagnostic)
    arm = result["arms"]["sparse_evidence"]
    assert arm["paired_cases"] == 1
    assert arm["same_evidence_pair"] is True
    assert arm["truncated_at_512"] == 1
    assert arm["substring_128_vs_512"]["arm_only_success"] == 1
    assert result["same_full_evidence_file_sha256"] is True
    text = "\n".join(token_budget_markdown(result))
    assert "512 tokens" in text
    assert "sparse_evidence" in text


def test_token_budget_selects_matching_model_from_multiple_runs() -> None:
    """异常边界：baseline 含 4B/8B 时必须选同模型，不能用最后一个 run."""
    baseline = _report("4b", "sparse_evidence", False, 128)
    baseline["runs"][0]["spec"]["model"] = "qwen:4b"
    other = _report("8b", "sparse_evidence", True, 128)
    other["runs"][0]["spec"]["model"] = "qwen:8b"
    baseline["runs"].append(other["runs"][0])
    diagnostic = _report("512", "sparse_evidence", False, 512)
    diagnostic["runs"][0]["spec"]["model"] = "qwen:4b"
    result = token_budget_summary(baseline, diagnostic)
    test = result["arms"]["sparse_evidence"]["substring_128_vs_512"]
    assert test["base_only_success"] == 0
    assert test["arm_only_success"] == 0
    assert result["arms"]["sparse_evidence"]["paired_cases"] == 1


def test_token_budget_indexes_multiple_arms_on_same_row() -> None:
    """边界：replay 可把 sparse/hybrid 放在同一题行，必须逐臂展开."""
    baseline = _report("128", "sparse_evidence", False, 128)
    diagnostic = _report("512", "sparse_evidence", False, 512)
    row = diagnostic["runs"][0]["rows"][0]
    row["arms"]["hybrid_evidence"] = {
        "substring": True,
        "f1": 1.0,
        "eval_tokens": 512,
    }
    diagnostic["runs"][0]["metrics"]["overall"]["hybrid_evidence"] = {
        "end_to_end_accuracy": 1.0,
        "mean_f1": 1.0,
    }
    result = token_budget_summary(baseline, diagnostic)
    assert result["arms"]["sparse_evidence"]["paired_cases"] == 1
    assert result["arms"]["hybrid_evidence"]["paired_cases"] == 0
    assert result["arms"]["hybrid_evidence"]["end_to_end_accuracy"] == 1.0


def test_sparse_evidence_subset_match_compares_actual_text(tmp_path: Path) -> None:
    """正常/异常：逐题比较 JSONL 文本，缺失文件明确不可验证."""
    left = tmp_path / "left.jsonl"
    right = tmp_path / "right.jsonl"
    row = {"question_id": "q1", "arm": "sparse_evidence", "evidence": "same"}
    left.write_text(json.dumps(row) + "\n", encoding="utf-8")
    right.write_text(json.dumps(row) + "\n", encoding="utf-8")
    baseline = {"run_metadata": {"evidence": str(left)}}
    diagnostic = {"run_metadata": {"evidence": str(right)}}
    match = sparse_evidence_subset_match(baseline, diagnostic)
    assert match["status"] == "verified"
    assert match["compared"] == match["exact_matches"] == 1
    right.write_text(json.dumps({**row, "evidence": "different"}) + "\n", encoding="utf-8")
    assert sparse_evidence_subset_match(baseline, diagnostic)["status"] == "mismatch"
    missing = {"run_metadata": {"evidence": str(tmp_path / "none.jsonl")}}
    assert sparse_evidence_subset_match(baseline, missing)["status"] == ("evidence_file_missing")


def test_hybrid_evidence_subset_can_be_verified_independently(tmp_path: Path) -> None:
    """正常路径：整文件 SHA 不同仍可逐题校验 hybrid 子集，不借用 sparse 标签."""
    left = tmp_path / "left.jsonl"
    right = tmp_path / "right.jsonl"
    sparse = {"question_id": "q1", "arm": "sparse_evidence", "evidence": "sparse"}
    hybrid = {"question_id": "q1", "arm": "hybrid_evidence", "evidence": "same-hybrid"}
    left.write_text(json.dumps(sparse) + "\n" + json.dumps(hybrid) + "\n", encoding="utf-8")
    right.write_text(json.dumps(hybrid) + "\n", encoding="utf-8")
    baseline = _report("128", "hybrid_evidence", False, 128)
    diagnostic = _report("512", "hybrid_evidence", True, 512)
    baseline["run_metadata"]["evidence"] = str(left)
    diagnostic["run_metadata"]["evidence"] = str(right)
    baseline["run_metadata"]["evidence_sha256"] = "left-sha"
    diagnostic["run_metadata"]["evidence_sha256"] = "right-sha"
    result = token_budget_summary(baseline, diagnostic, evidence_arm="hybrid_evidence")
    subset = result["evidence_subset"]
    assert subset["arm"] == "hybrid_evidence"
    assert subset["status"] == "verified"
    assert subset["exact_matches"] == subset["compared"] == 1
    assert result["arms"]["hybrid_evidence"]["same_evidence_pair"] is True
    assert result["same_full_evidence_file_sha256"] is False
    assert "hybrid_evidence evidence subset" in "\n".join(token_budget_markdown(result))


def test_token_budget_without_reports_is_empty() -> None:
    """边界：缺基线或诊断时不生成伪结果."""
    assert token_budget_summary(None, None) == {}
    assert token_budget_markdown({}) == []


def test_token_budget_sha_mismatch_is_explicit() -> None:
    """异常边界：证据文件不同必须保留 false，不能声称同证据."""
    left = _report("128", "a", False, 128)
    right = _report("512", "a", False, 512)
    right["run_metadata"]["evidence_sha256"] = "different"
    result = token_budget_summary(left, right)
    assert result["same_full_evidence_file_sha256"] is False
