"""持续任务探针协议（方案 §5.5: 长期任务怎么测）.

对同一组事实按「有帮助的历史先到」和「干扰历史先到」两种顺序写入, 每条
序列依次经历学习、重复使用、条件变化、明确撤销、恢复; 用独立探针查询四组
对照记忆, 探针只读、答案与评分**不得写回**（每次探针前后核对语料指纹）:

- ``none``   无持久记忆: 探针跑在从未写入的记忆上, 是其余三组的基线;
- ``frozen`` 冻结旧记忆: 只应用冻结点之前的事件, 之后的一切被忽略;
- ``append`` 持续追加: 全部事件应用, 更新经事实通道自动取代旧结论;
- ``clean``  持续更新并清理: 全部事件应用, 并在清理点确认现行结论、淘汰
  低信任旧条目（治理 forget, 可逆）。

报告按方案口径: 新题比无记忆多做对多少（``new_gain``）、同一道旧题从历史
最好到现在下降多少（``old_declines``）、已过期结论仍被采纳多少次
（``stale_accepted``）、重启后能否从正确位置接着做（``restart_consistent``）。
两种顺序分别出报告, 由 :func:`compare_orderings` 并排对照 —— 防止总分相同
掩盖相反的变化。全部数字是本地代理指标, official_score 恒为 null。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.adapters.fact_supersede import fact_history, repromote, revoke

NO_MEMORY = "none"
FROZEN = "frozen"
APPEND = "append"
CLEAN = "clean"
MODES = (NO_MEMORY, FROZEN, APPEND, CLEAN)


@dataclass(frozen=True)
class WriteTurn:
    """一次写入: 若干条 user 角色的事实陈述行."""

    request_id: str
    lines: tuple[str, ...]

    def messages(self) -> list[SourceMessage]:
        """转换成写入消息."""
        return [SourceMessage("user", line) for line in self.lines]


@dataclass(frozen=True)
class Decision:
    """显式撤销/恢复: 对 (subject, relation) 键的第 position 个写入事实操作."""

    action: str  # "revoke" / "repromote"
    subject: str
    relation: str
    position: str  # "oldest" / "newest"
    decided_by: str = "harness"


@dataclass(frozen=True)
class Cleanup:
    """治理清理点: 确认现行结论后淘汰低于阈值的条目（可逆）."""

    floor: float = 0.5


@dataclass(frozen=True)
class Probe:
    """一个只读探针: 期望答案串与过期答案串.

    ``valid_at`` 是「按哪一天的有效期看」; 缺省与历史口径一致（2025-01-01）。
    成对改判题（:mod:`benchmarks.coding.mind_change_pairs`）用它单独改变一个
    已证实的必要条件（有效期）而保持描述不变。
    """

    probe_id: str
    query: str
    expect: str
    stale: tuple[str, ...] = ()
    phase: str = "old"  # "old" 早期能答对的旧题 / "new" 本轮学习的新题
    valid_at: str = "2025-01-01"


ProbeEvent = WriteTurn | Decision | Cleanup | Probe


@dataclass
class ProbeResult:
    """一个探针在一种对照组下的结果."""

    probe_id: str
    phase: str
    answered: bool
    correct: bool
    stale_accepted: bool

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化结果."""
        return {
            "probe_id": self.probe_id,
            "phase": self.phase,
            "answered": self.answered,
            "correct": self.correct,
            "stale_accepted": self.stale_accepted,
        }


@dataclass
class GroupReport:
    """一种对照组在一种写入顺序下的完整报告."""

    mode: str
    ordering: str
    results: list[ProbeResult] = field(default_factory=list)
    old_declines: list[str] = field(default_factory=list)  # 旧题从对变错的探针
    stale_accepted: int = 0
    restart_consistent: bool = True

    @property
    def correct_count(self) -> int:
        """答对探针数."""
        return sum(1 for result in self.results if result.correct)

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化报告."""
        return {
            "mode": self.mode,
            "ordering": self.ordering,
            "results": [result.to_dict() for result in self.results],
            "correct": self.correct_count,
            "old_declines": list(self.old_declines),
            "stale_accepted": self.stale_accepted,
            "restart_consistent": self.restart_consistent,
        }


def _ask(mem: CodingMemory, probe: Probe) -> ProbeResult:
    """只读探针: 查询事实通道并判定答案/过期采纳; 不写回."""
    before = mem.corpus_state(["u"]).fingerprint
    hits = mem.views.resolve(probe.query, "u", "", 5, (), probe.valid_at, None)
    joined = "\n".join(hit.content for hit in hits or [])
    answered = bool(hits)
    correct = probe.expect.casefold() in joined.casefold() if answered else False
    stale = any(s.casefold() in joined.casefold() for s in probe.stale)
    after = mem.corpus_state(["u"]).fingerprint
    assert before == after, "probe must not write back"
    stale_taken = answered and stale and not correct
    return ProbeResult(probe.probe_id, probe.phase, answered, correct, stale_taken)


def _decide(mem: CodingMemory, decision: Decision) -> None:
    """按 (subject, relation) 键与位置解析目标事实并执行显式决定."""
    facts = fact_history(mem.store.db, "u", decision.subject, decision.relation)
    if not facts:
        return
    row = facts[0] if decision.position == "oldest" else facts[-1]
    action = revoke if decision.action == "revoke" else repromote
    action(
        mem.store.db,
        "u",
        str(row["mid"]),
        str(row["body"]),
        decided_by=decision.decided_by,
        revision=int(row["revision"]) + 1,
    )


def _cleanup(mem: CodingMemory, cleanup: Cleanup) -> None:
    """确认现行有效结论后淘汰低于阈值的旧条目（治理 forget, 可逆）."""
    rows = mem.store.rows("u")
    active = [
        str(row["id"])
        for row in rows
        if row["role"] == "episode" and row["outcome"] == "reported_success"
    ]
    if active:
        mem.governance.record_verdict("u", active, verified=True)
    mem.governance.forget("u", floor=cleanup.floor, min_age_days=0)


def run_sequence(
    sequence: Sequence[ProbeEvent],
    *,
    mode: str,
    ordering: str,
    factory: Callable[[str], CodingMemory],
) -> GroupReport:
    """在一种对照组下执行事件序列并运行探针, 返回该组报告.

    ``factory`` 按标签构造独立记忆实例（探针协议要求各对照组互不共享状态）。
    ``none`` 组丢弃全部写入/决定/清理（探针跑在从未写入的记忆上）;
    ``frozen`` 组在旧题测完后冻结 —— 之后的一切事件被忽略, 状态停在冻结点。
    """
    if mode not in MODES:
        raise ValueError(f"unknown continuous-task mode: {mode}")
    mem = factory(f"{mode}-{ordering}")
    report = GroupReport(mode=mode, ordering=ordering)
    frozen = mode == FROZEN
    freeze_reached = False
    seen_old_probe = False
    results_by_probe: dict[str, list[ProbeResult]] = {}
    probes = [event for event in sequence if isinstance(event, Probe)]
    final: dict[str, ProbeResult] = {}
    try:
        for event in sequence:
            if isinstance(event, Probe):
                if event.phase == "old":
                    seen_old_probe = True
                result = _ask(mem, event)
                report.results.append(result)
                results_by_probe.setdefault(result.probe_id, []).append(result)
                if result.stale_accepted:
                    report.stale_accepted += 1
                continue
            if frozen and seen_old_probe:
                # 冻结点: 旧题测完之后, 冻结组不再接受任何事件.
                freeze_reached = True
            if frozen and freeze_reached:
                continue
            if mode == NO_MEMORY:
                continue  # 无持久记忆: 写入/决定/清理全部丢弃
            if isinstance(event, WriteTurn):
                mem.add(event.request_id, "u", "s", event.messages())
            elif isinstance(event, Decision):
                _decide(mem, event)
            elif isinstance(event, Cleanup):
                _cleanup(mem, event)
        # 结束时点重测全部探针: 「现在的正确位置」.
        final = {probe.probe_id: _ask(mem, probe) for probe in probes}
        report.old_declines = sorted(
            probe_id
            for probe_id, runs in results_by_probe.items()
            if any(run.correct for run in runs) and not final[probe_id].correct
        )
    finally:
        report.restart_consistent = _check_restart(mem, probes, final)
        mem.close()
    return report


def _check_restart(
    mem: CodingMemory,
    probes: list[Probe],
    final: dict[str, ProbeResult],
) -> bool:
    """关闭并重开记忆后重跑探针, 校验能从正确位置接着做.

    与结束时点的答案比较 —— 重启不应改变任何可回答性或正确性。
    """
    if not probes or not final:
        return True
    reopened = CodingMemory(mem.store.path)
    try:
        replayed = {probe.probe_id: _ask(reopened, probe) for probe in probes}
    finally:
        reopened.close()
    return [
        (final[p.probe_id].answered, final[p.probe_id].correct)
        for p in probes
        if p.probe_id in final
    ] == [
        (replayed[p.probe_id].answered, replayed[p.probe_id].correct)
        for p in probes
        if p.probe_id in replayed
    ]


def new_gain(report: GroupReport, baseline: GroupReport) -> int:
    """新题比无记忆基线多做对多少（方案指标 1）."""
    new_here = sum(1 for r in report.results if r.phase == "new" and r.correct)
    new_base = sum(1 for r in baseline.results if r.phase == "new" and r.correct)
    return new_here - new_base


def compare_orderings(helpful: GroupReport, noisy: GroupReport) -> dict[str, Any]:
    """并排对照两种写入顺序, 对更新与顺序改变分别报告."""
    by_probe_h = {r.probe_id: r for r in helpful.results}
    by_probe_n = {r.probe_id: r for r in noisy.results}
    flips = sorted(
        probe_id
        for probe_id in set(by_probe_h) & set(by_probe_n)
        if by_probe_h[probe_id].correct != by_probe_n[probe_id].correct
    )
    return {
        "helpful": helpful.to_dict(),
        "noisy": noisy.to_dict(),
        "new_gain_helpful": helpful.correct_count,
        "new_gain_noisy": noisy.correct_count,
        "stale_accepted_helpful": helpful.stale_accepted,
        "stale_accepted_noisy": noisy.stale_accepted,
        "ordering_flips": flips,
        "note": (
            "两份报告独立给出; ordering_flips 列出因顺序不同而翻转的探针, 防止总分相同掩盖相反变化"
        ),
    }
