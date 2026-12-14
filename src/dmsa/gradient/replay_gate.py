"""离线策略回放的多目标固定升级门禁.

门禁同时检查召回、排序质量、上下文开销与透明度: 召回不得退化, 排序质量不得下降,
没有收益的样本不允许变贵, 并且必须存在可重复的严格改善。透明度维度
(取代信息送达率 / provenance 正确性)按"全测或全不测"参与比较:
未测量时规则与旧版完全一致, 测量后要求逐例不回退, 其严格改善也计入晋升理由,
并允许样本为实测透明度收益支付额外 token(标记文本本身有成本)。
"""

from __future__ import annotations

import math

from dmsa.gradient.replay_models import (
    GATE_VERSION,
    TRANSPARENCY_FIELDS,
    CaseResult,
    ReplayReport,
)


def _valid_result(item: CaseResult, report: ReplayReport) -> bool:
    """拒绝格式错误及超预算的单例结果."""
    if not isinstance(item, CaseResult):
        return False
    if (
        not isinstance(item.retrieved_ids, tuple)
        or not isinstance(item.relevant_ids, tuple)
        or not item.relevant_ids
        or any(
            not isinstance(x, str) or not x
            for x in (item.case_id, item.slice, *item.retrieved_ids, *item.relevant_ids)
        )
    ):
        return False
    return (
        len(item.retrieved_ids) <= report.top_k
        and len(set(item.retrieved_ids)) == len(item.retrieved_ids)
        and len(set(item.relevant_ids)) == len(item.relevant_ids)
        and type(item.used_chars) is int
        and 0 <= item.used_chars <= report.max_chars
        and type(item.used_tokens) is int
        and 0 <= item.used_tokens <= report.max_tokens
        and all(
            x is None or (type(x) in (int, float) and math.isfinite(x) and 0.0 <= x <= 1.0)
            for x in (item.supersession_delivery, item.provenance_accuracy)
        )
    )


def gate(report: ReplayReport) -> bool:
    """拒绝无效或回归证据, 并要求至少一例在召回、排序或透明度上严格改善."""
    if not isinstance(report, ReplayReport):
        return False
    if (
        report.gate_version != GATE_VERSION
        or not isinstance(report.before, tuple)
        or not isinstance(report.after, tuple)
        or not report.before
        or len(report.before) != len(report.after)
    ):
        return False
    if (
        not report.corpus_hash
        or not report.cases_hash
        or not report.baseline_hash
        or not report.candidate_hash
        or any(
            type(x) is not int or x < 1 for x in (report.top_k, report.max_chars, report.max_tokens)
        )
    ):
        return False
    if any(not _valid_result(item, report) for item in (*report.before, *report.after)):
        return False
    # 透明度维度全测或全不测, 防止只挑有利样本测量后混入晋升理由。
    for field in TRANSPARENCY_FIELDS:
        flags = [getattr(x, field) is not None for x in (*report.before, *report.after)]
        if any(flags) and not all(flags):
            return False
    before = {x.case_id: x for x in report.before}
    after = {x.case_id: x for x in report.after}
    if before.keys() != after.keys():
        return False
    if len(before) != len(report.before) or any(not item.relevant_ids for item in report.before):
        return False
    improvement = False
    for key, old in before.items():
        new = after[key]
        if old.slice != new.slice or old.relevant_ids != new.relevant_ids:
            return False
        if not all(math.isfinite(x.recall) for x in (old, new)) or new.recall < old.recall:
            return False
        if not all(math.isfinite(x.ndcg) for x in (old, new)) or new.ndcg < old.ndcg:
            return False
        transparency_gain = False
        for field in TRANSPARENCY_FIELDS:
            old_value, new_value = getattr(old, field), getattr(new, field)
            if old_value is None:
                continue
            if new_value < old_value or not math.isfinite(new_value):
                return False
            transparency_gain |= new_value > old_value
        # 没有收益的样本不允许变贵, 避免用 token 换无关证据;
        # 但实测透明度收益允许为标记文本支付额外 token。
        if (
            new.recall <= old.recall
            and new.used_tokens > old.used_tokens
            and not transparency_gain
        ):
            return False
        improvement |= new.recall > old.recall or new.ndcg > old.ndcg or transparency_gain
    return improvement and report.mean_ndcg_after >= report.mean_ndcg_before
