"""无证据先验配对的模型匹配、臂名兼容与边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_prior import (
    match_prior_memory_run,
    prior_vs_memory_paired,
)


def _run(label: str, model: str, arm: str, successes: dict[str, bool]) -> dict[str, Any]:
    """构造单臂模型报告."""
    return {
        "spec": {"label": label, "model": model},
        "rows": [
            {
                "question_id": question_id,
                "question_type": "t",
                "arms": {arm: {"substring": success}},
            }
            for question_id, success in successes.items()
        ],
    }


def test_match_prior_memory_run_prefers_exact_model() -> None:
    """正常路径：相同模型名优先于标签规模匹配."""
    prior = {"spec": {"label": "qwen3-8b-prior", "model": "qwen3:8b"}}
    runs = [
        {"spec": {"label": "4b", "model": "qwen3:4b"}},
        {"spec": {"label": "8b", "model": "qwen3:8b"}},
    ]
    assert match_prior_memory_run(prior, runs) is runs[1]


def test_match_prior_memory_run_falls_back_to_size() -> None:
    """边界：微调模型名不同但标签规模唯一时可配对."""
    prior = {"spec": {"label": "qwen3-4b-prior", "model": "dmsa-eval-qwen3:4b"}}
    runs = [{"spec": {"label": "4b-forced", "model": "other-4b-checkpoint"}}]
    assert match_prior_memory_run(prior, runs) is runs[0]


def test_match_prior_memory_run_rejects_ambiguous_or_missing() -> None:
    """异常路径：规模缺失或候选不唯一时不得跨模型硬配."""
    prior = {"spec": {"label": "unknown-prior", "model": "x"}}
    assert match_prior_memory_run(prior, []) is None
    prior = {"spec": {"label": "8b-prior", "model": "x"}}
    runs = [
        {"spec": {"label": "a8b", "model": "a8b"}},
        {"spec": {"label": "b8b", "model": "b8b"}},
    ]
    assert match_prior_memory_run(prior, runs) is None


def test_prior_vs_memory_paired_supports_different_arm_names() -> None:
    """正常路径：memory/prior 臂名不同也能按题对齐并做 McNemar."""
    memory = _run("4b", "m4", "sparse_evidence", {"q1": True, "q2": False})
    prior = _run("4b-prior", "m4", "prior", {"q1": False, "q2": False})
    result = prior_vs_memory_paired(memory, prior)
    assert result["paired_cases"] == 2
    assert result["overall"]["base_only_success"] == 1
    assert result["overall"]["arm_only_success"] == 0
    assert result["by_question_type"]["t"]["paired_cases"] == 2


def test_prior_vs_memory_paired_skips_unusable_rows() -> None:
    """边界：缺行、多臂行或空输入不能产生错误配对."""
    memory = _run("4b", "m4", "sparse_evidence", {"q1": True})
    prior = _run("4b-prior", "m4", "prior", {"q2": True})
    assert prior_vs_memory_paired(memory, prior)["paired_cases"] == 0
    multi = {
        "rows": [
            {"question_id": "q1", "question_type": "t", "arms": {"a": {}, "b": {}}}
        ]
    }
    assert prior_vs_memory_paired(multi, prior)["paired_cases"] == 0
    empty = prior_vs_memory_paired({"rows": []}, {"rows": []})
    assert empty["paired_cases"] == 0
    assert empty["overall"]["paired_cases"] == 0
