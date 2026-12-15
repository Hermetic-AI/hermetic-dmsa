"""05E 影子实验: 模型只提名, 程序决定可用性; 提案只在临时副本里生效.

固定夹具 (``design/proposal-fixtures.json`` 中 direction 为 "05") 只把 ``model_input`` 当作
候选输入, 回包由测试逐条注入; ``expected`` 与判定理由留在测试端, 不进入被测模块。下面
依次验证: 三种回包的处置、多余字段 / 错误类型 / 越权编号的拒绝、关闭时什么都没有、
开启后正式证据不变、临时副本的对照结果, 以及迟到、超时、撤权、强制清除与换作用域。
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from dmsa.memory import CodingMemory
from dmsa.memory.kernel.support_nodes import SupportError
from dmsa.memory.kernel.support_proposal import parse_input, validate
from dmsa.memory.kernel.support_shadow import (
    Reply,
    Task,
    clear_proposal_provider,
    make_task,
    register_proposal_provider,
    replay,
    shadow_records,
)
from dmsa.memory.kernel.support_shadow_replay import score
from dmsa.memory.kernel.support_store import clear_support
from tests.support_state_support import add, find, memory, node_for

NOTES = Path(__file__).resolve().parents[1] / "docs/note/1214创新方向/design"
FIXTURES = NOTES / "proposal-fixtures.json"
MODEL, PROMPT, DAY = "fixed-fixture", "prompt/1", "2026-12-15"
TRIP = "I am travelling to Berlin next week."
POLICY = "The employee policy allows business class for senior employees."
RESTATED = POLICY[:-1] + ", as restated in the handbook."
APPROVAL = "The director approved business class for this trip."
RULE = "Business class is allowed when the trip is approved and the grade qualifies."
GRANT = "Business class is allowed when the trip is approved and a special approval exists."
CONCLUSION = "I can book business class for this trip."
VALID = {
    "conclusion_id": "C",
    "groups": [["P1", "P2"], ["P1", "P4"]],
    "same_root_pairs": [["P2", "P3"]],
    "evidence_ids": ["R1", "R2"],
}
FORMAL = ("support_groups", "support_members", "support_current", "support_decisions")


def fixture() -> dict[str, Any]:
    """05 的固定夹具 (合成数据)."""
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    return next(case for case in data["cases"] if case["direction"] == "05")


def english_input() -> dict[str, Any]:
    """与回放世界同一批句子的候选输入 (临时编号)."""
    return {
        "conclusion": {"id": "C", "text": CONCLUSION},
        "premises": [
            {"id": "P1", "text": TRIP},
            {"id": "P2", "text": POLICY},
            {"id": "P3", "text": RESTATED},
            {"id": "P4", "text": APPROVAL},
        ],
        "sources": [{"id": "R1", "text": RULE}, {"id": "R2", "text": GRANT}],
    }


def fixed(reply: dict[str, Any], revision: int) -> Any:
    """固定回包的供给器: 不建客户端, 调用与等待为零."""
    calls: list[Task] = []

    def provider(task: Task) -> Reply:
        calls.append(task)
        return Reply(reply, revision or task.revision)

    provider.calls = calls  # type: ignore[attr-defined]
    return provider


def world(path: Path) -> CodingMemory:
    """结论没有任何正式依赖; 四个候选前提与两份原件各自成行."""
    mem = memory(path, support_state=2)
    for request, text in (
        ("t", TRIP),
        ("p", POLICY),
        ("p2", RESTATED),
        ("a", APPROVAL),
        ("r1", RULE),
        ("r2", GRANT),
        ("c", CONCLUSION),
    ):
        add(mem, request, text)
    return mem


def task_for(mem: CodingMemory) -> Task:
    line = lambda request, text: node_for(mem, request, text)  # noqa: E731
    return make_task(
        "u",
        line("c", CONCLUSION),
        [line("t", TRIP), line("p", POLICY), line("p2", RESTATED), line("a", APPROVAL)],
        [line("r1", RULE), line("r2", GRANT)],
        [("P2",), ("P4",)],  # 先撤政策条款, 再撤特批
        mem.store.revision("u"),
        DAY,
    )


def snapshot(mem: CodingMemory) -> dict[str, list[tuple[Any, ...]]]:
    """正式依赖与状态的逐表快照 (证明影子不动正式证据)."""
    return {
        table: [
            tuple(row)
            for row in mem.store.db.execute(f"SELECT * FROM {table} WHERE user_id='u'")
        ]
        for table in FORMAL
    }


@pytest.fixture(autouse=True)
def _off_afterwards() -> None:
    yield
    clear_proposal_provider()


def test_fixed_fixture_replies_are_handled_as_specified() -> None:
    """固定样例: 合法的只进影子记录, 把转述当独立依据的拒绝, 迟到的丢弃."""
    case = fixture()
    source = parse_input(case["model_input"])
    outcomes = [
        validate(
            source,
            check["mock"],
            submitted_revision=check["submitted_revision"],
            current_revision=check["current_revision"],
        ).action
        for check in case["checks"]
    ]
    assert outcomes == [check["expected"] for check in case["checks"]]


BAD: list[tuple[str, dict[str, Any]]] = [
    ("extra field", {**VALID, "confidence": 0.9}),
    ("missing field", {key: value for key, value in VALID.items() if key != "evidence_ids"}),
    ("wrong type", {**VALID, "groups": "P1 P2"}),
    ("empty group", {**VALID, "groups": [[]]}),
    ("self pair", {**VALID, "same_root_pairs": [["P2", "P2"]]}),
    ("foreign conclusion", {**VALID, "conclusion_id": "X"}),
    ("foreign premise", {**VALID, "groups": [["P1", "P9"], ["P1", "P4"]]}),
    ("foreign evidence", {**VALID, "evidence_ids": ["R1", "R7"]}),
    ("restatement", {**VALID, "groups": [["P1", "P2"], ["P1", "P3"]], "same_root_pairs": []}),
    ("thin evidence", {**VALID, "groups": [["P1", "P4"], ["P1", "P2"]], "evidence_ids": ["R1"]}),
    ("declared same root", {**VALID, "groups": [["P1", "P2"], ["P1", "P3"]]}),
]


@pytest.mark.parametrize(("name", "payload"), BAD)
def test_malformed_or_unbacked_proposals_are_rejected(name: str, payload: dict[str, Any]) -> None:
    """异常路径: 多余字段、缺字段、错误类型、越权编号、转述冒充独立依据、原件不够."""
    checked = validate(
        parse_input(english_input()), payload, submitted_revision=1, current_revision=1
    )

    assert checked.action == "reject"


def test_task_carries_only_temporary_ids_and_text(tmp_path: Path) -> None:
    """正常路径: 传给供给器的只有临时编号与文字; 去重键随版本、输入、模型或协议变化."""
    mem = world(tmp_path / "a")
    register_proposal_provider(fixed(VALID, 0), model=MODEL, prompt_version=PROMPT)
    task = task_for(mem)

    replay(mem.store, task)

    assert task.source.ids.keys() == {"C", "P1", "P2", "P3", "P4", "R1", "R2"}
    assert set(task.mapping) == set(task.source.ids)
    assert "\x1f" not in "".join(task.source.ids.values())  # 只传文字, 不传节点编号
    assert task.key == task_for(mem).key
    assert task.key != replace(task, revision=task.revision + 1).key
    assert task.key != replace(task, model="other").key
    assert task.key != replace(task, prompt_version="prompt/2").key
    assert task.key != replace(task, day="2026-12-16").key
    mem.close()


def test_off_means_no_client_no_task_no_projection(tmp_path: Path) -> None:
    """开关: 默认关闭 —— 没有供给器时不调用、不建影子表、不写记录, 也造不出任务."""
    mem = world(tmp_path / "a")
    provider = fixed(VALID, 0)
    register_proposal_provider(provider, model=MODEL, prompt_version=PROMPT)
    task = task_for(mem)
    provider.calls.clear()  # type: ignore[attr-defined]
    clear_proposal_provider()

    assert replay(mem.store, task)["action"] == "off"
    assert provider.calls == []  # type: ignore[attr-defined]
    tables = "SELECT name FROM sqlite_master WHERE type='table'"
    assert "support_shadow" not in {row[0] for row in mem.store.db.execute(tables)}
    with pytest.raises(SupportError):
        task_for(mem)
    mem.close()


def test_shadow_leaves_formal_evidence_untouched(tmp_path: Path) -> None:
    """开关: 影子开启后, 正式依赖、状态与检索结果与关闭时完全一致, 只多一行影子记录."""
    mem = world(tmp_path / "a")
    question = "Can I book business class for this trip?"
    before, shown = snapshot(mem), find(mem, question)
    provider = fixed(VALID, 0)
    register_proposal_provider(provider, model=MODEL, prompt_version=PROMPT)

    report = replay(mem.store, task_for(mem))

    truth = {"supported": [True, False], "impact": ["C"]}  # 真值留在测试端
    assert (report["action"], report["drift"], report["history_diff"]) == ("shadow_only", 0, 0)
    assert snapshot(mem) == before
    assert find(mem, question) == shown
    assert len(shadow_records(mem.store.db, "u")) == 1
    assert report["conclusion"] == ["supported", "pending"]
    assert report["impact"] == ["C"]
    assert report["extra_touched"] > 0
    perfect = {"false_stops": 0, "missed_stops": 0, "precision": 1.0, "recall": 1.0}
    assert score(report, truth) == perfect
    # 两步都判反时: 误停与漏停各一, 精确率与召回率都是 0。
    wrong = score({"conclusion": ["pending", "supported"], "impact": ["P1"]}, truth)
    assert wrong == {"false_stops": 1, "missed_stops": 1, "precision": 0.0, "recall": 0.0}
    mem.close()


def test_late_timeout_revoked_and_cleared_replies_are_dropped(tmp_path: Path) -> None:
    """异常路径: 迟到、超时、回复期间被撤权、作用域已清 —— 一律丢弃, 不扩大权限."""
    mem = world(tmp_path / "a")
    register_proposal_provider(fixed(VALID, 1), model=MODEL, prompt_version=PROMPT)

    late = replay(mem.store, task_for(mem))

    assert late["action"] == "discard"
    assert "impact" not in late

    def slow(task: Task) -> Reply:
        time.sleep(0.2)
        return Reply(VALID, task.revision)

    register_proposal_provider(slow, model=MODEL, prompt_version=PROMPT)
    assert replay(mem.store, task_for(mem), timeout_s=0.02)["reason"] == "no reply before timeout"

    def revoked(task: Task) -> Reply:
        clear_proposal_provider()
        return Reply(VALID, task.revision)

    register_proposal_provider(revoked, model=MODEL, prompt_version=PROMPT)
    assert replay(mem.store, task_for(mem))["reason"] == "provider revoked while replying"

    register_proposal_provider(fixed(VALID, 0), model=MODEL, prompt_version=PROMPT)
    task = task_for(mem)
    mem.store.db.execute("DELETE FROM requests WHERE user_id='u'")
    mem.store.db.commit()
    assert replay(mem.store, task)["reason"] == "scope cleared"
    mem.close()


def test_rejected_reply_is_recorded_without_touching_the_graph(tmp_path: Path) -> None:
    """对照: 把转述当独立依据的回包被拒绝并留档; 正式证据不变, 没有波及."""
    mem = world(tmp_path / "a")
    before = snapshot(mem)
    bad = {**VALID, "groups": [["P1", "P2"], ["P1", "P3"]], "same_root_pairs": []}
    register_proposal_provider(fixed(bad, 0), model=MODEL, prompt_version=PROMPT)

    report = replay(mem.store, task_for(mem))

    assert (report["action"], report["reason"]) == (
        "reject",
        "a restatement is not a second independent basis",
    )
    assert "impact" not in report
    assert snapshot(mem) == before
    assert shadow_records(mem.store.db, "u")[0]["action"] == "reject"
    assert shadow_records(mem.store.db, "someone-else") == []
    mem.close()


def test_scope_clear_removes_shadow_records_for_every_view(tmp_path: Path) -> None:
    """强制清除: 影子记录随作用域一起清掉, 任何视图都不再留有拟变更."""
    mem = world(tmp_path / "a")
    register_proposal_provider(fixed(VALID, 0), model=MODEL, prompt_version=PROMPT)
    replay(mem.store, task_for(mem))
    assert len(shadow_records(mem.store.db, "u")) == 1

    clear_support(mem.store.db, "u")
    mem.store.db.commit()

    assert shadow_records(mem.store.db, "u") == []
    mem.close()
