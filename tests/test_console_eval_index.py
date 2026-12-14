"""评测产物索引：摘要、对比与代理指标榜单。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services import eval_index as index_module
from dmsa.console.services.eval_index import ResultIndex, higher_is_better, summarize
from dmsa.errors import ConsoleError


def _write(root: Path, name: str, payload: dict[str, Any]) -> Path:
    """写入一个产物文件。"""
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _coding_payload(**metrics: float) -> dict[str, Any]:
    """构造 coding 形状产物。"""
    return {
        "schema_version": "1.0",
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "run_metadata": {"seed": 17, "git_commit": "abc123", "arms": ["no_memory", "sparse"]},
        "metrics": {"evidence_recall": 0.5, "ndcg": 0.4, "misleading_memory_rate": 0.1, **metrics},
        "metrics_by_arm_and_noise": {"no_memory": {"low": {"evidence_recall": 0.5}}},
        "noise_levels": {
            "low": [{"task_id": "t1"}, {"task_id": "t2"}],
            "high": [{"task_id": "t3"}],
        },
    }


def _vertical_payload(recall: float) -> dict[str, Any]:
    """构造 vertical 形状产物。"""
    return {
        "evaluation_type": "longmemeval_retrieval_local",
        "official_score": None,
        "run_metadata": {"dataset": "longmemeval_s_cleaned", "git_commit": "abc123"},
        "metrics": {
            "overall": {
                "sparse": {
                    "task_count": 20,
                    "recall_any@10": recall,
                    "mrr": 0.3,
                    "mean_search_ms": 12.5,
                }
            },
            "by_question_type": {},
        },
        "rows": [{"question_id": f"q{index}"} for index in range(5)],
    }


def test_summarize_coding_artifact(tmp_path: Path) -> None:
    """coding 产物摘要包含关键指标、行数与强制口径徽章。"""
    path = _write(tmp_path, "coding.json", _coding_payload())

    summary = summarize(
        index_module.RunRef("coding", path, path.stat().st_size, path.stat().st_mtime),
        _coding_payload(),
    )

    assert summary["kind"] == "coding"
    assert summary["evaluation_type"] == "synthetic_proxy_not_official"
    assert summary["official_score"] is None
    assert summary["badge"]
    assert summary["headline"]["evidence_recall"] == 0.5
    assert summary["row_count"] == 3
    assert summary["has_matrix"] is True


def test_summarize_vertical_artifact(tmp_path: Path) -> None:
    """vertical 产物摘要按 arm 前缀摊平指标。"""
    path = _write(tmp_path, "vertical.json", _vertical_payload(0.7))

    summary = summarize(
        index_module.RunRef("vertical", path, path.stat().st_size, path.stat().st_mtime),
        _vertical_payload(0.7),
    )

    assert summary["kind"] == "vertical"
    assert summary["headline"]["sparse.recall_any@10"] == 0.7
    assert summary["row_count"] == 5


def test_runs_skip_plans_and_non_artifacts(tmp_path: Path) -> None:
    """计划文件与非评测 JSON 不进入索引。"""
    _write(tmp_path, "run.json", _coding_payload())
    _write(tmp_path, "run.plan.json", {"plan": True})
    _write(tmp_path, "notes.json", {"hello": "world"})
    _write(tmp_path, ".hidden.json", _coding_payload())

    run_ids = [summary["run_id"] for summary in ResultIndex(tmp_path).runs()]

    assert run_ids == ["run"]


def test_runs_skip_oversized_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """超过体积上限的产物只记警告，不进入索引。"""
    _write(tmp_path, "big.json", _coding_payload())
    monkeypatch.setattr(index_module, "MAX_ARTIFACT_BYTES", 1)

    assert ResultIndex(tmp_path).runs() == []


def test_runs_skip_unparsable_artifacts(tmp_path: Path) -> None:
    """无法解析的产物被跳过而不是让整个索引失败。"""
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    _write(tmp_path, "good.json", _coding_payload())

    assert [summary["run_id"] for summary in ResultIndex(tmp_path).runs()] == ["good"]


def test_summary_rejects_unknown_and_unsafe_ids(tmp_path: Path) -> None:
    """未知或带路径分隔符的 run_id 一律拒绝。"""
    index = ResultIndex(tmp_path)

    with pytest.raises(ConsoleError, match="unknown run id"):
        index.summary("missing")
    with pytest.raises(ConsoleError, match="invalid run id"):
        index.summary("../escape")


def test_load_returns_full_payload(tmp_path: Path) -> None:
    """load 返回完整产物，供详情与分页使用。"""
    _write(tmp_path, "run.json", _coding_payload())

    payload = ResultIndex(tmp_path).load("run")

    assert payload["metrics"]["ndcg"] == 0.4


def test_compare_reports_deltas_against_first_run(tmp_path: Path) -> None:
    """对比以第一个 run 为基线计算差分。"""
    _write(tmp_path, "a.json", _coding_payload())
    _write(tmp_path, "b.json", _coding_payload(evidence_recall=0.75))

    result = ResultIndex(tmp_path).compare(["a", "b"])

    assert result["baseline"] == "a"
    assert result["deltas"]["evidence_recall"]["b"] == 0.25
    assert result["official_score"] is None


def test_compare_requires_two_runs(tmp_path: Path) -> None:
    """少于两个 run 时拒绝对比。"""
    _write(tmp_path, "a.json", _coding_payload())

    with pytest.raises(ConsoleError, match="at least two"):
        ResultIndex(tmp_path).compare(["a"])


def test_compare_skips_metrics_missing_in_baseline(tmp_path: Path) -> None:
    """基线里不存在的指标不产生差分。"""
    _write(tmp_path, "a.json", _coding_payload())
    _write(tmp_path, "b.json", _vertical_payload(0.7))

    result = ResultIndex(tmp_path).compare(["a", "b"])

    assert result["deltas"] == {}
    assert result["runs"][1]["run_id"] == "b"


def test_leaderboard_sorts_by_direction(tmp_path: Path) -> None:
    """榜单方向遵循指标语义：误导率越低越好。"""
    _write(tmp_path, "a.json", _coding_payload(misleading_memory_rate=0.4))
    _write(tmp_path, "b.json", _coding_payload(misleading_memory_rate=0.1))

    board = ResultIndex(tmp_path).leaderboard(metric="misleading_memory_rate")

    assert [row["run_id"] for row in board["rows"]] == ["b", "a"]
    assert [row["rank"] for row in board["rows"]] == [1, 2]
    assert board["higher_is_better"] is False
    assert board["official_score"] is None


def test_leaderboard_defaults_to_most_covered_metric(tmp_path: Path) -> None:
    """未指定指标时取覆盖运行最多的指标；并列取字典序最小。"""
    _write(tmp_path, "v.json", _vertical_payload(0.6))

    board = ResultIndex(tmp_path).leaderboard()

    assert board["metric"] == "sparse.mean_search_ms"
    assert board["ranked"] == 1
    assert board["total"] == 1
    assert board["unranked"] == []


def test_leaderboard_rejects_unknown_metric(tmp_path: Path) -> None:
    """未知指标直接报错，而不是静默返回空榜单。"""
    _write(tmp_path, "v.json", _vertical_payload(0.6))

    with pytest.raises(ConsoleError, match="unknown leaderboard metric"):
        ResultIndex(tmp_path).leaderboard(metric="nope")


def test_rows_source_falls_back_to_payload(tmp_path: Path) -> None:
    """小产物不建 sidecar，行数据源直接来自内存产物。"""
    _write(tmp_path, "run.json", _coding_payload())

    source, declared = ResultIndex(tmp_path).rows("run")

    assert declared == "synthetic_proxy_not_official"
    assert [level for level, _ in source] == ["low", "low", "high"]


def test_rows_rejects_unknown_and_unsafe_ids(tmp_path: Path) -> None:
    """行数据源同样拒绝未知与带路径分隔符的 run_id。"""
    index = ResultIndex(tmp_path)

    with pytest.raises(ConsoleError, match="unknown run id"):
        index.rows("missing")
    with pytest.raises(ConsoleError, match="invalid run id"):
        index.rows("../escape")


def test_summary_rejects_non_artifact_payload(tmp_path: Path) -> None:
    """没有任何评测字段的 JSON 不算产物。"""
    _write(tmp_path, "notes.json", {"hello": "world"})

    with pytest.raises(ConsoleError, match="not a recognizable"):
        ResultIndex(tmp_path).summary("notes")


def test_load_rejects_non_object_payload(tmp_path: Path) -> None:
    """顶层不是对象的 JSON 视为不可解析产物。"""
    (tmp_path / "list.json").write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(ConsoleError, match="not a JSON object"):
        ResultIndex(tmp_path).load("list")


def test_refs_on_missing_root(tmp_path: Path) -> None:
    """结果目录不存在时返回空引用列表。"""
    index = ResultIndex(tmp_path / "absent")

    assert index.root == tmp_path / "absent"
    assert index.refs() == []


def test_load_evicts_least_recently_used_payload(tmp_path: Path) -> None:
    """LRU 只保留最近使用的若干份产物。"""
    for name in ("a", "b", "c", "d", "e"):
        _write(tmp_path, f"{name}.json", _coding_payload())
    index = ResultIndex(tmp_path)

    for name in ("a", "b", "c", "d", "e", "a"):
        index.load(name)

    assert len(index._payloads) == index_module.PAYLOAD_LRU
    assert "b" not in index._payloads
    assert "a" in index._payloads


def test_higher_is_better_semantics() -> None:
    """延迟、成本、误导率判为越低越好。"""
    assert higher_is_better("evidence_recall") is True
    assert higher_is_better("sparse.mean_search_ms") is False
    assert higher_is_better("misleading_memory_rate") is False
    assert higher_is_better("total_cost_usd") is False
