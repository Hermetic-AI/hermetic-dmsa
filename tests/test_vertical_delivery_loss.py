"""四层交付损耗报表的测试：归因桶互斥、答案串代理口径与数据形状兼容。"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from benchmarks.vertical.delivery_loss import (
    BUCKETS,
    answer_in_text,
    build,
    classify,
    normalize,
    rate,
)
from benchmarks.vertical.evidence_join import EvidenceJoinError

RESULTS = Path(__file__).resolve().parents[1] / "benchmarks" / "results"

_FROZEN = (
    RESULTS / "vertical-longmemeval-qa-v2.json",
    RESULTS / "vertical-longmemeval-qa-v2-evidence.jsonl",
    RESULTS / "vertical-longmemeval-hybrid.json",
    RESULTS / "vertical-longmemeval-hits.jsonl",
    RESULTS / "vertical-500-qwen-hybrid-4b-stop.json",
    RESULTS / "vertical-qwen3-tei-hybrid-evidence.jsonl",
    RESULTS / "vertical-longmemeval-hybrid-qwen3-tei.json",
)
requires_frozen_results = pytest.mark.skipif(
    not all(path.is_file() for path in _FROZEN),
    reason="冻结评测结果未随仓库检出",
)


def test_normalize_folds_whitespace_and_case() -> None:
    """规范化必须把大小写与空白折叠掉，否则包含判断会漏。"""
    assert normalize("  Bachelor   Of  SCIENCE ") == "bachelor of science"


def test_answer_in_text_ignores_empty_gold() -> None:
    """空 gold 答案串不得判成命中。"""
    assert answer_in_text([""], "anything") is False
    assert answer_in_text(["degree"], "I got my degree here") is True


def test_classify_buckets_are_mutually_exclusive() -> None:
    """四类归因必须覆盖所有组合且互斥。"""
    assert classify(True, True, True) == "answered_correct"
    assert classify(False, True, True) == "answered_correct"
    assert classify(False, False, False) == "gold_session_not_selected"
    assert classify(True, False, False) == "selected_but_answer_not_delivered"
    assert classify(True, True, False) == "answer_delivered_but_wrong"
    assert set(BUCKETS) == {
        "answered_correct",
        "gold_session_not_selected",
        "selected_but_answer_not_delivered",
        "answer_delivered_but_wrong",
    }


def test_rate_returns_none_on_empty_denominator() -> None:
    """分母为 0 必须返回 None，不能伪造 0 的比率。"""
    assert rate(3, 6) == 0.5
    assert rate(0, 0) is None


def _args(**overrides) -> argparse.Namespace:
    base = {
        "qa": RESULTS / "vertical-longmemeval-qa-v2.json",
        "evidence": RESULTS / "vertical-longmemeval-qa-v2-evidence.jsonl",
        "retrieval": RESULTS / "vertical-longmemeval-hybrid.json",
        "hits": RESULTS / "vertical-longmemeval-hits.jsonl",
        "arm": "sparse_evidence",
        "retrieval_arm": None,
        "top_k": 5,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


@requires_frozen_results
def test_build_matches_known_sparse_rates() -> None:
    """与已落盘的 sparse 结果对账：入选率必须等于 0.706，端到端必须等于 0.216。"""
    report = build(_args())
    assert report["layer_rates"]["selected_rate"] == 0.706
    assert report["layer_rates"]["end_to_end_rate"] == 0.216
    assert report["selection_crosscheck"]["n_disagree"] == 0
    assert sum(report["buckets"].values()) == report["layer_rates"]["n_answered"]


@requires_frozen_results
def test_build_reads_replay_shape_and_topk_lookup() -> None:
    """重放形状的落盘缺 evidence_recall 时必须回退同源检索落盘，并按 top_k 取 recall_any。"""
    report = build(
        _args(
            qa=RESULTS / "vertical-500-qwen-hybrid-4b-stop.json",
            evidence=RESULTS / "vertical-qwen3-tei-hybrid-evidence.jsonl",
            retrieval=RESULTS / "vertical-longmemeval-hybrid-qwen3-tei.json",
            arm="hybrid_evidence",
            retrieval_arm="hybrid",
        )
    )
    assert report["layer_rates"]["selected_rate"] == 0.942
    assert report["selection_crosscheck"]["selected_source"] == ["retrieval_scores"]
    assert report["join_validation"]["evidence_digest_checked"] is True
    assert report["join_validation"]["n_rankings_crosschecked"] == 500


@requires_frozen_results
def test_build_rejects_cross_run_retrieval_pairing() -> None:
    """回归（方案 §2.5）: 证据与检索来自不同运行时必须拒绝合表，不再静默混用.

    原事故: 回答与证据取自 Qwen3 运行，入选判断却取自 nomic 检索文件，
    500 题里只有 108 题排名一致，导致 18 题会话命中标记错误。
    """
    with pytest.raises(EvidenceJoinError, match="top-k ranking differs"):
        build(
            _args(
                qa=RESULTS / "vertical-500-qwen-hybrid-4b-stop.json",
                evidence=RESULTS / "vertical-qwen3-tei-hybrid-evidence.jsonl",
                retrieval=RESULTS / "vertical-longmemeval-hybrid.json",
                arm="hybrid_evidence",
                retrieval_arm="hybrid",
            )
        )
