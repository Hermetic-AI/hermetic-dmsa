"""对明确的登记和版本请求只使用当前可见的完整原件。"""

import re
from collections.abc import Mapping

from dmsa.memory.kernel.record_attribute import attribute_match

_PRESENT = re.compile(
    r"who is the (?:present|current) (guide|leader|director) for ([a-z'-]+(?: [a-z'-]+){0,4})\?",
    re.I,
)
_VERSION = re.compile(
    r"(?:回看|查看|查询)(?:第)?版本([一二三四五六七八九十]|\d{1,10})[，,]\s*"
    r"(?:查|找|给出)(?:当时)?(?:对此事项|本事项)?(?:有效|生效)的记录[。.]?"
)
_FIELD = re.compile(
    r"(?:请)?查([一-鿿]{2,12}?)现行([一-鿿]{2,12})[。.]?|"
    r"([一-鿿]{2,12}?)(?:现用|当前使用)的([一-鿿]{2,12})有记录吗[？?]|"
    r"(?:回看|查阅)([一-鿿]{2,12}?)(?:初版|第一版)(?:公告|通知)[，,]"
    r"([一-鿿]{2,12})是否(?:已经|已)?登记[？?]"
)
_UNSAFE = re.compile(
    r"草案|拟定|撤|取消|作废|失效|待定|建议|可能|暂定|如果|[？?；;]|"
    r"不再|没有|未|仅限|截至|生效|\d{4}年|[。].+"
)
_FIRST = re.compile(r"最初|起初|原定|初版|最先|先用|原为")
_EDIT = re.compile(r"更正为|更改为|调整为|改为|改成|改到|换成")
_FINAL = re.compile(r"最终(?:确认|确定|定为|选定)|最后.+(?:定为|确认为)")
_UNIT = re.compile(
    r"[零〇一两二三四五六七八九十百千万\d]+(厘米|米|毫米|响|次|分钟|元|人|天|件|个|台)"
)


def wants(query: str, *, day: str | None = None) -> bool:
    """带业务日期的请求交由已有的日期规则。"""
    return day is None and bool(
        _VERSION.fullmatch(query)
        or _PRESENT.fullmatch(query)
        or _FIELD.fullmatch(query)
        or _EN_VERSION.fullmatch(query)
        or _LATEST.fullmatch(query)
    )


def _linked(first: str, later: str) -> bool:
    """同一字段后可直接接修订动作，省略字段时要求同一主体和明确的计量关系。"""
    subject = _FIRST.split(first, maxsplit=1)[0].removesuffix("的")
    rest = later.removeprefix("复核后，")
    if _short_link(first, later):
        return True
    if len(subject) < 2 or not rest.startswith(subject):
        return False
    suffix = rest[len(subject) :]
    if re.match(
        r"(?:再次|随后|再|又)?(?:更正为|更改为|调整为|改为|改成|改到|换成|最终确认|最终定为)",
        suffix,
    ):
        return True
    return bool(
        re.match(r"的(?:频率|次数)(?:调整为|改为|更正为)", suffix)
        and re.search(r"每(?:小时|分钟|天|周|月)", first)
        and _PERIOD.findall(first) == _PERIOD.findall(later)
        and _UNIT.search(first)
    )


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None, revision: int | None = None
) -> tuple[str, ...] | None:
    """有多个同级更正、无关字段或登记空档时拒绝按写入顺序猜测。"""
    if not wants(query, day=day):
        return None
    if present := _PRESENT.fullmatch(query):
        role, site = map(re.escape, present.groups())
        matches = []
        for key, text in rows.items():
            if not re.search(rf"\b{role}\b", text, re.I):
                continue
            if not re.fullmatch(
                rf"(?i:(?:{site}'s (?:current )?{role} is|the (?:current )?{role} for {site} is)) "
                r"[A-Z][a-z'-]+(?: [A-Z][a-z'-]+){0,2}\.",
                text,
            ) or re.search(r"\b(?:Unknown|Pending|Missing|Unconfirmed)\b", text):
                return ()
            matches.append(key)
        return tuple(matches) if len(matches) == 1 else ()
    if field := _FIELD.fullmatch(query):
        owner, name = [v for v in field.groups() if v]
        if re.search("或|和|与|及|授权|签字|日期|限制|条件", name):
            return None
        request = f"{owner}当前的{name}是什么？"
        matches = []
        for key, line in rows.items():
            if owner in line and name in line and _UNSAFE.search(line):
                return ()
            if field[5] and not re.search("初版|第一版", line):
                continue
            if attribute_match(request, line):
                matches.append(key)
        return tuple(matches) if len(matches) == 1 else ()
    if match := _EN_VERSION.fullmatch(query):
        return _english(match, rows, revision)
    if _LATEST.fullmatch(query):
        return _latest(query, rows)
    return at_revision(query, rows, revision)


def at_revision(query: str, rows: Mapping[str, str], revision: int | None) -> tuple[str, ...]:
    """版本数字只校对请求坐标，不从写入条数推断可见性。"""
    m = _VERSION.fullmatch(query)
    if not m or revision is None:
        return ()
    number = int(m[1]) if m[1].isdigit() else "〇一二三四五六七八九十".find(m[1])
    if number != revision or not 1 <= len(rows) <= 12:
        return ()
    keys = list(rows)
    first = rows[keys[0]]
    if not _FIRST.search(first) or any(_UNSAFE.search(s) for s in rows.values()):
        return ()
    phase = 0
    for key in keys[1:]:
        line = rows[key]
        if not _linked(first, line) or not re.search(
            r"(?:为|成|到|确认|确定)[一-鿿0-9]+。?$", line
        ):
            return ()
        level = 3 if _FINAL.search(line) else 2 if re.search("再次|随后|又改|再改", line) else 1
        if level <= phase or (level < 3 and not _EDIT.search(line)):
            return ()
        if _UNIT.findall(first) != _UNIT.findall(line) or _PERIOD.findall(first) != _PERIOD.findall(
            line
        ):
            return ()
        phase = level
    return (keys[-1],)


_EN_VERSION = re.compile(
    r"(?:at|as of) revision (one|two|three|[0-9]{1,9}), (?:retrieve|show|give) the "
    r"then-current record for ([a-z][a-z'-]+(?: [a-z][a-z'-]+){0,5})\.?",
    re.I,
)
_LATEST = re.compile(
    r"([一-鿿]{2,18})最后(?:把|选了|改成|定为)[一-鿿]{2,18}[？?]\s*只引最新一次确认。?"
)
_PERIOD = re.compile(r"每(?:小时|分钟|天|周|月)")
_WEEK = re.compile("星期[一二三四五六日天]")
_RISK = re.compile(
    r"\b(?:not|never|draft|pending|expired|revoked|unless|if|only|might|may|"
    r"proposed|until|before|after|from|effective|except|cancelled|withdrawn)\b|[;?!]|\.\s",
    re.I,
)


def _short_link(first: str, later: str) -> bool:
    """省略主语时要求回指同一实体和量纲，或明确的同类日程变更。"""
    name = re.match(r"([一-鿿]{2,10})的[一-鿿]{2,8}先用", first)
    if name and re.fullmatch(re.escape(name[1]) + r"随后(?:改成|换成|改为)[一-鿿]{2,8}。?", later):
        return True
    item = re.fullmatch(r"(?:后来|随后)?这(?:批|个|些)([一-鿿]{1,6})(?:改成|改为).+", later)
    if item and _UNIT.findall(first) and _UNIT.findall(first) == _UNIT.findall(later):
        return bool(re.search(re.escape(item[1]) + r"(?:订|定|选|用|的)", first))
    return bool(
        _WEEK.search(first)
        and re.fullmatch(r"(?:公告|通知)(?:更改为|改为)星期[一二三四五六日天]。?", later)
    )


def _english(
    match: re.Match[str], rows: Mapping[str, str], revision: int | None
) -> tuple[str, ...]:
    """仅接受请求有明确主体锚点、计量一致的英文更正。"""
    raw = match[1].lower()
    num = int(raw) if raw.isdigit() else ("one", "two", "three").index(raw) + 1
    if revision != num or len(rows) != 2:
        return ()
    (_, first), (last, edit) = rows.items()
    first, edit = first.casefold(), edit.casefold()
    if (
        _RISK.search(first)
        or _RISK.search(edit)
        or not re.search(r"\b(first|initial|original)\b", first)
    ):
        return ()
    name = match[2].casefold()
    if not any(
        re.match(re.escape(n) + r"(?:'s|’s)? ", first)
        for n in (name, re.sub(r" (?:survey|makers|project|team|group)$", "", name))
    ):
        return ()
    duration = re.search(r"\bevery (?:[a-z]+|\d+) (days?|weeks?|hours?)\.", first)
    if duration and re.fullmatch(
        r"(?:a |the )?correction changed the interval to "
        r"(?:[a-z]+|\d+) " + duration[1] + r"\.",
        edit,
    ):
        return (last,)
    size = re.search(
        r"\b\d+ (centimetres|meters|metres|inches|millimetres) (?:high|long|wide)\.", first
    )
    if size and re.fullmatch(
        r"(?:a |the )?(?:later |revised )?(?:sketch|drawing|plan) "
        r"(?:increased|reduced|changed) it to \d+ " + size[1] + r"\.",
        edit,
    ):
        return (last,)
    return ()


def _latest(query: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """最新值须能连回初值和同一属性的修订，不采纳不相干的最后一行。"""
    if len(rows) not in (2, 3):
        return None
    keys = list(rows)
    first, edit = rows[keys[0]], rows[keys[1]]
    if not _FIRST.search(first) or not _linked(first, edit):
        return None
    if any(_UNSAFE.search(x) for x in rows.values()):
        return ()
    if _UNIT.findall(first) != _UNIT.findall(edit) or _PERIOD.findall(first) != _PERIOD.findall(
        edit
    ):
        return ()
    tail = rows[keys[-1]]
    if len(rows) == 3 and not (
        _linked(first, tail)
        or (_FINAL.search(tail) and re.match(r"最后的[^，。]{1,10}把", tail))
        or re.match(r"^(?:采购)?复核后选定", tail)
    ):
        return ()
    period = _PERIOD.findall(first)
    if period and period == _PERIOD.findall(edit):
        label = re.search(r"(?:响|次|个|件|台)([一-鿿]{2,8})。?$", first)
        if not label or label[1] not in query or not query.startswith(_FIRST.split(first)[0]):
            return None
        if len(rows) == 3 and not (
            _FINAL.search(tail)
            and label[1] in tail
            and _PERIOD.findall(tail) == period
            and _UNIT.findall(tail) == _UNIT.findall(first)
        ):
            return ()
    elif _WEEK.search(first) and _WEEK.search(edit):
        if not query.startswith(_FIRST.split(first)[0]):
            return None
        if len(rows) == 3 and not (_FINAL.search(tail) and _WEEK.search(tail)):
            return ()
    elif _UNIT.findall(first) and "这" in edit:
        if not query.startswith(_FIRST.split(first)[0]) or not any(
            w in first for w in re.findall(r"口径|直径|高度|长度|宽度", query)
        ):
            return None
        if len(rows) == 3 and not (
            re.search("复核后选定|最终选定", tail) and _UNIT.findall(first) == _UNIT.findall(tail)
        ):
            return ()
    else:
        return None
    return (keys[-1],)
