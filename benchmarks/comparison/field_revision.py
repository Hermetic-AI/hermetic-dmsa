"""查询时解析候选字段的替换关系，只改变当前交付视图。"""

from __future__ import annotations

import re
from datetime import date

from dmsa.console.comparison.store import Json

_HISTORY = re.compile(
    r"原先|最初|原定|原来|之前|历史|曾经|当时|过去|变更前|旧值|前后|变化过程|变更记录|修改记录|以前|最早|旧版|怎么变|哪些变化"
)
_CHANGE = re.compile(r"变更为|改为|更正为|替换为|调整为|调至|改用|更新为")
_UNCERTAIN = re.compile(
    r"新增|增加|追加|也可|备选|同时|如果|假如|拟|计划|建议|可能|是否|尚未|并未|不再|取消|不要|未确认|[？?]|不改|未改|不能|不应|未能|暂未|并非|并不|无需|不会|没有|否认|不建议"
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SCOPE = re.compile(
    r"生产环境|测试环境|开发环境|去程|回程|同事|客户|我方|我的|本人|本次|[甲乙丙丁]项目|项目[甲乙丙丁]|华东|华北|华南|华西|项目[A-Za-z0-9]+|[A-Za-z0-9]+项目"
)


def applicable(query: str, change: str, day: str | None) -> bool | None:
    """明确的闭区间内生效。没有足够时间信息时保留双方。"""
    dates = _DATE.findall(change)
    if not dates:
        if re.search(
            r"临时|仅限|仅在|期间|本周|本月|今天|明天|下周|暂时|\d+[年月日]|仅对|只对", change
        ):
            return None
        return True
    requested = _DATE.findall(query)
    if len(requested) > 1:
        return None
    when = requested[0] if requested else (day or "")[:10]
    try:
        at = date.fromisoformat(when)
        if len(dates) == 2 and re.search(
            r"\d{4}-\d\d-\d\d\s*(?:至|到|~|—)\s*\d{4}-\d\d-\d\d", change
        ):
            start, end = map(date.fromisoformat, dates)
            return start <= at <= end if start <= end else None
        if len(dates) == 1 and re.search(r"\d{4}-\d\d-\d\d起", change):
            return at >= date.fromisoformat(dates[0])
    except ValueError:
        return None
    return None


def identity(f: Json) -> str:
    """把抽取器误填入主体的字段名或取值视为空主体。"""
    subject = str(f.get("subject") or "").strip()
    return "" if subject in (f["name"], f["value"]) else subject


def resolve(
    query: str, fields: dict[int, list[Json]], texts: dict[int, str], day: str | None
) -> list[Json]:
    """只在实际已交付候选间解析，位置取自授权原件顺序，不读评分标签。"""
    if _HISTORY.search(query):
        return []
    groups: dict[tuple[str, str, str], list[tuple[int, Json]]] = {}
    for pos in sorted(texts):
        rows = fields.get(pos, [])
        if len(rows) != 1:
            continue
        f = rows[0]
        quote = f.get("quote", "")
        if (
            f.get("state") != "bound"
            or not quote
            or quote.strip() != texts[pos].strip()
            or not f.get("value")
            or str(f["value"]) not in quote
        ):
            continue
        groups.setdefault((f["name"], f["kind"], identity(f)), []).append((pos, f))
    links: list[Json] = []
    for (name, _, subject), group in groups.items():
        if len(group) < 2:
            continue
        old_pos, old = group[0]
        for new_pos, new in group[1:]:
            before, after = old["quote"], new["quote"]
            marker = _CHANGE.search(after)
            if (
                len(_CHANGE.findall(after)) != 1
                or not marker
                or _UNCERTAIN.search(after)
                or old["value"] == new["value"]
                or str(new["value"]) not in after[marker.end() :]
                or set(_SCOPE.findall(before)) != set(_SCOPE.findall(after))
                or (subject and (subject not in before or subject not in after))
                or (
                    not subject
                    and (
                        not re.search(r"原定|原先|此前|原为|原计划", before)
                        or name not in after
                        or len(group) != 2
                    )
                )
            ):
                break
            if len(group) > 2 and any(_DATE.search(f["quote"]) for _, f in group):
                break
            active = applicable(query, after, day)
            if active is None or (_DATE.search(query) and not _DATE.search(after)):
                break
            links.append(
                {
                    "field": name,
                    "old": old_pos,
                    "new": new_pos,
                    "hidden": old_pos if active else new_pos,
                    "reason": "replaced" if active else "outside_window",
                }
            )
            if active:
                old_pos, old = new_pos, new
    return links
