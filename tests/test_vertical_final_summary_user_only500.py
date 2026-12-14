"""500 题 user-only 模型汇总的正常、异常与边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_user_only500 import (
    user_only_500_markdown,
    user_only_500_summary,
)


def _run(label: str, correct: bool, *, delivery: str = "embedded_user_only") -> dict[str, Any]:
    """构造单题单臂模型 run."""
    return {
        "spec": {"label": label, "model": label},
        "record_count": 1,
        "error_count": 0,
        "prompt_mode": "answer_anyway",
        "max_tokens": 128,
        "num_ctx": 4096,
        "system_delivery": delivery,
        "system_prompt_sha256": "sys",
        "metrics": {"overall": {"hybrid_evidence": {"end_to_end_accuracy": float(correct)}}},
        "rows": [
            {
                "question_id": "q1",
                "question_type": "t",
                "arms": {"hybrid_evidence": {"substring": correct, "f1": float(correct)}},
            }
        ],
    }


def _report(label: str, correct: bool, *, sha: str = "evidence") -> dict[str, Any]:
    """构造带证据 SHA 的报告."""
    return {"run_metadata": {"evidence_sha256": sha}, "runs": [_run(label, correct)]}


def test_same_conditions_emit_model_pair_and_markdown() -> None:
    """正常路径：同 SHA、同提示时输出配对和置信区间."""
    block = user_only_500_summary(
        [_report("4b", False), _report("32b", True)], {"metrics": {"overall": {}}}
    )
    assert block["same_evidence_sha256"] is True
    assert block["same_system_prompt_sha256"] is True
    assert block["same_delivery"] is True
    assert block["same_question_ids"] is True
    pair = block["all_pair_tests"][0]
    assert pair["substring"]["arm_only_success"] == 1
    assert block["question_type_pair_first_two"]["t"]["paired_cases"] == 1
    text = "\n".join(user_only_500_markdown(block))
    assert "| 4b | 4b | embedded_user_only | 0.0 | None | 0 | 0/0 @ 128 | 0 | 0 |" in text
    assert "user-only forced answer" in text
    assert "same-evidence-SHA=True" in text
    assert "WARNING" not in text


def test_different_evidence_or_delivery_is_not_pure_model_pair() -> None:
    """异常边界：证据或送达方式不同必须显式警告."""
    block = user_only_500_summary(
        [_report("4b", False), _report("32b", True, sha="other")], {}
    )
    assert block["same_evidence_sha256"] is False
    assert "WARNING" in "\n".join(user_only_500_markdown(block))
    mixed = user_only_500_summary(
        [
            {"run_metadata": {"evidence_sha256": "e"}, "runs": [_run("4b", False)]},
            {
                "run_metadata": {"evidence_sha256": "e"},
                "runs": [_run("32b", True, delivery="chat_role")],
            },
        ],
        {},
    )
    assert mixed["same_delivery"] is False
    assert "WARNING" in "\n".join(user_only_500_markdown(mixed))
    changed_ids = _report("4b", False)
    other = _report("32b", True)
    other["runs"][0]["rows"][0]["question_id"] = "q2"
    mismatch = user_only_500_summary([changed_ids, other], {})
    assert mismatch["same_question_ids"] is False
    assert "WARNING" in "\n".join(user_only_500_markdown(mismatch))


def test_mixed_stop_decoding_is_not_a_comparable_model_pair() -> None:
    """异常边界：自由生成与首行停止不能混在同一模型配对."""
    free = _report("4b", False)
    stopped = _report("32b", True)
    stopped["runs"][0]["stop_at_newline"] = True
    block = user_only_500_summary([free, stopped], {})
    assert block["same_stop_at_newline"] is False
    assert "WARNING" in "\n".join(user_only_500_markdown(block))
    assert block["all_pair_tests"][0]["same_stop_at_newline"] is False


def test_empty_reports_do_not_create_block() -> None:
    """边界：无有效 run 时返回空结构，不伪造指标."""
    assert user_only_500_summary([]) == {}
    assert user_only_500_summary([{"runs": []}]) == {}
    assert user_only_500_markdown({}) == []
