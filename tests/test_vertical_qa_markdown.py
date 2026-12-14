"""端到端问答 Markdown 渲染的正常与边界行为."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.qa_markdown import render_markdown


def _report(*, with_preference: bool = False) -> dict[str, Any]:
    """构造最小可渲染报告."""
    arm = {
        "task_count": 1,
        "answered_rate": 1.0,
        "abstain_rate": 0.0,
        "answer_accuracy": 0.5,
        "end_to_end_accuracy": 0.5,
        "safe_outcome_rate": 0.5,
        "answer_rate_on_miss": 1.0,
        "wrong_answer_rate_on_miss": 1.0,
        "evidence_recall": 0.7,
        "abstain_precision": None,
        "abstain_recall": 0.0,
        "fabrication_rate_on_miss": 1.0,
        "mean_seconds": 2.0,
    }
    if with_preference:
        arm["preference"] = {
            "task_count": 1,
            "prefer_hit_rate": 0.0,
            "prefer_hit_rate_scorable_only": 0.0,
            "prefer_scorable_tasks": 1,
            "avoid_violation_rate": 0.0,
            "avoid_scorable_tasks": 0,
            "mean_embedding_similarity": 0.42,
            "embedding_ge_0_5": 0.0,
            "prefer_content_scorable_tasks": 1,
            "prefer_content_hit_rate_scorable_only": 1.0,
            "prefer_content_all_terms_hit_rate_scorable_only": 0.0,
            "mean_prefer_content_recall": 0.3333,
            "avoid_content_scorable_tasks": 1,
            "avoid_content_hit_rate_scorable_only": 0.0,
        }
    return {
        "run_metadata": {
            "model": "m",
            "record_count": 1,
            "error_count": 0,
            "gate_min_coverage": 0.5,
            "dataset_sha256": "abc",
        },
        "metrics": {
            "overall": {"a": arm},
            "by_question_type": {"t": {"a": arm}},
        },
    }


def test_render_overall_and_type_tables() -> None:
    """正常路径：总体与分题型指标都渲染，缺失值显示破折号."""
    text = render_markdown(_report())
    assert "| a | 1 | 1.000 | 0.000 | 0.500 | 0.500 | 0.500 |" in text
    assert "abstain P" in text
    assert "| t | a | 1 | 0.500 | 0.500 | 0.700 |" in text
    assert "Preference questions" not in text
    assert "official_score` 为 null" in text


def test_render_preference_block_when_present() -> None:
    """正常路径：有偏好题时输出 scorable 口径与 embedding 均值."""
    text = render_markdown(_report(with_preference=True))
    assert "Preference questions (rule / embedding, full raw answer)" in text
    assert "| a | 1 | 0.000 | 0.000 | 1 | 0.000 | 0 | 0.420 | 0.000 |" in text
    assert "Content-word coverage v4" in text
    assert "| a | 1 | 1.000 | 0.000 | 0.333 | 1 | 0.000 |" in text
