"""Qwen hybrid 模型汇总的正常、缺失与跨证据配对测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_qwen_models import (
    qwen_diagnostic_entries,
    qwen_diagnostic_markdown,
    qwen_model_markdown,
    qwen_model_summary,
    qwen_pair_notes,
)


def _run(
    label: str,
    model: str,
    successes: dict[str, bool],
    *,
    embedded: bool = False,
) -> dict[str, Any]:
    """构造单模型 run."""
    rows = [
        {
            "question_id": question_id,
            "question_type": "t",
            "arms": {"hybrid_evidence": {"substring": value, "f1": float(value)}},
        }
        for question_id, value in successes.items()
    ]
    accuracy = sum(successes.values()) / len(successes)
    return {
        "spec": {"label": label, "model": model},
        "record_count": len(rows),
        "error_count": 0,
        "force_answer": True,
        "embed_system_in_prompt": embedded,
        "system_prompt_sha256": "same-system",
        "rows": rows,
        "metrics": {
            "overall": {
                "hybrid_evidence": {
                    "task_count": len(rows),
                    "end_to_end_accuracy": accuracy,
                    "mean_f1": accuracy,
                }
            }
        },
    }


def _sparse_row(question_id: str, success: bool) -> dict[str, Any]:
    """构造 sparse 基线行，避免长字典重复。"""
    return {
        "question_id": question_id,
        "arms": {"sparse_evidence": {"substring": success, "f1": float(success)}},
    }


def _report() -> dict[str, Any]:
    """两个模型共享证据的最小报告."""
    return {
        "run_metadata": {"evidence_sha256": "same"},
        "runs": [
            _run("4b", "qwen:4b", {"q1": False, "q2": False}),
            _run("8b", "qwen:8b", {"q1": True, "q2": False}),
        ],
    }


def test_qwen_model_summary_pairs_same_evidence_and_recall() -> None:
    """正常路径：输出模型指标、SHA、配对和证据命中分层."""
    retrieval = {
        "rows": [
            {"question_id": "q1", "arms": {"hybrid": {"recall_any": {"5": True}}}},
            {"question_id": "q2", "arms": {"hybrid": {"recall_any": {"5": False}}}},
        ]
    }
    sparse = {"runs": [{"rows": [_sparse_row("q1", False), _sparse_row("q2", False)]}]}
    result = qwen_model_summary(_report(), retrieval, sparse)
    assert result["evidence_sha256"] == "same"
    assert result["error_count"] == 0
    assert result["forced_pair_tests"][0]["same_evidence_sha256"] is True
    split = result["evidence_splits"][0]["evidence_split"]
    assert split["hit"]["cases"] == 1
    assert split["miss"]["cases"] == 1
    pair = result["retrieval_arm_pair_4b"]
    assert pair["paired_cases"] == 2
    assert pair["substring"]["arm_only_success"] == 0
    text = "\n".join(qwen_model_markdown(result))
    assert "Same Qwen hybrid evidence" in text
    assert "same-evidence-SHA=True" in text


def test_qwen_model_summary_accepts_extra_report_without_merging_file() -> None:
    """正常路径：追加报告展开到模型表与配对，保留各文件 SHA."""
    report = _report()
    extra = {
        "run_metadata": {"evidence_sha256": "same"},
        "runs": [_run("32b", "qwen:32b", {"q1": True, "q2": True})],
    }
    result = qwen_model_summary(report, None, {}, [extra])
    assert [item["label"] for item in result["models"]] == ["4b", "8b", "32b"]
    assert result["forced_pair_tests"][-1]["label"] == "32b"
    assert result["all_reports_same_evidence_sha256"] is True
    assert result["error_count"] == 0


def test_all_model_pairs_flag_different_prompt_delivery() -> None:
    """异常边界：embedded 与 chat-role 不能称为纯模型对照."""
    report = _report()
    report["runs"][1]["embed_system_in_prompt"] = True
    provenance = {
        "models": {
            "qwen:4b": {"system_role_rendered": False},
            "qwen:8b": {"system_role_rendered": True},
        }
    }
    result = qwen_model_summary(report, None, {}, [], provenance)
    pair = result["all_pair_tests"][0]
    assert pair["baseline_prompt_delivery"] == "dropped"
    assert pair["candidate_prompt_delivery"] == "embedded_plus_chat_role"
    assert pair["same_prompt_delivery"] is False
    assert "不能解释为纯模型对照" in pair["prompt_delivery_note"]
    assert pair["same_system_prompt_sha256"] is True


def test_user_only_delivery_is_not_merged_with_dual_system() -> None:
    """回归：user-only 与 embedded+chat-role 不是同一提示条件."""
    report = _report()
    report["runs"][0]["system_delivery"] = "embedded_user_only"
    report["runs"][1]["system_delivery"] = "embedded_plus_chat_role"
    result = qwen_model_summary(report, None, {})
    pair = result["all_pair_tests"][0]
    assert pair["baseline_prompt_delivery"] == "embedded_user_only"
    assert pair["candidate_prompt_delivery"] == "embedded_plus_chat_role"
    assert pair["same_prompt_delivery"] is False


def test_qwen_pair_notes_include_uncertainty_and_sha_mismatch() -> None:
    """正常/异常：32B notes 带 p/F1 区间与未校正声明，SHA 不一致另告警."""
    block = {
        "all_reports_same_evidence_sha256": False,
        "all_pair_tests": [
            {
                "label": "qwen-hybrid-32b-forced",
                "baseline": "4b",
                "accuracy_delta": 0.0584,
                "substring": {"mcnemar_p_exact_two_sided": 0.118},
                "f1_bootstrap": {
                    "mean_f1_delta": 0.066,
                    "ci95_low": -0.004,
                    "ci95_high": 0.134,
                },
            },
            {"label": "8b", "baseline": "4b"},
        ],
    }
    notes = qwen_pair_notes(block)
    assert len(notes) == 2
    assert "p=0.118" in notes[0]
    assert "未做多重比较校正" in notes[0]
    assert "SHA 不一致" in notes[1]
    assert qwen_pair_notes({}) == []


def test_qwen_extra_report_with_different_sha_is_flagged() -> None:
    """异常边界：追加模型若不是同一证据文件，不能宣称全部同 SHA."""
    extra = {
        "run_metadata": {"evidence_sha256": "different"},
        "runs": [_run("32b", "qwen:32b", {"q1": True, "q2": True})],
    }
    result = qwen_model_summary(_report(), None, {}, [extra])
    assert result["all_reports_same_evidence_sha256"] is False
    pair = result["forced_pair_tests"][-1]
    assert pair["same_evidence_sha256"] is False


def test_diagnostic_entries_show_actual_token_limit_and_truncation() -> None:
    """正常路径：512-token 诊断显示 512，不沿用旧的 128 文案或计数."""
    run = _run("qwen3-4b-512", "qwen3:4b", {"q1": False})
    run["max_tokens"] = 512
    run["rows"][0]["arms"]["hybrid_evidence"].update(
        answer_raw="reasoning still running", eval_tokens=512, abstained=False
    )
    entries = qwen_diagnostic_entries([{"runs": [run]}])
    entry = entries[0][0]
    assert entry["max_tokens"] == 512
    assert entry["truncated"] == 1
    assert entry["compared_answered_with_raw"] == 1
    text = "\n".join(qwen_diagnostic_markdown(entries))
    assert "1/1 @ 512" in text
    assert "128/512-token" in text


def test_qwen_model_summary_without_report_is_empty() -> None:
    """边界：没有模型结果时不伪造表格或配对."""
    assert qwen_model_summary(None, None, {}) == {}
    assert qwen_model_markdown({}) == []


def test_retrieval_arm_pair_uses_only_shared_questions() -> None:
    """边界：跨检索证据比较只对齐共有题，且明确不是同证据 SHA."""
    sparse = {"runs": [{"rows": [_sparse_row("q1", True), _sparse_row("q3", True)]}]}
    result = qwen_model_summary(_report(), None, sparse)
    pair = result["retrieval_arm_pair_4b"]
    assert pair["paired_cases"] == 1
    assert "不是同证据 SHA" in pair["comparison_note"]
