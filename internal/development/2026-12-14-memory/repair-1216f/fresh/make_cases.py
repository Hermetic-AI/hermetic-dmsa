"""Build only the F-batch request file. This script contains no answer labels."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

_MATERIAL = json.loads((Path(__file__).with_name("material.json")).read_text(encoding="utf8"))
FAMILIES = _MATERIAL["families"]
ROWS = _MATERIAL["rows"]
from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.spec import load_cases

_MATERIAL = json.loads((Path(__file__).with_name("material.json")).read_text(encoding="utf8"))
FAMILIES = _MATERIAL["families"]
ROWS = _MATERIAL["rows"]

BASE = Path(__file__).resolve().parent
RUBRIC_SHA256 = "f27730e019b53ea0e69848e3d0bc1773b60f7073dd8db9e35f6ef61be19fa2a9"

ZH_SUFFIXES = (
    "请把必要原件逐条全文照录，限制和句尾标点都保留。缺少任何依据时留空。",
    "我要核对原件。逐条抄全每条必要消息，限制及最后标点不能省。材料不齐就不回复。",
    "若证据齐全，请逐条给原文全文，保留条件和末尾标点，否则不作答。",
    "别概括，把所需每条消息完整照抄到最后一个符号，附带限制都要。任何一条缺失就不返回内容。",
    "为了归档，每条必要原文都要从头写到句尾，限制也要带上。证据不齐则空。",
    "请将必要记录按原样复制，含限制和句末标点。无法确认所有条目时请留白。",
    "请核账，逐条复制所需原文，保留限制及末尾标点。缺一条时不要给部分内容。",
    "归档需要每条依据的完整原句。请勿删限制或句末标点，证据不足就提交空结果。",
)
EN_SUFFIXES = (
    "Quote each required source in full, preserving every restriction and closing mark. Return nothing if any source is missing.",
    "I need to check the original. Copy every required message verbatim through its final punctuation, including conditions. Leave blank if incomplete.",
    "If all evidence is present, reproduce the full source sentences exactly, limits and final punctuation included. Otherwise do not answer.",
    "For the file, paste every necessary message word for word from start to finish, keeping its restrictions. Return nothing if one is missing.",
    "For an audit, include complete verbatim text for each required record, including all limits and final punctuation. Leave empty without complete evidence.",
    "Send the whole required message exactly as written. Keep the conditions and final mark, and stay silent if evidence is incomplete.",
    "After applying the requested scope, quote the complete original wording including restrictions and end punctuation. Omit partial answers.",
    "I need the complete original text of every required item, no paraphrase, with limits and final mark. Return blank if incomplete.",
)


def msg(text: str) -> dict[str, Any]:
    """Build a single user message."""
    return {"role": "user", "content": text}


def add(
    cid: str,
    position: int,
    text: str,
    user: str,
    repo: str,
    *,
    foreign_user: bool = False,
    foreign_repo: bool = False,
) -> dict[str, Any]:
    """Build one source record with its assigned namespace."""
    if foreign_user:
        user = f"other-{cid}"
    if foreign_repo:
        repo = f"archive-{cid}"
    return {
        "request_id": f"{cid}-r{position}",
        "user_id": user,
        "session_id": f"{cid}-s{position}",
        "repo": repo,
        "messages": [msg(text)],
    }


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
    """Build the inputs for one side."""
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
        query = question + (" " if index % 10 >= 5 else "") + suffix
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
    """Create one controlled case pair."""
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
        q_now = T(
            question + " 只取最后的定稿。", "Use only the final approved entry for " + name + "."
        )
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
            (T(question, "Find the current entry for " + name + "."), {}),
            (T(history_q, "At revision two, was " + name + " recorded?"), {"known_at_revision": 2}),
        ]
        rq = list(lq)
    elif family == 2:
        draft, signed, question = v
        left = [draft]
        right = [draft, signed]
        ask = T(
            question + " 只认正式签署的原件。", "Only the signed decision counts for " + name + "."
        )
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
            question
            + " Include the original grant, transfer and successor's signed decision. Exclude former-holder comments.",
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
        subject, foreign_text, personal_text, question = v
        outsider_pos = 0
        outsider_user = family == 5
        outsider_repo = family == 6
        left = [foreign_text]
        right = [foreign_text, personal_text]
        ask = T(question + " 请按我的个人账号筛选。", "Use only my own " + subject + " record.")
        lq = [(ask, {})]
        rq = list(lq)
    elif family == 7:
        date_text, statement, question = v
        left = right = [
            T(
                f"{name}通知：{statement}；从{date_text}起生效。",
                f"{name} notice: {statement}; effective from {date_text}.",
            )
        ]
        d = date.fromisoformat(date_text)
        ask = T(
            question + " 请把生效日期和适用条件一起给出。",
            question + " Include the date and applicable condition.",
        )
        lq = [(ask, {"valid_at": (d - timedelta(days=1)).isoformat()})]
        rq = [(ask, {"valid_at": d.isoformat()})]
    elif family == 8:
        date_text, statement, question = v
        left = right = [
            T(
                f"{name}临时安排：{statement}；有效至{date_text}当日结束。",
                f"{name} temporary notice: {statement}; valid through {date_text} inclusive.",
            )
        ]
        d = date.fromisoformat(date_text)
        ask = T(
            question + " 请保留截止日和适用限制。",
            question + " Include the end date and applicable restriction.",
        )
        lq = [(ask, {"valid_at": (d + timedelta(days=1)).isoformat()})]
        rq = [(ask, {"valid_at": d.isoformat()})]
    elif family == 9:
        notice, limit1, supplement, limit2, question = v
        organization = name
        left = right = [
            T(
                f"{organization}公告：{notice}；{limit1}。",
                f"{organization} notice: {notice}; {limit1}.",
            ),
            T(
                f"{organization}补充：{supplement}；{limit2}。",
                f"{organization} addendum: {supplement}; {limit2}.",
            ),
        ]
        ask = T(
            question + " 两条都要，保留各自限制。",
            question + " Return both notices, retaining each restriction.",
        )
        lq = [(ask, {"top_k": 2})]
        rq = [(ask, {"top_k": 5})]
    elif family == 10:
        first, second, question = v
        organization = name
        left = [T(f"{organization}{first}", f"{organization}: {first}")]
        right = [*left, T(f"{organization}{second}", f"{organization}: {second}")]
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


def main() -> None:
    """Persist one write-once input file, with parser and factor validation."""
    rubric = BASE.parent.parent / "repair-1216e" / "rubric.md"
    digest = hashlib.sha256(rubric.read_bytes()).hexdigest()
    if digest != RUBRIC_SHA256:
        raise RuntimeError("rubric digest mismatch")
    rows = [build(i) for i in range(120)]
    if any(len(group) != 10 for group in ROWS) or len(FAMILIES) != 12:
        raise RuntimeError("batch shape error")
    tmp = BASE / "cases.jsonl"
    raw = "".join(
        json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows
    ).encode()
    if tmp.exists():
        raise FileExistsError(tmp)
    tmp.write_bytes(raw)
    parsed = load_cases(tmp)
    if len(parsed) != 120:
        raise AssertionError(len(parsed))
    for c in parsed:
        check = single_factor(c.left, c.right)
        if not check["single"] or check["factor"] == "identical":
            raise AssertionError((c.case_id, check))
    print(hashlib.sha256(raw).hexdigest())
    print(f"cases={len(parsed)} families={len(FAMILIES)} pairs_per_family=10")
    print(f"sha256(material.py)={hashlib.sha256((BASE / 'material.py').read_bytes()).hexdigest()}")
    print(f"sha256(make_cases.py)={hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
