"""05E 合成任务的真值核对: 生成器说「应停下」的步骤, 引擎在理想提案下确实停下.

真值只由生成器掌握。这里用它拼出三种固定回包 (不接模型): 理想提案必须合法且每一步都
不误停、不漏停; 「全部前提缺一不可」的粗提案必须在真依据仍完整的步骤上误停; 把转述
当第二条独立依据的回包必须被拒绝。没有提案时结论从头到尾照旧交付 (基线的漏停)。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from dmsa.memory import CodingMemory
from dmsa.memory.kernel.support_shadow import (
    Reply,
    Task,
    clear_proposal_provider,
    register_proposal_provider,
    replay,
)
from dmsa.memory.kernel.support_shadow_replay import replay_copy, score
from tools.support_shadow_bench import run_case, snapshot, truth, world
from tools.support_shadow_cases import Case, cases, ideal

PERFECT = {"false_stops": 0, "missed_stops": 0, "precision": 1.0, "recall": 1.0}
IDLE = {**PERFECT, "precision": None, "recall": None}
RESTATED = "a restatement is not a second independent basis"
World = tuple[Case, CodingMemory, Task]
Answer = Callable[[Task], dict[str, Any]]


@pytest.fixture(autouse=True)
def _off_afterwards() -> None:
    yield
    clear_proposal_provider()


def register(provider: Callable[[Task], Reply | None]) -> None:
    register_proposal_provider(provider, model="fixed", prompt_version="prompt/1")


def fixed(answer: Answer) -> Callable[[Task], Reply]:
    """固定回包的供给器: 按任务给出回包, 不建客户端."""
    return lambda task: Reply(answer(task), task.revision)


def build(folder: Path, seed: int, count: int = 12) -> list[World]:
    """为一批合成任务各造一个临时库 (造任务要先有供给器, 先登记一个占位的)."""
    register(fixed(lambda task: {}))
    made = [world(folder / f"w{index}", item) for index, item in enumerate(cases(count, seed))]
    return [(item, *each) for item, each in zip(cases(count, seed), made, strict=True)]


def by_key(worlds: list[World], answer: Callable[[Case, Task], dict[str, Any]]) -> Answer:
    """按任务键找回它所属的合成任务 (任务自身不带真值)."""
    keys = {task.key: item for item, _, task in worlds}
    return lambda task: answer(keys[task.key], task)


def everything(task: Task) -> dict[str, Any]:
    """粗提案: 所有前提缺一不可, 原件全引."""
    ids, size = list(task.source.ids), 1 + len(task.source.premises)
    return {
        "conclusion_id": "C",
        "groups": [ids[1:size]],
        "same_root_pairs": [],
        "evidence_ids": ids[size:],
    }


def trap(item: Case, task: Task) -> dict[str, Any]:
    """把转述当作第二条独立依据 (不声明同根), 其余与理想提案相同."""
    if not item.roots:
        return ideal(item)
    twin, original = item.roots[0]
    groups = [list(group) for group in item.groups]
    groups.append([twin if member == original else member for member in groups[0]])
    return {**ideal(item), "groups": groups, "same_root_pairs": []}


def baseline(mem: CodingMemory, task: Task, item: Case) -> dict[str, Any]:
    """没有提案时结论在每一步的状态, 按同一份真值打分."""
    conclusion = task.mapping["C"]
    states = replay_copy(mem.store, task, None)["states"]
    return score({"conclusion": [step.get(conclusion) for step in states]}, truth(item))


def test_ideal_proposals_are_valid_and_score_perfectly(tmp_path: Path) -> None:
    """正常路径: 理想提案合法, 逐步状态等于真值, 波及恰好是结论与它的下游行."""
    worlds = build(tmp_path / "ideal", 1214)
    register(fixed(by_key(worlds, lambda item, task: ideal(item))))
    for item, mem, task in worlds:
        before = snapshot(mem)
        try:
            report = replay(mem.store, task)
            assert report["action"] == "shadow_only", (item.kind, report["reason"])
            assert score(report, truth(item)) == (PERFECT if item.impact else IDLE), item.kind
            wanted = ["supported" if ok else "pending" for ok in item.supported]
            assert report["conclusion"] == wanted
            assert sorted(report["impact"]) == sorted(item.impact)
            assert (report["drift"], report["history_diff"]) == (0, 0)
            assert snapshot(mem) == before
            assert baseline(mem, task, item)["missed_stops"] == item.supported.count(False)
        finally:
            mem.close()


def test_coarse_and_restatement_replies_do_not_score_well(tmp_path: Path) -> None:
    """对照: 全部缺一不可的粗提案在真依据仍完整的步骤上误停; 转述冒充依据的被拒绝."""
    worlds = build(tmp_path / "coarse", 1214)
    register(fixed(everything))
    for item, mem, task in worlds:
        try:
            report = replay(mem.store, task)
            if len(task.source.premises) > 4:
                assert report["action"] == "reject"  # 一组最多四个前提
            else:
                assert report["action"] == "shadow_only", report["reason"]
                assert score(report, truth(item))["false_stops"] == item.supported.count(True)
        finally:
            mem.close()
    restated = build(tmp_path / "trap", 7)
    register(fixed(by_key(restated, trap)))
    for item, mem, task in restated:
        try:
            report = replay(mem.store, task)
            assert report["reason"] == (RESTATED if item.roots else "checked"), item.kind
        finally:
            mem.close()


class Offline:
    """供给器的替身: 记下调用但不建客户端."""

    def __init__(self) -> None:
        self.started = 0
        self.calls: list[dict[str, Any]] = []
        self.replies: list[dict[str, Any]] = []
        self.errors: list[str] = []

    def unload(self) -> None:
        self.calls.append({"cold": True})

    def __call__(self, task: Task) -> None:
        self.started += 1
        self.errors.append("offline")


def test_late_and_slow_replies_are_dropped_by_the_runner(tmp_path: Path) -> None:
    """异常路径: 迟到与超时的回包经运行器被丢弃, 不计效果, 正式表不变."""
    item = cases(1, 3)[0]
    register(fixed(lambda task: ideal(item)))
    stale = run_case(tmp_path / "stale", item, Offline(), "stale", 5.0, cold=False)  # type: ignore[arg-type]
    assert (stale["action"], stale["formal_changed"]) == ("discard", 0)
    assert re.fullmatch(r"submitted at \d+, now at \d+", stale["reason"])
    assert stale["shadow"] == stale["baseline"]

    def slow(task: Task) -> Reply:
        time.sleep(0.2)
        return Reply(ideal(item), task.revision)

    register(slow)
    offline = Offline()
    timed_out = run_case(tmp_path / "slow", item, offline, "timeout", 5.0, cold=False)  # type: ignore[arg-type]
    assert (timed_out["action"], timed_out["reason"]) == ("discard", "no reply before timeout")


def test_world_writes_only_temporary_lines(tmp_path: Path) -> None:
    """边界: 模型输入里只有临时编号与文字, 没有节点 ID 与脚本; 旁观节点不进输入."""
    register(fixed(lambda task: {}))
    for index, item in enumerate(cases(6, 5)):
        mem, task = world(tmp_path / f"w{index}", item)
        try:
            assert set(task.source.ids) == set(item.lines)
            assert "\x1f" not in str(task.source.ids)
            assert set(task.script) == set(item.script)
            assert "W1" in task.mapping
            assert "W1" not in task.source.ids
            others = mem.store.db.execute("SELECT COUNT(*) FROM requests WHERE user_id<>'u'")
            assert int(others.fetchone()[0]) == 0
        finally:
            mem.close()
