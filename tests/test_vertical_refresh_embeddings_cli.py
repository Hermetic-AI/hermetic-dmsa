"""偏好 embedding 离线刷新的结果结构兼容测试."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.refresh_embeddings_cli import (
    recompute_metrics,
    rows_from_payload,
)


def test_rows_from_payload_accepts_qa_rows() -> None:
    """正常路径：QA 报告直接返回顶层 rows."""
    rows = [{"question_id": "q"}]
    assert rows_from_payload({"rows": rows}) == (rows, "rows")


def test_rows_from_payload_flattens_replay_runs() -> None:
    """正常路径：replay_compare 的多个 run 合并刷新，保留 run 引用."""
    first = [{"question_id": "q1"}]
    second = [{"question_id": "q2"}]
    payload: dict[str, Any] = {"runs": [{"rows": first}, {"rows": second}]}
    rows, location = rows_from_payload(payload)
    assert location == "runs"
    assert rows == first + second


def test_recompute_metrics_refreshes_replay_runs() -> None:
    """正常路径：replay 每个 run 都重算，偏好 embedding 进入 overall."""
    row = {
        "question_id": "q1",
        "question_type": "single-session-preference",
        "gold_answer": ["The user would prefer Adobe Premiere Pro."],
        "arms": {
            "a": {
                "substring": False,
                "f1": 0.0,
                "abstained": False,
                "answer_raw": "Adobe Premiere Pro",
                "preference": {
                    "rule": {"prefer_hit": True, "avoid_violation": False},
                    "embedding_similarity": 0.75,
                },
            }
        },
    }
    payload: dict[str, Any] = {"runs": [{"rows": [row]}]}
    assert recompute_metrics(payload) == 1
    block = payload["runs"][0]["metrics"]["overall"]["a"]["preference"]
    assert block["mean_embedding_similarity"] == 0.75
    assert block["embedding_scorable_tasks"] == 1


def test_rows_from_payload_rejects_missing_rows() -> None:
    """异常路径：没有可刷新行时必须报错，不能静默写出空改动."""
    with pytest.raises(VerticalEvalError, match="rows or runs"):
        rows_from_payload({})


def test_recompute_metrics_adds_content_coverage_without_embedding_call() -> None:
    """正常路径：rules-only 重算生成内容词指标，不触碰 embedding 服务."""
    row = {
        "question_type": "single-session-preference",
        "gold_answer": ["The user would prefer quinoa and roasted vegetables."],
        "arms": {
            "a": {
                "abstained": False,
                "answer_raw": "Try quinoa.",
                "preference": {"rule": {"rule_version": "old"}},
            }
        },
    }
    payload: dict[str, Any] = {"rows": [row], "run_metadata": {"arms": ["a"]}}
    assert recompute_metrics(payload) == 1
    block = payload["metrics"]["overall"]["a"]["preference"]
    assert block["prefer_content_scorable_tasks"] == 1
    assert block["mean_prefer_content_recall"] == round(1 / 3, 4)
    assert block["embedding_scorable_tasks"] == 0
