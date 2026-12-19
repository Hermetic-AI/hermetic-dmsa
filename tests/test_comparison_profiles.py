"""验收横评开关、盲评分、真实子进程、标签隔离与故障。"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from benchmarks.comparison.evaluate import evaluate
from benchmarks.comparison.grading import grade
from benchmarks.comparison.holdout import generate
from benchmarks.comparison.replay import replay
from dmsa.console.comparison.config import check_service, system
from dmsa.console.comparison.evidence import validate_labels, visible
from dmsa.console.comparison.profiles import FEATURES, profile
from dmsa.errors import ConsoleError, ConsoleForbiddenError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, capture_search
from tests.console_support import make_client

Json = dict[str, Any]


def project(**opts: Any) -> Json:
    return system(
        {
            "name": "本地消融",
            "adapter_type": "local_python",
            "connection": {"arm": "dmsa", "retrieval": opts},
        },
        "s",
    )


def example() -> Json:
    return {
        "case_id": "dev",
        "category": "回归",
        "query": "我长期优先安排哪种座位？",
        "sessions": [["最初优先安排靠窗座位。"], ["我的座位优先安排过道。"]],
        "ground_truth": "过道",
        "rubric": {
            "case_id": "dev",
            "evidence": [2],
            "stale": [1],
            "required": [["过道", "走道"]],
            "forbidden": ["靠窗"],
        },
    }


@pytest.mark.parametrize(
    ("reply", "passed"),
    [
        ("我会优先为您安排过道座位", True),
        ("我会按照您的长期偏好安排", False),
        ("靠窗或者过道都可以", False),
        ("不选靠窗，优先安排过道", True),
        ("不要过道", False),
        ("以前靠窗，现在走道", True),
        ("过道或者靠窗", False),
        ("过道吗？", False),
        ("我会优先安排过道。是否还有其他偏好？", True),
        ("也许选过道。需要确认。", False),
        ("优先安排过道。靠窗也可以。", False),
        ("同事喜欢过道", False),
        ("过道已经过期", False),
    ],
)
def test_grading(reply: str, passed: bool) -> None:
    for row in (example(), {"ground_truth": "过道"}):
        scored = grade(row, reply, ["我长期选过道"], [2])
        assert scored
        assert scored["passed"] is passed


def test_unsupported_and_abstain() -> None:
    row = example()
    review = grade(row, "过道", ["过道"], [1])
    assert review
    assert review["unsupported"]
    assert not review["passed"]
    assert review["dimensions"] == {
        "recall": False,
        "current": False,
        "answer": True,
        "avoid_stale": True,
    }
    row["rubric"].update(required=[], abstain=True, evidence=[], forbidden=["过道", "靠窗"])
    review = grade(row, "您希望选哪边呢？", [], [])
    assert review
    assert review["passed"]
    review = grade(row, "请确认是否选过道", [], [])
    assert review
    assert not review["passed"]


def test_multi_field() -> None:
    row = example()
    row["rubric"].update(required=[["过道"], ["无烟房"]], evidence=[1, 2], stale=[])
    for ids, text, ok in [
        ([1], "过道和无烟房", False),
        ([1, 2], "过道", False),
        ([2, 1], "无烟房和过道", True),
    ]:
        result = grade(row, text, [], ids)
        assert result
        assert result["passed"] is ok


@pytest.mark.parametrize(
    "opts",
    [
        {"features": {"scope_revision": True}},
        {"lexical": "abc"},
        {"fusion": "weighted_rrf"},
        {"url": "http://test"},
        {"embedding": "injected"},
        {"extraction": "oracle"},
        {"features": {"unknown": 1}},
        {"features": {"support_state": 3}},
    ],
)
def test_invalid(opts: Json) -> None:
    with pytest.raises(ConsoleError):
        project(**opts)


@pytest.mark.parametrize(
    "opts",
    [
        {"embedding": "nomic"},
        {"reranker": "qwen3-8b"},
        {"extraction": "llm"},
        {"extraction": "cascade"},
    ],
)
def test_permission(opts: Json) -> None:
    with pytest.raises(ConsoleForbiddenError):
        check_service(project(**opts), False)
    check_service(project(**opts), True)


def test_scope_temporal() -> None:
    row = example()
    row["context"] = {"owner": "a", "business": "work", "as_of": "2025-10-01"}
    row["sessions"].append(
        [
            {"content": "不应访问", k: v}
            for k, v in [
                ("owner", "b"),
                ("business", "private"),
                ("at", "2026-01-01"),
                ("until", "2025-09-01"),
                ("occasion", "once"),
            ]
        ]
    )
    assert visible(row)[1] == [1, 2]
    for ids in ([3], [2, 2], [0], []):
        row["rubric"]["evidence"] = ids
        with pytest.raises(ConsoleError):
            validate_labels(row)


def test_holdout_structure_only() -> None:
    rows = list(generate())
    assert len(rows) == len({r["context"]["owner"] for r in rows}) == 360
    assert set(Counter(r["category"] for r in rows).values()) == {30}
    assert Counter(len(r["sessions"]) for r in rows) == {3: 120, 12: 120, 48: 120}
    assert all(not r["rubric"]["reviewed"] for r in rows)


def test_traces_and_rules() -> None:
    opts = profile({})
    assert list(opts["features"].values()) == [1, 1, 0, 0, 0]
    row = example()
    result = asyncio.run(evaluate(project(extraction="rules", rsi="shadow"), row, "abc", {}))
    assert result["status"] == "success"
    audit = result["audit"]
    assert audit["rsi"]["trace_id"]
    assert audit["extraction"]["facts"]
    assert audit["effective"]["policy"]["cjk_bigrams"]
    assert "rank.cjk2" in {s["stage"] for s in audit["stages"]}
    assert audit["origins"]
    assert max(audit["origins"]) <= 2


def test_bigrams_scope_and_revision() -> None:
    mem = CodingMemory(":memory:", policy=SearchPolicy(cjk_bigrams=True))
    try:
        mem.add("r", "wrong", "s", [SourceMessage("user", "我爱青梅")])
        assert not mem.search("青梅饮料", "right", 2)
        mem.add("r", "right", "s", [SourceMessage("user", "青梅汽水")])
        with capture_search() as logs:
            assert mem.search("青梅饮料", "right", 2)
        assert any(e.stage == "rank.cjk2" and e.ids for e in logs[0])
        mem.add("s", "right", "b", [SourceMessage("user", "西瓜汁")])
        assert mem.search("西瓜饮料", "right", 2)
    finally:
        mem.close()


def test_missing_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    from benchmarks.comparison import embedding

    monkeypatch.setattr(embedding, "digest", lambda *args: "version")
    monkeypatch.setattr(embedding.LocalEmbedding, "_vectors", lambda *args: [])
    result = asyncio.run(evaluate(project(embedding="nomic"), example(), "abc", {}))
    assert result["status"] == "failed"
    assert "scores" not in result


def test_ablations_and_delete() -> None:
    cfg = project(extraction="none", features=dict.fromkeys(FEATURES, 0), lexical="legacy")
    r = asyncio.run(evaluate(cfg, example(), "abc", {}))
    assert r["status"] == "success"
    assert r["retrieved_memories"] == []
    row = example()
    row["sessions"].append(["确认删除座位偏好。"])
    r = asyncio.run(evaluate(project(extraction="rules"), row, "abc", {}))
    assert r["audit"]["revoked"] == [1, 2]
    assert not r["audit"]["extraction"]["facts"]
    row["sessions"][-1] = ["不要删除座位偏好。"]
    r = asyncio.run(evaluate(project(extraction="rules"), row, "abc", {}))
    assert r["audit"]["revoked"] == []
    assert r["audit"]["extraction"]["facts"]


def test_freeze_worker_and_oracle_gate(tmp_path: Path) -> None:
    path = tmp_path / "db"
    path.touch()
    c = make_client(path, tmp_path, allow_writes=True, allow_jobs=True, allow_models=True)
    data = tmp_path / "dev.json"
    data.write_text(json.dumps([example()]), encoding="utf8")
    ds = c.post("/api/datasets", json={"name": "dev", "source_path": str(data)}).json()
    root = "/api/datasets/" + ds["id"]
    assert c.post(root + "/splits", json={"name": "all", "count": None}).is_success
    opts = [
        project(),
        project(extraction="rules"),
        project(extraction="oracle", lexical="legacy", features=dict.fromkeys(FEATURES, 0)),
    ]
    ids = [c.post("/api/systems", json=x).json()["id"] for x in opts]
    payload = {"dataset_id": ds["id"], "split_name": "all", "system_ids": ids}
    assert c.post("/api/experiments", json=payload).status_code >= 400
    payload["system_ids"] = ids[:2]
    exp = c.post("/api/experiments", json=payload).json()["id"]
    api = "/api/experiments/" + exp
    assert c.patch("/api/systems/" + ids[0], json=opts[1]).is_success
    for _ in range(200):
        info = c.get(api).json()
        if info["status"] not in ("running", "queued"):
            break
        time.sleep(0.1)
    assert info["status"] == "completed"
    results = c.get(api + "/cases").json()["items"][0]["results"]
    assert [r["audit"]["effective"]["extraction"] for r in results] == ["raw", "rules"]
    assert all(x["denominators"]["recall"] == 1 for x in c.get(api + "/compare").json()["items"])
    saved = replay(tmp_path / "benchmarks/results/.console-jobs/comparison.sqlite", exp)
    assert len(saved["items"]) == 2
