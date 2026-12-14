"""检索层评测命令行摘要渲染与默认臂解析的正常、异常与边界行为."""

from __future__ import annotations

import pytest

from benchmarks.vertical.cli import _markdown, default_arms


def _report(top_ks: list[int]) -> dict[str, object]:
    """构造一个最小报告结构."""
    return {
        "run_metadata": {
            "dataset_sha256": "abc",
            "git_commit": "def",
            "record_count": 2,
            "top_ks": top_ks,
        },
        "metrics": {
            "overall": {
                "sparse": {
                    "task_count": 2,
                    "recall_any@1": 0.5,
                    "recall_any@5": 0.5,
                    "recall_any@10": 1.0,
                    "mrr": 0.5,
                    "mean_search_ms": 1.0,
                }
            },
            "by_question_type": {
                "temporal-reasoning": {
                    "sparse": {
                        "task_count": 2,
                        "recall_any@1": 0.5,
                        "recall_any@5": 0.5,
                        "recall_any@10": 1.0,
                        "mrr": 0.5,
                    }
                }
            },
        },
    }


def test_markdown_uses_largest_top_k_for_type_table() -> None:
    """正常路径：分题型表用本次运行的最大 k，而不是写死 10."""
    text = _markdown(_report([1, 5, 10]))
    assert "| Type | Arm | Tasks | R_any@10 | MRR |" in text
    assert "| temporal-reasoning | sparse | 2 | 1.000 | 0.500 |" in text


def test_markdown_falls_back_when_k_absent() -> None:
    """边界：本次运行没有 k=10 时，分题型表改用实际最大 k 且不写 0."""
    text = _markdown(_report([1, 5]))
    assert "| Type | Arm | Tasks | R_any@5 | MRR |" in text
    assert "| temporal-reasoning | sparse | 2 | 0.500 | 0.500 |" in text
    assert "R_any@10" not in text


def test_longmemeval_aggregate_empty_rows() -> None:
    """边界：空检索结果集返回 task_count 0."""
    from benchmarks.vertical.longmemeval import aggregate

    report = aggregate([], (1, 5), ("sparse",))
    assert report["overall"]["sparse"] == {"task_count": 0}
    assert report["by_question_type"] == {}


def test_default_arms_puts_hybrid_first_with_embedder() -> None:
    """正常路径：配置 embedder 时 hybrid 是默认检索臂且排在首位."""
    for kind in ("tei", "ollama"):
        arms = default_arms(kind)
        assert arms[0] == "hybrid"
        assert set(arms) == {"hybrid", "sparse", "sparse_as_of", "recency"}


def test_default_arms_without_embedder_drops_hybrid() -> None:
    """边界：无 embedder 时 dense 通道不可用，回退纯稀疏臂."""
    assert default_arms("none") == ("sparse", "sparse_as_of", "recency")
    assert default_arms(None) == ("sparse", "sparse_as_of", "recency")


def test_default_arms_rejects_unknown_kind() -> None:
    """异常路径：未知 embedder 种类直接报错，不猜测默认臂."""
    with pytest.raises(ValueError, match="unknown embedder kind"):
        default_arms("magic")
