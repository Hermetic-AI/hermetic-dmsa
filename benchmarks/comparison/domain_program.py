"""按当前授权记录归纳临时字段，编译有来源的比较式。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from benchmarks.comparison.condition_program import DATE, HISTORY, WINDOW, compile_clause
from benchmarks.comparison.revision_graph import verified_view
from dmsa.console.comparison.store import Json

NUMBER = r"[+-]?\d+(?:\.\d+)?"
UNIT = r"[A-Za-zµ°%/\u4e00-\u9fff]*"
OPS = {
    "大于等于": "ge",
    "不低于": "ge",
    "至少": "ge",
    ">=": "ge",
    "≥": "ge",
    "不超过": "le",
    "小于等于": "le",
    "至多": "le",
    "不高于": "le",
    "<=": "le",
    "≤": "le",
    "超过": "gt",
    "大于": "gt",
    ">": "gt",
    "低于": "lt",
    "小于": "lt",
    "<": "lt",
    "等于": "eq",
    "=": "eq",
}
OP = re.compile("|".join(re.escape(x) for x in OPS))


def norm(s: str) -> str:
    """规范化全角符号，单位保留大小写。"""
    return unicodedata.normalize("NFKC", s).strip()


def infer(key: str, value: str) -> tuple[str, str]:
    """由字段语义和词法形状共同判断；点分版本不转浮点数。"""
    if re.fullmatch(DATE, value):
        return "date", ""
    if re.fullmatch(r"[vV]?\d+(?:\.\d+)+", value) and (
        value.count(".") > 1
        or value.lower().startswith("v")
        or re.search("版本|version", key, re.I)
    ):
        return "version", ""
    if re.search("编号|编码|序号|单号|标识|代码|id$", key, re.I) or re.fullmatch(r"0\d+", value):
        return "identifier", ""
    match = re.fullmatch(f"({NUMBER})\\s*({UNIT})", value)
    if match:
        return "quantity", match[2]
    if re.search(r"[A-Za-z]", value) and re.search(r"\d", value):
        return "identifier", ""
    return "enum", ""


def compare(kind: str, unit: str, value: str, actual: str) -> int | None:
    """返回三路比较结果，类型或单位不一致则拒绝比较。"""
    if not actual:
        return None
    if kind == "version":

        def parts(s: str) -> tuple[int, ...]:
            return tuple(map(int, s.lstrip("vV").split(".")))

        if not all(re.fullmatch(r"[vV]?\d+(?:\.\d+)*", s) for s in (value, actual)):
            return None
        left, right = parts(actual), parts(value)
        n = max(len(left), len(right))
        left += (0,) * (n - len(left))
        right += (0,) * (n - len(right))
        return (left > right) - (left < right)
    if kind == "quantity":
        vals = [re.fullmatch(f"({NUMBER})\\s*" + re.escape(unit), s) for s in (actual, value)]
        a, b = vals
        if not a or not b:
            return None
        return int(Decimal(a[1]) > Decimal(b[1])) - int(Decimal(a[1]) < Decimal(b[1]))
    if kind == "date":
        try:
            d1, d2 = date.fromisoformat(actual), date.fromisoformat(value)
            return (d1 > d2) - (d1 < d2)
        except ValueError:
            return None
    return 0 if actual == value else 1


@dataclass(frozen=True)
class Term:
    """运行时生成的字段定义及本次运算结果。"""

    key: str
    kind: str
    op: str
    unit: str
    operands: tuple[str, ...]
    actual: str
    match: bool | None


def compile_term(key: str, rule: str, actual: str, query: str, day: str | None) -> Term:
    """只解释有限操作符，不把原文当作代码。"""
    rule, actual = norm(rule), norm(actual)
    key = norm(key).casefold()
    dates = re.findall(DATE, query)
    if WINDOW.search(rule) or re.search(DATE + r"起|(?:截至|有效至)" + DATE, rule):
        terms = [t for t in compile_clause(rule) if t.key == "date"]
        at = dates[0] if len(dates) == 1 else (day or "")
        matched = terms[0].evaluate(query, day) if terms else None
        return Term(key, "date", "between", "", tuple(re.findall(DATE, rule)), at, matched)
    m = OP.search(rule)
    op = OPS[m[0]] if m else "eq"
    value = rule[m.end() :].strip() if m else re.sub(r"^(?:仅限|仅对|仅在|只有|仅|限于)", "", rule)
    values = tuple(v.strip() for v in re.split(r"[、,]|或者|或", value) if v.strip())
    kind, unit = infer(key, value)
    verdict = None
    if len(values) > 1 and not m:
        kind, op = "set", "in"
        verdict = actual in values if actual else None
    elif len(values) == 1 and not re.search("除外|以外|不含|非|不适用|并且", value):
        if not actual and kind == "date" and len(dates) <= 1:
            actual = dates[0] if dates else (day or "")[:10]
        if not actual and value in query and len(value) > 1:
            actual = value
        cmp = compare(kind, unit, value, actual)
        if cmp is not None and (op == "eq" or kind in ("date", "quantity", "version")):
            verdict = {
                "eq": cmp == 0,
                "gt": cmp > 0,
                "ge": cmp >= 0,
                "lt": cmp < 0,
                "le": cmp <= 0,
            }[op]
            if kind == "enum" and cmp and (actual in value or value in actual):
                verdict = None
    return Term(key, kind, op, unit, values, actual, verdict)


def domain_view(
    query: str,
    texts: dict[int, str],
    day: str | None,
    audit: Json,
    bundle: Json,
    log: Json,
    layered: bool,
) -> set[int]:
    """字段仅限本次查询。缺少有效的新提取时保持原有 P3.3 交付。"""
    from benchmarks.comparison.layered_graph import apply_layers

    hidden = verified_view(query, texts, day, audit, log, True)
    events = bundle.get("events", [])
    if (
        bundle.get("status") != "ok"
        or [e["origin"] for e in events] != sorted(texts)
        or HISTORY.search(query)
    ):
        return hidden
    registry: dict[str, set[tuple[str, str]]] = {}
    compiled: dict[int, Json] = {}
    for e in events:
        if not e["valid"] or e["op"] == "unknown":
            continue
        # 引文中出现值不代表操作成立，单独查验非生效类行为。
        evidence = {
            "proposal": r"提议|建议|草案|送审|未决|还没|计划|打算|待审|要不|也许|拟定",
            "deny": r"否认|被否|拒绝|不接受|未批准|未获|没有|辟谣|未通过|未同意",
            "remove": r"撤回|取消|移除|删除|撤销|不再参加|退出|移出|剔除|注销|作废",
        }
        if e["op"] in evidence and not re.search(evidence[e["op"]], texts[e["origin"]]):
            log.setdefault("unverified_actions", []).append(e["origin"])
            continue
        slot = norm(e["slot"]).casefold()
        kind, unit = infer(slot, norm(e["value"]))
        registry.setdefault(slot, set()).add((kind, unit))
        terms = [
            compile_term(c["key"], c["rule"], c["actual"], query, day) for c in e["conditions"]
        ]
        compiled[e["origin"]] = {
            "slot": slot,
            "value": norm(e["value"]),
            "kind": kind,
            "unit": unit,
            "op": e["op"],
            "terms": [asdict(t) for t in terms],
        }
    signatures: dict[str, set[tuple[str, str]]] = {}
    for row in compiled.values():
        for t in row["terms"]:
            signatures.setdefault(t["key"], set()).add((t["kind"], t["unit"]))
    enum_members: dict[str, set[str]] = {}
    for row in compiled.values():
        for t in row["terms"]:
            if t["kind"] == "enum":
                enum_members.setdefault(t["key"], set()).update(t["operands"])
    outside = set(log["program"]["outside"])
    for pos, row in compiled.items():
        terms = row["terms"]
        flags = []
        for t in terms:
            flag = t["match"]
            if len(signatures[t["key"]]) != 1 or (
                t["kind"] == "enum" and flag is False and t["actual"] not in enum_members[t["key"]]
            ):
                flag = None
            t["match"] = flag
            flags.append(flag)
        row["match"] = False if False in flags else None if None in flags else True
        if row["op"] in ("deny", "proposal") or row["match"] is False:
            outside.add(pos)
        elif row["match"] is None or (terms and pos not in outside):
            hidden.discard(pos)
    # 不同属性恰好出现相同值时，不能用末条的修订意图跨属性覆盖。
    for edge in log.get("graph", {}).get("edges", []):
        a, b = edge["old"], edge["new"]
        if (
            a in compiled
            and b in compiled
            and (
                compiled[a]["slot"] != compiled[b]["slot"]
                or b in outside
                or compiled[b]["match"] is None
            )
        ):
            hidden.discard(a)
    log.update(fields=compiled, registry={k: sorted(v) for k, v in registry.items()})
    if outside == texts.keys():
        log["fallback"] = "no_applicable_source"
        return set()
    hidden |= outside
    if hidden == texts.keys():
        hidden = outside.copy()
    if layered:
        hidden = apply_layers(texts, compiled, hidden, outside, log)
    return hidden if hidden != texts.keys() else set()
