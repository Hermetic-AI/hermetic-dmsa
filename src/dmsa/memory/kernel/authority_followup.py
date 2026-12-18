"""按事项识别撤权对象。无法确认否定对象时不采纳后续普通签字。"""

import re
from collections.abc import Mapping

_CN_LOSS = r"(?:无权|不再|不得签|(?:无|没有|失去|不具备)(?:签字|签署|决定|审批|签批)权)"
_EN_LOSS = (
    r"(?:no longer|has no (?:decision authority|authority|signing rights?)|cannot sign|"
    r"has lost (?:all signing rights|authority|signing rights?))"
)
_CANCEL = r"(?:revoked|withdrawn|rescinded|void|cancelled|canceled)"
VOID = re.compile(
    rf"失去全部签字权|撤销|撤回|撤职|收回|作废|取消|禁止|失效|{_CN_LOSS}|\b(?:{_CANCEL}|{_EN_LOSS})\b"
)
_DENIED = re.compile(
    r"^(?:现任|原任)?([\u4e00-\u9fff·]{2,8}?)(?:本人)?[, :]?"
    rf"(?:目前|现在|暂时|当前|从即日起|即日起)?(?:现已|已经|已|现)?{_CN_LOSS}"
)
_ENGLISH = re.compile(
    r"^([a-z'-]+(?: [a-z'-]+){0,2}?)(?: (?:now |currently )?(?:is |has |can )?"
    rf"{_EN_LOSS}|'s (?:authority|signing rights?) (?:was |were |has been |have been )?"
    rf"{_CANCEL})\b"
)
TRANSFER = re.compile(r"移交|转交|交接|接替|接手|\b(?:transferred|handed over|took over)\b")
_RENEW = re.compile(r"重新(?:只|仅)?授权|再次授权|明确恢复授权|\bre-?authori[sz]ed\b")


def renewal(text: str) -> str:
    """只用明示重新授权开启新的签字期。"""
    return _RENEW.sub(lambda m: "只授权" if not m[0].isascii() else "authorized", text, count=1)


def revoked(text: str, owner: str) -> bool:
    """仅忽略能单独识别为另一人的无权陈述。"""
    text = re.sub(r"(?<=[\u4e00-\u9fff,])\s+(?=[\u4e00-\u9fff])", "", text)
    if not VOID.search(text):
        return False
    actor = _DENIED.match(text) or _ENGLISH.match(text)
    if not actor or VOID.search(text, actor.end()):
        return True
    if actor[1] == owner or re.search(
        r"和|与|及|、|权限|授权|签字权|审批权|决定权|\band\b", actor[1]
    ):
        return True
    if owner.isascii():
        return owner in actor[1].split() or actor[1].endswith(" " + owner)
    return actor[1].endswith(owner)


def global_loss(text: str, person: str) -> bool:
    """未指定事项的全局失权也要阻止现任继续签署，禁止姓名部分匹配。"""
    if not person:
        return False
    return bool(
        re.fullmatch(
            rf"{re.escape(person)}(?:已|已经)?(?:无权签字|失去全部签字权|不再有签字权|"
            r"的全部签字权已撤销| (?:can no longer sign|has lost all signing rights|cannot sign))",
            text,
        )
    )


def resolve_topic(q: str, rows: Mapping[str, str], default: str) -> str:
    """询问简写事项时，只有唯一的完整授权名称可以扩展，后续仍须全名比对。"""
    head = re.split(r"[?。!]|\.\s", q, maxsplit=1)[0].casefold()
    zh = re.fullmatch(
        r"(?:请)?(?:查找|查|找|核对|查询|附|提供)([一-鿿]{2,32}?)(?:的)?"
        r"(?:授权条款|审批权限?|权限|原授权|授权规则)(?:原文)?[和及与、].+",
        head,
    )
    en = re.fullmatch(
        r"(?:which ([a-z-]+) was signed, (?:and )?.+|"
        r"find the approved ([a-z-]+) and the rule .+|quote the signed ([a-z-]+) and .+)",
        head,
    )
    if not (zh or en):
        return default
    label = zh[1] if zh else next(x for x in en.groups() if x) if en else ""
    candidates = set()
    for raw in rows.values():
        line = raw.casefold().strip(" .。")
        grant = re.fullmatch(
            r"[一-鿿·]{2,8}拥有决定(.+?)的唯一权限|"
            r"[a-z'-]+(?: [a-z'-]+){0,2} alone has authority over (.+)",
            line,
        )
        if grant:
            full = grant[1] or grant[2]
            if full == label or full.endswith((" " if en else "") + label):
                candidates.add(full)
    return next(iter(candidates)) if len(candidates) == 1 else label if not candidates else ""
