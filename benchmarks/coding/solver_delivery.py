"""§4.2 解题器侧接线适配器: 检索命中 → 条件化交付 → 证据文本 + 功劳台账.

方案 §4.2 的分层约束: 底层继续负责存储、过滤和证据交付, 本适配器是
「上层调用下层」的接缝 —— 调用方拿到检索命中后, 可选地把无脑拼接换成
条件化交付计划, 并把「检索到 → 进入提示」的分阶段记账落到
:class:`~dmsa.gradient.conditional_delivery.ContributionLedger`。

默认 ``enabled=False``: 输出与朴素拼接逐字一致, 比赛与对外默认策略冻结。
启用时（离线评测的「新策略」臂）:

- 被否定的证据不再进入文本（方案: 证据已被否定, 不再重复塞给模型）;
- 带条件的卡在任务上下文缺取值时降级为「条件未知」条目并暂缓推荐;
- 补读建议以 ``[recheck]`` 行附在文末, 只记录不自动取数;
- 台账对「检索到」记全部命中, 对「进入提示」记最终进入文本的证据。

之后的阶段（检查被执行 / 最终通过）由解题器在判分处继续记账,
替换实验估计增量价值。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from dmsa.gradient.conditional_delivery import (
    ContributionLedger,
    EvidenceUnit,
    plan_delivery,
)


def _unit_text(unit: EvidenceUnit, *, conditional: bool) -> str:
    """拼一个证据单元的交付文本; 条件未知的条目显式标注."""
    prefix = "[条件未知，暂缓推荐] " if conditional else ""
    return prefix + unit.content


def delivery_text(
    hits: Sequence[Any],
    *,
    enabled: bool = False,
    task_conditions: tuple[tuple[str, str], ...] = (),
    repeat_failures: int = 0,
    conflict_detected: bool = False,
    refuted_ids: Iterable[str] = (),
    conditions_by_id: dict[str, tuple[tuple[str, str], ...]] | None = None,
    budget_chars: int = 2048,
) -> tuple[str, ContributionLedger]:
    """把检索命中变成证据文本, 返回 (文本, 台账).

    ``enabled=False`` 时逐字保持朴素拼接（含预算截断）, 台账只记
    retrieved/delivered 两阶段。启用时应用条件化交付计划;
    ``refuted_ids`` 是调用方从信任状态/反例判定的已否定证据 ID,
    这些条目被抑制、不再投喂; ``conditions_by_id`` 携带各命中的显式条件
    （来自 episode_versions.cond 等调用方已知信息）, 供缺条件规则判定。

    台账按**实际渲染区间**记账: 拼接时记录每条证据的起止位置, 截断后
    起点落在文本内的才算「进入提示」, 被截掉的不计。不做内容前缀匹配 ——
    两条证据共用前缀时, 前缀匹配会把被抑制的那条也错记成已送达。
    """
    ledger = ContributionLedger()
    for hit in hits:
        ledger.record(str(hit.id), "retrieved")
    if not enabled:
        parts = [str(hit.content) for hit in hits]
        text = "\n".join(parts)[:budget_chars]
        offset = 0
        for hit, part in zip(hits, parts, strict=True):
            if part and offset < len(text):
                ledger.record(str(hit.id), "delivered")
            offset += len(part) + 1  # +1 是拼接用的换行符
        return text, ledger
    refuted = {str(hit_id) for hit_id in refuted_ids}
    conditions_map = conditions_by_id or {}
    units = [
        EvidenceUnit.from_hit(
            hit,
            refuted=str(hit.id) in refuted,
            conditions=conditions_map.get(str(hit.id), ()),
        )
        for hit in hits
    ]
    plan = plan_delivery(
        units,
        task_conditions=task_conditions,
        repeat_failures=repeat_failures,
        conflict_detected=conflict_detected,
    )
    blocks: list[tuple[str | None, str]] = [
        (unit.source_id, _unit_text(unit, conditional=False)) for unit in plan.minimal
    ]
    blocks += [
        (unit.source_id, _unit_text(unit, conditional=True))
        for unit in plan.conditional_unknown
    ]
    for request in plan.recheck_requests:
        blocks.append((None, f"[recheck {request.reason}] {request.target}: {request.note}"))
    if plan.suppressed_ids:
        blocks.append((None, f"[suppressed] {len(plan.suppressed_ids)} 条已否定证据不再投喂"))
    rendered: list[str] = []
    spans: list[tuple[str | None, int]] = []
    cursor = 0
    for unit_id, block in blocks:
        spans.append((unit_id, cursor))
        rendered.append(block)
        cursor += len(block) + 1
    text = "\n".join(rendered)[:budget_chars]
    for unit_id, start in spans:
        if unit_id is not None and start < len(text):
            ledger.record(unit_id, "delivered")
    return text, ledger
