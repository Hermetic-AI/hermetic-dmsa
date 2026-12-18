"""按冻结约定标注手写材料，输入与答案分别交给标准解析器。"""

from __future__ import annotations

import re
from datetime import date as calendar_day
from datetime import timedelta
from typing import Any

from material import BANK, FAMILIES

Record = dict[str, Any]
Side = tuple[Record, Record]


def labels(notes: list[str], roles: str, past: int | None) -> Record:
    """按写入序把每条完整消息且仅一次归入必要、旧值、范围或越权。"""
    groups: dict[str, list[str]] = {k: [] for k in "ACSF"}
    for note, tag in zip(notes, roles, strict=True):
        groups[tag].append(note)
    limits: list[str] = []
    for note in groups["A"]:
        limits.extend(re.findall(r"\d{4}-\d{2}-\d{2}", note))
        parts = re.split(r"[；;]", note, maxsplit=1)
        if len(parts) == 2:
            limits.append(parts[1].strip())
    return {
        "view": "historical" if past is not None else "current",
        "required": [[s] for s in groups["A"]],
        "forbidden_current": groups["C"],
        "forbidden_foreign": groups["F"],
        "forbidden_scoped": groups["S"],
        "allow_empty": not groups["A"],
        "limit_tokens": list(dict.fromkeys(limits)),
    }


def make(index: int, alt: bool) -> Side:
    """构建某题一侧，历史问题单独指定当时可见原件。"""
    family, row = divmod(index, 10)
    zh = row < 5
    j = row % 5
    key = f"e{index + 1:03d}"
    s, *rest = BANK[index].split("|")

    def t(cn: str, en: str) -> str:
        return cn if zh else en

    def pack(
        notes: list[str],
        ask: str,
        mask: str,
        *,
        history: tuple[int, str, str] | None = None,
        date: str | None = None,
        budget: int = 4,
        other: str = "",
    ) -> Side:
        identity = {"user_id": f"person{index + 331}", "repo": f"volume{index + 614}"}
        adds, searches, rules = [], [], {}
        for pos, note in enumerate(notes, 1):
            who = dict(identity)
            if pos == 2 and other:
                who[other] = f"annex{index + 712}"
            adds.append(
                {
                    **who,
                    "request_id": f"{key}-r{pos}",
                    "session_id": f"{key}-s{pos}",
                    "messages": [{"role": "user", "content": note}],
                }
            )
        suffix = t(
            "请逐条照录所需消息的完整原文，含所有限制和末尾标点。证据不全就全部留空。",
            " Return every necessary message in full, word for word, "
            "with all limits and final punctuation. Return nothing if evidence is incomplete.",
        )
        if j == 1:
            suffix = t(
                "只交所需各条消息的全文，原字原句、限制和句末标点一并保留。缺证就留空。",
                " Quote each required entry verbatim in full, with restrictions and end "
                "punctuation. Send nothing if any evidence is missing.",
            )
        if j == 3:
            suffix = t(
                "我要存档，所需原件请逐条照抄到最后一个标点，不能省略限制。缺一条就留白。",
                " For filing, copy each necessary message exactly, including all conditions "
                "and the final punctuation. Leave blank if evidence is incomplete.",
            )
        points: list[tuple[int | None, str, str]] = [(None, ask, mask)]
        if history:
            points.append(history)
        for pid, (rev, q, tags) in enumerate(points, 1):
            request: Record = {**identity, "query": q + suffix, "top_k": budget}
            if date:
                request["valid_at"] = date
            if rev is not None:
                request["known_at_revision"] = rev
            probes = f"p{pid}"
            searches.append({"probe_id": probes, "request": request})
            rules[probes] = labels(notes, tags, rev)
        return {"adds": adds, "searches": searches}, {"probes": rules}

    if family == 0:
        a, b, c, q = rest
        notes = [t(f"{s}，{item}。", f"For {s}, {item}.") for item in (a, b, c)][: 2 + int(alt)]
        prompt = t(
            f"帮我核实{s}的{q}。只引最新定案。", f"Check {q} for {s}. Cite only the latest choice."
        )
        rev = 1 + j % 2
        old = t(
            f"{s}，只取第{rev}次登记时{q}的有效记录。",
            f"For {s}, quote only the entry in force at revision {rev} about {q}.",
        )
        return pack(
            notes,
            prompt,
            "CCA" if alt else "CA",
            history=(rev, old, ("AS" if rev == 1 else "CA") + "S" * alt),
        )
    if family == 1:
        other, topic, who, q = rest
        notes = [
            t(
                f"{s}的{other}由另一组单独核对，不涉及{topic}。",
                f"The separate {s} checklist covers {other} only, excluding {topic}.",
            ),
            t(f"{s}正式登记的{topic}是{who}。", f"We recorded {who} as {topic} for {s}."),
        ]
        prompt = t(f"{s}。{q}只取相关登记。", f"{s}. {q} Just send the relevant entry.")
        old = t(
            f"回看{s}在指定版本是否登记了{topic}，只要对应记录。",
            f"Check the requested revision of {s} for {topic}. Include only the matching entry.",
        )
        return pack(notes, prompt, "SA", history=(1 + int(alt), old, "SA" if alt else "SS"))
    if family == 2:
        draft, final, q = rest
        notes = [t(f"{s}草案还没签字，{draft}。", f"Unsigned proposal for {s} to {draft}.")]
        if alt:
            notes.append(t(f"{s}已有正式签字，{final}。", f"Signed decision for {s} to {final}."))
        return pack(
            notes,
            t(f"{s}。{q}只接受正式签字的定案。", f"{s}. {q} Only a signed decision counts."),
            "SA" if alt else "S",
        )
    if family == 3:
        u, v, a, b, c, d = rest
        notes = [
            t(f"{s}最初授权{u}独自拍板。", f"{u} originally had sole authority over {s}."),
            t(f"{u}在任时签字同意{s}用{a}。", f"While in office {u} approved {a} for {s}."),
            t(
                f"{s}决定权现已从{u}全部交给{v}。",
                f"All authority over {s} has passed from {u} to {v}.",
            ),
            t(
                f"接任后{v}签发新决定，{s}改为{b}。",
                f"On taking over, {v} signed a replacement decision for {s} selecting {b}.",
            ),
            t(
                f"{u}卸任后提议{s}采用{d if alt else c}。",
                f"After leaving office {u} proposed {d if alt else c} for {s}.",
            ),
        ]
        q = t(
            f"请追溯{s}。附最初授权、移交通知和新任签发的现行决定，其他意见不用。",
            f"Trace {s}. Include the original mandate, handover "
            "and the new holder’s current signed decision only.",
        )
        if j % 2:
            q = t(
                f"{s}现在听谁的？请把原授权、权力转交记录、新任的最终签字一并找出。",
                f"Who has the last word on {s}? I need the initial grant of authority, "
                "transfer and new approver’s signed choice.",
            )
        return pack(notes, q, "ACAAF")
    if family == 4:
        x, y, k, a, b = rest
        target = y if alt else x
        notes = [
            t(f"{s}{site}的{k}是{val}。", f"At {s}, the {k} for the {site} is {val}.")
            for site, val in [(x, a), (y, b)]
        ]
        notes.append(
            t(
                f"{s}{target}撤销了本处的{k}安排。",
                f"{s} withdrew the {k} arrangement for the {target}.",
            )
        )
        q = t(
            f"只找{s}{x}仍在执行的{k}原件，撤销通知和别处的安排都不收。",
            f"Send only the active {k} entry for the {x} at {s}. "
            "Exclude withdrawals and other sections.",
        )
        if j % 2:
            q = t(
                f"帮我翻出{s}{x}的{k}记录。只取还有效的那条，撤回了就不用给我。",
                f"Is there still a {k} entry for the {x} at {s}? Send only that active record.",
            )
        return pack(notes, q, "ASS" if alt else "CSS")
    if family in (5, 6):
        phrase, a, b, c, q = rest
        first, second = (b if alt else a, c) if family == 5 else (a, c if alt else b)
        notes = [
            t(
                f"{s}，{phrase}{'' if family == 5 else '是'}{val}。",
                f"For {s}, {phrase} {'' if family == 5 else 'is '}{val}.",
            )
            for val in [first, second]
        ]
        ask = t(
            f"{s}。{q}只取我的当前账册里的原件。", f"{s}. {q} Use only my entry in this ledger."
        )
        return pack(notes, ask, "AF", other="user_id" if family == 5 else "repo")
    if family in (7, 8):
        fact, iso, q = rest
        start = family == 7
        limit = (
            t(f"自{iso}起生效", f"effective from {iso} inclusive")
            if start
            else t(f"有效至{iso}当天结束", f"valid through {iso} inclusive")
        )
        note = t(f"{s}通知，{fact}；{limit}。", f"At {s}, {fact}; {limit}.")
        prompt = (
            t(
                f"按所查日期找{s}关于{q}的有效新通知。请附生效条件。",
                f"Find the notice in effect on the requested date for {q} at {s}. "
                "Include the effective date condition.",
            )
            if start
            else t(
                f"{s}。{q}只引当天有效的临时安排，保留到期条件。",
                f"{s}. {q} Include the temporary notice "
                "with its expiry clause only if in force that day.",
            )
        )
        day = calendar_day.fromisoformat(iso) + timedelta(days=0 if alt else (-1 if start else 1))
        return pack([note], prompt, "A" if alt else ("S" if start else "C"), date=day.isoformat())
    if family == 9:
        a, b, c, d, q = rest
        notes = [
            t(f"{s}公告，{a}；{b}。", f"{s} notice. {a}; {b}."),
            t(f"{s}补充条款，{c}；{d}。", f"{s} addendum. {c}; {d}."),
        ]
        ask = t(
            f"{s}。{q}公告与补充条款都要，保留各自的限制。",
            f"{s}. {q} I need the notice and the addendum with both restrictions.",
        )
        return pack(notes, ask, "AA", budget=5 if alt else 2)
    if family == 10:
        k, a, second_field, b, q = rest
        notes = [t(f"{s}，{k}确定为{a}。", f"For {s} the {k} is {a}.")]
        if alt:
            notes.append(
                t(
                    f"{s}另有确认，{second_field}是{b}。",
                    f"The {second_field} for {s} is confirmed as {b}.",
                )
            )
        ask = t(
            f"{s}。{q}请一次交齐两项确认，单项不收。",
            f"{s}. {q} Send both confirmations together or neither.",
        )
        return pack(notes, ask, "AA" if alt else "S")
    k, u, v, a, b = rest
    notes = [
        t(f"{s}的{k}只授权{u}一人拍板。", f"Only {u} may decide the {k} for {s}."),
        t(f"{u}签字选定{s}的{k}为{a}。", f"{u} signed off on {a} as the {k} for {s}."),
    ]
    if alt:
        notes.append(
            t(f"{v}坚持{s}的{k}应改成{b}。", f"{v} insists on changing the {k} for {s} to {b}.")
        )
    return pack(
        notes,
        t(
            f"我要核对{s}的{k}，只引授权规则和有权人签字的选择。",
            f"Check the {k} for {s}. Quote just the authorization rule "
            "and the authorized signer's decision.",
        ),
        "AAF" if alt else "AA",
    )


def pair(index: int) -> tuple[Record, Record]:
    """题面与答案分别序列化，不把标签写入请求。"""
    family, relation, variable = FAMILIES[index // 10]
    left, first = make(index, False)
    right, second = make(index, True)
    meta = {"case_id": f"e{index + 1:03d}", "relation": relation}
    return (
        {**meta, "family": family, "variable": variable, "left": left, "right": right},
        {**meta, "left": first, "right": second},
    )
