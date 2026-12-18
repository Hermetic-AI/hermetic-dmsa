"""在短原件窗口内核对唯一授权链。简称只能对应唯一实名。"""

import re
from collections.abc import Mapping

from dmsa.memory.kernel import delegation_focus_office as office
from dmsa.memory.kernel.authority_followup import VOID

_CN = r"[一-鿿·]{2,5}?"
_EN = r"[a-z'-]+(?: [a-z'-]+)??"
_GRANT = (
    rf"(?P<item>[一-鿿]{{2,16}}?)的唯一审批权原属(?P<name>{_CN})",
    rf"(?P<item>[一-鿿]{{2,16}}?)(?:只能由|一直由|原由)(?P<name>{_CN})(?:独自)?(?:批准|审批|决定)",
    rf"(?P<item>[一-鿿]{{2,16}}?)审批权只属于(?P<name>{_CN})",
    rf"(?P<name>{_EN}) (?:alone could (?:choose|approve)|"
    r"had sole approval of|held sole authority over) "
    r"(?:(?:the|a) )?(?P<item>[a-z -]+)",
    rf"only (?P<name>{_EN}) held authority to approve "
    r"(?:(?:the|a) )?(?P<item>[a-z -]+)",
)
_TRANSFER = (
    rf"(?P<old>{_CN})(?:离岗时|卸任时|签字)?(?:将|把)(?P<item>[一-鿿]{{2,16}}?)"
    rf"(?:审批权|决定权|权限)(?:完整|正式)?(?:移交|交给|转交)给?(?P<new>{_CN})",
    rf"(?P<old>{_EN}) (?:formally )?(?:transferred|passed|signed) (?:all )?"
    rf"(?P<item>[a-z -]+?) (?:approval|authority) (?:over )?to (?P<new>{_EN})",
)
_SIGN = (
    rf"(?P<actor>{_CN})(?:接手后|接任后)?签(?:字(?:确定|定为|选用|选定)|署|发)(?P<value>.+)",
    rf"(?P<actor>{_EN}) signed (?:the final (?:choice of|card for)|a plan for|for) (?P<value>.+)",
)
_BAD = re.compile(
    r"草案|讨论|提议|建议|尚未|代签|暂定|仅限|生效|[?？;；]|\.\s|。|"
    r"\b(?:draft|pending|if|not|never|suggested|proposed|unless|effective|until|from)\b"
)


def _matches(patterns: tuple[str, ...], text: str) -> re.Match[str] | None:
    """要求整条符合，避免截取否定句中的片段。"""
    return next((m for p in patterns if (m := re.fullmatch(p, text))), None)


def _same(short: str, full: str, other: str) -> bool:
    """只允许唯一英文名的省略姓氏写法。"""
    return short == full or (
        short.isascii() and full.startswith(short + " ") and other.split()[0] != short
    )


def _linked(item: str, moved: str, query: str) -> bool:
    """授权事项可以省略属性尾词，交接不能改变对象。"""
    if not item.isascii():
        return moved in item and len(moved) >= 2 and moved in query
    if moved == "that":
        return True
    primary = item.split()[0]
    return moved in (item, primary) or (moved == primary + "-setting" and "schedule" in item)


def transfer(query: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """仅在明确追溯原授权、交接和继任者签字时核对省略式链条。"""
    if not office.trace(query) or not office.succession(query):
        return None
    if not re.search(r"排除离任者|exclude former-holder comments", query):
        return None
    if re.search(r"截至|只限|历史|生效|\b(?:before|after|as of|until|only for)\b", query):
        return ()
    events = [(key, text.casefold().strip(" 。.")) for key, text in rows.items()]
    if not events or not (grant := _matches(_GRANT, events[0][1])):
        return None
    if len(events) < 3 or not (move := _matches(_TRANSFER, events[1][1])):
        return ()
    old, new = grant["name"], move["new"]
    if not old.isascii() and re.search("和|或|与|及|、", old + new):
        return ()
    if (
        old == new
        or not _same(move["old"], old, new)
        or not _linked(grant["item"], move["item"], query)
        or any(VOID.search(text) for _, text in events)
        or any(_BAD.search(text) for _, text in events[:2])
    ):
        return ()
    if old.isascii():
        wanted = re.search(r"\b(?:for|about|on) (?:the )?([a-z -]+?)(?:[.,;?]|$)", query)
        if wanted and wanted[1] != grant["item"]:
            return ()
        if re.search(r"\b(?:except|unless|without|not signed|not the)\b", query):
            return ()
    if not grant["item"].isascii() and re.search("另|其他|别处", query):
        return ()
    who = re.search(r"\b([a-z-]+)'s signed\b", query.replace("successor's signed", ""))
    if who and not _same(who[1], new, old):
        return ()
    chosen = []
    for key, text in events[2:]:
        if signed := _matches(_SIGN, text):
            if _BAD.search(text) or not _same(signed["actor"], new, old):
                return ()
            if re.search(
                r"另一个|其他|别处|撤|移交|转交|\b(?:other|unrelated|transferred)\b",
                signed["value"],
            ):
                return ()
            chosen.append(key)
        elif not re.fullmatch(
            rf"(?:离岗后的)?{re.escape(old)}(?:离任后|卸任后|离开后|随后|后来)?"
            r"(?:又|还|仍)?(?:建议|提议|主张|推荐|说).+|"
            rf"(?:(?:after leaving|after stepping down), )?(?:{re.escape(old)}|"
            rf"{re.escape(old.split()[0])}) (?:later )?"
            r"(?:recommended|suggested|urged|argued for|asked for|pressed for) .+",
            text,
        ) or re.search(r"签|授权|移交|[。;；]|\b(?:signed|authority|transferred)\b", text):
            return ()
    return (events[0][0], events[1][0], chosen[0]) if len(chosen) == 1 else ()
