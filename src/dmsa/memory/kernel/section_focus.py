"""同一事项分给多个对象时，核对明确写出的组织、分区与事项。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from unicodedata import normalize

_ZH = r"[\u3400-\u9fffA-Za-z0-9-]"
_EN = r"[a-z0-9'-]+(?: [a-z0-9'-]+){0,7}"
_REVOKE = re.compile(
    r"撤回|撤销|取消|作废|废止|停止|不再|"
    r"\b(?:cancel\w*|withdraw\w*|withdrew|scrapped|dropped|revok\w*|no longer)\b"
)
_UNSAFE = re.compile(
    r"批准|签字|授权|移交|如果|另行|例外|除外|不含|原本|更正|拟定|建议|暂定|调整|生效|"
    r"截止|过期|此前|改为|不适用|未定|或者|与其|以及|分别|截至|20\d\d[年/-]|"
    r"不是|不为|不再|尚未|只在|临时|下周|周末|原来|调整|待定|原定|曾经|草案|讨论稿|供讨论|初稿|未签|拟议|除非|未撤|未取消|不要|"
    r"\b(?:if|until|unless|except|not|invalid|unknown|unspecified|pending|proposed|formerly|previous|"
    r"corrected|instead|updated|tentative|maybe|draft|proposal|unsigned|signed|approved|authorized|"
    r"forbidden|either|and|or|changed|before|after|from|temporary|never|no|former|"
    r"until|during|effective|since|may|might|could|without|weekends?)\b"
)
_LIMIT_ZH = re.compile(
    rf"[,;(](?:仅限于?|只限于?|仅适用于?|只适用于?|只供|仅供|仅对|限)"
    rf"(?P<who>{_ZH}{{2,20}}?)(?:有效|使用|适用)?\)?$"
)
_LIMIT_EN = re.compile(
    rf"(?:\(|, | )(?:only for|valid only for|exclusively for|restricted to|"
    rf"applies (?:solely|only) to|solely for) (?:the )?(?P<who>{_EN})\)?$"
)


@dataclass(frozen=True)
class _Topic:
    """限定的主体、分区和事项，分区位于限制语或主句中。"""

    owner: str
    section: str
    field: str
    limit: bool
    english: bool


def _norm(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split()).strip(" .。")


_ACTIVE_ZH = r"(?:仍在执行|还在执行|现行|(?:仍然?|还|目前|当前|现在)?有效)"
_RECORD_ZH = re.compile(
    r"^(?:请|帮我)?(?:仅|只)?(?:查找|找|查阅|查询|查|翻出|取|提供|给出)"
    rf"(?P<owner>{_ZH}{{3,40}}?)(?P<active>{_ACTIVE_ZH})?的"
    rf"(?P<field>{_ZH}{{2,24}}?)(?:记录|原件|原文|条目)$"
)
_RECORD_EN = re.compile(
    r"^(?:please )?(?:(?:send|show|quote|give|find|return|retrieve) (?:only )?"
    r"(?:the )?(?:active|current|valid)|is there still (?:a|an)) "
    rf"(?P<field>{_EN}) (?:entry|record|note) for (?:the )?(?P<section>{_EN}) "
    rf"(?:at|of) (?P<owner>{_EN})$"
)
_CURRENT = re.compile(
    rf"(?:只|仅)(?:取|找|要|给|查){_ACTIVE_ZH}的(?:那条|记录|原件|条目)"
    r"|(?:send|return|give|show) only (?:that|the) (?:active|current|valid) (?:record|entry)"
)
_OMIT = re.compile(
    r"(?:撤销|撤回|取消)(?:了)?就(?:不用给我|不要|留空|不返回)"
    r"|(?:不要|不含|略去|排除)(?:撤销|撤回|取消)通知"
    r"|(?:撤销|撤回|取消)通知(?:和(?:别处|其他分区|其他组)(?:的安排)?)?都?不(?:收|要|用)"
    r"|(?:exclude|omit|skip) (?:withdrawals|cancellations|revocations)"
    r"(?: and other (?:sections|branches|groups))?"
)


def _active_record(head: str, tails: list[str]) -> _Topic | None:
    """只接受明确要求现行原件的单一对象。撤销通知作为排除项仍参与核对。"""
    if not all(_CURRENT.fullmatch(t) or _OMIT.fullmatch(t) for t in tails):
        return None
    if (hit := _RECORD_ZH.fullmatch(head)) and (
        hit["active"] or any(_CURRENT.fullmatch(t) for t in tails)
    ):
        return _Topic(hit["owner"], "", hit["field"], False, False)
    if hit := _RECORD_EN.fullmatch(head):
        return _Topic(hit["owner"], hit["section"], hit["field"], False, True)
    return None


def _parse(query: str) -> _Topic | None:
    """仅接收一项明确的询问；不从返回值反推用户指定的是哪个分区。"""
    head = re.split(r"[?。,.!;]", query)[0]
    if _REVOKE.search(query):
        return None
    head = re.sub(r"^(?:请|帮我|我要|想|要|查找|查询|查|找|摘录|给我|只看|请问|告诉我)+", "", head)
    if found := re.fullmatch(
        rf"({_ZH}{{2,32}}?)(?:为|给|面向|针对)({_ZH}{{2,20}}?)(?:定|设定|规定|制定|选定)?的"
        rf"({_ZH}{{2,24}}?)(?:是什么|是哪个|是多少)?",
        head,
    ):
        return _Topic(found[1], found[2], found[3], True, False)
    if found := re.fullmatch(
        rf"({_ZH}{{4,40}})的({_ZH}{{2,24}}?)(?:现在|目前|当前)?(?:定的|规定的)?"
        r"(?:是什么|是哪个|是多少|是什么样的)",
        head,
    ):
        who, field = found.groups()
        field = re.sub(r"^(?:当前|目前|现在)(?=.{2})", "", field)
        return _Topic(who, "", field, False, False)
    command = re.match(
        r"^(?:please )?(?:what is|what's|look up|find|show me|give me|quote|retrieve|tell me)"
        r" (?:the )?(?:current |applicable )?",
        head,
    )
    if not command:
        return None
    head = head[command.end() :]
    phrase = rf"({_EN})"
    if found := re.fullmatch(
        rf"{phrase} (?:at|of) {phrase} for (?:the )?{phrase}",
        head,
    ):
        field, owner, section = found.groups()
        return _Topic(owner, section, field, True, True)
    if found := re.fullmatch(
        rf"{phrase} for (?:the )?{phrase} (?:at|of) {phrase}",
        head,
    ):
        field, section, owner = found.groups()
        return _Topic(owner, section, field, False, True)
    return None


def _topic(query: str, day: str | None) -> _Topic | None:
    if day or len(query) > 240 or "\n" in query:
        return None
    q = _norm(query)
    head, *tails = [part.strip() for part in re.split(r"[?。,.!;]", q) if part.strip()] or [""]
    if not head or _UNSAFE.search(head) or _REVOKE.search(head):
        return None
    if re.search(
        r"比较|分别|以及|或者|排除|哪几|历史|旧版|原先|\b(?:both|compare|previous|except|exclude|history|originally)\b",
        head,
    ):
        return None
    if record := _active_record(head, tails):
        return record
    topic = _parse(q)
    if topic is None:
        return None
    named_section = bool(topic.section)
    # 只接受无业务限定的输出要求，不能抢先处理版本、权限、日期或缺证指令。
    for part in tails:
        if topic.english:
            if re.fullmatch(
                r"(?:quote|show|return|keep|include|give|copy) (?:the |that |this )?"
                r"(?:restriction|section|group|original|text|scope)(?: only)?"
                r"(?: and (?:omit|skip) (?:the )?other (?:group|section))?",
                part,
            ):
                continue
        else:
            if re.fullmatch(
                r"(?:并|同时)?(?:请|把)?(?:保留|附上|带上)?(?:范围|适用)?限制(?:也?抄下来)?", part
            ):
                continue
            if re.fullmatch(r"(?:其他|其余)(?:组别|分区|组)(?:不用|不要|不需要)", part):
                continue
            which = re.fullmatch(
                r"(?:请)?(?:只|仅)(?:找|查|给|取|看)(.{2,12}?)(?:这边)?的?原文", part
            )
            if which and (topic.section or topic.owner).endswith(which[1]):
                named_section = True
                continue
        return None
    # 无明确分区回指的普通“某某的字段是多少”不能触发选择。
    return topic if named_section else None


def wants(query: str, *, day: str | None = None) -> bool:
    """日期、版本变更、授权交由专门规则判断。"""
    return _topic(query, day) is not None


def _contains(part: str, line: str, english: bool) -> bool:
    return (
        bool(re.search(rf"(?<![\w-]){re.escape(part)}(?![\w-])", line)) if english else part in line
    )


def _subject(t: _Topic, line: str) -> str | None:
    """读取赋值主句里的分区，不能把取值里出现的地名当成分区。"""
    if t.english:
        pattern = (
            rf"(?:at )?{re.escape(t.owner)}[:,]? (?:the )?{re.escape(t.field)} "
            rf"for (?:the )?({_EN}) (?:is|was set to) .+"
        )
    else:
        pattern = rf"({_ZH}{{2,40}})的(?:当前|目前|现在)?{re.escape(t.field)}(?:定为|是|为|设为).+"
    found = re.fullmatch(pattern, line)
    if not found:
        return None
    # 机构前置的逗号仅分隔标题，取值部分不应包含另一个分区的赋值。
    tail = line[found.end(1) :]
    return (
        None
        if re.search(r"[:,()/、]|\b(?:but|while|whereas|only)\b|另|仅|除外", tail)
        else found[1]
    )


def _restricted(t: _Topic, line: str) -> str | None:
    """明确的限制语须附着在同一主语和原属性上。"""
    limit = (_LIMIT_EN if t.english else _LIMIT_ZH).search(line)
    if not limit:
        return None
    base = line[: limit.start()].strip()
    owner, field = re.escape(t.owner), re.escape(t.field)
    if t.english:
        pattern = (
            rf"(?:at )?{owner}[:,]? (?:(?:chose|selected|picked|set) .+ as (?:the )?{field}|"
            rf"(?:the )?{field} (?:is|was set to) .+)"
        )
    else:
        pattern = rf"{owner}的{field}(?:定为|是|为|设为|选定为).+"
    if re.search(
        r"[,():/、]|\b(?:but|while|whereas|only)\b|仅|另", base.removeprefix(t.owner).lstrip(",: ")
    ):
        return None
    return limit["who"] if re.fullmatch(pattern, base) else None


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """只从同一事项的明确分档中选取原文；目标撤回或有冲突时不拼接。"""
    topic = _topic(query, day)
    if not topic:
        return None
    target = topic.section or topic.owner
    found: dict[str, list[str]] = {}
    revocations: list[str] = []
    ambiguous = False
    for key, raw in rows.items():
        line = _norm(raw)
        revoked = _REVOKE.search(line)
        field = _contains(topic.field, line, topic.english)
        if revoked:
            if (
                not field
                and not _contains(target, line, topic.english)
                and not _contains(topic.owner, line, topic.english)
                and not re.search(r"全部|一切|所有|\b(?:all|everything)\b", line)
            ):
                continue
            # 没说清事项或机构的撤销信息，不能当作“别处分区的撤销”跳过。
            if not field or (topic.section and not _contains(topic.owner, line, topic.english)):
                ambiguous = True
            else:
                revocations.append(line)
            continue
        if not field or (topic.section and not _contains(topic.owner, line, topic.english)):
            continue
        if _UNSAFE.search(line) or re.search(r"[?;!。]|\.\s", line) or "\n" in raw:
            ambiguous = True
            continue
        name = _restricted(topic, line) if topic.limit else _subject(topic, line)
        if not name:
            ambiguous = True
            continue
        found.setdefault(name, []).append(key)
    if ambiguous or target not in found:
        return ()
    for line in revocations:
        affected = {n for n in found if _contains(n, line, topic.english)}
        if target in affected or len(affected) != 1:
            return ()
    if len(found[target]) != 1:
        return ()
    return tuple(found[target])
