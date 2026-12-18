"""按事项核对独家签批、权力流向与正式意见。只消费已授权的完整行。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from unicodedata import normalize

from dmsa.memory.kernel import authority_chain
from dmsa.memory.kernel import authority_followup as rights
from dmsa.memory.kernel import delegation_focus_office as office

_RULE = re.compile(
    r"授权|有权|决定权|签批|签字权|分工|签署权|唯一|移交|签署规则|签名规则|"
    r"\b(?:mandate|authori[sz]\w*|assignment|signing|signatory|signature|sole|"
    r"transfer|handover|approval rule)\b"
)
_RESULT = re.compile(
    r"签字|签发|签署|签报|定案|决定|选择|选了|意见|"
    r"\b(?:choice|selection|decision|submission|selected|signed|signature|approval|vote|resolution)\b"
)
_SIGNED = re.compile(
    r"签批|签字(?:的)?(?:定案|确认|选择)|新任签发|最终签字|签字选定|签署|正式签|签名|"
    r"\b(?:signed|signer|signing rule|signature|signatory|sign off)\b"
)
_BAD = re.compile(
    r"草案|草稿|讨论稿|提议|建议|匿名|示例|未签|没签|没有签|待签|拟定|如果|假如|"
    r"据说|传言|未确认|无效|代签|拒签|未获|仅供|未批准|并未|"
    r"\b(?:anonymous|draft|unsigned|proposal|proposed|suggests?|allegedly|unapproved|might|if|unless|not|never)\b"
)
_CN = r"[\w·-]{1,20}?"
_EN = r"[\w'-]+(?: [\w'-]+){0,2}?"
_SOLO = r"(?:唯一|独家|独自|独占|单独|最终|专属)"
_POWER = r"(?:决定权|签字权|签署权|审批权|签批权|裁决权|决策权)"
_JOB = r"(?:签批人|决定人|决策人|签署人|签字人|获授权的人|审批人)"
_DECIDE = r"(?:作出?|做出?)?(?:最终)?(?:决定|决策|拍板|裁定)"
_SIGN = r"(?:签字|签名|签批|签发|签署)"
_ENG_POWER = (
    r"(?:(?:the )?(?:sole |exclusive |final )?(?:authority|"
    r"signing rights?|decision power|final say))"
)


def intent(q: str) -> bool:
    """只接管同时问权力依据和所选结果的非个人事项。"""
    if office.standalone(q) or (office.trace(q) and office.succession(q) and _RESULT.search(q)):
        return True
    return bool(
        _RULE.search(q) and _RESULT.search(q) and not re.search(r"我(?:的|本人)|\b(?:my|me|i)\b", q)
    )


def _topic(q: str) -> str:
    """保留完整项目名和事项，拒绝仅按关键词交叉命中。"""
    head = re.split(r"[?。!]|\. ", q, maxsplit=1)[0]
    if re.search(r"[\u4e00-\u9fff]", head):
        head = re.sub(
            r"^(?:请|我要|我想)?(?:追溯|查验|查找|查询|查|关于|针对|核对|给出|问|提供)", "", head
        )
        return re.split(
            r"[,：:]|(?:现在|如今)?(?:听谁的|由谁)|(?:最[终后]|到底)?(?:选了|选的|选择了|定了|采用了|由谁)|"
            r"(?:依照|依据|根据|按|依)(?:本|这|现)|(?:的)?(?:签批规则|授权条款|唯一决定人|最后决定)",
            head,
            maxsplit=1,
        )[0]
    head = re.sub(
        r"^(?:trace|who has the last word on|"
        r"look up|find|show|check|regarding|for|on|about) (?:the )?",
        "",
        head,
    )
    head = re.sub(r"^(?:what|which) .+? (?:for|governs|applies to|determines) (?:the )?", "", head)
    head = re.sub(
        r"^(?:what|which) (?:is|was) (?:the )?(?:final |signed )?"
        r"(?:decision|choice|resolution) (?:on|about) (?:the )?",
        "",
        head,
    )
    return re.split(r",| (?:under|according to|based on) ", head, maxsplit=1)[0]


@dataclass(frozen=True)
class _Rule:
    """前任为空表示初始规则，同名表示确认续任。"""

    key: str
    person: str
    previous: str = ""


def _authority(key: str, text: str, topic: str) -> _Rule | None:
    """先限定事项再解析初始持有人、续任、移交及接手。"""
    item = re.escape(topic)
    if parsed := office.holder(item, text):
        return _Rule(key, *parsed)
    scope = rf"(?:(?:起初|最初|原先)?(?:关于|针对)?{item}(?:本轮|本次|当前)?(?:分工|安排)?|"
    scope += rf"(?:(?:this|current) (?:round|term) )?(?:(?:on the )?form )?for (?:the )?{item})"
    clause = re.sub(rf"^{scope}\s*[,：:]\s*", "", text)
    if clause == text:
        old = re.fullmatch(rf"(?:起初|原先|最初)?{item}(?:只归|只由|仅由)({_CN}){_DECIDE}", text)
        if not old:
            old = re.fullmatch(
                rf"(?:at the outset |initially |originally )?({_EN}) alone "
                rf"(?:decides?|decided) on (?:the )?{item}",
                text,
            )
        if not old:
            old = re.fullmatch(rf"{item}的(?:唯一|独家){_JOB}(?:为|是)({_CN})", text)
        if not old:
            old = re.fullmatch(
                rf"({_EN}) is the (?:only|sole) (?:signatory|approver|decision maker) "
                rf"for (?:the )?{item}",
                text,
            )
        return _Rule(key, old[1]) if old else None
    cn = rf"(?P<who>{_CN})"
    en = rf"(?P<who>{_EN})"
    for pattern in (
        rf"(?:仅有|仅|只有|唯有|只认|只承认){cn}(?:可以|能|可|拥有|享有|有权|有)?"
        rf"(?:{_SOLO})?(?:{_POWER}|{_DECIDE}|{_SIGN}(?:才算数|的决定|的定案|最终方案|确认)?)",
        rf"(?!.*(?:继续|仍然|仍))(?:由)?{cn}(?:一人|独自|单独)(?:负责)?(?:{_DECIDE}|{_SIGN})",
        rf"(?:{_SOLO})?{_POWER}(?:只在|属于|归|仅归){cn}(?:手里|手中)?",
        rf"(?:{_SOLO}){_JOB}(?:是|为){cn}",
        rf"(?:最终)?(?:决定|定案|方案)(?:须|必须|应当)由{cn}{_SIGN}",
        rf"only {en} (?:can|may|shall|has|has the authority to) "
        r"(?:decide|choose|sign off|sign(?: the final (?:selection|decision))?|final say)",
        rf"(?:the )?(?:sole|only|exclusive) (?:decision maker|approver|signatory) is {en}",
        rf"{en} (?:alone is authori[sz]ed to (?:choose|decide|sign)|is the sole signatory)",
        rf"(?:the )?final (?:choice|decision) belongs to {en} alone",
        rf"(?:a |the )?(?:final )?(?:decision|choice) (?:needs|requires) the signature of {en}",
        rf"only (?:a |the )?(?:choice|decision) signed by {en} counts",
    ):
        if match := re.fullmatch(pattern, clause):
            return _Rule(key, match["who"])
    keep = re.fullmatch(
        rf"({_CN})(?:继续|仍然|仍){_SOLO}{_DECIDE}|"
        rf"({_EN}) (?:retains|keeps) {_ENG_POWER}",
        clause,
    )
    if keep:
        name = keep[1] or keep[2]
        return _Rule(key, name, name)
    old_cn, new_cn = rf"(?P<old>{_CN})", rf"(?P<new>{_CN})"
    old_en, new_en = rf"(?P<old>{_EN})", rf"(?P<new>{_EN})"
    for pattern in (
        rf"{old_cn}(?:现已|已)?(?:把|将)?(?:{_SOLO})?{_POWER}(?:移交|转交|转|交接)给{new_cn}",
        rf"{new_cn}(?:已)?(?:接手|接管|接替){old_cn}的(?:{_SOLO})?{_POWER}",
        rf"(?:即日起)?由{new_cn}(?:接替|代替|替换){old_cn}{_DECIDE}",
        rf"{old_cn}(?:卸任|离任|退出),\s*由{new_cn}(?:一人|独自){_DECIDE}",
        rf"{_POWER}(?:已)?从{old_cn}(?:移交|转交|转)给{new_cn}",
        rf"{old_en} (?:has )?(?:handed|transferred|passed) {_ENG_POWER} to {new_en}",
        rf"{new_en} (?:has )?(?:taken over|takes over) from {old_en} as sole approver",
        rf"{new_en} (?:now )?has {_ENG_POWER} in place of {old_en}",
        rf"{old_en} (?:steps down|resigns) and {new_en} alone decides",
    ):
        if match := re.fullmatch(pattern, clause):
            return _Rule(key, match["new"], match["old"])
    return None


def _opinion(text: str, topic: str, person: str, signed: bool) -> bool:
    """签批查询只承认正式签署，普通意见也必须来自同一权利人。"""
    item, name = re.escape(topic), re.escape(person)
    if (
        _BAD.search(text)
        or re.search(r"[。;]|\.\s", text)
        or rights.VOID.search(text)
        or re.search(r"待定|未定|未确认|\b(?:pending|undecided|tbd)\b", text)
    ):
        return False
    if office.signed_choice(item, name, text):
        return True
    official = (
        rf"{name}(?:已|正式)?{_SIGN}(?:确认|批准|同意)?[,：: ]*{item}(?:选用|采用|选|定为|为|是).+",
        rf"{item}(?:已)?由{name}{_SIGN}(?:确认)?[,: ]*(?:选用|采用|定为|为).+",
        rf"{name} (?:has )?signed (?:off on )?(?:the )?(?:final )?(?:choice of |decision of )?"
        rf".+ (?:for|as) (?:the )?{item}",
    )
    ordinary = (
        rf"{name}(?:为|给){item}(?:选定|选择|挑选)了?.+",
        rf"{name}(?:签报|写道|在表上写道|的表上写着|提交了对)[,: ]*{item}"
        r"(?:的选择,)?[,]?(?:我选|选的是|选择|选|定为|采用).+",
        rf"{name}(?:填写|提交|选择|选定)的{item}(?:是|为).+",
        rf"(?:关于)?{item},\s*{name}(?:填了|写了|选了|选定|选择).+",
        rf"{name} (?:picked|chose|selected|submits?|submitted) .+ for (?:the )?{item}",
        rf"{name} (?:wrote|stated|said)[,: ]+(?:my )?choice for (?:the )?{item} is .+",
        rf"(?:on the form )?for (?:the )?{item}, {name} (?:selected|chose|checked the box for) .+",
    )
    return any(re.fullmatch(p, text) for p in (official if signed else official + ordinary))


def select(q: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """核对权限来源及每次交接，要求唯一且完整的生效证据。"""
    if (handoff := authority_chain.transfer(q, rows)) is not None:
        return handoff
    topic = rights.resolve_topic(q, rows, _topic(q))
    if not topic:
        return ()
    if len(topic) > 140:
        return None
    owner: _Rule | None = None
    chain: list[str] = []
    suspended = False
    transferred = False
    standalone = office.standalone(q) and not _RULE.search(q) and not office.trace(q)
    certified: dict[str, str] = {}
    votes: dict[str, str] = {}
    seen: set[str] = set()
    signed = bool(_SIGNED.search(q) or "签字" in q)
    for key, raw in rows.items():
        if "\n" in raw or re.search(r"[?？]", raw):
            continue
        text = normalize("NFKC", raw).casefold().replace("’", "'")
        text = re.sub('[“”"]', "", text).strip(" .。")
        if topic not in text and not rights.global_loss(text, owner.person if owner else ""):
            continue
        if rights.revoked(text, owner.person if owner else ""):
            suspended = True
            owner = None
            transferred = False
            chain.clear()
            votes.clear()
            certified.clear()
            seen.clear()
            continue
        renewed = rights.renewal(text)
        if suspended and renewed == text:
            continue
        if (
            standalone
            and not _BAD.search(text)
            and not re.search(r"[。;]|\.\s|待定|未定|\bpending\b", text)
            and office.decision(re.escape(topic), text)
        ):
            certified.setdefault(text, key)
        rule = _authority(key, renewed, topic)
        if not rule and rights.TRANSFER.search(text) and not _BAD.search(text):
            return ()
        if renewed != text:
            if not rule or rule.previous or _BAD.search(text):
                return ()
            suspended = False
            votes.clear()
            seen.clear()
            owner = None
            chain.clear()
            transferred = False
        if rule and not _BAD.search(text):
            if text in seen and owner and owner.person != rule.person:
                return ()
            if text in seen:
                continue
            seen.add(text)
            if re.search(r"和|与|、|\band\b|\bor\b", rule.person):
                return ()
            if rule.previous:
                if not owner or rule.previous != owner.person:
                    return ()
            elif owner and rule.person != owner.person:
                return ()
            if not owner or owner.person != rule.person:
                transferred = owner is not None
                chain.append(key)
            if not owner or owner.person != rule.person or rule.previous:
                votes.clear()
            strict = bool(
                re.search(
                    r"签批人|签字才|签署最终|签名的|必须由.+签|"
                    r"sign off|signature|signatory|signed by",
                    text,
                )
            )
            if strict and not signed:
                votes.clear()
            signed = signed or strict
            owner = rule
        elif owner and _opinion(text, topic, owner.person, signed):
            votes.setdefault(text, key)
    if suspended:
        return ()
    if (
        owner
        and re.search(r"本轮|本次|this (?:round|term)", q)
        and not owner.previous
        and re.search(r"起初|最初|原先|at the outset|originally|initially", rows[owner.key], re.I)
    ):
        return ()
    if office.succession(q) and not transferred:
        return ()
    if standalone and not owner and len(certified) == 1:
        return tuple(certified.values())
    if not owner or len(votes) != 1:
        return ()
    if transferred and office.trace(q):
        return (*chain, next(iter(votes.values())))
    return owner.key, next(iter(votes.values()))
