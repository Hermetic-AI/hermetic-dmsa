"""成对改判题（goal 提示词 P2-A; 研究议程选题四: 哪些变化应该让 Agent 改主意）.

在持续任务探针协议（:mod:`benchmarks.coding.continuous_task`）上扩展: 每道题是一对
「只改一件事」的事件序列 —— 原题与变体绑定, **两题都符合预期才算配对成功**。这样
一个永远输出相同答案的系统不能靠稳定性拿高分, 一个永远改口的产品也不能靠多变
拿高分。题库与预期行为在 :mod:`benchmarks.coding.mind_change_cases`。

规矩: 只置换无依赖、等权、并列的证据, 保留真实事件时间与因果先后 —— 构造时校验
「只改一件事」（:func:`single_change`）: 至多替换或增删一条写入 / 决定, 其余事件只
允许换顺序; 探针与标记必须逐字相同。涉及淘汰回看的那部分依赖 D2（默认未决）,
本模块**不评测**。

「决策」的代理口径: 探针读到的是记忆在那一刻返回的内容。预期行为因此写成「正确的
决定需要看到什么 / 不能再看到什么」—— 这是对 Agent 行为的代理, 不是直接观测。
全部确定性、不调模型; ``official_score`` 恒为 null。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.coding.continuous_task import APPEND, Decision, Probe, ProbeResult, WriteTurn
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory
from dmsa.memory.adapters.fact_supersede import fact_history, repromote, revoke

FACTS = ("write:", "decision:")


class MindChangeError(DMSAError):
    """成对改判题的构造违反「只改一件事」或运行口径不受支持."""


@dataclass(frozen=True)
class Mark:
    """一个版本标记: 记下此刻事实层的版本号, 供「按当时所知」回放使用."""

    name: str


@dataclass(frozen=True)
class Reading:
    """一次带版本界限的只读探针: ``mark`` 指明按哪个时点所知回放."""

    probe: Probe
    mark: str = "now"


PairEvent = WriteTurn | Decision | Probe | Mark | Reading
Factory = Callable[[str], CodingMemory]


def _describe(event: PairEvent) -> str:
    """事件的可比描述: 写入与决定按内容比较, 探针 / 标记 / 读按身份比较。"""
    if isinstance(event, WriteTurn):
        return f"write:{event.lines}"
    if isinstance(event, Decision):
        return f"decision:{event.action}:{event.subject}:{event.relation}:{event.position}"
    if isinstance(event, Probe):
        return f"probe:{event.probe_id}:{event.query}:{event.expect}:{event.valid_at}"
    if isinstance(event, Mark):
        return f"mark:{event.name}"
    return f"reading:{event.probe.probe_id}:{event.mark}"


def single_change(original: Sequence[PairEvent], variant: Sequence[PairEvent]) -> dict[str, Any]:
    """校验「只改一件事」: 至多替换或增删一条证据（写入 / 决定）, 或只换顺序。

    探针、标记与读必须在两题里逐字相同 —— 改了题面就不是「只改一件事」。
    """
    before, after = Counter(map(_describe, original)), Counter(map(_describe, variant))
    removed = list((before - after).elements())
    added = list((after - before).elements())
    moved = [name for name in removed + added if not name.startswith(FACTS)]
    evidence = [name for name in removed + added if name.startswith(FACTS)]
    reordered = (
        not removed
        and not added
        and list(map(_describe, original)) != list(map(_describe, variant))
    )
    ok = not moved and len(evidence) <= 2 and len(removed) <= 1 and len(added) <= 1
    return {
        "removed": len(removed),
        "added": len(added),
        "reordered": reordered,
        "evidence_changed": evidence,
        "ok": ok or (not removed and not added and reordered),
    }


@dataclass(frozen=True)
class Pair:
    """一对只改一件事的序列: 原题与变体."""

    pair_id: str
    kind: str
    label: str
    original: tuple[PairEvent, ...]
    variant: tuple[PairEvent, ...]

    def __post_init__(self) -> None:
        """构造即校验: 不满足「只改一件事」的题不允许存在。"""
        change = single_change(self.original, self.variant)
        if not change["ok"]:
            raise MindChangeError(f"{self.pair_id} changes more than one thing: {change}")


def _revision(mem: CodingMemory) -> int:
    """事实层此刻的版本号（最大已记录版本）。"""
    row = mem.store.db.execute(
        "SELECT COALESCE(MAX(revision), 0) FROM temporal_facts WHERE user_id=?", ("u",)
    ).fetchone()
    return int(row[0])


def _read(mem: CodingMemory, probe: Probe, revision: int | None) -> tuple[ProbeResult, str]:
    """只读探针: 按有效期日与版本界限查事实通道, 返回判定与读到的正文。"""
    before = mem.corpus_state(["u"]).fingerprint
    hits = mem.views.resolve(probe.query, "u", "", 5, (), probe.valid_at, revision) or []
    text = "\n".join(hit.content for hit in hits)
    assert before == mem.corpus_state(["u"]).fingerprint, "probe must not write back"
    answered = bool(hits)
    correct = probe.expect.casefold() in text.casefold() if answered else False
    stale = answered and not correct and any(s.casefold() in text.casefold() for s in probe.stale)
    return ProbeResult(probe.probe_id, probe.phase, answered, correct, stale), text


def _decide(mem: CodingMemory, decision: Decision) -> None:
    """按 (主语, 关系) 键与位置解析目标事实并执行显式决定。"""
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


def run_sequence(
    sequence: Sequence[PairEvent], factory: Factory, label: str, *, mode: str = APPEND
) -> dict[str, Any]:
    """执行一条成对序列: 普通探针按当前状态读, 带标记的读按当时版本回放。

    只支持持续追加（``append``）口径 —— 成对改判问的是「新证据到来后怎么改」。
    """
    if mode != APPEND:
        raise MindChangeError(f"mind-change pairs only support the append mode, got {mode}")
    mem = factory(label)
    marks: dict[str, int] = {}
    probes: dict[str, dict[str, Any]] = {}
    readings: dict[str, dict[str, Any]] = {}
    try:
        for event in sequence:
            if isinstance(event, Mark):
                marks[event.name] = _revision(mem)
            elif isinstance(event, WriteTurn):
                mem.add(event.request_id, "u", "s", event.messages())
            elif isinstance(event, Decision):
                _decide(mem, event)
            elif isinstance(event, Reading):
                result, text = _read(mem, event.probe, marks[event.mark])
                readings[f"{event.probe.probe_id}@{event.mark}"] = {
                    **result.to_dict(),
                    "text": text,
                }
            elif isinstance(event, Probe):
                result, text = _read(mem, event, None)
                probes[event.probe_id] = {**result.to_dict(), "text": text}
    finally:
        mem.close()
    return {"probes": probes, "readings": readings, "marks": marks}
