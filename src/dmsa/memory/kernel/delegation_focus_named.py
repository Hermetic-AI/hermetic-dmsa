"""具名授权按授予人、受托人、场所和动作核对，只返回输入行键。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from unicodedata import normalize

_DATE = re.compile(
    r"日期|生效|截至|有效|到期|起效|自何|何日|当时|何时|哪日|指定日|哪天|当日|当天|今天|明天|昨天|\d{1,4}[-/.年月]\d|"
    r"\d+[年月日号]|[一二三四五六七八九十]+月|"
    r"\b(?:date|day|applicable|valid|effective|expires?|as of|today|yesterday|tomorrow|"
    r"january|february|march|april|may \d|june|july|august|september|october|november|december)\b"
)
_CN_VERB = r"(?:授权|允许|委托|许可|准许|委派|指派|批准)"
_EN_VERB = (
    r"(?:authori[sz](?:e[sd]?|ing)|allow(?:s|ed|ing)?|permit(?:s|ted|ting)?|"
    r"grant(?:s|ed|ing)?|let(?:s|ting)?)"
)
_CUE = re.compile(
    rf"转授权|{_CN_VERB}|撤回|撤销|权限|"
    rf"\b(?:{_EN_VERB}|permission|delegation|delegated|revocation|revoked?)\b"
)
_CN_REVOKE = r"(?:撤销|撤回|收回|取消|终止|禁止|(?:并未|不再|未|不)(?:允许|授权|委托|许可))"
_EN_REVOKE = (
    r"(?:revokes?|revoked|withdrew|withdraws?|rescinded|cancelled|forbids|"
    r"(?:no longer |(?:does|did) not )(?:allows?|permits?|authori[sz]es?))"
)
_TRANSFER = re.compile(
    r"[,， ]*(?:(?:可|可以|允许|有权)(?:再)?转(?:授权|委托)|"
    r"with (?:the )?(?:power|permission|right|authority) to (?:re)?delegate|"
    r"(?:and )?(?:can|may) (?:re)?delegate)$"
)
_DENY_TRANSFER = re.compile(
    r"[,， ]*(?:(?:不得|不可|禁止|不允许)转(?:授权|委托)|"
    r"without (?:the )?(?:power|permission|right|authority) to delegate|"
    r"(?:and )?(?:cannot|may not) delegate)$"
)


def dated(q: str) -> bool:
    """日期和有效期的选择交给日期模块。"""
    return bool(_DATE.search(q))


def _text(s: str) -> str:
    """保留词界，统一中英文标点、大小写和空格。"""
    return " ".join(normalize("NFKC", s).casefold().replace("’", "'").split()).strip(" .。?!")


@dataclass(frozen=True)
class _Ask:
    """空受托人表示询问获授者，非空中介表示追问转委托链。"""

    giver: str
    actor: str
    action: str
    site: str = ""
    via: str = ""
    status: bool = False


def _question(q: str) -> _Ask | None:
    """从不同问法识别参与方，不从答案反推查询。"""
    if not _CUE.search(q) or len(q) > 512:
        return None
    head = re.split(r"[?。!]|\. ", q, maxsplit=1)[0]
    head = re.sub(r"^(?:请|帮我)?(?:查询|查找|查|核对|查看|问|给出|显示)", "", head)
    cn = re.fullmatch(
        r"(.+?)(?:经由|通过|经)(.+?)(?:从|向)(.+?)(?:取得|获得|得到|获准)"
        r"(?:在|去)?(?:哪(?:个|一|些)?(?:场所|地点|场馆|[\w])|哪里)(.+?)(?:的)?(?:权限|授权|许可)?",
        head,
    )
    if cn:
        return _Ask(cn[3], cn[1], cn[4], via=cn[2])
    en = re.fullmatch(
        r"(?:where|at which \w+) (?:can|may) (.+?) (.+?) "
        r"(?:under |by |with )?(?:the )?(?:delegation |permission |grant )?"
        r"from (.+?) (?:via|through) (.+)",
        head,
    )
    if en:
        return _Ask(en[3], en[1], en[2], via=en[4])
    place = re.match(r"^(?:在|于)([^,]+),\s*", head)
    if place:
        head = head[place.end() :]
    who = re.fullmatch(rf"(.+?){_CN_VERB}(?:给)?(?:谁|哪位|何人)(?:在(.+?)[, ])?(.+)", head)
    if who:
        return _Ask(who[1], "", who[3].removeprefix("在"), place[1] if place else who[2] or "")
    by = re.fullmatch(rf"(?:who|whom) (?:did|does|has|can) (.+?) {_EN_VERB} (?:to )?(.+)", head)
    if by:
        action, site = _area(by[2])
        return _Ask(by[1], "", action, site)
    passive = re.fullmatch(rf"(?:who|whom) (?:was|is|has been) {_EN_VERB} by (.+?) to (.+)", head)
    if passive:
        action, site = _area(passive[2])
        return _Ask(passive[1], "", action, site)
    status = bool(
        re.search(r"决定|撤销|最新|状态|撤回|\b(?:decision|status|latest|revoked|withdrawn)\b", q)
    )
    pair = re.fullmatch(
        rf"(.+?)(?:给|对|向|{_CN_VERB})(.+?)在(.+?)(?:的)?(?:授权|许可|委托|权限|决定)(?:状态)?",
        head,
    )
    if pair:
        return _Ask(pair[1], pair[2], pair[3], status=status)
    decision = re.search(
        r"(?:decision|grant|permission|authorization) (?:by|from) (.+?) "
        rf"(?:(?:about|on|regarding) )?(?:{_EN_VERB}|for) ([\w'-]+) (?:to )?(.+)",
        head,
    )
    if decision:
        action, site = _area(decision[3])
        return _Ask(decision[1], decision[2], action, site, status=status)
    return None


def _area(phrase: str) -> tuple[str, str]:
    """分离英文动作和场所。"""
    parts = re.split(r" (?:at|in|inside) (?:the )?", phrase, maxsplit=1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def intent(query: str) -> bool:
    """预筛明确具名的授权问题。"""
    return _question(query) is not None


@dataclass(frozen=True)
class _Grant:
    """一条授权事件，地点保持分立。"""

    key: str
    giver: str
    actor: str
    sites: frozenset[str]
    revoked: bool
    transfer: bool


def _event(key: str, line: str, ask: _Ask) -> _Grant | None:
    """逐项验证动作和场所，否定转授不等同撤销本人使用权。"""
    if "\n" in line or re.search(r"[?？]", line):
        return None
    text = _text(line)
    if re.search(r"[。;；]|\b(?:if|unless|might|could)\b|如果|假如|可能", text):
        return None
    if not _CUE.search(text) and not re.search(rf"{_CN_REVOKE}|\b{_EN_REVOKE}\b", text):
        return None
    passive = re.fullmatch(
        rf"([\w'-]+) (?:was|is|has been) (not )?({_EN_VERB}) by ([\w'-]+) to (.+)", text
    )
    if passive:
        verb = "revoked" if passive[2] else passive[3]
        text = f"{passive[4]} {verb} {passive[1]} to {passive[5]}"
    text = re.sub(
        r"^(\w+) (?:revoked|withdrew|rescinded) (\w+)'s (?:permission|right) to ",
        r"\1 revoked \2 to ",
        text,
    )
    denied = _DENY_TRANSFER.search(text)
    flag = denied or _TRANSFER.search(text)
    if flag:
        text = text[: flag.start()]
    cn = re.fullmatch(
        rf"([\w-]+?)({_CN_REVOKE}|{_CN_VERB})(?:了)?(?:给|对|向)?([\w-]+?)在(.+)", text
    )
    if cn:
        revoked = bool(re.fullmatch(_CN_REVOKE, cn[2]))
        body = re.sub(r"的(?:授权|权限|许可|委托)$", "", cn[4]) if revoked else cn[4]
        if not body.endswith(ask.action):
            return None
        site = body.removesuffix(ask.action)
        if not ask.site and not ask.via and site:
            return None
        giver, actor = cn[1], cn[3]
    else:
        en = re.fullmatch(
            rf"([\w'-]+(?: [\w'-]+){{0,3}}?) ({_EN_REVOKE}|{_EN_VERB}) "
            r"(?:(?:the )?(?:permission|authorization|grant) for )?"
            r"(.+?) (?:(?:the )?(?:right|permission) )?to (.+)",
            text,
        )
        if not en:
            return None
        action, site = _area(en[4])
        if action != ask.action:
            return None
        giver, actor = en[1], en[3]
        revoked = bool(re.fullmatch(_EN_REVOKE, en[2]))
    sites = frozenset(re.split(r"和|及|、|与| and |, ", site))
    return _Grant(key, giver, actor, sites, revoked, bool(flag and not denied))


def select(q: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """对每个有向授权关系和场所应用最后决定，整链必须同时成立。"""
    ask = _question(q)
    if not ask:
        return None
    current: dict[tuple[str, str, str], _Grant] = {}
    for key, line in rows.items():
        event = _event(key, line, ask)
        if event and event.giver in (ask.giver, ask.via):
            for site in event.sites:
                current[event.giver, event.actor, site] = event
    answers: set[tuple[str, ...]] = set()
    for (giver, actor, site), event in current.items():
        if (ask.actor and actor != ask.actor) or (ask.site and site != ask.site):
            continue
        if not event.revoked and any(current.get((giver, actor, s)) != event for s in event.sites):
            continue
        if not ask.via:
            if giver == ask.giver and (ask.status or not event.revoked):
                answers.add((event.key,))
            continue
        parent = current.get((ask.giver, ask.via, site))
        if (
            giver == ask.via
            and site
            and parent
            and parent.transfer
            and not parent.revoked
            and not event.revoked
            and len({ask.giver, ask.via, actor}) == 3
            and event.sites <= parent.sites
            and all(current.get((ask.giver, ask.via, s)) == parent for s in parent.sites)
        ):
            answers.add((parent.key, event.key))
    return next(iter(answers)) if len(answers) == 1 else ()
