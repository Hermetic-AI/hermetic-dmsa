"""分数门端到端反事实的正常、边界和连接异常测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.gate_score_sweep import (
    qa_rows_for_source,
    score_decisions,
    sweep_score_rows,
)


def _source() -> dict:
    """构造可复用的已作答结果。"""
    return {
        "answer": "Delta",
        "answer_raw": "Delta",
        "abstained": False,
        "evidence_chars": 100,
        "evidence_recall": False,
        "substring": True,
        "f1": 1.0,
    }


def _qa_row() -> dict:
    """构造单题 QA 行。"""
    return {
        "question_id": "q1",
        "question_type": "t",
        "gold_answer": ["Delta"],
        "arms": {"sparse_evidence": _source()},
    }


def test_score_decisions_top1_floor_and_or() -> None:
    """正常路径：top1 阈值、relative-floor 与 OR 决策分别计算."""
    hits = [{"score": 0.02}, {"score": 0.01}, {"score": 0.009}]
    decisions = score_decisions(hits, score_threshold=0.03, floor_ratio=0.45, min_evidence=4)
    assert decisions["top1_score<0.030000"] is True
    assert decisions["score_floor_survivors<4"] is True
    assert decisions["top1_or_floor"] is True
    kept = [{"score": 0.1}, {"score": 0.09}, {"score": 0.08}, {"score": 0.07}]
    decisions = score_decisions(kept, score_threshold=0.03, floor_ratio=0.45, min_evidence=4)
    assert decisions["top1_or_floor"] is False


def test_sweep_reuses_answer_and_converts_abstention() -> None:
    """正常路径：低分被替换为 UNKNOWN，高分保留原答案。"""
    rows, names = sweep_score_rows(
        [_qa_row()],
        [
            {
                "question_id": "q1",
                "arm": "sparse",
                "hits": [],
                "ranked": [],
                "gold_session_ids": ["s1"],
            }
        ],
        score_threshold=0.03,
    )
    assert len(names) == 3
    assert rows[0]["arms"][names[0]]["abstained"] is True
    assert rows[0]["arms"][names[0]]["answer"] == "UNKNOWN"
    assert rows[0]["arms"][names[0]]["substring"] is False


def test_sweep_rejects_missing_qa_or_dump() -> None:
    """异常路径：无法按题连接时必须失败，不能默认为未命中或高分."""
    with pytest.raises(ValueError, match="missing source answer or retrieval dump"):
        sweep_score_rows([_qa_row()], [], score_threshold=0.03)
    row = _qa_row()
    del row["arms"]["sparse_evidence"]
    with pytest.raises(ValueError, match="missing source answer"):
        sweep_score_rows(
            [row],
            [{"question_id": "q1", "hits": []}],
            score_threshold=0.03,
        )


def test_missing_recall_is_derived_from_verified_dump() -> None:
    """边界：replay 行缺 recall 时由同题 dump 补齐，不保持 unknown."""
    row = _qa_row()
    del row["arms"]["sparse_evidence"]["evidence_recall"]
    converted, _ = sweep_score_rows(
        [row],
        [
            {
                "question_id": "q1",
                "hits": [{"score": 0.9}],
                "ranked": ["s1"],
                "gold_session_ids": ["s1"],
            }
        ],
        score_threshold=0.03,
    )
    assert converted[0]["arms"]["top1_or_floor"]["evidence_recall"] is True


def test_qa_rows_for_replay_requires_one_matching_run() -> None:
    """异常边界：runs 结构缺行或多模型匹配时不能静默输出空指标."""
    report = {
        "runs": [
            {
                "metrics": {"overall": {"hybrid_evidence": {}}},
                "rows": [_qa_row()],
            }
        ]
    }
    assert qa_rows_for_source(report, "hybrid_evidence") == [_qa_row()]
    with pytest.raises(ValueError, match="exactly one non-empty"):
        qa_rows_for_source({"runs": []}, "hybrid_evidence")
    report["runs"].append(report["runs"][0])
    with pytest.raises(ValueError, match="exactly one non-empty"):
        qa_rows_for_source(report, "hybrid_evidence")


def test_sweep_rejects_recall_mismatch() -> None:
    """异常路径：QA 与 hits dump 的 gold 召回不一致时禁止连接."""
    with pytest.raises(ValueError, match="evidence_recall mismatch"):
        sweep_score_rows(
            [_qa_row()],
            [
                {
                    "question_id": "q1",
                    "hits": [{"score": 0.9}],
                    "ranked": ["s1"],
                    "gold_session_ids": ["s1"],
                }
            ],
            score_threshold=0.03,
        )
