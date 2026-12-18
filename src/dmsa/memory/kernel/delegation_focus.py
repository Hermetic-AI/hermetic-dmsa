"""从已获准的短句中提取个人指派、角色权限与直授依据。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from unicodedata import normalize

from dmsa.memory.kernel import delegation_focus_choice as choice_focus
from dmsa.memory.kernel import delegation_focus_named as named_focus
from dmsa.memory.kernel import delegation_focus_office as office
from dmsa.memory.kernel import delegation_focus_sign as sign_focus
from dmsa.memory.kernel.verbatim_intent import clean_query

_SELF = re.compile(r"我(?!们)|\b(?:my|me|i)\b")
_JOB = re.compile(
    r"岗位|职务|职位|身份|委派|任命|委任|指派|角色|任职|何职|"
    r"\b(?:role|post|assignment|position|office|appointment|job|duty|assigned)\b"
)
_RIGHT = re.compile(
    r"授权|权限|权力|职权|特权|职责|有权|可执行|能做|允许|获准|"
    r"\b(?:rights?|authority|powers?|privileges?|permissions?|authori[sz]\w*|"
    r"allowed|permitted|access|granted|entitled|revoked|allow|may i do|can i do)\b"
)
_NEG = re.compile(
    r"不可|不再|不允许|无权|不能|禁止|不得|未获|未被|并非|不是|撤[回销]|收回|"
    r"解除|撤职|免去|取消|失效|卸任|暂停授权|"
    r"\b(?:no longer|not|never|cannot|can't|denied|forbidden|revoked?|"
    r"withdrawn|rescinded|cancelled|removed|lost|expired|suspended|prohibited)\b"
)
_ROLE = r"[\w-]+(?: [\w-]+){0,4}"
_TITLE = r"(?:role|post|office|position|assignment|job|duty station)"
_EN_ASSIGN = re.compile(
    rf"(?:my (?:(?P<org>.+?) )?{_TITLE} (?:is|was|became|changed to)|"
    r"i (?:am|was|have been)(?: (?:now |newly )?(?:assigned|appointed|named|designated|"
    r"elected|chosen|hired|promoted)(?: as)?)?|"
    r"(?P<issuer>.+?) (?:appointed|named|assigned|elected|designated) me(?: as| to)?)"
    rf" (?:the |an? )?(?P<title>{_ROLE})"
)
_CN_ASSIGN = re.compile(
    r"(?P<org>.*?)(?:我(?:被任命|被委派|被指派|被|获|现|改|受聘|受命)?(?:担任|出任|任职为|任|是|为|"
    r"改任|指派为|委派为)|(?:委任|任命|聘任|聘|安排|委派|指定|指派|分配|分给)"
    r"我(?:担任|出任|作为|为|做|在)?|(?:我的)?(?:岗位|角色|身份|职务|职位|定岗)"
    r"(?:是|为|改为|变更为)|指派(?:为)?)"
    r"(?P<title>[\w-]+?)(?:席位|一职)?"
)
_EN_POWER = re.compile(
    r"(?P<who>.+?) (?:can|may|shall|is allowed to|is permitted to|is authori[sz]ed to|"
    r"has (?:the )?(?:authority|right|permission) to|is responsible for) (?P<action>.+)"
)
_CN_POWER = re.compile(
    r"(?P<who>.+?)(?:获授权(?:可|能)?|被授权|有权|允许|获准|可以|可|能|负责|享有)"
    r"(?P<action>.+)"
)
_PROJECT = re.compile(
    r"\bproject (?!appointment|role|permission|assignment|"
    r"authority|rights?|is\b)([\w-]+)\b|([\w-]+)项目"
)
_PREFIX = re.compile(
    r"^(?:project ([\w-]+)[:，,] "
    r"|(?:in|for|on|at|under) (?:the )?(?:project )?([\w-]+)(?: project)?[,，:]? |"
    r"(?:在|于)?([\w-]+?项目)(?:中|内|下)?[，,:：]?)"
)


def _text(value: str) -> str:
    """统一标点与大小写，保留词界。"""
    return " ".join(normalize("NFKC", value).casefold().replace("’", "'").split()).strip(
        " 。.！!?？"
    )


def wants(query: str, *, day: str | None = None) -> bool:
    """预筛个人权限、具名委托和决定查询，日期型问句交由时效模块。"""
    q = _text(clean_query(query))
    if choice_focus.intent(q) and not named_focus.dated(q.replace("生效", "")):
        return True
    if named_focus.dated(q):
        return False
    if office.signed_only(q) or sign_focus.intent(q) or named_focus.intent(q):
        return True
    if re.search(r"\bmy [\w-]+['’]s\b|我的(?:同事|朋友|下属|同学)|我(?:能|可以)?查[看询]", q):
        return False
    return bool(
        _SELF.search(q)
        and _RIGHT.search(q)
        and (
            _JOB.search(q)
            or re.search(
                r"权限|授权|有权|获准|被允许|\b(?:permissions?|authority|rights?|allowed|granted|authori[sz]\w*|revoked)\b",
                q,
            )
        )
    )


@dataclass(frozen=True)
class _Fact:
    """只存当前请求内的原件键和关联字段。"""

    key: str
    scope: str
    role: str
    action: str
    negative: bool


def _clean(scope: str) -> str:
    """去掉范围连接词，不对职位做子串或模糊比较。"""
    name = re.sub(r"^(?:我在|在|于|我的|the |in |for |project )", "", scope).strip(" ,:，的")
    return name.removesuffix(" project")


def _parse(key: str, line: str) -> _Fact | None:
    """按完整语句识别人称，不从他人陈述中截出我的授权。"""
    if "\n" in line or re.search(r"[?？]", line):
        return None
    text = _text(line)
    personal = text.startswith("我在")
    prefix = _PREFIX.match(text)
    scope = ""
    if prefix:
        scope = _clean(prefix[1] or prefix[2] or prefix[3])
        text = text[prefix.end() :].strip()
        if personal:
            text = "我" + text
    if not text or re.search(r"[。;；]|\b(?:if|unless|might|could)\b|如果|假如|拟任|可能", text):
        return None
    tail = re.search(r" (?:in|for|on|at) (?:the )?(?:project ([\w-]+)|([\w-]+) project)$", text)
    if tail:
        scope = tail[1] or tail[2]
        text = text[: tail.start()]
    neg = bool(_NEG.search(text))
    if neg:
        if _SELF.search(text) and not (
            _JOB.search(text)
            or _RIGHT.search(text)
            or re.search(
                r"不再担任|不再是|不是|免去|撤职|撤任|被撤|撤销|不得|不能|不可|无权|不再可|撤回|"
                r"\b(?:may|cannot|can|assigned|removed|lost|no longer (?:an? |the ))\b",
                text,
            )
        ):
            return None
        text = re.sub(r"\b(?:can(?:not|'t)|may not)\b", "can", text)
        text = re.sub(r"\b(?:no longer |not )", "", text)
        text = re.sub(r"不再|不得|无权|不能|不可|不允许", "可", text)
        revoked = re.fullmatch(
            r"(?:the )?(.+?)(?:'s)? (?:authority|permission|access|right).*? (?:is|was|has been) "
            r"(?:revoked|withdrawn|cancelled)",
            text,
        )
        cancel = re.fullmatch(r"(?:撤销|撤回|取消|收回)(.+?)(?:的)?(?:授权|权限|资格|许可).*", text)
        withdrawal = revoked or cancel
        if not _SELF.search(text) and withdrawal:
            return _Fact(key, scope, withdrawal[1], "*", True)
        if _SELF.search(text):
            return _Fact(key, scope, "", "*", True)
    direct = re.fullmatch(
        r"(?:i (?:am |was |have been )?(?:authori[sz]ed|permitted|allowed|"
        r"granted permission|granted access) to |"
        r"i have (?:the )?(?:authority|right|permission) to |(?:我)?(?:被授权|获准|获授权|有权)|"
        r"(?:授权|允许|准许)我(?:可以|可)?)(.+)",
        text,
    )
    if direct:
        return _Fact(key, scope, "", direct[1], neg)
    revoked_role = re.fullmatch(
        r"(.+?)(?:的)?(?:权限|授权|许可)(?:已)?(?:被)?(?:收回|撤销|撤回|取消|失效)", text
    )
    if revoked_role:
        return _Fact(key, scope, revoked_role[1], "*", True)
    if neg and text.startswith("禁止"):
        return _Fact(key, scope, text[2:], "!", True)
    grant = _EN_POWER.fullmatch(text) or _CN_POWER.fullmatch(text)
    if grant:
        who = re.sub(r"^(?:the |an? )", "", grant["who"]).removesuffix("已")
        if who in ("我", "i"):
            who = ""
        return _Fact(key, scope, who, grant["action"], neg)
    match = _EN_ASSIGN.fullmatch(text) or _CN_ASSIGN.fullmatch(text)
    if match:
        if re.search(
            r"\b(?:travel[l]?ing|going|working|planning|waiting|looking)\b", match["title"]
        ):
            return None
        org = match["org"] or match.groupdict().get("issuer") or ""
        if re.search(r"他的|她的|他们|同事|别人|的$|\b(?:his|her|their)\b", org):
            return None
        return _Fact(key, scope or _clean(org), match["title"], "", neg)
    return None


def _in_query(scope: str, q: str) -> bool:
    """英文范围用完整词，中文项目用显式项目名。"""
    if scope.isascii():
        return bool(re.search(r"(?<!\w)" + re.escape(scope) + r"(?!\w)", q))
    if scope.endswith("项目"):
        return bool(
            re.search(r"(?:^|在|的|关于|请列|查|给|问|于|请问|看|[，, ])" + re.escape(scope), q)
        )
    return scope in q


def _matches(q: str, action: str) -> bool:
    """询问一项具体操作时，不能用另一项权限代答。"""
    match = re.search(
        r"\b(?:am i (?:allowed|authori[sz]ed)|do i have permission) to (.+)$|"
        r"我(?:是否|还|仍|现在)*(?:有权|获准|被允许)(.+?)(?:吗|么)?$",
        q,
    )
    if not match:
        return True
    target = match[1] or match[2]
    return target == action or target in ("做什么", "执行什么操作", "do what")


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """按最新指派和精确角色返回完整依据，撤回或缺环时拒绝交付。"""
    if not wants(query, day=day):
        return None
    q = _text(clean_query(query))
    if office.signed_only(q) and day is not None:
        return ()
    if (receipt := office.receipt(q, rows)) is not None:
        return receipt
    if choice_focus.intent(q):
        return choice_focus.select(q, rows)
    selected = named_focus.select(q, rows)
    if selected is not None:
        return selected
    if sign_focus.intent(q):
        return sign_focus.select(q, rows)
    facts = [item for k, v in rows.items() if (item := _parse(k, v))]
    if not facts:
        return (
            () if rows and any(_JOB.search(v) or _RIGHT.search(v) for v in rows.values()) else None
        )
    scopes = {f.scope for f in facts if f.scope}
    named = {s for s in scopes if _in_query(s, q)}
    explicit = bool(_PROJECT.search(q))
    if len(named) > 1 or (not named and len(scopes) > 1):
        return ()
    scope = next(iter(named or scopes), "")
    if (
        scope
        and not named
        and (explicit or re.search(r"\bmy [\w-]+ (?:role|post|position|office|job)\b", q))
    ):
        return ()
    local = [f for f in facts if not f.scope or f.scope == scope]
    assignments = [f for f in local if not f.action]
    direct = [f for f in local if not f.role]
    if (
        direct
        and direct[-1].negative
        and (not assignments or local.index(assignments[-1]) < local.index(direct[-1]))
    ):
        return ()
    if direct and not direct[-1].negative and (not assignments or not _JOB.search(q)):
        return (direct[-1].key,) if _matches(q, direct[-1].action) else ()
    if not assignments:
        return ()
    assigned = assignments[-1]
    role_query = re.search(
        r"\bas (?:an? |the )?([\w-]+)(?:[,.?]|$)|作为([\w-]+?)(?:时|的|我|[，,])", q
    )
    if role_query and (role_query[1] or role_query[2]) != assigned.role:
        return ()
    if assigned.negative:
        return ()
    grants = [f for f in local if f.role == assigned.role and f.action]
    if grants and any(
        f.action == "!" and f.role == assigned.role + grants[-1].action
        for f in local[local.index(grants[-1]) + 1 :]
    ):
        return ()
    if any(f.scope for f in grants):
        grants = [f for f in grants if f.scope or f.negative]
    if not grants or grants[-1].negative or not _matches(q, grants[-1].action):
        return ()
    return assigned.key, grants[-1].key
