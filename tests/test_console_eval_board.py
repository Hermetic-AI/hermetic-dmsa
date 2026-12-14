"""代理指标榜单契约：指标并集、默认指标、排名、未排名清单与类型解析。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services.eval_index import ResultIndex
from dmsa.errors import ConsoleError


def _write(root: Path, name: str, payload: dict[str, Any]) -> Path:
    """写入一个产物文件。"""
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _coding(recall: float, **extra: Any) -> dict[str, Any]:
    """构造 coding 形状产物（payload 声明类型）。"""
    return {
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "run_metadata": {"git_commit": "abc123"},
        "metrics": {"evidence_recall": recall, "ndcg": 0.4, "misleading_memory_rate": 0.1},
        "metrics_by_arm_and_noise": {"no_memory": {"low": {"evidence_recall": recall}}},
        "noise_levels": {"low": [{"task_id": "t1"}]},
        **extra,
    }


def _vertical(recall: float, **extra: Any) -> dict[str, Any]:
    """构造 vertical 形状产物（不声明类型，类型由形状派生）。"""
    return {
        "official_score": None,
        "run_metadata": {"dataset": "longmemeval_s_cleaned"},
        "metrics": {"overall": {"sparse": {"task_count": 20, "recall_any@10": recall}}},
        "rows": [{"question_id": "q1"}],
        **extra,
    }


def _generic(score: float) -> dict[str, Any]:
    """构造 generic 形状产物（无类型可派生）。"""
    return {"official_score": None, "metrics": {"score": score}}


def test_leaderboard_defaults_to_most_covered_metric(tmp_path: Path) -> None:
    """默认指标取覆盖运行最多者，并列时取字典序最小。"""
    _write(tmp_path, "a.json", _coding(0.5))
    _write(tmp_path, "b.json", _coding(0.7))
    _write(tmp_path, "v.json", _vertical(0.6))

    board = ResultIndex(tmp_path).leaderboard()

    assert board["metric"] == "evidence_recall"
    assert [row["run_id"] for row in board["rows"]] == ["b", "a"]
    assert [row["run_id"] for row in board["unranked"]] == ["v"]
    assert board["ranked"] == 2
    assert board["total"] == 3


def test_leaderboard_rejects_unknown_metric(tmp_path: Path) -> None:
    """未知指标抛 ConsoleError（API 层映射为 400）。"""
    _write(tmp_path, "a.json", _coding(0.5))

    with pytest.raises(ConsoleError, match="unknown leaderboard metric"):
        ResultIndex(tmp_path).leaderboard(metric="nope")


def test_leaderboard_rejects_unknown_metric_without_runs(tmp_path: Path) -> None:
    """没有任何产物时显式指标同样算未知。"""
    with pytest.raises(ConsoleError, match="unknown leaderboard metric"):
        ResultIndex(tmp_path).leaderboard(metric="evidence_recall")


def test_leaderboard_without_runs_is_empty(tmp_path: Path) -> None:
    """空目录返回空榜单，且不抛错。"""
    board = ResultIndex(tmp_path).leaderboard()

    assert board["metric"] == ""
    assert board["rows"] == []
    assert board["unranked"] == []
    assert board["metrics"] == []
    assert board["evaluation_types"] == []
    assert board["ranked"] == 0
    assert board["total"] == 0


def test_leaderboard_lists_every_unranked_run(tmp_path: Path) -> None:
    """缺少所选指标的运行全部进入 unranked，并给出各自可用指标。"""
    _write(tmp_path, "a.json", _coding(0.5))
    _write(tmp_path, "b.json", _coding(0.7))
    _write(tmp_path, "v.json", _vertical(0.6))

    board = ResultIndex(tmp_path).leaderboard(metric="sparse.recall_any@10")

    assert [row["run_id"] for row in board["rows"]] == ["v"]
    assert [row["run_id"] for row in board["unranked"]] == ["a", "b"]
    assert {row["reason"] for row in board["unranked"]} == {"metric_not_available"}
    assert board["unranked"][0]["available_metrics"] == [
        "evidence_recall",
        "misleading_memory_rate",
        "ndcg",
    ]
    assert board["total"] == board["ranked"] + len(board["unranked"]) == 3


def test_leaderboard_row_exposes_full_run_context(tmp_path: Path) -> None:
    """已排名记录带齐文件、形状、类型来源、指标、行数、体积、时间与元数据。"""
    path = _write(tmp_path, "a.json", _coding(0.5))

    row = ResultIndex(tmp_path).leaderboard(metric="evidence_recall")["rows"][0]

    assert row["rank"] == 1
    assert row["run_id"] == "a"
    assert row["file"] == "a.json"
    assert row["kind"] == "coding"
    assert row["evaluation_type"] == "synthetic_proxy_not_official"
    assert row["evaluation_type_source"] == "payload"
    assert row["value"] == 0.5
    assert row["headline"]["ndcg"] == 0.4
    assert row["row_count"] == 1
    assert row["size_bytes"] == path.stat().st_size
    assert row["modified_at"] == path.stat().st_mtime
    assert row["run_metadata"] == {"git_commit": "abc123"}


def test_leaderboard_filters_rows_and_unranked(tmp_path: Path) -> None:
    """类型筛选同时作用于 rows 与 unranked。"""
    _write(tmp_path, "a.json", _coding(0.5))
    _write(tmp_path, "v.json", _vertical(0.6))
    _write(tmp_path, "w.json", _vertical(0.8))

    board = ResultIndex(tmp_path).leaderboard(metric="evidence_recall", evaluation_type="vertical")

    assert board["rows"] == []
    assert [row["run_id"] for row in board["unranked"]] == ["v", "w"]
    assert board["total"] == 2
    assert {item["key"] for item in board["metrics"]} == {
        "evidence_recall",
        "misleading_memory_rate",
        "ndcg",
        "sparse.recall_any@10",
        "sparse.task_count",
    }


def test_leaderboard_ranks_from_one_and_breaks_ties_by_run_id(tmp_path: Path) -> None:
    """同值运行按 run_id 定序，rank 从 1 连续编号。"""
    for name in ("c", "a", "b"):
        _write(tmp_path, f"{name}.json", _coding(0.5))

    board = ResultIndex(tmp_path).leaderboard(metric="evidence_recall")

    assert [row["run_id"] for row in board["rows"]] == ["a", "b", "c"]
    assert [row["rank"] for row in board["rows"]] == [1, 2, 3]


def test_leaderboard_sorts_ascending_for_lower_is_better(tmp_path: Path) -> None:
    """误导率越低排名越靠前。"""
    _write(
        tmp_path,
        "high.json",
        _coding(0.5, metrics={"evidence_recall": 0.5, "ndcg": 0.4, "misleading_memory_rate": 0.9}),
    )
    _write(
        tmp_path,
        "low.json",
        _coding(0.5, metrics={"evidence_recall": 0.5, "ndcg": 0.4, "misleading_memory_rate": 0.1}),
    )

    board = ResultIndex(tmp_path).leaderboard(metric="misleading_memory_rate")

    assert [row["run_id"] for row in board["rows"]] == ["low", "high"]
    assert board["higher_is_better"] is False


def test_leaderboard_metrics_catalog_reports_counts_and_types(tmp_path: Path) -> None:
    """指标目录给出并集、覆盖次数、方向与涉及的评测类型。"""
    _write(tmp_path, "a.json", _coding(0.5))
    _write(tmp_path, "b.json", _coding(0.7))
    _write(tmp_path, "v.json", _vertical(0.6))

    catalog = {item["key"]: item for item in ResultIndex(tmp_path).leaderboard()["metrics"]}

    assert catalog["evidence_recall"] == {
        "key": "evidence_recall",
        "count": 2,
        "higher_is_better": True,
        "evaluation_types": ["synthetic_proxy_not_official"],
    }
    assert catalog["sparse.task_count"]["count"] == 1
    assert catalog["sparse.task_count"]["evaluation_types"] == ["vertical"]
    keys = [item["key"] for item in ResultIndex(tmp_path).leaderboard()["metrics"]]
    assert keys == sorted(catalog)


def test_leaderboard_evaluation_type_resolution_order(tmp_path: Path) -> None:
    """类型解析顺序：payload → run_metadata → kind → unknown。"""
    _write(tmp_path, "payload.json", _coding(0.5))
    _write(
        tmp_path,
        "meta.json",
        _vertical(0.6, run_metadata={"dataset": "x", "evaluation_type": "custom_from_metadata"}),
    )
    _write(tmp_path, "kind.json", _vertical(0.7))
    _write(tmp_path, "default.json", _generic(0.25))
    index = ResultIndex(tmp_path)

    def _only_row(metric: str, run_id: str) -> dict[str, Any]:
        board = index.leaderboard(metric=metric, evaluation_type="")
        return next(row for row in board["rows"] if row["run_id"] == run_id)

    payload_row = _only_row("evidence_recall", "payload")
    assert payload_row["evaluation_type"] == "synthetic_proxy_not_official"
    assert payload_row["evaluation_type_source"] == "payload"

    meta_row = _only_row("sparse.recall_any@10", "meta")
    assert meta_row["evaluation_type"] == "custom_from_metadata"
    assert meta_row["evaluation_type_source"] == "run_metadata"

    kind_row = _only_row("sparse.recall_any@10", "kind")
    assert kind_row["evaluation_type"] == "vertical"
    assert kind_row["evaluation_type_source"] == "kind"

    default_row = _only_row("score", "default")
    assert default_row["evaluation_type"] == "unknown"
    assert default_row["evaluation_type_source"] == "default"

    assert index.leaderboard()["evaluation_types"] == [
        "custom_from_metadata",
        "synthetic_proxy_not_official",
        "unknown",
        "vertical",
    ]


def test_leaderboard_filters_by_derived_type(tmp_path: Path) -> None:
    """按形状派生的类型也能筛选（此前几乎全部是 unknown）。"""
    _write(tmp_path, "a.json", _coding(0.5))
    _write(tmp_path, "v.json", _vertical(0.6))
    _write(tmp_path, "g.json", _generic(0.25))

    board = ResultIndex(tmp_path).leaderboard(evaluation_type="unknown")

    assert [row["run_id"] for row in board["unranked"]] == ["g"]
    assert board["rows"] == []
    assert board["total"] == 1
