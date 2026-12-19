"""把授权原文与有出处的条件片段编译为可审计的三值谓词，不执行输入代码。"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from dmsa.console.comparison.store import Json

DATE = r"\d{4}-\d{2}-\d{2}"
WINDOW = re.compile(rf"({DATE})\s*(?:至|到|~|—)\s*({DATE})")
HISTORY = re.compile(r"最早|最初|原先|原来|调整前|变更前|之前|以前|历史|演变|前后|哪几次")
PENDING = re.compile(
    r"建议|提案|未批准|否认|草案|考虑|拟定|传言|未签|还没签|拒绝|尚未|待审|未获|是否|[?？]"
)
LIMIT = re.compile(
    r"(至少|超过|大于|不低于|小于|低于|不超过|至多|大于等于|>=|<=|>|<)\s*(\d+(?:\.\d+)?)\s*(天|元|人|件|GB|MB|小时|%)"
)
GROUPS = {
    "environment": ("测试", "生产", "开发", "预发"),
    "direction": ("去程", "回程"),
    "medium": ("印刷版", "电子版", "纸质版", "数字版"),
    "owner": ("我的", "同事", "客户的", "本人"),
    "region": ("华东", "华北", "华南", "华西"),
}
ID = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z]{1,6}[-_]?\d{1,8})(?![A-Za-z0-9])")


def scope(text: str) -> dict[str, set[str]]:
    """提取显式同维枚举，避免单独出现的环境词误判。"""
    values = {key: {v for v in group if v in text} for key, group in GROUPS.items()}
    if not re.search(r"环境|集群|实例|部署|服务器", text):
        values.pop("environment")
    if re.search(r"编号|单号|订单|包裹|工单|售后|项目|设备|账号", text):
        values["identifier"] = set(ID.findall(text))
    return {key: v for key, v in values.items() if v}


@dataclass(frozen=True)
class Predicate:
    """操作数只允许日期、枚举集合或同单位数值。"""

    key: str
    op: str
    values: tuple[str, ...]

    def evaluate(self, query: str, day: str | None) -> bool | None:
        """未知不等于不匹配。"""
        if self.key == "date":
            days = re.findall(DATE, query)
            if len(days) > 1 or (not days and not day):
                return None
            try:
                x = date.fromisoformat(days[0] if days else str(day)[:10])
                lo, hi = map(date.fromisoformat, self.values)
            except ValueError:
                return None
            return lo <= x <= hi if lo <= hi else None
        if self.op == "in":
            actual = scope(query).get(self.key, set())
            if len(actual) != 1:
                return None
            return bool(actual.intersection(self.values))
        matches = re.findall(
            r"(?<![\d.])(\d+(?:\.\d+)?)\s*" + re.escape(self.key) + r"(?![a-zA-Z])", query
        )
        if len(matches) != 1:
            return None
        a, b = Decimal(matches[0]), Decimal(self.values[0])
        return {"ge": a >= b, "gt": a > b, "le": a <= b, "lt": a < b}.get(self.op)


def compile_clause(text: str) -> list[Predicate]:
    """保留条件合取；多个日期窗口与否定范围不猜测。"""
    if re.search(r"或者|或是|除外|不适用|并非|除了|以外|排除|或", text):
        return []
    result = []
    dates = re.findall(DATE, text)
    window = WINDOW.search(text)
    if dates:
        if window and len(dates) == 2:
            result.append(Predicate("date", "between", window.groups()))
        elif len(dates) == 1 and re.search(DATE + r"起", text):
            result.append(Predicate("date", "between", (dates[0], "9999-12-31")))
        elif len(dates) == 1 and re.search(r"(?:截至|有效至)" + DATE, text):
            result.append(Predicate("date", "between", ("0001-01-01", dates[0])))
        else:
            return []
    for op, n, unit in LIMIT.findall(text):
        cmp = (
            "ge"
            if op in ("至少", "不低于", "大于等于", ">=")
            else "gt"
            if op in ("超过", "大于", ">")
            else "le"
            if op in ("不超过", "至多", "<=")
            else "lt"
        )
        result.append(Predicate(unit, cmp, (n,)))
    for key, values in scope(text).items():
        result.append(Predicate(key, "in", tuple(sorted(values))))
    return result


def compile_view(
    query: str, texts: dict[int, str], day: str | None, audit: Json, log: Json
) -> set[int]:
    """原件有明确边界时，以程序复算的适用性约束语义选择。"""
    hidden = set(audit.get("hidden", [])) & texts.keys()
    trace: Json = {
        "clauses": [],
        "outside": [],
        "protected": [],
        "history": bool(HISTORY.search(query)),
    }
    log["program"] = trace
    if trace["history"]:
        return set()
    if audit.get("status") != "ok" or audit.get("origins") != sorted(texts):
        return set()
    outside: set[int] = set()
    protected: set[int] = set()
    for pos, text in sorted(texts.items()):
        fragment = audit.get("condition", "")
        grounded = fragment if fragment and fragment in text else ""
        terms = compile_clause(text)
        if grounded and terms:
            # 证据片段只能补充有完整原文支持的谓词，不能越过原文否定。
            terms = list(dict.fromkeys(compile_clause(grounded) + terms))
        if not terms or PENDING.search(text):
            continue
        flags = [t.evaluate(query, day) for t in terms]
        verdict = False if False in flags else None if None in flags else True
        trace["clauses"].append(
            {
                "origin": pos,
                "fragment": grounded,
                "terms": [asdict(t) for t in terms],
                "results": flags,
                "match": verdict,
            }
        )
        if verdict is False:
            outside.add(pos)
        elif verdict is None:
            protected.add(pos)
        elif len(texts) == 2 and pos == max(texts) and audit["intent"] == "override":
            protected.add(pos)
            if any(t.key == "date" or t.op != "in" for t in terms):
                hidden.add(min(texts))
    trace.update(outside=sorted(outside), protected=sorted(protected))
    if outside == texts.keys():
        trace["conflict"] = True
        return set()
    hidden = (hidden | outside) - protected
    if hidden == texts.keys():
        return outside
    return hidden
