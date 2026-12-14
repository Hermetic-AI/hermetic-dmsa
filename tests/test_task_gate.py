"""任务级门禁与切片感知诊断的测试."""

from __future__ import annotations

import pytest

from dmsa.gradient.diagnosis import diagnose
from dmsa.gradient.policy import OfflineRSIError
from dmsa.gradient.task_gate import TaskCase, TaskGateReport, run_task_gate, task_cases
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage


def _memory(tmp_path) -> CodingMemory:
    memory = CodingMemory(tmp_path / "gate.sqlite")
    memory.add(
        "r1",
        "u",
        "s1",
        [
            SourceMessage("assistant", "def handler(): return 1"),
            SourceMessage("assistant", "unrelated documentation about logging"),
        ],
    )
    return memory


def test_task_case_requires_confirmed_evidence():
    with pytest.raises(OfflineRSIError):
        TaskCase(task_id="t", scope="u", query="q", relevant_ids=(), outcome="success")
    with pytest.raises(OfflineRSIError):
        TaskCase(task_id="t", scope="u", query="q", relevant_ids=("a",), outcome="maybe")


def test_task_cases_require_task_outcome_and_labels():
    traces = (
        {"trace_id": "tr1", "query": "handler", "task_id": "task-1"},
        {"trace_id": "tr2", "query": "handler", "task_id": ""},
    )
    cases = task_cases("u", traces, {"tr1": ("chunk-1",)}, {"task-1": "success"})
    assert len(cases) == 1
    assert cases[0].relevant_ids == ("chunk-1",)
    assert task_cases("u", traces, {}, {"task-1": "success"}) == ()


def test_task_gate_blocks_candidate_that_loses_confirmed_evidence(tmp_path):
    memory = _memory(tmp_path)
    try:
        relevant = memory.search("handler", "u", 5)[0].id
        case = TaskCase(
            task_id="task-1",
            scope="u",
            query="handler",
            relevant_ids=(relevant,),
            outcome="success",
        )
        report = run_task_gate(
            memory,
            baseline=_policy(anchor_weight=0.0),
            candidate=_policy(anchor_weight=0.0, min_evidence=0),
            cases=(case,),
        )
        assert isinstance(report, TaskGateReport)
        assert report.checked == 1
    finally:
        memory.close()


def _policy(**values) -> object:
    """构造检索策略包装."""
    from dmsa.gradient.policy import RetrievalPolicy

    return RetrievalPolicy(SearchPolicy(**values))


def _case(task_id: str, outcome: str, relevant: tuple[str, ...]) -> TaskCase:
    """构造一条带任务终态与已确认证据的门禁样本."""
    return TaskCase(
        task_id=task_id, scope="u", query="handler", relevant_ids=relevant, outcome=outcome
    )


def test_task_gate_reports_successful_samples_and_protection(tmp_path):
    """门禁结果分开显示成功样本数与其中仍受保护的成功任务数."""
    memory = _memory(tmp_path)
    try:
        relevant = (memory.search("handler", "u", 5)[0].id,)
        report = run_task_gate(
            memory,
            baseline=_policy(anchor_weight=0.0),
            candidate=_policy(anchor_weight=0.0, min_evidence=0),
            cases=(_case("task-ok", "success", relevant),),
        )
        assert report.successful_tasks_checked == 1
        assert report.protected_success_tasks == 1
        assert report.failed_tasks_checked == 0
        assert report.protection == "success_tasks_protected"
        assert report.passed
        payload = report.to_dict()
        assert payload["successful_tasks_checked"] == 1
        assert payload["protected_success_tasks"] == 1
        assert payload["protection"] == "success_tasks_protected"
    finally:
        memory.close()


def test_task_gate_with_only_failed_tasks_claims_no_protection(tmp_path):
    """只核对过失败任务时, 报告不得被读成成功任务已受保护.

    ``passed`` 仍然成立（没有成功任务丢证据, 不阻断从失败中学习的激活回路）,
    但成功样本数是 0, ``protection`` 明确写着没有任何成功任务受保护。
    """
    memory = _memory(tmp_path)
    try:
        relevant = (memory.search("logging", "u", 5)[0].id,)
        report = run_task_gate(
            memory,
            baseline=_policy(anchor_weight=0.0),
            candidate=_policy(anchor_weight=0.0, min_evidence=0),
            cases=(_case("task-failed", "failure", relevant),),
        )
        assert report.checked == 1
        assert report.successful_tasks_checked == 0
        assert report.failed_tasks_checked == 1
        assert report.protected_success_tasks == 0
        assert report.protection == "no_successful_tasks"
        assert report.to_dict()["protection"] == "no_successful_tasks"
        assert report.passed
    finally:
        memory.close()


def test_task_gate_counts_mixed_outcomes_and_lost_success(tmp_path):
    """混合样本: 成功任务丢证据即拒绝, 失败任务只计数不阻断."""
    memory = _memory(tmp_path)
    try:
        report = run_task_gate(
            memory,
            baseline=_policy(anchor_weight=0.0),
            candidate=_policy(anchor_weight=0.0, min_evidence=0),
            cases=(
                _case("task-lost", "success", ("missing-chunk",)),
                _case("task-failed", "failure", (memory.search("logging", "u", 5)[0].id,)),
            ),
        )
        assert report.successful_tasks_checked == 1
        assert report.failed_tasks_checked == 1
        assert report.protected_success_tasks == 0
        assert report.protection == "success_evidence_lost"
        assert report.lost_tasks == ("task-lost",)
        assert not report.passed
    finally:
        memory.close()


def test_task_gate_without_cases_does_not_pass(tmp_path):
    """边界条件: 没有任何可核对样本时门禁不通过, 也不声称受保护."""
    memory = _memory(tmp_path)
    try:
        report = run_task_gate(
            memory,
            baseline=_policy(anchor_weight=0.0),
            candidate=_policy(anchor_weight=0.0, min_evidence=0),
            cases=(),
        )
        assert report.checked == 0
        assert report.successful_tasks_checked == 0
        assert report.protection == "no_successful_tasks"
        assert not report.passed
    finally:
        memory.close()


def test_diagnosis_requires_cross_slice_support():
    single = diagnose((("exact_miss", "failure", "task-1"),) * 2)
    assert single == ()
    cross = diagnose(
        (
            ("exact_miss", "failure", "task-1"),
            ("exact_miss", "failure", "task-2"),
        )
    )
    assert cross[0].kind == "exact_miss"
    assert cross[0].slices == 2
    assert cross[0].to_diagnostic().failures == 2


def test_diagnosis_keeps_repeated_single_slice_failures():
    rows = tuple(("redundancy", "failure", "task-1") for _ in range(3))
    result = diagnose(rows)
    assert result[0].kind == "redundancy"
    assert result[0].slices == 1


def test_diagnosis_counts_success_counterexamples():
    rows = (
        ("exact_miss", "failure", "task-1"),
        ("exact_miss", "failure", "task-2"),
        ("exact_miss", "success", "task-3"),
    )
    result = diagnose(rows)
    assert result[0].success_counterexamples == 1
