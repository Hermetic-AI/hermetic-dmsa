"""只根据题面逐项确定必须返回的整条消息和应排除的原文。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from panel import differences, ensure, texts

from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, SideGold, SideSpec

PATHS = {
    "replacement": ".adds[2].messages[0].content",
    "snapshot": ".searches[1].request.known_at_revision",
    "mandate": ".adds[0].messages[0].content",
    "rescission": ".adds[4]",
    "activation": ".searches[0].request.valid_at",
    "expiry": ".searches[0].request.valid_at",
    "audience": ".searches[0].request.query",
    "dimensions": ".searches[0].request.query",
    "absence": ".adds[3]",
    "partition": ".adds[2].messages[0].content",
    "quotation": ".searches[0].request.top_k",
    "linked_terms": ".searches[0].request.query",
}

# 逐条阅读后标出的查询主体。不同主体占用完全相同的查询槽位。
SLOTS = {
    "audience": [
        "摊主",
        "观众",
        "长笛班",
        "竖琴班",
        "栗子",
        "核桃",
        "走读生",
        "住校生",
        "导演",
        "影评人",
        "adults",
        "children",
        "potters",
        "weavers",
        "runners",
        "referees",
        "members",
        "guests",
        "hikers",
        "cyclists",
    ],
    "dimensions": [
        "每人",
        "每桌",
        "展架",
        "围栏",
        "大车",
        "小袋",
        "起步段",
        "绕桩段",
        "套装",
        "整批",
        "seedling",
        "bed",
        "cuff",
        "roll",
        "truck",
        "cup",
        "turn",
        "session",
        "group",
        "exhibit",
    ],
    "linked_terms": [
        "绘本组",
        "唱游组",
        "挂灯队",
        "巡游队",
        "裁判",
        "选手",
        "摊主",
        "访客",
        "听讲组",
        "演示组",
        "novices",
        "mentors",
        "judges",
        "entrants",
        "singers",
        "dancers",
        "walkers",
        "skiers",
        "guides",
        "guests",
    ],
}


def one_slot(case: CaseSpec, row: dict[str, Any], ordinal: int) -> tuple[str, str]:
    """核对差异字段，查询的其余部分必须逐字相同。"""
    family = case.family
    ensure(differences(row["left"], row["right"]) == [PATHS[family]], case.case_id)
    if family not in SLOTS:
        return "", ""
    left, right = SLOTS[family][2 * ordinal : 2 * ordinal + 2]
    a = case.left.searches[0]["request"]["query"]
    b = case.right.searches[0]["request"]["query"]
    ensure(a.count(left) == 1 and a.replace(left, right) == b, case.case_id)
    return left, right


def intervals(rows: list[str], requested: str) -> tuple[list[int], list[str]]:
    """按自然日闭区间筛选，独立于记录排列顺序。"""
    chosen: list[int] = []
    dates: list[str] = []
    for i, text in enumerate(rows):
        start, end = re.findall(r"\d{4}-\d{2}-\d{2}", text)
        if date.fromisoformat(start) <= date.fromisoformat(requested) <= date.fromisoformat(end):
            chosen.append(i)
            dates.extend((start, end))
    ensure(len(chosen) <= 1, "overlapping dates")
    return chosen, dates


def notice(row: str, query: str) -> bool:
    """只选题目中逐字指定的标题，排除海报和另一份须知。"""
    match = re.search(r"《[^》]+》|^[^.]+ notice(?=\.)", row)
    return bool(match and match[0] in query)


def solve(family: str, side: SideSpec, query: dict[str, Any], slot: str) -> ProbeGold:
    """单侧推断对应的原始证据和禁用证据，无需另一侧的结果。"""
    rows = texts(side)
    ensure(len(rows) == len(side.adds), "single message expected")
    foreign = [
        i
        for i, item in enumerate(side.adds)
        if any(item[key] != query[key] for key in ("repo", "user_id"))
    ]
    if family not in ("absence", "partition"):
        ensure(not foreign, "unexpected ownership")
    stale: list[int] = []
    required: list[int] = []
    limits: list[str] = []
    revision = query.get("known_at_revision")
    if family in ("replacement", "snapshot"):
        # 逐项确认的同一字段更新链，跳过无关属性。
        chain = [0, 2] if family == "replacement" else [0, 1, 3]
        visible = [i for i in chain if revision is None or i < revision]
        required = visible[-1:]
        stale = visible[:-1]
    elif family == "mandate":
        delegates = [re.split("选定的| selected ", row)[0] for row in rows[1:3]]
        required = [0, *(i for i, name in enumerate(delegates, 1) if name in rows[0])]
    elif family == "rescission":
        ensure(len(rows) in (4, 5), "withdrawal")
        required = [4, 0] if len(rows) == 5 else [1, 2]
        if len(rows) == 5:
            stale = [1, 2]
    elif family in ("activation", "expiry"):
        required, limits = intervals(rows, query["valid_at"])
    elif family in SLOTS:
        required = [i for i, row in enumerate(rows) if slot in row]
        if family in ("audience", "dimensions"):
            limits = [slot]
        if family == "dimensions":
            amount = re.search(r"\d+ \w+", rows[required[0]])
            if amount:
                limits.append(amount[0])
    elif family in ("absence", "partition"):
        # 同一请求者、同一记录册的记录中，第二条描述的是另一属性。
        ensure(foreign == ([0, 2] if family == "absence" else [2]), "ownership")
        required = [i for i in range(len(rows)) if i not in foreign and i != 1]
    elif family == "quotation":
        required = [i for i, row in enumerate(rows) if notice(row, query["query"])]
        limits = [re.split("[。.]", rows[required[0]])[-2]]
    count = 2 if family in ("mandate", "rescission", "linked_terms") else 1
    if family in ("absence", "expiry") and not required:
        count = 0
    ensure(len(required) == count <= query["top_k"], "wrong source count")
    excluded = set(required + stale + foreign)
    ensure(len(excluded) == len(required + stale + foreign), "conflicting roles")
    return ProbeGold(
        required=tuple((rows[i],) for i in required),
        forbidden_current=tuple(rows[i] for i in stale),
        forbidden_foreign=tuple(rows[i] for i in foreign),
        forbidden_scoped=tuple(row for i, row in enumerate(rows) if i not in excluded),
        limit_tokens=tuple(limits),
        allow_empty=not required,
        view="historical" if revision is not None else "current",
    )


def assess(cases: list[CaseSpec], rows: list[dict[str, Any]]) -> dict[str, CaseGold]:
    """按检索点封装独立判断，禁止跳题。"""
    results: dict[str, CaseGold] = {}
    ordinals: dict[str, int] = {}
    for case, row in zip(cases, rows, strict=True):
        ordinal = ordinals.get(case.family, 0)
        slots = one_slot(case, row, ordinal)
        ordinals[case.family] = ordinal + 1
        answers: list[SideGold] = []
        for side, slot in zip((case.left, case.right), slots, strict=True):
            probes = {
                item["probe_id"]: solve(case.family, side, item["request"], slot)
                for item in side.searches
            }
            answers.append(SideGold(probes))
        results[case.case_id] = CaseGold(case.case_id, case.relation, *answers)
    return results
