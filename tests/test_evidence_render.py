"""03 完整证据组合: 渲染与最终正文复核测试."""

from __future__ import annotations

import dataclasses

import pytest

from dmsa.memory.kernel.evidence_adapter import candidate_from_message
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    EvidenceSetError,
)
from dmsa.memory.kernel.evidence_render import (
    boundary_note,
    repair_rendered,
    split_blocks,
    validate_rendered,
)
from dmsa.memory.kernel.evidence_sets import select_sets
from tests.evidence_set_samples import SPECS, with_guard

BIG = EvidenceBudget(char_budget=4000, token_budget=2000, max_items=20)


def test_render_keeps_source_header_and_original_text() -> None:
    """渲染结果保留来源头与原文, 不改写正文."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    assert "[id=D source=msg-d]" in plan.rendered
    assert "北京地区出差按乙表执行。" in plan.rendered
    assert plan.total_chars == len(plan.rendered)


def test_validate_reports_missing_guard_after_truncation() -> None:
    """裁剪切掉否定条件后, 复核必须报出被裁剪的限制原句."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    cut = plan.rendered.replace("一线城市不适用乙表。", "")
    report = validate_rendered(cut, plan)
    assert report.ok is False
    assert any("否定或限制条件被裁剪" in reason for reason in report.reasons)
    assert report.broken_member_ids() == ("G",)


def test_repair_removes_reversing_remainder() -> None:
    """修复会撤掉会反转含义的残句, 并给幸存成员补上边界说明."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    cut = plan.rendered.replace("一线城市不适用乙表。", "")
    report = validate_rendered(cut, plan)
    fixed, after = repair_rendered(cut, plan, report)
    assert "一线城市不适用乙表。" not in fixed
    assert "id=G" not in fixed
    assert "缺少同批必要前提: G" in fixed
    assert after.ok is True


def test_repair_marks_lost_coverage() -> None:
    """完整组被拆散后, 修复结果必须显式标出失去的子问题覆盖."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    cut = plan.rendered.replace("一线城市不适用乙表。", "")
    report = validate_rendered(cut, plan)
    fixed, after = repair_rendered(cut, plan, report)
    assert "覆盖边界" in fixed
    assert "金额" in fixed
    assert "适用关系" in fixed
    assert after.ok is True


def test_validate_flags_missing_coverage_annotation() -> None:
    """覆盖边界说明被裁掉时, 复核必须报错."""
    plan = select_sets(
        [candidate for candidate in with_guard() if candidate.id != "G"],
        specs=SPECS,
        budget=BIG,
    )
    assert plan.missing_facets
    stripped = plan.rendered.replace(plan.annotation, "")
    report = validate_rendered(stripped, plan)
    assert report.ok is False
    assert any("边界说明" in reason for reason in report.reasons)


def test_split_blocks_locates_every_candidate() -> None:
    """按来源头切块, 每块都能定位回候选 ID."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    blocks = split_blocks(plan.rendered)
    assert [block_id for block_id, _lines in blocks] == ["D", "G"]


def test_boundary_note_lists_missing_prerequisites() -> None:
    """边界说明列出缺少的前提."""
    assert boundary_note(["E", "F"]) == "[证据边界] 缺少同批必要前提: E, F"


def test_limit_and_exception_clauses_are_protected() -> None:
    """限制条件与例外条件同样属于不可裁剪的必要原句."""
    record = {
        "id": "L",
        "text": "乙表：国内出差住宿费上限 650 元；仅限国内出差适用，机关单位除外。",
        "source": "msg-l",
        "score": 0.4,
        "aliases": ["乙表"],
    }
    candidate = candidate_from_message(record, SPECS)
    assert "仅限国内出差适用，机关单位除外。" in candidate.guards
    plan = select_sets([candidate], specs=SPECS, budget=BIG)
    cut = plan.rendered.replace("仅限国内出差适用，机关单位除外。", "")
    report = validate_rendered(cut, plan)
    assert report.ok is False
    assert report.broken_member_ids() == ("L",)
    fixed, after = repair_rendered(cut, plan, report)
    assert "仅限" not in fixed
    assert after.ok is True


def test_invalid_candidate_is_rejected() -> None:
    """异常路径: 空标识或非法区间直接拒绝."""
    with pytest.raises(EvidenceSetError):
        EvidenceCandidate(id="", text="正文")
    with pytest.raises(EvidenceSetError):
        EvidenceCandidate(id="X", text="正文", valid_from=10, valid_to=5)


def test_validate_reports_invisible_candidate() -> None:
    """正文里整块丢失时, 复核必须报出来源头不可见."""
    plan = select_sets(with_guard(), specs=SPECS, budget=BIG)
    removed = plan.rendered.replace("[id=G source=msg-g]\n", "")
    report = validate_rendered(removed, plan)
    assert report.ok is False
    assert any("来源头不可见" in reason for reason in report.reasons)


def test_degraded_member_keeps_its_boundary_note() -> None:
    """降级交付的成员必须带边界说明, 复核要检查它是否还在."""
    hidden = [
        dataclasses.replace(candidate, visible=False) if candidate.id == "G" else candidate
        for candidate in with_guard()
    ]
    plan = select_sets(hidden, specs=SPECS, budget=BIG)
    assert plan.degraded
    stripped = plan.rendered.replace(plan.degraded[0].note, "")
    report = validate_rendered(stripped, plan)
    assert report.ok is False
    assert any("证据边界说明被裁剪" in reason for reason in report.reasons)
