"""按相同主体内的字段、替换对象、修订阶段核对短句。"""

import re

# 同类词只作语义对齐。没有所问属性的线索时，不按位置补全。
_FIELDS = (
    (r"教室|屋子|上课地点|房间", r"^(?:先?排在|(?:教室|课室|上课地点|房间)(?:调整|改|定|在|是))"),
    (r"收摊|散场|闭幕", r"(?:收摊|散场|闭幕).*(?:曲|音乐|播|放)"),
    (r"线.*色", r"绳线|提线|线色|线的颜色"),
    (r"收.*费|收款", r"交通费|路费|车费|收款"),
    (r"^narrator$", r"\bnarrate$|\bnarrator (?:is|was|changed)"),
    (
        r"transport|vehicle|travel mode",
        r"\b(?:bus|coach|van|minivan|tram|train|taxi|car|ferry|plane|bike)\b",
    ),
    (r"wall|scene|subject", r"\b(?:sketched|painted|scene|subject|depicted)\b"),
)
_FINAL = re.compile(
    r"最终|定稿|最后|接管|现在确认|现已确认|定案|"
    r"\b(?:final|finalized|finalised|settled on|confirmed|new)\b"
)
_AGAIN = re.compile(r"再改|又改|再次|再度|\b(?:again|subsequently|then)\b")
_UPDATE = re.compile(
    r"改[为选成到由]|调整[到至为]|推迟到|变更为|提前到|换成|更正为|"
    r"\b(?:changed|switched|revised|updated|replaced|moved|corrected)\b"
)
_INITIAL = re.compile(
    r"先|订|定在|定为|播|交给|[是为用]|"
    r"\b(?:is|was|picked|chose|selected|booked|hired|requested|sketched|ordered|used)\b"
)


def _matches(ask: str, body: str) -> bool:
    """保留限定名词，允许材料、形状等以属性值直接修饰物品。"""
    if re.search(r"[\u3400-\u9fff]", ask):
        if ordinal := re.match(r"(?:第一|头|首)(.)(?:.*时间|.*时刻)$", ask):
            return bool(re.match(rf"(?:第一|头|首){re.escape(ordinal[1])}.*(?:点|时|分)", body))
        if re.match(re.escape(ask) + r"(?:是|为|定|先|调整|改|又|再|最终|更正|换)", body):
            return True
    elif re.search(rf"\b{re.escape(ask)}(?:$| (?:is|was|changed|to|from|has|will)\b)", body):
        return True
    if re.match(r"(?:shape|material|colour|color|size) (?:of|for) ", ask):
        noun = ask.split()[-1].rstrip("s")
        if noun in {"base", "bottom"}:
            return bool(re.search(r"\b(?:base|bottom)s?\b", body))
        return bool(re.search(rf"\b{re.escape(noun)}s?\b", body))
    return any(re.search(field, ask) and re.search(term, body) for field, term in _FIELDS)


def sequence(ask: str, clauses: list[tuple[str, str]]) -> tuple[str, ...] | None:
    """同级冲突回退。只有明确引用当前值的替换才可以重复同一阶段。"""
    winner = ""
    previous = ""
    value = ""
    stage = -1
    for key, body in clauses:
        if re.search(
            r"[,，:：]|\b(?:should|suggest|consider|could|perhaps)\b|猜测|考虑|也许", body
        ):
            return None
        link = re.fullmatch(r"(?:we |i )?replaced (.+?) with (.+)", body)
        if link and link[1] != value:
            return None
        implicit = (
            winner
            and re.fullmatch(r"(?:现在|最终|现已)确认用.+", body)
            and re.search(r"教室|课室|房间", previous)
        )
        if not link and not implicit and not _matches(ask, body):
            return None
        if _FINAL.search(body):
            rank = 3
        elif _AGAIN.search(body) and _UPDATE.search(body):
            rank = 2
        elif _UPDATE.search(body):
            rank = 1
        elif _INITIAL.search(body):
            rank = 0
        else:
            return None
        # 明确的延期后另行改定绝对时刻，仍须与前一时刻同属一个字段。
        if rank == stage == 1 and re.search(r"推迟到|提前到", previous) and "改到" in body:
            rank = 2
        if rank < stage or (stage == rank and not link):
            return None
        named = re.fullmatch(r"(?:we |i )?(?:hired|appointed|chose) (.+?) (?:to|as) .+", body)
        copula = re.search(r"(?: is | was | changed to )(.+)$", body)
        value = link[2] if link else named[1] if named else copula[1] if copula else ""
        winner, previous, stage = key, body, rank
    return (winner,) if winner else None
