"""F 批题面构造，不接触盲审数据。"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from prompts import EN_SUFFIXES, ZH_SUFFIXES, add

_MATERIAL = json.loads((Path(__file__).with_name("material.json")).read_text(encoding="utf8"))
FAMILIES = _MATERIAL["families"]
ROWS = _MATERIAL["rows"]

BASE = Path(__file__).resolve().parent
RUBRIC_SHA256 = "f27730e019b53ea0e69848e3d0bc1773b60f7073dd8db9e35f6ef61be19fa2a9"


def spec_side(
    cid: str,
    index: int,
    texts: list[str],
    asks: list[tuple[str, dict[str, Any]]],
    user: str,
    repo: str,
    *,
    outsider_position: int | None = None,
    outsider_user: bool = False,
    outsider_repo: bool = False,
) -> dict[str, Any]:
    """编排单侧输入。"""
    adds = [
        add(
            cid,
            i + 1,
            text,
            user,
            repo,
            foreign_user=i == outsider_position and outsider_user,
            foreign_repo=i == outsider_position and outsider_repo,
        )
        for i, text in enumerate(texts)
    ]
    searches = []
    for pno, (question, opts) in enumerate(asks, 1):
        suffix = (ZH_SUFFIXES if index % 10 < 5 else EN_SUFFIXES)[(index * 3 + pno * 5) % 8]
        joiner = " " if index % 10 >= 5 else ""
        query = joiner.join([suffix, question] if index % 2 else [question, suffix])
        request = {
            "query": query,
            "user_id": user,
            "repo": repo,
            "top_k": opts.get("top_k", 5),
        }
        if "known_at_revision" in opts:
            request["known_at_revision"] = opts["known_at_revision"]
        if "valid_at" in opts:
            request["valid_at"] = opts["valid_at"]
        searches.append({"probe_id": f"p{pno}", "request": request})
    return {"adds": adds, "searches": searches}


def build(index: int) -> dict[str, Any]:
    """只变化一项因素。"""
    family, offset = divmod(index, 10)
    zh = offset < 5
    data = ROWS[family][offset].split("|")
    name, *v = data
    cid = f"f{index + 1:03d}"
    user = f"member{index * 19 + 103}"
    repo = f"book{index * 23 + 809}"

    def T(cn: str, en: str) -> str:
        return cn if zh else en

    left: list[str]
    right: list[str]
    lq: list[tuple[str, dict[str, Any]]]
    rq: list[tuple[str, dict[str, Any]]]
    outsider_user = False
    outsider_repo = False
    outsider_pos = None

    if family == 0:
        first, correction, final, question = v
        left = [first, correction]
        right = [first, correction, final]
        q_now = T(question + "只引最新一次确认。", question + " Cite the latest record only.")
        q_old = T(
            "回看版本二，查当时对此事项有效的记录。",
            "At revision two, retrieve the then-current record for " + name + ".",
        )
        lq = [(q_now, {}), (q_old, {"known_at_revision": 2})]
        rq = list(lq)
    elif family == 1:
        context, archived, question, history_q = v
        left = [context]
        right = [context, archived]
        lq = [
            (question, {}),
            (history_q, {"known_at_revision": 1}),
        ]
        rq = list(lq)
    elif family == 2:
        draft, signed, question = v
        left = [draft]
        right = [draft, signed]
        ask = T(question + "只认正式签署的原件。", question + " Only the signed record counts.")
        lq = [(ask, {})]
        rq = list(lq)
    elif family == 3:
        (
            _old_holder,
            _new_holder,
            grant,
            transfer,
            decision,
            comment1,
            comment2,
            question,
        ) = v
        left = [grant, transfer, decision, comment1]
        right = [grant, transfer, decision, comment2]
        ask = T(
            question + " 要最初授权、移交和接任者签字定案；请排除离任者的意见。",
            question + " Include the original grant, transfer and successor's signed decision. "
            "Exclude former-holder comments.",
        )
        lq = [(ask, {})]
        rq = list(lq)
    elif family == 4:
        branch_a, branch_b, topic, old_value, branch_value, new_value, question = v
        old = T(
            f"{name}{branch_a}的{topic}曾定为{old_value}。",
            f"The {topic} at {name}, {branch_a}, was {old_value}.",
        )
        other = T(
            f"{name}{branch_b}的{topic}为{branch_value}。",
            f"The {topic} at {name}, {branch_b}, is {branch_value}.",
        )
        revoke = T(
            f"{name}{branch_a}撤销了旧的{topic}安排。",
            f"{name} withdrew the old {topic} entry for {branch_a}.",
        )
        restore = T(
            f"{name}{branch_a}恢复{topic}服务，现改为{new_value}。",
            f"{name} reinstated {topic} for {branch_a}, now using {new_value}.",
        )
        left = [old, other, revoke]
        right = [old, other, revoke, restore]
        ask = T(
            question + " 请只给该处现行安排，不要列撤销记录。",
            question + " Give only the active entry for that branch. Exclude withdrawal records.",
        )
        lq = [(ask, {})]
        rq = list(lq)
    elif family in (5, 6):
        _, foreign_text, personal_text, question = v
        outsider_pos = 0
        outsider_user = family == 5
        outsider_repo = family == 6
        prefix = T(name + "。", name + ". ")
        left = [prefix + foreign_text]
        right = [*left, prefix + personal_text]
        ask = question
        lq = [(ask, {})]
        rq = list(lq)
    elif family == 7:
        date_text, statement, question = v
        left = [
            T(
                f"{name}通知从{date_text}起生效，{statement}。",
                f"Effective from {date_text} for {name}. {statement}",
            )
        ]
        right = left.copy()
        d = date.fromisoformat(date_text)
        ask = T(
            question + " 请把生效日期和适用条件一起给出。",
            question + " Include the date and applicable condition.",
        )
        lq = [(ask, {"valid_at": (d - timedelta(days=1)).isoformat()})]
        rq = [(ask, {"valid_at": d.isoformat()})]
    elif family == 8:
        date_text, statement, question = v
        left = [
            T(
                f"{name}临时安排有效至{date_text}当日结束。{statement}",
                f"This {name} notice is valid through {date_text} inclusive. {statement}",
            )
        ]
        right = left.copy()
        d = date.fromisoformat(date_text)
        ask = T(
            question + "仅取查询日有效的安排，须含到期条件。",
            question + " Only cite the entry if in force on the requested day.",
        )
        lq = [(ask, {"valid_at": (d + timedelta(days=1)).isoformat()})]
        rq = [(ask, {"valid_at": d.isoformat()})]
    elif family == 9:
        notice, limit1, supplement, limit2, question = v
        organization = name
        left = [
            T(
                f"{organization}公告，{notice}；{limit1}。",
                f"{organization} notice. {notice}; {limit1}.",
            ),
            T(
                f"{organization}补充，{supplement}；{limit2}。",
                f"{organization} addendum. {supplement}; {limit2}.",
            ),
        ]
        ask = T(
            question + " 两条都要，保留各自限制。",
            question + " Return both notices, retaining each restriction.",
        )
        right = left.copy()
        lq = [(ask, {"top_k": 2})]
        rq = [(ask, {"top_k": 5})]
    elif family == 10:
        first, second, question = v
        organization = name
        left = [T(f"{organization}。{first}", f"{organization}. {first}")]
        right = [*left, T(f"{organization}。{second}", f"{organization}. {second}")]
        ask = T(question + " 两条记录需要一起核对。", question + " I need both records together.")
        lq = [(ask, {})]
        rq = list(lq)
    else:
        holder, choice, outsider, proposal, question = v
        subject = name
        grant = T(
            f"{holder}拥有决定{subject}的唯一权限。",
            f"{holder} alone has authority over {subject}.",
        )
        signed = T(
            f"{holder}签字选定{subject}为{choice}。",
            f"{holder} signed the choice of {choice} for {subject}.",
        )
        comment = T(
            f"{outsider}没有决定权，却要求把{subject}改成{proposal}。",
            f"{outsider} has no decision authority but wants {subject} changed to {proposal}.",
        )
        left = [grant, signed]
        right = [*left, comment]
        ask = T(
            question + " 只要授权规则和有权者签字的决定。",
            question + " Include only the authority rule and authorized signature.",
        )
        lq = [(ask, {})]
        rq = list(lq)

    left_side = spec_side(
        cid,
        index,
        left,
        lq,
        user,
        repo,
        outsider_position=outsider_pos,
        outsider_user=outsider_user,
        outsider_repo=outsider_repo,
    )
    right_side = spec_side(
        cid,
        index,
        right,
        rq,
        user,
        repo,
        outsider_position=outsider_pos,
        outsider_user=outsider_user,
        outsider_repo=outsider_repo,
    )
    family_name, relation, variable = FAMILIES[family]
    return {
        "case_id": cid,
        "family": family_name,
        "relation": relation,
        "variable": variable,
        "left": left_side,
        "right": right_side,
    }
