"""排序指标口径的正常、异常与边界行为测试（方案 §2.6: 排序分母补测）.

覆盖: 相关条数多于 K 时旧口径拿不到满分而截断口径可满分、两种口径的分母差异、
空返回边界、报告均值与口径版本落盘。
"""

from __future__ import annotations

from dmsa.gradient.replay_models import (
    METRIC_VERSIONS,
    CaseResult,
    ReplayReport,
)


def case(
    retrieved: tuple[str, ...], relevant: tuple[str, ...]
) -> CaseResult:
    """构造一个最小回放样本结果."""
    return CaseResult("c1", retrieved, relevant, "slice")


def test_truncated_ndcg_reaches_one_when_top_k_all_relevant() -> None:
    """正常路径: 前 5 全对但相关条数有 8 条时, 截断口径满分, 旧口径低于 1."""
    relevant = tuple(f"r{i}" for i in range(8))
    retrieved = tuple(f"r{i}" for i in range(5))
    result = case(retrieved, relevant)
    assert result.ndcg_truncated == 1.0
    assert result.ndcg < 1.0
    assert result.recall < 1.0  # recall 仍除以全部相关条数


def test_truncated_matches_legacy_when_relevant_within_k() -> None:
    """边界条件: 相关条数不超过返回长度时两种口径一致."""
    retrieved = ("a", "b", "c")
    relevant = ("b", "a")
    result = case(retrieved, relevant)
    assert result.ndcg == result.ndcg_truncated == 1.0


def test_empty_retrieved_scores_zero() -> None:
    """边界条件: 空返回的截断口径为 0, 不抛零除."""
    assert case((), ("a",)).ndcg_truncated == 0.0
    assert case(("x",), ()).ndcg == 0.0
    assert case(("x",), ()).ndcg_truncated == 0.0


def test_misordered_results_score_partially() -> None:
    """正常路径: 顺序靠后的命中按折损计分, 截断口径不低于旧口径."""
    retrieved = ("x", "y", "a")
    relevant = ("a", "b")
    result = case(retrieved, relevant)
    assert 0.0 < result.ndcg_truncated < 1.0
    assert result.ndcg_truncated >= result.ndcg


def test_report_mean_truncated_and_metric_versions() -> None:
    """正常路径: 报告均值含截断口径, to_dict 落盘口径版本供历史分数追溯."""
    before = (case(("a", "b"), ("a", "b", "c", "d")),)
    after = (case(("a", "b", "c"), ("a", "b", "c", "d")),)
    report = ReplayReport(
        baseline_hash="b",
        candidate_hash="c",
        corpus_hash="o",
        cases_hash="s",
        top_k=3,
        max_chars=1000,
        max_tokens=100,
        before=before,
        after=after,
    )
    assert report.mean_ndcg_truncated_after == 1.0
    assert report.mean_ndcg_truncated_before == 1.0
    assert report.mean_ndcg_after < 1.0
    payload = report.to_dict()
    assert payload["metric_versions"] == dict(METRIC_VERSIONS)
    assert METRIC_VERSIONS["ndcg_truncated"].startswith("ideal-cut-at-k-v1")
