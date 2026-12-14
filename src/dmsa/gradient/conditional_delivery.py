"""条件化证据交付的规则版（方案 §4.2, 可关闭、默认不接入检索主路径）.

四个确定性规则, 把「这次要不要用、怎么用」从无脑投喂变成显式交付计划:

1. **最小证据**: 同源重复只保留一个代表（内容摘要去重）; 被否定的证据整体
   抑制, 不再重复塞给模型; 最小集按「有效结论 → 排除性检查 → 条件来源」
   截断, 优先保留可核查的函数与断言;
2. **缺条件标记**: 带条件的经验卡在任务上下文缺少对应条件取值或取值相反时,
   转入 ``conditional_unknown`` 并列出缺失键 —— 标记未知、暂缓推荐补丁,
   而不是当作无条件下结论投喂;
3. **卡住再补读**: 只在重复失败、新旧结论冲突、缺关键前提时产出
   :class:`RecheckRequest` 建议（读当前实现 / 跑相关检查）; 只记录建议,
   不自动取数;
4. **按证据分配功劳**: :class:`ContributionLedger` 把「检索到 → 进入提示 →
   检查被执行 → 最终通过」分阶段记账。只有替换实验能估计一条记忆在当前
   上下文的增量价值; 单次任务失败只能产生待查线索, 不直接推翻事实.

分层: 本模块只消费交付视图与调用方提供的任务上下文, 不触库 —— 存储与
过滤仍由 memory 层负责（mcp_server → gradient → memory 方向不变）。
比赛与对外默认策略继续冻结; 在线使用先只记录建议, 验证后再小范围启用。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

# 规则版本号: 交付计划与功劳台账落盘时携带, 供离线评测决定哪些规则值得保留.
CONDITIONAL_DELIVERY_VERSION = "conditional-rule-v0"

# 最小证据集上限: 旧结论 + 排除性检查 + 条件来源.
MINIMAL_SET_LIMIT = 3
# 触发「重复失败补读」建议的最低重复失败次数.
RECHECK_FAILURE_THRESHOLD = 2

_NODEID_RE = re.compile(r"[\w./-]+\.py::[\w.\[\]-]+(?:::[\w.\[\]-]+)*")
_OUTCOME_RE = re.compile(r"\boutcome=([\w]+)\]")
_WHITESPACE_RE = re.compile(r"\s+")

STAGES = ("retrieved", "delivered", "check_executed", "passed")
STAGE_RANK = {stage: rank for rank, stage in enumerate(STAGES)}


@dataclass(frozen=True)
class EvidenceUnit:
    """一条候选证据的交付视图.

    ``conditions`` 是显式条件集合（如 ``(("cache_key", "tenant"),)``）;
    ``discriminating_check`` 是能排除错误解释的检查节点（``path.py::node``）;
    ``refuted`` 表示证据已被否定（失效/争议/反例）; ``stale`` 表示其锚点相对
    当前代码已过期。
    """

    source_id: str
    content: str
    outcome: str = "unknown"
    conditions: tuple[tuple[str, str], ...] = ()
    discriminating_check: str | None = None
    refuted: bool = False
    stale: bool = False

    @property
    def digest(self) -> str:
        """规范化正文的内容摘要; 相同摘要视为同源重复."""
        return hashlib.sha256(
            _WHITESPACE_RE.sub(" ", self.content).strip().encode("utf8")
        ).hexdigest()

    @classmethod
    def from_hit(cls, hit: Any, **overrides: Any) -> EvidenceUnit:
        """从检索命中构造交付视图: 正文取去除来源头后的部分.

        结果行（``outcome=...``）与检查节点从内容里解析; 其余字段可覆盖.
        """
        content = str(hit.content)
        outcome_match = _OUTCOME_RE.search(content)
        outcome = outcome_match.group(1) if outcome_match else "unknown"
        node = _NODEID_RE.search(content)
        defaults: dict[str, Any] = {
            "source_id": str(hit.id),
            "content": content,
            "outcome": outcome,
            "discriminating_check": node.group(0) if node else None,
        }
        defaults.update(overrides)
        return cls(**defaults)


@dataclass(frozen=True)
class RecheckRequest:
    """一条补读建议: 只记录, 不自动取数."""

    reason: str
    target: str
    note: str = ""

    def to_dict(self) -> dict[str, str]:
        """返回可序列化的建议."""
        return {"reason": self.reason, "target": self.target, "note": self.note}


@dataclass(frozen=True)
class DeliveryPlan:
    """一次条件化交付的完整计划."""

    minimal: tuple[EvidenceUnit, ...]
    conditional_unknown: tuple[EvidenceUnit, ...]
    missing_conditions: tuple[str, ...]
    recheck_requests: tuple[RecheckRequest, ...]
    suppressed_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的交付计划."""
        return {
            "version": CONDITIONAL_DELIVERY_VERSION,
            "minimal": [unit.source_id for unit in self.minimal],
            "conditional_unknown": [unit.source_id for unit in self.conditional_unknown],
            "missing_conditions": list(self.missing_conditions),
            "recheck_requests": [request.to_dict() for request in self.recheck_requests],
            "suppressed_ids": list(self.suppressed_ids),
        }


def _condition_conflicts(
    unit_conditions: tuple[tuple[str, str], ...], task_conditions: dict[str, str]
) -> list[str]:
    """返回与任务上下文缺失或相反的条件键."""
    conflicts: list[str] = []
    for key, value in unit_conditions:
        if key not in task_conditions or task_conditions[key] != value:
            conflicts.append(key)
    return conflicts


def _dedup_by_digest(units: list[EvidenceUnit]) -> list[EvidenceUnit]:
    """桶内按规范化正文摘要去重, 只保留第一个代表."""
    seen: set[str] = set()
    out: list[EvidenceUnit] = []
    for unit in units:
        if unit.digest in seen:
            continue
        seen.add(unit.digest)
        out.append(unit)
    return out


def plan_delivery(
    units: Sequence[EvidenceUnit],
    *,
    task_conditions: Iterable[tuple[str, str]] = (),
    repeat_failures: int = 0,
    conflict_detected: bool = False,
) -> DeliveryPlan:
    """按四条规则把候选证据变成交付计划.

    ``task_conditions`` 是当前任务的已知条件（如 ``(("cache_key", "user"),)``）;
    ``repeat_failures`` 是同一任务的重复失败次数; ``conflict_detected`` 表示
    当前代码与旧结论冲突。

    顺序无关: 先按条件对齐分桶（对齐 / 条件未知）, 再在**桶内**按内容摘要去重。
    去重不跨桶 —— 同一修法、条件各不相同的卡不会互相顶掉, 否则交付结果会
    依赖输入顺序（三张同文异条件的平台卡换序, 正确平台的卡只在部分排列中
    入选最小集）。
    """
    task = dict(task_conditions)
    suppressed: list[str] = []
    candidates: list[EvidenceUnit] = []
    for unit in units:
        if unit.refuted:
            # 证据已被否定, 不再重复塞给模型.
            suppressed.append(unit.source_id)
            continue
        candidates.append(unit)

    conditional_unknown: list[EvidenceUnit] = []
    missing: set[str] = set()
    aligned: list[EvidenceUnit] = []
    for unit in candidates:
        conflicts = _condition_conflicts(unit.conditions, task)
        if unit.conditions and conflicts:
            # 缺条件或条件相反: 标记未知, 暂缓推荐.
            conditional_unknown.append(unit)
            missing.update(conflicts)
        else:
            aligned.append(unit)

    aligned = _dedup_by_digest(aligned)
    conditional_unknown = _dedup_by_digest(conditional_unknown)

    def priority(unit: EvidenceUnit) -> tuple[int, int]:
        return (0 if unit.outcome == "reported_success" else 1, 1 if unit.stale else 0)

    ordered = sorted(aligned, key=priority)
    minimal = tuple(ordered[:MINIMAL_SET_LIMIT])

    requests: list[RecheckRequest] = []
    if repeat_failures >= RECHECK_FAILURE_THRESHOLD:
        target = (minimal[0].discriminating_check if minimal else "") or "current implementation"
        requests.append(
            RecheckRequest("repeat_failure", target, "重复失败: 补跑相关检查或重读当前实现")
        )
    if conflict_detected:
        requests.append(
            RecheckRequest(
                "conflict", "current source", "新旧结论冲突: 重读当前实现后再决定是否复用"
            )
        )
    for unit in conditional_unknown[:1]:
        keys = ",".join(key for key, _value in unit.conditions)
        requests.append(
            RecheckRequest(
                "missing_precondition",
                keys or "conditions",
                f"经验卡带条件 {keys}, 当前任务缺少对应取值, 先确认再复用",
            )
        )
    return DeliveryPlan(
        minimal=minimal,
        conditional_unknown=tuple(conditional_unknown),
        missing_conditions=tuple(sorted(missing)),
        recheck_requests=tuple(requests),
        suppressed_ids=tuple(dict.fromkeys(suppressed)),
    )


class ContributionLedger:
    """按「检索到 → 进入提示 → 检查被执行 → 最终通过」分阶段的功劳台账.

    台账记录每个来源**最远到达**的阶段: 重复或倒退的阶段登记被忽略,
    更晚的阶段正常推进。台账只记录发生了什么, 不估计因果贡献 —— 只有
    替换实验（同上下文换入换出单条记忆）能估计增量价值; 单次任务失败
    产生待查线索, 不直接推翻事实。
    """

    def __init__(self) -> None:
        """初始化空台账."""
        self._stages: dict[str, str] = {}

    def record(self, source_id: str, stage: str) -> None:
        """登记一个来源到达的阶段; 只向更晚的阶段推进."""
        if stage not in STAGE_RANK:
            raise ValueError(f"unknown contribution stage: {stage}")
        current = self._stages.get(source_id)
        if current is not None and STAGE_RANK[stage] <= STAGE_RANK[current]:
            return  # 幂等: 重复或倒退的阶段登记忽略
        self._stages[source_id] = stage

    def snapshot(self) -> dict[str, Any]:
        """返回台账快照: 每来源的最远阶段与按阶段计数."""
        per_stage: dict[str, int] = dict.fromkeys(STAGES, 0)
        for stage in self._stages.values():
            per_stage[stage] += 1
        return {
            "version": CONDITIONAL_DELIVERY_VERSION,
            "stages": dict(sorted(self._stages.items())),
            "per_stage": per_stage,
        }
