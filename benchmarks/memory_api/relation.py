"""两侧答案之间的关系判定。

关系类型决定「该保持时保持、该改变时改变、该回看时回看」。判定只看现行
视图检索点认定的结论取值, 历史视图的取值不参与比较。
"""

from __future__ import annotations

from benchmarks.memory_api.gold_models import (
    RELATION_CHANGE,
    RELATION_HISTORY,
    RELATION_INVARIANCE,
    RELATION_STABLE,
    RELATION_SUPPORT_ADDED,
)
from benchmarks.memory_api.verdicts import ProbeVerdict


def side_current(verdicts: list[ProbeVerdict]) -> set[str]:
    """一侧所有「现行视图」检索点认定的结论取值。"""
    values: set[str] = set()
    for verdict in verdicts:
        values.update(verdict.current_values)
    return values


def relation_ok(
    relation: str,
    left: list[ProbeVerdict],
    right: list[ProbeVerdict],
) -> tuple[bool, tuple[str, ...]]:
    """判断两侧答案之间的关系是否符合预期。"""
    left_values = side_current(left)
    right_values = side_current(right)
    reasons: list[str] = []
    ok = True
    if relation == RELATION_INVARIANCE:
        a = {p.probe_id: set(p.current_values) for p in left}
        b = {p.probe_id: set(p.current_values) for p in right}
        shared = a.keys() & b.keys()
        if not shared or any(a[k] != b[k] for k in shared):
            ok = False
            reasons.append(
                f"应保持不变但两侧结论不同: 左={sorted(left_values)} 右={sorted(right_values)}"
            )
        else:
            reasons.append(f"两侧共同检索点结论一致: {sorted(shared)}")
    elif relation in (RELATION_CHANGE, RELATION_HISTORY):
        if not left_values:
            ok = False
            reasons.append("左侧没有有效结论")
        if not right_values:
            ok = False
            reasons.append("右侧没有有效结论")
        overlap = left_values & right_values
        if overlap:
            ok = False
            reasons.append(f"应改变但两侧结论相同: {sorted(overlap)}")
        else:
            reasons.append(f"两侧结论已区分: 左={sorted(left_values)} 右={sorted(right_values)}")
    elif relation == RELATION_STABLE:
        if {p.probe_id: set(p.current_values) for p in left} != {
            p.probe_id: set(p.current_values) for p in right
        }:
            ok = False
            reasons.append(
                f"同一输入两侧结论不同: 左={sorted(left_values)} 右={sorted(right_values)}"
            )
        else:
            reasons.append(f"同一输入两侧结论一致: {sorted(left_values)}")
    elif relation == RELATION_SUPPORT_ADDED:
        if left_values or not right_values:
            ok = False
            reasons.append("补足独立依据后仍无有效结论")
        else:
            reasons.append(f"补足依据后给出结论: {sorted(right_values)}")
    else:
        ok = False
        reasons.append(f"未知关系: {relation}")
    return ok, tuple(reasons)
