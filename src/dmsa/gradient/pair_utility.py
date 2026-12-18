"""从同一任务的四次受控回放学习证据对的收益与风险，不写入在线信任。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from dmsa.gradient.policy import OfflineRSIError


@dataclass(frozen=True)
class Trial:
    """固定读者、任务、预算以及来源顺序，四次结果均需实际判分。"""

    task: str
    reader: str
    a: str
    b: str
    budget: int
    empty: bool
    only_a: bool
    only_b: bool
    both: bool

    def __post_init__(self) -> None:
        """拒绝同一来源、空标识或未判分的对照记录。"""
        if not all(
            isinstance(k, str) and k.strip() for k in (self.task, self.reader, self.a, self.b)
        ):
            raise OfflineRSIError("missing trial identity")
        if type(self.budget) is not int or self.budget < 1 or self.a == self.b:
            raise OfflineRSIError("invalid pair or budget")
        if not all(type(k) is bool for k in (self.empty, self.only_a, self.only_b, self.both)):
            raise OfflineRSIError("all four outcomes must be scored")

    @property
    def interaction(self) -> int:
        """差分交互，不能把冗余带来的负差分等同于负迁移。"""
        return self.both - self.only_a - self.only_b + self.empty


def run_trial(
    task: str,
    reader: str,
    a: str,
    b: str,
    budget: int,
    evaluate: Callable[[tuple[str, ...], int], bool],
) -> Trial:
    """将同一预算传给四个独立实验，调用方负责重置环境和判分。"""
    return Trial(
        task,
        reader,
        a,
        b,
        budget,
        evaluate((), budget),
        evaluate((a,), budget),
        evaluate((b,), budget),
        evaluate((a, b), budget),
    )


@dataclass(frozen=True)
class Estimate:
    """对每个读者和有序证据对分别累计真实的救回、损害和协同。"""

    n: int
    rescued: int
    harmed: int
    complement: int
    lost_single: int
    mean_interaction: float

    @property
    def recommendation(self) -> str:
        """少于三题或无独有收益时保留观察。任何退步优先复核。"""
        if self.harmed or self.lost_single:
            return "review"
        if self.n >= 3 and self.complement >= 2:
            return "candidate"
        return "observe"


def learn(trials: Iterable[Trial]) -> dict[tuple[str, str, str, int], Estimate]:
    """按读者、两个来源和预算分组，防止重试冒充独立任务。"""
    groups: dict[tuple[str, str, str, int], dict[str, Trial]] = {}
    for item in trials:
        group = groups.setdefault((item.reader, item.a, item.b, item.budget), {})
        if item.task in group:
            raise OfflineRSIError("duplicate task in pair")
        group[item.task] = item
    estimates = {}
    for key, tasks in groups.items():
        rows = tasks.values()
        estimates[key] = Estimate(
            n=len(tasks),
            rescued=sum(t.both and not t.empty for t in rows),
            harmed=sum(t.empty and not t.both for t in rows),
            complement=sum(t.both and not (t.empty or t.only_a or t.only_b) for t in rows),
            lost_single=sum(not t.both and (t.only_a or t.only_b) for t in rows),
            mean_interaction=sum(t.interaction for t in rows) / len(tasks),
        )
    return estimates


def evaluate_holdout(train: list[Trial], holdout: list[Trial]) -> dict[str, int]:
    """冻结训练组的候选选择，留出组只评分。未见过或需复核的组合退回无记忆。"""
    if not train or not holdout:
        raise OfflineRSIError("both splits must be nonempty")
    if {t.task for t in train}.intersection(t.task for t in holdout):
        raise OfflineRSIError("holdout tasks overlap training")
    estimates = learn(train)
    learn(holdout)  # 同样拒绝重复记录
    used = rescued = harmed = passed = unknown = 0
    for item in holdout:
        estimate = estimates.get((item.reader, item.a, item.b, item.budget))
        unknown += int(estimate is None)
        choose = estimate is not None and estimate.recommendation == "candidate"
        used += int(choose)
        outcome = item.both if choose else item.empty
        passed += int(outcome)
        rescued += int(outcome and not item.empty)
        harmed += int(not outcome and item.empty)
    return {
        "n": len(holdout),
        "unknown": unknown,
        "used": used,
        "passed": passed,
        "empty_passed": sum(t.empty for t in holdout),
        "both_passed": sum(t.both for t in holdout),
        "rescued": rescued,
        "harmed": harmed,
        "net": rescued - harmed,
    }
