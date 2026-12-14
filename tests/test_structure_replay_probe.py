"""structure_replay_probe 的消融矩阵形状与边界测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.structure_replay_probe import run
from dmsa.errors import DMSAError

CODE_TURN = {
    "order": 2,
    "request_id": "req-2",
    "session_id": "sess-req-2",
    "messages": [
        {
            "role": "assistant",
            "content": "def wrapper():\n    return helper()\n",
        }
    ],
}
PLAIN_TURN = {
    "order": 1,
    "request_id": "req-1",
    "session_id": "sess-req-1",
    "messages": [{"role": "user", "content": "修复 wrapper 的重试次数上限"}],
}
NOISE_TURN = {
    "order": 0,
    "request_id": "req-0",
    "session_id": "sess-req-0",
    "messages": [{"role": "user", "content": "网页配色与主题切换的无关讨论"}],
}


def _plan(tmp_path: Path) -> Path:
    items = [
        {
            "case": {
                "repo": "repo-a",
                "task": "t1",
                "revision": "r1",
                "kind": "bug",
                "split": "dev",
                "query": "修复 wrapper 的重试次数上限",
            },
            "noise": "relevant",
            "history": [PLAIN_TURN, CODE_TURN],
        },
        {
            "case": {
                "repo": "repo-a",
                "task": "t1",
                "revision": "r1",
                "kind": "bug",
                "split": "dev",
                "query": "修复 wrapper 的重试次数上限",
            },
            "noise": "noisy",
            "history": [NOISE_TURN, PLAIN_TURN, CODE_TURN],
        },
    ]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    return path


def test_run_ablation_matrix_shape(tmp_path: Path) -> None:
    report = run([_plan(tmp_path)])
    assert report["official_score"] is None
    assert report["evaluation_type"] == "real_corpus_ablation_proxy_not_official"
    assert report["corpus"]["cases"] == 2
    assert report["structure_edges_deleted"] >= 1
    assert set(report["matrix"]) == {"default", "relation_window"}
    for row in report["matrix"].values():
        assert set(row["ast_edges_present"]) == {"recall", "ndcg"}
        assert set(row["delta"]) == {"recall", "ndcg"}
        assert row["cases_recall_improved_when_deleted"] >= 0
        assert row["cases_recall_regressed_when_deleted"] >= 0


def test_run_missing_plan_raises(tmp_path: Path) -> None:
    with pytest.raises(DMSAError):
        run([tmp_path / "absent.json"])
