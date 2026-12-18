"""核验并列登记的标题、字段和值，避免用两条无关原件拼出一组。"""

import re
from collections.abc import Mapping

_REQUEST = re.compile(
    r"(?:give me|provide|retrieve|return|i need) (?:both )?(?:the )?"
    r"([a-z-]+(?: [a-z-]+){0,2}) (name|entry|title|number|marking) and "
    r"(?:the )?([a-z-]+(?: [a-z-]+){0,2}) location"
    r"(?: together| as (?:separate|two) (?:full|complete) (?:entries|records))?"
    r"\. i need both records together\.?"
)
_NOTICE = re.compile(
    r"(?:copy|quote|reproduce) both ([a-z-]+) (?:notes|notices)"
    r"(?: with all their limits| in full, keeping both conditions)\.?"
)
_LOCATION = re.compile(
    r"\b(?:at|in|inside|on|beside|near|under|behind|above|below|outside) (?:a |the )?\w+"
)
_ASSERT = {
    "name": r"\b(?:named|called|name is)\b",
    "number": r"\b(?:is|number|no\.) (?:[a-z]*\d[\w-]*)\b",
    "title": r"\b(?:title|titled|is called|is)\b",
    "marking": r"\b(?:label|marking|marked|labelled|labeled)\b",
    "entry": r"\b(?:is|assigned|appointed|teaches|leads|named)\b",
}


def labels(query: str) -> tuple[str, ...]:
    """只接管明确的双记录请求，带额外范围或否定的交给其他规则。"""
    if pair := re.fullmatch(
        r"(?:交接([一-鿿]{2,18})时，|(?:交班时)?(?:同时)?核对|归档|请提供)"
        r"([一-鿿]{2,14})[和与]([一-鿿]{2,14}?)(?:两个原始登记都要|，两条原件缺一不可|"
        r"两条完整记录|两个登记)?。\s*两条记录需要一起核对。?",
        query,
    ):
        return ("登记", pair[1] or "", pair[2], pair[3])
    if match := _REQUEST.fullmatch(query):
        return match.groups()
    if note := _NOTICE.fullmatch(query):
        return (note[1],)
    return ()


def _mentions(label: str, text: str) -> bool:
    """连字符和空格等价，允许最后一个名词带复数。"""
    words = re.split("[- ]", label)
    return bool(re.search(r"\b" + r"[- ]".join(map(re.escape, words)) + r"s?\b", text))


def _notices(topic: str, rows: Mapping[str, str]) -> tuple[str, ...]:
    """主通知和补充必须同署名、各有正文及限制，整组须能核对主题。"""
    owner = ""
    roles: dict[str, str] = {}
    bodies = []
    for key, line in rows.items():
        entry = re.fullmatch(
            r"([a-z' -]+) (notice|addendum|supplement)\. ([^.;!?]+); ([^.;!?]+)\.", line
        )
        if not entry or (owner and entry[1] != owner) or not re.search(r"\w", entry[3]):
            return ()
        owner = entry[1]
        if not re.search(r"\b(?:must|only|per|before|after|required|keep|mark every)\b", entry[4]):
            return ()
        bodies.append(entry[3])
        roles["main" if entry[2] == "notice" else "extra"] = key
    content = " ".join(bodies)
    if not _mentions(topic, owner + " " + content):
        if topic == "visitor":
            if not re.search(r"\b(?:guests|visitors|attendees)\b", content):
                return ()
        elif topic == "workshop":
            if not re.search(r"\b(?:apprentices|trainees|students)\b", content) or not re.search(
                r"\b(?:kiln|studio|workshop|forge)\b", owner
            ):
                return ()
        else:
            return ()
    return (roles["main"], roles["extra"]) if len(roles) == 2 else ()


def select(fields: tuple[str, ...], rows: Mapping[str, str]) -> tuple[str, ...]:
    """同名标题下两个正文必须各自回答一项，任何缺口都拒绝整组。"""
    if len(rows) != 2 or any(
        re.search(r"\b(?:not|no|missing|unknown|withdrawn|draft|pending|unconfirmed)\b", line)
        for line in rows.values()
    ):
        return ()
    if len(fields) == 4:
        return _register(fields, rows)
    if len(fields) == 1:
        return _notices(fields[0], rows)
    item, kind, target = fields
    owner = ""
    roles: dict[str, str] = {}
    for key, line in rows.items():
        part = re.fullmatch(r"([a-z' -]+)\. ([^.;!?]+)\.", line)
        if not part or (owner and owner != part[1]):
            return ()
        owner, body = part.groups()
        if _mentions(target, body) and _LOCATION.search(body):
            roles["place"] = key
        elif re.search(_ASSERT[kind], body) and (
            _mentions(item, body)
            or (kind in {"marking", "name"} and _mentions(item, owner))
            or (kind == "entry" and item.endswith("er") and _mentions(item[:-2] + "es", body))
        ):
            roles["value"] = key
        else:
            return ()
    return (roles["value"], roles["place"]) if len(roles) == 2 else ()


def covers(topic: str, body: str) -> bool:
    """只在正文核对主题，避免从标题或限制借词。"""
    if topic.isascii():
        if "-" in topic:
            if not topic.strip("-"):
                return False
            return all(covers(word, body) for word in topic.split("-") if word)
        return bool(
            re.search(rf"\b{re.escape(topic)}s?\b", body)
            or (topic == "evening" and re.search(r"\b(?:after dark|at dusk)\b", body))
            or (topic == "exit" and re.search(r"\b(?:leave|depart) (?:via|by|through)\b", body))
        )
    if topic in body:
        return True
    if len(topic) == 2 and topic[0] in "借领租":
        return bool(
            re.search(
                rf"{topic[0]}(?:取)?[一-鿿]{{0,3}}{topic[1]}|{topic[1]}[^，；。]{{0,8}}{topic[0]}取",
                body,
            )
        )
    if topic == "取水":
        return bool(re.search("饮水龙头|取水口|饮水机", body))
    return len(topic) == 4 and topic[:2] in body and topic[2:] in body


def _register(fields: tuple[str, ...], rows: Mapping[str, str]) -> tuple[str, ...]:
    """两个字段分别在同一标题下断言，标题相同本身不算命中。"""
    _, name, first, second = fields
    found = {}
    owner = ""
    for key, line in rows.items():
        part = re.fullmatch(r"([一-鿿]{2,24})。([^。；！？]+)。", line)
        if not part or (owner and owner != part[1]) or (name and part[1] != name):
            return ()
        owner, body = part.groups()
        if re.search("未定|未知|未登记|尚未|待定|可能|建议|没有|并非|不在", body):
            return ()
        if first.endswith(("编号", "号码")):
            primary = first[:-2] in owner and bool(
                re.search("号为|[一二三四五六七八九十0-9]号", body)
            )
        elif first.endswith("楼层"):
            primary = first[:-2] in owner and bool(re.search("[一二三四五六七八九十0-9]层", body))
        elif first.endswith("到货状态"):
            primary = first[:-4] in owner and bool(re.search("到货|送达|签收", body))
        else:
            primary = (
                first in owner + body and first[-2:] in body and bool(re.search("为|是", body))
            )
        if second.endswith("用色"):
            secondary = bool(re.search(r"(?:画|作品).*(?:用|涂).+色|作品使用.+颜料", body))
        else:
            item = re.sub("(?:储存地点|位置|地点)$", "", second)
            secondary = (item in body or (item == "控制台" and "切换台" in body)) and bool(
                re.search(r"(?:放在|存放于|在|位于).+", body)
            )
        if primary == secondary:
            return ()
        found[primary] = key
    return (found[True], found[False]) if len(found) == 2 else ()
