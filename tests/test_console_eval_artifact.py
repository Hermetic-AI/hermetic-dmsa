"""评测产物整形：详情、行分页的边界与异常路径（含 sidecar 失效与不可写回落）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import eval_detail
from dmsa.console.api import eval_index as eval_index_api
from dmsa.console.services import eval_artifact
from dmsa.console.services.eval_index import ResultIndex, RunRef, summarize
from dmsa.console.services.eval_summary import _numbers
from tests.console_support import build_store, make_client_for

_Clients = dict[str, TestClient]


def _write(root: Path, name: str, text: str) -> Path:
    """把原始文本写进结果目录。"""
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def _coding(rows: int = 6) -> dict[str, Any]:
    """构造 coding 形状产物。"""
    return {
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "run_metadata": {"git_commit": "abc123"},
        "metrics": {"evidence_recall": 0.5, "ndcg": 0.4},
        "metrics_by_arm_and_noise": {"no_memory": {"low": {"evidence_recall": 0.5}}},
        "noise_levels": {
            "low": [{"task_id": f"t{index}", "arm": "sparse"} for index in range(rows)]
        },
    }


@pytest.fixture
def clients(tmp_path: Path) -> _Clients:
    """只挂载评测索引与详情路由的客户端。"""
    (tmp_path / "benchmarks" / "results").mkdir(parents=True, exist_ok=True)
    store = build_store(tmp_path / "memory.sqlite")
    return {
        "index": make_client_for(eval_index_api, store, tmp_path),
        "detail": make_client_for(eval_detail, store, tmp_path),
    }


# ---------------------------------------------------------------------------
# 服务层：边界与异常
# ---------------------------------------------------------------------------


def test_level_counts_ignores_non_dict_and_non_list() -> None:
    """噪声档不是字典或值不是列表时安全返回空/部分计数。"""
    assert eval_artifact.level_counts({}) == {}
    assert eval_artifact.level_counts({"noise_levels": []}) == {}
    assert eval_artifact.level_counts({"noise_levels": {"low": "nope", "high": [1, 2]}}) == {
        "high": 2
    }


def test_detail_without_summary_uses_placeholder_ref() -> None:
    """未提供摘要时按占位引用推导，体积与时间为 0。"""
    body = eval_artifact.detail("run", _coding())

    assert body["summary"]["run_id"] == "run"
    assert body["summary"]["file"] == "run.json"
    assert body["summary"]["size_bytes"] == 0
    assert body["summary"]["modified_at"] == 0.0
    assert body["noise_levels"] == {"low": 6}
    assert body["official_score"] is None


def test_detail_defaults_missing_fields() -> None:
    """缺失 metrics / 矩阵 / 噪声档时详情字段回落为空结构。"""
    body = eval_artifact.detail("run", {"official_score": None})

    assert body["metrics_detail"] == {}
    assert body["noise_levels"] == {}
    assert body["metrics_by_arm_and_noise"] == {}
    assert body["metrics_by_task_kind"] == {}
    assert body["noise_degradation_low_to_high"] == {}
    assert body["evaluation_type"] == "unknown"


def test_evaluation_type_rejects_non_text_values() -> None:
    """非字符串或空串的声明一律回落为 unknown。"""
    assert eval_artifact.evaluation_type({"evaluation_type": 5}) == "unknown"
    assert eval_artifact.evaluation_type({"evaluation_type": ""}) == "unknown"
    assert eval_artifact.evaluation_type({"evaluation_type": "custom"}) == "custom"


def test_resolve_evaluation_type_follows_fallback_chain(tmp_path: Path) -> None:
    """类型回退顺序：payload → run_metadata → kind → unknown。"""
    path = _write(tmp_path, "run.json", json.dumps(_coding()))
    ref = RunRef("run", path, path.stat().st_size, path.stat().st_mtime)
    index = ResultIndex(tmp_path)

    payload_summary = summarize(ref, _coding())
    meta_summary = summarize(
        ref,
        {
            "official_score": None,
            "metrics": {"a": 1},
            "run_metadata": {"evaluation_type": "from_meta"},
        },
    )
    kind_summary = summarize(
        ref, {"official_score": None, "metrics": {"overall": {"sparse": {"recall": 1.0}}}}
    )
    generic_summary = summarize(ref, {"official_score": None, "metrics": {"a": 1}})

    assert eval_artifact.resolve_evaluation_type(index, payload_summary) == (
        "synthetic_proxy_not_official"
    )
    assert eval_artifact.resolve_evaluation_type(index, meta_summary) == "from_meta"
    assert eval_artifact.resolve_evaluation_type(index, kind_summary) == "vertical"
    assert eval_artifact.resolve_evaluation_type(index, generic_summary) == "unknown"


def test_rows_page_defaults_to_first_page() -> None:
    """未传分页参数时使用默认页大小。"""
    body = eval_artifact.rows_page(_coding(rows=45))

    assert body["page"] == 1
    assert body["page_size"] == 40
    assert body["pages"] == 2
    assert len(body["items"]) == 40
    assert body["total"] == 45


def test_rows_page_reads_runs_list_for_selftest() -> None:
    """selftest 产物的 runs 列表同样可分页。"""
    payload = {
        "summary": {"baseline": {"overall": {"resolved_rate": 0.5}}},
        "runs": [{"task_id": "r1"}, "not-a-row", {"task_id": "r2"}],
    }

    body = eval_artifact.rows_page(payload)

    assert body["total"] == 2
    assert [item["task_id"] for item in body["items"]] == ["r1", "r2"]


def test_rows_page_skips_malformed_row_containers() -> None:
    """行容器形状非法时只保留真正的行对象。"""
    payload = {
        "rows": [{"question_id": "q1"}, 7, {"question_id": "q2"}],
    }
    assert eval_artifact.rows_page(payload)["total"] == 2

    noise_payload = {"noise_levels": {"low": [{"task_id": "t1"}, None], "high": "nope"}}
    body = eval_artifact.rows_page(noise_payload)
    assert body["total"] == 1
    assert body["items"][0]["task_id"] == "t1"


def test_row_level_and_arms_fall_back_to_row_fields() -> None:
    """噪声档与 arm 可来自行内字段：字符串、整数与 arms 字典。"""
    payload = {
        "rows": [
            {"task_id": "a", "noise": "low", "arms": {"sparse": {}, "dense": {}}},
            {"task_id": "b", "level": 2, "arm": "no_memory"},
            {"task_id": "c", "level": True},
            {"task_id": "d"},
        ]
    }

    low = eval_artifact.rows_page(payload, noise="low")
    level_two = eval_artifact.rows_page(payload, noise="2")
    arms = eval_artifact.rows_page(payload, arm="dense")
    missing_arm = eval_artifact.rows_page(payload, arm="sparse", noise="2")

    assert [item["task_id"] for item in low["items"]] == ["a"]
    assert [item["task_id"] for item in level_two["items"]] == ["b"]
    assert [item["task_id"] for item in arms["items"]] == ["a"]
    assert missing_arm["items"] == []
    assert missing_arm["total"] == 0


def test_rows_page_kind_and_question_type_filters() -> None:
    """kind 与 question_type 筛选互斥生效。"""
    payload = {
        "rows": [
            {"question_id": "q1", "kind": "bug", "question_type": "single"},
            {"question_id": "q2", "kind": "feature", "question_type": "multi"},
        ]
    }

    assert eval_artifact.rows_page(payload, kind="bug")["total"] == 1
    assert eval_artifact.rows_page(payload, question_type="multi")["total"] == 1
    assert eval_artifact.rows_page(payload, kind="nope")["total"] == 0


def test_summarize_selftest_and_generic_shapes(tmp_path: Path) -> None:
    """selftest 与 generic 产物的关键指标提取。"""
    path = _write(tmp_path, "run.json", "{}")
    ref = RunRef("run", path, 2, 1.0)

    selftest = summarize(
        ref,
        {
            "summary": {
                "baseline": {"overall": {"resolved_rate": 0.5, "runs": 3}},
                "sparse": "not-a-dict",
                "dense": {"overall": "not-a-dict"},
            }
        },
    )
    generic = summarize(ref, {"metrics": {"score": 0.25}, "rows": []})
    vertical_empty = summarize(ref, {"metrics": {"overall": {}}})

    assert selftest["kind"] == "selftest"
    assert selftest["headline"] == {"baseline.resolved_rate": 0.5, "baseline.runs": 3.0}
    assert selftest["row_count"] == 0
    assert generic["kind"] == "generic"
    assert generic["headline"] == {"score": 0.25}
    assert vertical_empty["kind"] == "vertical"
    assert vertical_empty["headline"] == {}


def test_numbers_flattens_nested_leaves_and_caps_width() -> None:
    """数值摊平带前缀，超过 40 个叶子后停止。"""
    flat = _numbers({"a": {"b": 1}, "c": 2, "d": True, "e": "text", "f": [1, 2]})
    wide = _numbers({f"k{index}": index for index in range(60)})

    assert flat == {"a.b": 1.0, "c": 2.0}
    assert len(wide) == 40
    assert _numbers(5) == {}
