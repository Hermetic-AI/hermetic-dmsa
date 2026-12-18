"""对已按权限、版本和闸门过滤的单行证据，选择明确生效的一次修订。"""

import re
from collections.abc import Mapping
from datetime import date
from itertools import pairwise

from dmsa.memory.kernel.revision_focus_clauses import assertion, question
from dmsa.memory.kernel.revision_focus_language import request, stage, topic
from dmsa.memory.kernel.revision_focus_quantity import quantity
from dmsa.memory.kernel.revision_focus_records import lookup
from dmsa.memory.kernel.revision_focus_register import parse, registered
from dmsa.memory.kernel.revision_focus_terms import matches, related

_SPECIAL = re.compile(
    r"未经|无权|未获|未确认|未批准|未经许可|草案|拟议|或是|或者|"
    r"撤销|撤回|失效|暂停|废除|另行|改回|终止|下周|以后|下个|作罢|待定|尚未|建议|预计|"
    r"取消|作废|废止|停用|不再|禁止|否认|未改|没有|可能|拟定|打算|计划改|暂时|暂定|或许|"
    r"从未|并非|不是|未生效|只有|仅在|原先|条件|截至|截止|改吗|好吗|是否|"
    r"如果|仅限|只在|例外|除外|除非|周末|工作日|平日|每周|周[一二三四五六日]|下月|明天|"
    r"上限|额度|报销|标准|偏好|喜欢|住在|居住|授权|适用|有效期|原来|以前|分别|同时|"
    r"\b(?:unauthori[sz]ed|unconfirmed|unapproved|draft|not|never|former|pending|suspended|stopped|terminated|"
    r"revocation|will|would|wasn't|isn't|no longer|cancel\w*|revok\w*|withdraw\w*|expired|invalid|"
    r"possibly|might|may|could|maybe|proposed|tentative|if|unless|except|only|"
    r"weekends?|weekdays?|prefer\w*|lives?|living|previous\w*|formerly|before|"
    r"tomorrow|next|until|temporarily|both|and|or)\b",
    re.I,
)
_DATE = re.compile(r"(?<!\d)(\d{4})(?:-|年)(\d{1,2})(?:-|月)(\d{1,2})日?(?!\d)")
_MARK = re.compile(
    r"(?:自|从|^|effective |as of |from |starting |on )<date>\s*(?:开始|生效|起)?"
    r"|<date>(?:开始|生效|起)"
)
_NOW = re.compile(r"[,， ]*(?:即刻生效|立即生效|即日起生效|effective (?:now|immediately))$")
_AMBIGUOUS = re.compile(r"\d+月|[一二三四五六七八九十]+月|[;；、。!?！？\n]|[.]\s|\b20\d\d\b")


def wants(query: str, *, day: str | None = None) -> bool:
    """只预筛简短的单事实疑问句，特殊规则留给已有链路。"""
    if len(query) > 180:
        return False
    if intent := parse(query):
        subject = " ".join(intent[:2])
        if not (_SPECIAL.search(subject) or _AMBIGUOUS.search(subject)):
            return True
    q = question(query)
    return (
        3 <= len(q) <= 120
        and request(q)
        and not _SPECIAL.search(q)
        and not _AMBIGUOUS.search(_DATE.sub("", q))
        and not re.search(r"[,，]|以及|和|或|怎么|为什么", q)
    )


def _date_of(text: str) -> tuple[str, date | None] | None:
    """将明确日历日从文本中剥离，不把年份或相对时间猜成确定日期。"""
    found = _DATE.search(text)
    if not found:
        return text, None
    if _DATE.search(text, found.end()):
        return None
    stamp = date(*map(int, found.groups()))
    marked = _DATE.sub("<date>", text)
    cleaned = _MARK.sub("", marked).strip(" ,，")
    return None if "<date>" in cleaned else (cleaned, stamp)


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """按日期或明确修订链判定。全部排除或登记缺失时可明确留空。"""
    if not wants(query, day=day) or not rows or len(rows) > 240:
        return None
    try:
        parsed = _date_of(question(query))
        if not parsed:
            return None
        q, asked = parsed
        q = topic(q.replace("’", "'"))
        at = date.fromisoformat(day) if day else asked
    except ValueError:
        return None
    if asked and day and asked != at:
        return None
    if (intent := parse(query)) and not asked:
        result = registered(intent, rows, _SPECIAL)
        if result is not None or intent[2]:
            return result
    base: list[str] = []
    base_day: date | None = None
    changes: list[tuple[date | None, str]] = []
    phases: list[str] = []
    future = False
    for key, raw in rows.items():
        if not raw:
            continue
        if len(raw) > 360:
            return None
        text = _NOW.sub("", raw.strip().rstrip(".。").casefold())
        if not related(q, text):
            continue
        try:
            parsed = _date_of(text)
            if not parsed:
                return None
            line, start = parsed
        except ValueError:
            return None
        if _SPECIAL.search(line) or "\n" in line:
            return None
        number = quantity(line)
        if number:
            line, heading = number
        else:
            heading = ""
        if _AMBIGUOUS.search(line):
            return None
        line = assertion(line)
        if re.search(r"[,，]", line):
            return None
        normalized, phase = stage(line.replace("’", "'"))
        update = matches(q, normalized)
        if update is None:
            continue
        if heading:
            update = True
            phase = heading
        if start:
            if not at:
                return None
            if start > at:
                future = True
                continue
        if update:
            changes.append((start, key))
            phases.append(phase)
        else:
            base.append(key)
            base_day = start
    if len(base) > 1:
        return None
    if lookup(query.casefold().strip().rstrip("？?。."))[1]:
        return tuple(base) if base else None
    # 普通陈述若有更晚的生效日，则不能被更早或未注明日期的修订替换。
    if base_day and any(d is None or d <= base_day for d, _ in changes):
        return None
    if len(changes) > 1:
        # 日期优先。无日期时要求同主题修订阶段严格递进；不能靠较晚出现获胜。
        if all(d is None for d, _ in changes):
            ranks = [{"ordinary": 0, "next": 1, "final": 2}[phase] for phase in phases]
            if all(a < b for a, b in pairwise(ranks)):
                return (changes[-1][1],)
            return None
        dated = [(d, k) for d, k in changes if d]
        if len(dated) != len(changes):
            return None
        latest = max(d for d, _ in dated)
        winners = [k for d, k in dated if d == latest]
        return tuple(winners) if len(winners) == 1 else None
    if changes:
        return (changes[0][1],)
    if base:
        return tuple(base)
    return () if future else None
