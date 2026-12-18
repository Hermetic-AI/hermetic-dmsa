"""解析事项前置的正式定案、初始授权和交接记录，不推定作者权限。"""

import re
from collections.abc import Mapping

_ORIGIN = re.compile(
    r"(?:最初|原始|起初|原有|原)(?:的)?(?:授权|任命|委任|委托|决定权)|"
    r"\b(?:original|initial|first) (?:mandate|appointment|grant|authority|authorization)\b"
)
_HANDOVER = re.compile(r"移交|转交|交接|接任|继任|新任|\b(?:transfer|handover|successor)\b")
_OFFICIAL = re.compile(
    r"正式签(?:字|署|发|批)|签字(?:确认|定案)|"
    r"\bsigned (?:final )?(?:decision|resolution|approval|ruling)\b"
)
_REQUIRE = re.compile(
    r"只(?:接受|认|取|看)|必须|须有|仅限|仅认可|"
    r"\b(?:only|must|required|counts|accept|require)\b"
)


def trace(q: str) -> bool:
    """只在明确索取原授权时要求返回起始证据。"""
    return bool(_ORIGIN.search(q))


def succession(q: str) -> bool:
    """要求移交时，续任或单条初始授权不能替代。"""
    return bool(_HANDOVER.search(q))


def standalone(q: str) -> bool:
    """仅限带独立事项标题并指明只接受签署定案的业务请求。"""
    return bool(
        _OFFICIAL.search(q)
        and _REQUIRE.search(q)
        and "?" in q
        and re.search(r"^[^?。.!]{1,140}(?:。|\.\s)", q)
    )


def decision(item: str, text: str) -> bool:
    """无具名授权时只认事项和正式签字同时存在的原件。"""
    return bool(
        re.fullmatch(
            rf"{item}(?:已|现已)?(?:有|获|经)?正式签(?:字|署|发|批)(?:确认|定案)?[,:]\s*.+|"
            rf"(?:a |the )?signed (?:final )?(?:decision|resolution|approval|ruling) "
            rf"(?:for|on) (?:the )?{item}(?: to |[,:] ).+",
            text,
        )
    )


def holder(item: str, text: str) -> tuple[str, str] | None:
    """精确关联事项和权限方向，返回现任与必要的前任。"""
    cn = r"[\w·-]{1,20}?"
    en = r"[\w'-]+(?: [\w'-]+){0,2}?"
    title = rf"(?:the )?{item}"
    for pattern in (
        rf"({cn})将{item}(?:的)?(?:审批权|决定权|签字权)(?:正式|完整)?移交给?({cn})",
        rf"{item}(?:的)?(?:决定权|签字权|审批权)(?:现已|已|正式)?"
        rf"(?:从|由)({cn})(?:全部|正式)?(?:交|移交|转交|转)给({cn})",
        rf"(?:all |sole )?(?:authority|signing rights|decision power) (?:over|for|on) "
        rf"{title} (?:has |have |was |is )?(?:been )?(?:passed|transferred|handed over) "
        rf"from ({en}) to ({en})",
    ):
        if match := re.fullmatch(pattern, text):
            return match[2], match[1]
    for pattern in (
        rf"({cn})拥有决定{item}的唯一权限",
        rf"{item}的唯一审批权原属({cn})",
        rf"({en}) alone has authority over {title}",
        rf"{item}(?:最初|起初|原先|仅|只|最初只)(?:授权|委任|指定)({cn})"
        r"(?:一人|独自|单独|全权)(?:作出?|做出?)?(?:最终)?(?:决定|拍板|签署|审批)",
        rf"({en}) (?:originally |initially )?(?:had|has|held|holds) "
        rf"(?:sole|exclusive) authority (?:over|for|on) {title}",
        rf"only ({en}) (?:may|can|shall) (?:choose|decide|sign off on|approve) (?:on )?{title}",
    ):
        if match := re.fullmatch(pattern, text):
            return match[1], ""
    return None


def signed_choice(item: str, name: str, text: str) -> bool:
    """签署动作必须由当前在任者作出，不接受署名相近或不同事项。"""
    return bool(
        re.fullmatch(
            rf"(?:接任后|上任后|新任)?{name}(?:在任时|已|正式)?"
            rf"(?:签发|签署|签字)(?:新决定|选定|同意|批准|决定|确认)?[, :]?"
            rf"{item}(?:改为|选用|采用|用|定为|为|是).+|"
            rf"(?:(?:on taking over|after taking office|upon appointment),? )?{name} "
            rf"(?:has )?signed (?:a |the )?(?:replacement |new |final )?"
            rf"(?:decision|choice|resolution) "
            rf"(?:for|on) (?:the )?{item} (?:selecting|choosing|to use|approving) .+",
            text,
        )
    )


def signed_only(query: str) -> bool:
    """只有明确限定签署原件的一问一答才进入简短单据核对。"""
    return bool(
        re.fullmatch(
            r"[^?。.!]{3,100}\? *(?:[^?。.!]{1,20}。)?"
            r"(?:只认正式签署的原件|only the signed record counts)",
            query,
        )
    )


def receipt(query: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """仅采纳有签署动作且能关联请求的单据，草稿和缺签不能代替。"""
    if not signed_only(query):
        return None
    if len(rows) > 2:
        return ()
    subject = query.split("?")[0]
    if re.search(
        r"授权|委派|移交|截至|生效|[0-9]|\b(?:authority|transfer|before|after|only)\b", subject
    ):
        return ()
    if not subject.isascii():
        subject += query.partition("?")[2].partition("。")[0].removesuffix("只认正式签署的原件")
    found = []
    for key, raw in rows.items():
        text = raw.casefold().strip(" 。.")
        if re.search(
            r"撤|取消|作废|无权|失效|不再|[?？;；]|\brevoked\b|no longer|has no authority", text
        ):
            return ()
        if re.search(
            r"草案|初稿|草稿|拟稿|等批准|建议|未签|待签|未获|"
            r"\b(?:draft|sketch|unsigned|suggests?|proposes?|not signed)\b",
            text,
        ):
            continue
        if not re.search(r"签字|已签|签过|签名|\bsigned\b", text):
            continue
        if re.search(r"未|没|拒绝|代签|可能|否认|假如|\b(?:not|never|if|may|unapproved)\b", text):
            return ()
        if subject.isascii():
            words = set(re.findall("[a-z]{4,}", subject)) - {
                "what",
                "which",
                "approved",
                "should",
                "signed",
                "according",
                "record",
                "appears",
                "prepare",
                "order",
                "card",
                "sheet",
                "belongs",
                "deliver",
                "supplier",
                "crew",
            }
            if not any(re.search(rf"\b{w}s?\b", text) for w in words):
                continue
        elif not any(
            subject[i : i + 2] in text
            for i in range(len(subject) - 1)
            if subject[i : i + 2]
            not in {"签字", "记录", "正式", "什么", "按什", "只认", "原件", "只取", "只看"}
        ):
            continue
        if re.search(r"只看[一-鿿]{2,6}签字", subject):
            signer = subject.split("只看")[-1].split("签字")[0]
            if not re.match(re.escape(signer) + r"(?:已|曾)?签", text):
                return ()
        found.append(key)
    return tuple(found) if len(found) == 1 else ()
