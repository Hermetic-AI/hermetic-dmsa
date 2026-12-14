"""switch_replay_real 的计划加载、金标定位与报告形状测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.switch_replay_real import load_items, publish, run
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory


def _turn(request_id: str, text: str, role: str = "assistant") -> dict[str, str | list]:
    return {
        "order": int(request_id.split("-")[-1]),
        "request_id": request_id,
        "session_id": f"sess-{request_id}",
        "messages": [{"role": role, "content": text}],
    }


def _item(
    repo: str,
    revision: str,
    noise: str,
    turns: list,
    *,
    query: str = "修复调度器重试次数上限",
    kind: str = "bug",
) -> dict:
    return {
        "case": {
            "repo": repo,
            "task": f"task-{revision}",
            "revision": revision,
            "kind": kind,
            "split": "dev",
            "query": query,
        },
        "noise": noise,
        "history": turns,
    }


def _plan(tmp_path: Path, name: str, items: list) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    return path


GOOD_TURNS = [
    _turn("req-2", "调度器 scheduler_run 重试上限修复, 上限应为 3 次"),
    _turn("req-1", "scheduler_run 重试补丁 分析 dispatch_task 的重试次数"),
]
NOISE_TURN = _turn("req-0", "网页配色与主题切换的无关讨论")


def test_load_items_dedup_and_gold_requests(tmp_path: Path) -> None:
    plan_a = _plan(
        tmp_path,
        "a.json",
        [
            _item("repo-a", "r1", "relevant", GOOD_TURNS),
            _item("repo-a", "r1", "noisy", [NOISE_TURN, *GOOD_TURNS]),
        ],
    )
    plan_b = _plan(tmp_path, "b.json", [_item("repo-a", "r1", "noisy", [NOISE_TURN, *GOOD_TURNS])])
    items = load_items([plan_a, plan_b])
    assert [(entry["case"]["repo"], entry["noise"]) for entry in items] == [
        ("repo-a", "noisy"),
        ("repo-a", "relevant"),
    ]
    for entry in items:
        assert entry["gold_requests"] == {"req-2", "req-1"}


def test_load_items_gold_fallback_when_no_relevant_condition(tmp_path: Path) -> None:
    plan = _plan(tmp_path, "solo.json", [_item("repo-b", "r2", "noisy", [NOISE_TURN])])
    (entry,) = load_items([plan])
    assert entry["gold_requests"] == {"req-0"}


def test_publish_gold_excludes_noise_turns(tmp_path: Path) -> None:
    plan = _plan(
        tmp_path,
        "c.json",
        [
            _item("repo-a", "r1", "relevant", GOOD_TURNS),
            _item("repo-a", "r1", "noisy", [NOISE_TURN, *GOOD_TURNS]),
        ],
    )
    entries = load_items([plan])
    entry = next(e for e in entries if e["noise"] == "noisy")
    memory = CodingMemory(tmp_path / "pub.sqlite")
    try:
        case = publish(memory, entry, 0)
        rows = {str(row["id"]): str(row["text"]) for row in memory.store.rows("rr0000")}
    finally:
        memory.close()
    assert case is not None
    assert case.noise_group == "noisy"
    assert case.slice == "dev/bug"
    assert case.user_id == "rr0000"
    gold = set(case.relevant_ids)
    assert gold <= set(rows)
    assert len(gold) >= 2
    assert any("配色" in text for text in rows.values())
    assert not any("配色" in rows[cid] for cid in gold)


def test_publish_zero_gold_returns_none(tmp_path: Path) -> None:
    raw = _item("repo-a", "r1", "relevant", [_turn("req-9", "有效内容 应产生切片")])
    entry = {
        "case": raw["case"],
        "noise": raw["noise"],
        "turns": raw["history"],
        "gold_requests": {"not-written"},
    }
    memory = CodingMemory(tmp_path / "zero.sqlite")
    try:
        assert publish(memory, entry, 0) is None
    finally:
        memory.close()


def test_run_report_shape(tmp_path: Path) -> None:
    plan = _plan(
        tmp_path,
        "run.json",
        [
            _item("repo-a", "r1", "relevant", GOOD_TURNS),
            _item("repo-a", "r1", "noisy", [NOISE_TURN, *GOOD_TURNS]),
            _item(
                "repo-c",
                "r3",
                "relevant",
                [_turn("req-5", "特性新增 支持 unicode 格式化 helper")],
                kind="feature",
            ),
        ],
    )
    report = run([plan])
    assert report["official_score"] is None
    assert report["evaluation_type"] == "real_corpus_proxy_not_official"
    assert set(report["switches"]) == {
        "relation_window",
        "verification_weight",
        "observation_weight",
        "slot_packing",
        "history_chain",
        "applicability",
        "lineage_window",
    }
    assert report["corpus"]["cases"] == 3
    assert report["corpus"]["skipped_zero_gold"] == 0
    row = report["switches"]["slot_packing"]
    assert row["support"] == "real_commit_history_corpus"
    assert set(row["mean_recall"]) == {"default", "enabled"}
    assert set(row["recall_by_noise_group"]) == {"relevant", "noisy"}
    assert isinstance(row["budget_compliant"], bool)
    assert row["gate_version"] == "offline-rsi-gate-v3"


def test_run_missing_plan_raises(tmp_path: Path) -> None:
    with pytest.raises(DMSAError):
        run([tmp_path / "absent.json"])
