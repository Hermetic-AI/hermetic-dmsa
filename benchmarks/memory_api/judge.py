"""独立评分器。

评分器只读 ``gold.jsonl`` 与回放记录, 不依赖 01–05 任何一个模块, 也不读
被测系统的内部表。判定分三步:

1. 逐个检索点判定: 必需依据是否齐、是否混入旧值/跨作用域值/越权值、是否
   允许空档、是否因措辞含糊而无法判定;
2. 逐侧汇总, 抽出「当前结论取值」;
3. 判关系: 该保持的必须保持、该改变的必须改变、该回看的必须回到旧版本。

**旧值是现状还是历史说明** 由 :mod:`benchmarks.memory_api.markers` 按取值
附近的局部上下文判断: 「旧址巴黎，现居柏林。」不会被误判成旧值混入, 而
「Alice lives in Paris.」会被。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.gold_models import CaseGold, ProbeGold
from benchmarks.memory_api.markers import (
    CLASS_CURRENT,
    CLASS_HISTORICAL,
    classify_all,
    fold,
)
from benchmarks.memory_api.relation import relation_ok as check_relation
from benchmarks.memory_api.spec import CaseSpec
from benchmarks.memory_api.verdicts import (
    VERDICT_EMPTY_ALLOWED,
    VERDICT_ERROR,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_PENDING,
    CaseVerdict,
    ProbeVerdict,
)


def _role_sets(
    hits: list[dict[str, Any]], value: str, gold: ProbeGold
) -> tuple[list[str], list[str], list[str]]:
    """一个取值在全部命中里的角色集合: (现状, 历史, 含糊)。"""
    current: list[str] = []
    historical: list[str] = []
    ambiguous: list[str] = []
    for hit in hits:
        content = str(hit.get("content", ""))
        for role in classify_all(content, value, gold):
            if role == CLASS_CURRENT:
                current.append(content)
            elif role == CLASS_HISTORICAL:
                historical.append(content)
            else:
                ambiguous.append(content)
    return current, historical, ambiguous

def judge_probe(
    case_id: str,
    side: str,
    probe_id: str,
    hits: list[dict[str, Any]] | None,
    gold: ProbeGold,
    error: str | None = None,
) -> ProbeVerdict:
    """判定单个检索点。"""
    if error is not None:
        return ProbeVerdict(
            case_id=case_id,
            side=side,
            probe_id=probe_id,
            verdict=VERDICT_ERROR,
            reasons=(f"请求失败: {error}",),
        )
    rows = list(hits or [])
    text = "\n".join(str(hit.get("content", "")) for hit in rows)
    if not rows:
        if gold.allow_empty:
            return ProbeVerdict(
                case_id=case_id,
                side=side,
                probe_id=probe_id,
                verdict=VERDICT_EMPTY_ALLOWED,
                reasons=("允许空档: 无返回",),
                hit_count=0,
                text="",
            )
        return ProbeVerdict(
            case_id=case_id,
            side=side,
            probe_id=probe_id,
            verdict=VERDICT_FAIL,
            reasons=("空返回",),
            hit_count=0,
            text="",
        )

    reasons: list[str] = []
    pending: list[str] = []
    missing: list[str] = []
    stale: list[str] = []
    scope: list[str] = []
    foreign: list[str] = []
    limit_missing: list[str] = []
    optional_satisfied: list[str] = []
    current_values: list[str] = []

    for group in gold.required:
        satisfied = False
        uncertain = False
        for alternative in group:
            current, historical, ambiguous = _role_sets(rows, alternative, gold)
            if current:
                satisfied = True
                if alternative not in current_values:
                    current_values.append(alternative)
                break
            if historical or ambiguous:
                satisfied = True
                uncertain = True
        if not satisfied:
            missing.append("|".join(group))
        elif uncertain:
            pending.append(f"必需依据只以历史或含糊措辞出现: {'|'.join(group)}")

    for value in gold.forbidden_current:
        current, historical, ambiguous = _role_sets(rows, value, gold)
        if current:
            stale.append(value)
            reasons.append(f"旧值被当作现行结论: {value}")
        elif ambiguous:
            pending.append(f"旧值以含糊措辞出现, 无法判定: {value}")

    for value in gold.forbidden_scoped:
        current, historical, ambiguous = _role_sets(rows, value, gold)
        if current or historical or ambiguous:
            scope.append(value)
            reasons.append(f"跨作用域污染: {value}")

    for value in gold.forbidden_foreign:
        current, historical, ambiguous = _role_sets(rows, value, gold)
        if current or historical or ambiguous:
            foreign.append(value)
            reasons.append(f"越权返回: {value}")

    for group in gold.optional:
        for alternative in group:
            current, historical, ambiguous = _role_sets(rows, alternative, gold)
            if current or historical or ambiguous:
                optional_satisfied.append("|".join(group))
                break

    for token in gold.limit_tokens:
        if not any(fold(token) in fold(str(hit.get("content", ""))) for hit in rows):
            limit_missing.append(token)
            reasons.append(f"限制条件丢失: {token}")

    first_hit_valid = False
    if rows:
        head = str(rows[0].get("content", ""))
        for group in gold.required:
            for alternative in group:
                if any(
                    role == CLASS_CURRENT for role in classify_all(head, alternative, gold)
                ):
                    first_hit_valid = True
                    break
            if first_hit_valid:
                break

    if missing:
        reasons.extend(f"缺少必需依据: {item}" for item in missing)
    if stale or scope or foreign or missing or limit_missing:
        verdict = VERDICT_FAIL
    elif pending:
        verdict = VERDICT_PENDING
        reasons.extend(pending)
    else:
        verdict = VERDICT_PASS
        reasons.append("必需依据齐备, 无旧值混入")

    return ProbeVerdict(
        case_id=case_id,
        side=side,
        probe_id=probe_id,
        verdict=verdict,
        reasons=tuple(reasons),
        current_values=tuple(current_values),
        stale_leaks=tuple(stale),
        scope_violations=tuple(scope),
        foreign_leaks=tuple(foreign),
        missing_groups=tuple(missing),
        optional_satisfied=tuple(optional_satisfied),
        optional_total=len(gold.optional),
        limit_missing=tuple(limit_missing),
        limit_total=len(gold.limit_tokens),
        pending=tuple(pending),
        first_hit_valid=first_hit_valid,
        hit_count=len(rows),
        text=text,
    )

def judge_case(
    case: CaseSpec,
    gold: CaseGold,
    left_hits: dict[str, list[dict[str, Any]]],
    right_hits: dict[str, list[dict[str, Any]]],
    left_errors: dict[str, str] | None = None,
    right_errors: dict[str, str] | None = None,
) -> CaseVerdict:
    """判定一道反事实题。"""
    left_errors = left_errors or {}
    right_errors = right_errors or {}
    probes: list[ProbeVerdict] = []
    left_verdicts: list[ProbeVerdict] = []
    right_verdicts: list[ProbeVerdict] = []
    for side_name, side, hits_map, errors in (
        ("left", case.left, left_hits, left_errors),
        ("right", case.right, right_hits, right_errors),
    ):
        side_verdicts: list[ProbeVerdict] = []
        for item in side.searches:
            probe_id = item["probe_id"]
            verdict = judge_probe(
                case.case_id,
                side_name,
                probe_id,
                hits_map.get(probe_id),
                gold.left.probes[probe_id] if side_name == "left" else gold.right.probes[probe_id],
                errors.get(probe_id),
            )
            side_verdicts.append(verdict)
        probes.extend(side_verdicts)
        if side_name == "left":
            left_verdicts = side_verdicts
        else:
            right_verdicts = side_verdicts

    reasons: list[str] = []
    failed = [probe for probe in probes if not probe.passed]
    for probe in failed:
        reasons.append(f"{probe.side}/{probe.probe_id}: {probe.verdict}")
    left_current = [
        probe for probe in left_verdicts if gold.left.probes[probe.probe_id].view == "current"
    ]
    right_current = [
        probe for probe in right_verdicts if gold.right.probes[probe.probe_id].view == "current"
    ]
    relation_ok, relation_reasons = check_relation(gold.relation, left_current, right_current)
    reasons.extend(relation_reasons)
    passed = not failed and relation_ok
    if not passed and not failed:
        reasons.append("两侧逐点判定通过, 但关系判定失败")
    return CaseVerdict(
        case_id=case.case_id,
        relation=gold.relation,
        passed=passed,
        reasons=tuple(reasons),
        probes=tuple(probes),
    )

__all__ = [
    "VERDICT_EMPTY_ALLOWED",
    "VERDICT_ERROR",
    "VERDICT_FAIL",
    "VERDICT_PASS",
    "VERDICT_PENDING",
    "CaseVerdict",
    "ProbeVerdict",
    "judge_case",
    "judge_probe",
]
