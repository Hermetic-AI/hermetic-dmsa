"""V2 独立裁判，只读取标注和对外响应。"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from benchmarks.memory_api.gold_models import CaseGold, ProbeGold
from benchmarks.memory_api.markers import (
    CLASS_CURRENT,
    CLASS_HISTORICAL,
    classify_occurrence,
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

_HEADER = re.compile(
    r"^\s*\[(?:source=[\w.:-]+|(?:request|message)=[^\s\[\]]+"
    r"(?: (?:session|message|chars|role|outcome|request|source)=[^\s\[\]]+)*)\]"
    r"(?:\[(?:path|symbol)=[^\]\n]*\])*[ \t]*"
)


def _body(content: str) -> str:
    """仅移除已知前缀，正文中的标签与方括号保留。"""
    if match := _HEADER.match(content):
        content = content[match.end() :]
    return content.strip()


def _roles(content: str, value: str, gold: ProbeGold, probe: str) -> set[str]:
    """按完整值、预先指定的单位和所在分句识别证据。"""
    text = fold(content)
    pattern = re.escape(fold(value))
    if re.match(r"[a-z]", fold(value)):
        pattern = r"(?<![a-z0-9])" + pattern
    if re.fullmatch(r"(mon|tues|wednes|thurs|fri|satur|sun)day", fold(value)):
        pattern += "s?"
    if re.search(r"[a-z]$", fold(value)):
        pattern += r"(?![a-z0-9])"
    if value[0].isdigit():
        pattern = r"(?<![a-z0-9])(?<!\d[.,])" + pattern + r"(?!\d|[.,]\d)"
        if value.isdecimal():
            if probe == "p_appt" or (probe != "p_limit" and 1 <= int(value) <= 31):
                day = int(value)
                suffix = (
                    "th"
                    if 10 <= day % 100 <= 20
                    else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
                )
                pattern += rf"\s*(?:日|号|{suffix}\b)"
            elif probe == "p_limit":
                pattern += r"\s*(?:元|yuan\b|cny\b)"
            else:
                pattern += r"(?![a-z]|\s*(?:日|天))"
                if probe in {"p_passport", "p_wifi", "p_account"}:
                    pattern += r"(?!\s*(?:元|yuan\b))"
    roles = set()
    for match in re.finditer(pattern, text):
        before = re.split(r"[。；;，,\n.!?]", text[: match.start()])[-1]
        after = re.split(r"[。；;，,\n.!?]", text[match.end() :])[0]
        if probe == "p_appt" and (
            re.search(r"(?<!\d)(?!0?3月)\d+月\s*$", before)
            or re.search(
                r"(?:january|february|april|may|june|july|august|september|october|november|december)\s+$",
                before,
            )
            or re.match(r"\s+of\s+(?!march\b)[a-z]+", after)
        ):
            continue
        if probe == "p_end" and re.search(r"\bfrom\s*$|从\s*$", before):
            continue
        role = classify_occurrence(before, len(before), gold)
        if (
            re.match(r"\[(?:仅历史|history only|historical only)\]\s*$", text[: match.start()])
            or re.search(r"仅历史|已作废|已失效|已过期|superseded", before)
            or re.match(
                r"[\s）)\]，,]*(?:已作废|作废|已失效|已过期|已取消|仅历史|is obsolete)",
                text[match.end() :],
            )
        ):
            role = CLASS_HISTORICAL
        elif (
            text[: match.start()].strip() in {"[有争议]", "[disputed]"}
            or "有争议" in before
            or after.startswith("有争议")
        ):
            role = "ambiguous"
        roles.add(role)
    return roles


def judge_probe(
    case_id: str,
    side: str,
    probe_id: str,
    hits: list[dict[str, Any]] | None,
    gold: ProbeGold,
    error: str | None = None,
) -> ProbeVerdict:
    """判定单个检索点。"""
    rows = [_body(str(h.get("content", ""))) for h in hits or []]
    text = "\n".join(rows)
    base = ProbeVerdict(
        case_id,
        side,
        probe_id,
        VERDICT_FAIL,
        required_total=len(gold.required),
        view=gold.view,
        allow_empty=gold.allow_empty,
        optional_total=len(gold.optional),
        limit_total=len(gold.limit_tokens),
        limit_missing=gold.limit_tokens,
        missing_groups=tuple("|".join(g) for g in gold.required),
    )
    if error is not None:
        return replace(base, verdict=VERDICT_ERROR, reasons=(f"请求失败: {error}",))
    if hits is None:
        return replace(base, verdict="missing", reasons=("未执行或记录不可核实",))
    if not rows:
        if gold.allow_empty and not gold.required and not gold.limit_tokens:
            return replace(base, verdict=VERDICT_EMPTY_ALLOWED, reasons=("允许空档: 无返回",))
        return replace(base, reasons=("空返回",))

    def roles(value: str) -> set[str]:
        return {r for row in rows for r in _roles(row, value, gold, probe_id)}

    reasons: list[str] = []
    pending: list[str] = []
    missing: list[str] = []
    stale: list[str] = []
    scope: list[str] = []
    foreign: list[str] = []
    limit_missing: list[str] = []
    optional_satisfied: list[str] = []
    current_values: list[str] = []

    if not gold.required:
        reasons.append("无答案题仅允许空数组")
    uncertain = set()
    for group in gold.required:
        found = {r for alt in group for r in roles(alt)}
        if CLASS_CURRENT in found or (gold.view == "historical" and CLASS_HISTORICAL in found):
            current_values.append(fold(group[0]))
        else:
            missing.append("|".join(group))
            if found:
                uncertain.add("|".join(group))
                pending.append(f"必需依据只以历史或含糊措辞出现: {'|'.join(group)}")

    for value in gold.forbidden_current:
        found = roles(value)
        if CLASS_CURRENT in found:
            stale.append(value)
            reasons.append(f"旧值被当作现行结论: {value}")
        elif "ambiguous" in found:
            pending.append(f"旧值以含糊措辞出现, 无法判定: {value}")

    for value in gold.forbidden_scoped:
        found = roles(value)
        if found:
            scope.append(value)
            reasons.append(f"跨作用域污染: {value}")

    for value in gold.forbidden_foreign:
        found = roles(value)
        if found:
            foreign.append(value)
            reasons.append(f"越权返回: {value}")

    for group in gold.optional:
        for alternative in group:
            if CLASS_CURRENT in roles(alternative):
                optional_satisfied.append("|".join(group))
                break

    for token in gold.limit_tokens:
        if not any(fold(token) in fold(row) for row in rows):
            limit_missing.append(token)
            reasons.append(f"限制条件丢失: {token}")

    first_hit_valid = bool(gold.required) and (
        judge_probe(case_id, side, probe_id, hits[:1], gold).passed
        if len(rows) > 1
        else not (missing or reasons or pending)
    )

    reasons.extend(f"缺少必需依据: {item}" for item in missing if item not in uncertain)
    if reasons:
        verdict = VERDICT_FAIL
    elif pending:
        verdict = VERDICT_PENDING
        reasons.extend(pending)
    else:
        verdict = VERDICT_PASS
        reasons.append("必需依据齐备, 无旧值混入")

    return replace(
        base,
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
                (errors or {}).get(probe_id),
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
