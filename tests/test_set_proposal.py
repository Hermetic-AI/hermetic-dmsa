"""03 第二阶段: 候选组提案校验测试.

固定夹具来自 ``docs/note/1214创新方向/design/proposal-fixtures.json`` 的 direction
为 03 的一组: 只把 ``model_input`` 当候选输入, 预期结论留在测试端, ``mock`` 由程序
注入。真实模型推理不在本轮范围内, 状态为未测。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dmsa.memory.kernel.evidence_models import EvidenceCandidate
from dmsa.memory.kernel.evidence_proposal import (
    VERDICT_DISCARD,
    VERDICT_REJECT,
    VERDICT_SHADOW_ONLY,
    parse_proposal,
    validate_proposal,
)

FIXTURES = (
    Path(__file__).resolve().parent.parent
    / "docs"
    / "note"
    / "1214创新方向"
    / "design"
    / "proposal-fixtures.json"
)


def _fixture_case() -> dict[str, object]:
    """读取 03 方向的固定夹具."""
    payload = json.loads(FIXTURES.read_text(encoding="utf-8"))
    for case in payload["cases"]:
        if case.get("direction") == "03":
            return case
    raise AssertionError("03 方向夹具缺失")


def _candidates(case: dict[str, object]) -> dict[str, EvidenceCandidate]:
    """把夹具里的候选输入变成候选; 期望值不进这里."""
    model_input = case["model_input"]
    assert isinstance(model_input, dict)
    records = model_input["candidates"]
    assert isinstance(records, list)
    return {
        str(record["id"]): EvidenceCandidate(
            id=str(record["id"]),
            text=str(record["text"]),
            source=str(record.get("root", "")),
        )
        for record in records
    }


def _checks(case: dict[str, object]) -> list[dict[str, object]]:
    """取出该组的三个检查项."""
    checks = case["checks"]
    assert isinstance(checks, list)
    return list(checks)


@pytest.mark.parametrize("case_name", ["valid", "invalid", "stale"])
def test_fixture_replay_follows_expected_verdict(case_name: str) -> None:
    """固定夹具回放: 正常候选只进影子记录, 错误候选拒绝, 迟到结果丢弃."""
    case = _fixture_case()
    check = next(item for item in _checks(case) if item["case"] == case_name)
    candidates = _candidates(case)
    proposal = parse_proposal(check["mock"], tuple(candidates))
    decision = validate_proposal(
        proposal,
        candidates,
        submitted_revision=check["submitted_revision"],
        current_revision=check["current_revision"],
    )
    assert decision.verdict == check["expected"]


def test_valid_case_is_shadow_only_and_keeps_group() -> None:
    """正常候选: 只提名 D 与 E, 同源复述 A 与 B 被单独标出."""
    case = _fixture_case()
    check = next(item for item in _checks(case) if item["case"] == "valid")
    candidates = _candidates(case)
    proposal = parse_proposal(check["mock"], tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_SHADOW_ONLY
    assert decision.accepted_groups == (("D", "E"),)
    assert proposal.duplicates == (("A", "B"),)


def test_invalid_case_rejects_cross_version_join() -> None:
    """错误候选: 表版本不同, 拒绝把 D 与 F 拼在一起."""
    case = _fixture_case()
    check = next(item for item in _checks(case) if item["case"] == "invalid")
    candidates = _candidates(case)
    proposal = parse_proposal(check["mock"], tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any("版本" in reason for reason in decision.reasons)


def test_stale_case_is_discarded_by_revision() -> None:
    """迟到结果: 提案基于旧版本, 直接丢弃, 不污染新版本."""
    case = _fixture_case()
    check = next(item for item in _checks(case) if item["case"] == "stale")
    candidates = _candidates(case)
    proposal = parse_proposal(check["mock"], tuple(candidates))
    decision = validate_proposal(
        proposal,
        candidates,
        submitted_revision=check["submitted_revision"],
        current_revision=check["current_revision"],
    )
    assert decision.verdict == VERDICT_DISCARD


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"groups": [["A", "A"]]}, "编号重复"),
        ({"groups": [[]]}, "空组"),
        ({"groups": [["A", "B", "C", "D", "E"]]}, "组宽"),
        ({"groups": [["Z"]]}, "未知编号"),
        ({"groups": "D"}, "必须是数组"),
        ({"groups": [[1, 2]]}, "编号数组"),
        ({"extra": []}, "未知字段"),
        ("not-a-mapping", "必须是对象"),
    ],
)
def test_malformed_proposals_are_rejected(payload: object, fragment: str) -> None:
    """坏回包一律拒绝: 空组、重复编号、越权编号、错类型与多余字段."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="甲", source="a"),
        "B": EvidenceCandidate(id="B", text="乙", source="b"),
    }
    proposal = parse_proposal(payload, tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any(fragment in reason for reason in decision.reasons)


def test_duplicate_relation_must_be_same_source() -> None:
    """重复关系必须是同源复述, 跨源提名视为不可核验."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="甲", source="a"),
        "B": EvidenceCandidate(id="B", text="乙", source="b"),
    }
    proposal = parse_proposal({"duplicates": [["A", "B"]]}, tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any("同源" in reason for reason in decision.reasons)


def test_conflict_relation_must_be_verifiable() -> None:
    """冲突关系必须真的版本不同, 否则不予采信."""
    same = {
        "A": EvidenceCandidate(id="A", text="差旅乙表第 2 版上限 650 元。", source="a"),
        "B": EvidenceCandidate(id="B", text="差旅乙表第 2 版适用于北京。", source="b"),
    }
    proposal = parse_proposal({"conflicts": [["A", "B"]]}, tuple(same))
    decision = validate_proposal(proposal, same)
    assert decision.verdict == VERDICT_REJECT
    assert any("无法核验" in reason for reason in decision.reasons)
    different = {
        "A": EvidenceCandidate(id="A", text="差旅乙表第 1 版上限 550 元。", source="a"),
        "B": EvidenceCandidate(id="B", text="差旅乙表第 2 版适用于北京。", source="b"),
    }
    proposal = parse_proposal({"conflicts": [["A", "B"]]}, tuple(different))
    assert validate_proposal(proposal, different).verdict == VERDICT_SHADOW_ONLY


def test_group_with_invisible_candidate_is_rejected() -> None:
    """不可见证据不得进入提名组."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="甲乙表第 2 版", source="a"),
        "B": EvidenceCandidate(id="B", text="乙乙表第 2 版", source="b", visible=False),
    }
    proposal = parse_proposal({"groups": [["A", "B"]]}, tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any("不可见" in reason for reason in decision.reasons)


def test_group_with_inactive_candidate_is_rejected() -> None:
    """已失效证据不得进入提名组."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="甲乙表第 2 版", source="a"),
        "B": EvidenceCandidate(id="B", text="乙乙表第 2 版", source="b", active=False),
    }
    proposal = parse_proposal({"groups": [["A", "B"]]}, tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any("失效" in reason for reason in decision.reasons)


def test_group_with_different_table_objects_is_rejected() -> None:
    """指向不同表的候选不得拼成一组."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="差旅乙表第 2 版上限 650 元。", source="a"),
        "B": EvidenceCandidate(id="B", text="驻外补贴表第 2 版适用于北京。", source="b"),
    }
    proposal = parse_proposal({"groups": [["A", "B"]]}, tuple(candidates))
    decision = validate_proposal(proposal, candidates)
    assert decision.verdict == VERDICT_REJECT
    assert any("表对象" in reason for reason in decision.reasons)


def test_outdated_table_version_is_rejected() -> None:
    """过期表: 提名指向旧版而已知版本更新时拒绝."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="差旅乙表第 1 版住宿上限 550 元。", source="a"),
        "B": EvidenceCandidate(id="B", text="差旅乙表第 1 版适用于北京。", source="b"),
    }
    proposal = parse_proposal({"groups": [["A", "B"]]}, tuple(candidates))
    decision = validate_proposal(proposal, candidates, known_version="2")
    assert decision.verdict == VERDICT_REJECT
    assert any("过期表" in reason for reason in decision.reasons)


def test_revision_mismatch_counts_as_conflict() -> None:
    """候选自带版本不一致时, 冲突关系可以核验."""
    candidates = {
        "A": EvidenceCandidate(id="A", text="差旅乙表上限 650 元。", source="a", revision="2023"),
        "B": EvidenceCandidate(id="B", text="差旅乙表上限 700 元。", source="b", revision="2024"),
    }
    proposal = parse_proposal({"conflicts": [["A", "B"]]}, tuple(candidates))
    assert validate_proposal(proposal, candidates).verdict == VERDICT_SHADOW_ONLY
