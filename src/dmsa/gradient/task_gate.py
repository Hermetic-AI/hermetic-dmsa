"""任务级门禁: 用真实任务结果约束策略晋升.

任务结果本身不参与根因推断, 只回答一个问题: 在已经成功的任务里, 当时真正帮上忙的
证据, 换用候选策略后是否还能被召回. 任何一条成功任务丢失已确认证据, 候选策略即被拒绝.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from dmsa.gradient.policy import OfflineRSIError, RetrievalPolicy
from dmsa.gradient.replay_models import ReplayCase, search_coordinates
from dmsa.memory import CodingMemory, scope_key

# 门禁比较时使用的 top_k, 与检索回放保持同一量级.
DEFAULT_TOP_K = 5


@dataclass(frozen=True)
class TaskCase:
    """一条带任务结果与已确认证据的样本."""

    task_id: str
    scope: str
    query: str
    relevant_ids: tuple[str, ...]
    outcome: str
    trace_id: str = ""
    top_k: int | None = None
    valid_at: str | None = None

    def __post_init__(self) -> None:
        """拒绝空标识、未知终态与空证据标签."""
        if not self.task_id or not self.query:
            raise OfflineRSIError("task case requires nonempty identifiers")
        if self.outcome not in {"success", "failure"}:
            raise OfflineRSIError("task case outcome must be success or failure")
        if not self.relevant_ids or any(
            not isinstance(item, str) or not item for item in self.relevant_ids
        ):
            raise OfflineRSIError("task case requires confirmed relevant evidence")

    def to_replay_case(self) -> ReplayCase:
        """转换为回放样本, 切片标签使用任务标识."""
        return ReplayCase(
            case_id=f"task:{self.task_id}",
            user_id=self.scope,
            query=self.query,
            relevant_ids=self.relevant_ids,
            slice=self.task_id,
            top_k=self.top_k,
            valid_at=self.valid_at,
        )


@dataclass(frozen=True)
class TaskGateReport:
    """任务级门禁结果.

    ``checked`` 是核对过的任务总数, 其中成功任务与失败任务分开计数:
    ``successful_tasks_checked`` 条成功任务里, ``protected_success_tasks`` 条的
    已确认证据在候选策略下仍被召回。``passed`` 只说明没有成功任务丢失已确认
    证据; 只核对过失败任务时它同样成立, 但不代表任何成功任务受保护 ——
    展示时必须连同 ``protection`` 与成功样本数一起看。
    """

    checked: int
    retained: int
    improved: int
    lost_tasks: tuple[str, ...]
    failed_tasks: tuple[str, ...]
    successful_tasks_checked: int = 0
    protected_success_tasks: int = 0

    @property
    def failed_tasks_checked(self) -> int:
        """返回核对过的失败任务数."""
        return self.checked - self.successful_tasks_checked

    @property
    def passed(self) -> bool:
        """返回门禁是否通过: 核对过样本, 且成功任务不得丢失已确认证据."""
        return self.checked > 0 and not self.lost_tasks

    @property
    def protection(self) -> str:
        """返回成功任务实际受保护的情况, 三种取值互斥.

        ``success_tasks_protected``: 核对过成功任务且已确认证据都还在;
        ``no_successful_tasks``: 只核对过失败任务（或没有样本）, 没有任何
        成功任务受保护; ``success_evidence_lost``: 有成功任务丢失已确认证据。
        """
        if self.lost_tasks:
            return "success_evidence_lost"
        if self.successful_tasks_checked == 0:
            return "no_successful_tasks"
        return "success_tasks_protected"

    def to_dict(self) -> dict[str, Any]:
        """返回可持久化的规范字段."""
        return {
            "checked": self.checked,
            "successful_tasks_checked": self.successful_tasks_checked,
            "failed_tasks_checked": self.failed_tasks_checked,
            "protected_success_tasks": self.protected_success_tasks,
            "protection": self.protection,
            "retained": self.retained,
            "improved": self.improved,
            "lost_tasks": list(self.lost_tasks),
            "failed_tasks": list(self.failed_tasks),
            "passed": self.passed,
        }


def task_cases(
    scope: str,
    traces: tuple[dict[str, Any], ...],
    feedback_labels: dict[str, tuple[str, ...]],
    task_outcomes: dict[str, str],
) -> tuple[TaskCase, ...]:
    """把轨迹、已确认证据与任务结果拼成任务级样本.

    只有同时具备任务结果与人工/Agent 确认证据的轨迹才会成为样本,
    避免把"返回过但没被确认有用"的证据当作正标签.
    """
    cases: list[TaskCase] = []
    for trace in traces:
        task_id = str(trace.get("task_id") or "")
        if not task_id:
            continue
        outcome = task_outcomes.get(task_id)
        if outcome not in {"success", "failure"}:
            continue
        relevant = feedback_labels.get(str(trace["trace_id"]), ())
        if not relevant:
            continue
        cases.append(
            TaskCase(
                task_id=task_id,
                scope=scope_key(scope, str(trace.get("repo") or "")),
                query=str(trace["query"]),
                relevant_ids=tuple(relevant),
                outcome=outcome,
                trace_id=str(trace["trace_id"]),
                top_k=trace.get("top_k"),
                valid_at=trace.get("valid_at"),
            )
        )
    return tuple(cases)


def run_task_gate(
    memory: CodingMemory,
    baseline: RetrievalPolicy,
    candidate: RetrievalPolicy,
    cases: tuple[TaskCase, ...],
    *,
    top_k: int = DEFAULT_TOP_K,
) -> TaskGateReport:
    """在配对检索下检查候选策略是否保住成功任务用过的证据."""
    if not isinstance(cases, tuple):
        raise OfflineRSIError("task cases must be a tuple")
    if type(top_k) is not int or top_k < 1:
        raise OfflineRSIError("top_k must be a positive integer")
    retained = 0
    improved = 0
    successful = 0
    protected_success = 0
    lost: list[str] = []
    failed: list[str] = []
    for case in cases:
        scope = case.scope or case.task_id
        user, _, repo = scope.partition("#")
        before = memory.search(
            case.query,
            user,
            case.top_k or top_k,
            baseline.search,
            **search_coordinates(repo, case.valid_at),
        )
        after = memory.search(
            case.query,
            user,
            case.top_k or top_k,
            candidate.search,
            **search_coordinates(repo, case.valid_at),
        )
        before_ids = {hit.id for hit in before}
        after_ids = {hit.id for hit in after}
        needed = set(case.relevant_ids)
        success = case.outcome == "success"
        if success:
            successful += 1
        if needed <= after_ids:
            retained += 1
            if success:
                protected_success += 1
            if not needed <= before_ids:
                improved += 1
        elif success:
            lost.append(case.task_id)
        else:
            failed.append(case.task_id)
    return TaskGateReport(
        checked=len(cases),
        retained=retained,
        improved=improved,
        lost_tasks=tuple(lost),
        failed_tasks=tuple(failed),
        successful_tasks_checked=successful,
        protected_success_tasks=protected_success,
    )
