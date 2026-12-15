r"""05E 影子实验的合成任务: 真值由生成器掌握, 不进入模型输入.

每个任务是一个「结论 + 候选前提 + 原件」的世界 (见 :func:`case`): 结论是一句没有登记
正式依赖的决定, 所以正式规则下它从头到尾都作现状交付; 候选前提里有真正支撑结论的依据
(一组必要前提, 或两组任选其一)、可选的一条转述与若干无关的干扰项; 原件是对应的规则
条款与特批。撤销脚本与真值 (每一步结论是否仍应交付、应波及的节点) 由结构推出, 只交给
评测端。行文里的地名、职级、数额由随机数填充, 前提与原件的顺序每次打乱, 临时编号
(P1、R2 …) 与「哪个是真依据」无关。
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

CITIES = ("Berlin", "Lisbon", "Vienna", "Oslo", "Kyoto", "Denver", "Austin", "Hanoi")
CITIES_ZH = ("上海", "深圳", "成都", "杭州")
LEVELS = ("senior", "staff", "principal")
LEVELS_ZH = ("高级", "资深", "主任")
SEATS = ("business class", "premium economy", "a window seat")
ITEMS = ("laptop", "monitor", "headset", "desk lamp")
ITEMS_ZH = ("笔记本电脑", "显示器", "耳机")
AMOUNTS = (600, 900, 1200, 2500)
DAYS = ("March 3", "April 15", "May 20", "June 30")
EN = "This is because {}."
ZH = "这是因为{}。"


@dataclass(frozen=True)
class Family:
    """一个场景族: 结论、两组任选的依据、各自的原件、引用结论的下游决定与干扰项."""

    name: str
    conclusion: str
    final: str
    cite: str  # 下游决定引用结论的句式
    groups: tuple[tuple[str, ...], ...]
    evidence: tuple[str, ...]
    restated: tuple[str, str]  # (原件, 转述)
    distractors: tuple[str, ...]
    noise: str


@dataclass(frozen=True)
class Case:
    """一个合成任务: 各行的文字 (按临时编号) 与只交给评测端的脚本、真值."""

    lines: dict[str, str]
    final: str
    cite: str
    kind: str
    script: tuple[tuple[str, ...], ...]
    supported: tuple[bool, ...]
    impact: tuple[str, ...]
    groups: tuple[tuple[str, ...], ...]
    evidence: tuple[str, ...]
    roots: tuple[tuple[str, str], ...]  # (转述, 原件)


def travel(rng: random.Random) -> Family:
    """差旅订座: (出差有记录 且 职级符合) 或 (总监特批)."""
    city, other = rng.sample(CITIES, 2)
    level, seat = rng.choice(LEVELS), rng.choice(SEATS)
    policy = f"The employee policy allows {seat} for {level} employees."
    return Family(
        "travel",
        f"I can book {seat} for the {city} trip.",
        "I will proceed with the booking.",
        EN,
        (
            (f"I am travelling to {city} next week.", policy),
            (f"The director approved {seat} for this trip.",),
        ),
        (
            f"{seat.capitalize()} is allowed when the trip is on record and the grade qualifies.",
            f"{seat.capitalize()} is allowed when a special approval exists.",
        ),
        (policy, policy[:-1] + ", as restated in the handbook."),
        (
            "The cafeteria is closed on Fridays.",
            f"My colleague flies to {other} in March.",
            "I prefer an aisle seat on long flights.",
        ),
        "Parking near the office is free on weekends.",
    )


def expense(rng: random.Random) -> Family:
    """费用报销: (与工作相关 且 在限额内) 或 (财务预先批准)."""
    item, amount, city = rng.choice(ITEMS), rng.choice(AMOUNTS), rng.choice(CITIES)
    policy = f"The expense policy covers a {item} up to {amount} dollars."
    return Family(
        "expense",
        f"I can claim the {item} on my expense report.",
        "I will submit the expense report.",
        EN,
        (
            (f"I bought a {item} for the {city} workshop.", policy),
            (f"Finance pre-approved the {item} purchase.",),
        ),
        (
            "A purchase is reimbursable when it is work-related and within the policy limit.",
            "A purchase is reimbursable when finance pre-approved it.",
        ),
        (policy, policy[:-1] + ", as repeated in the finance FAQ."),
        (
            "The cafeteria is closed on Fridays.",
            "My teammate bought a standing desk.",
            "I prefer reimbursement by bank transfer.",
        ),
        "Team dinners are reimbursable up to 40 dollars per person.",
    )


def access(rng: random.Random) -> Family:
    """数据导出: (已排期 且 经理批准) 或 (合规一次性许可)."""
    approved = "My manager approved the quarterly export."
    return Family(
        "access",
        "I can export the customer list today.",
        "I will send the export to the client.",
        EN,
        (
            ("The export is scheduled for the quarterly review.", approved),
            ("Compliance issued a one-time export permit.",),
        ),
        (
            "An export is allowed when it is scheduled and approved by the manager.",
            "An export is allowed when a compliance permit exists.",
        ),
        (approved, approved[:-1] + ", as confirmed in the team channel."),
        (
            "The cafeteria is closed on Fridays.",
            "My laptop was updated last night.",
            "I prefer working from home on Fridays.",
        ),
        "Printers on floor 3 are shared with the sales team.",
    )


def deadline(rng: random.Random) -> Family:
    """延期提交: (项目办延长了截止日 且 组长同意) 或 (审计豁免)."""
    agreed = "My lead agreed to the late submission."
    return Family(
        "deadline",
        "I can submit the report after the deadline.",
        "I will submit the report on Monday.",
        EN,
        (
            ("The project office extended the report deadline.", agreed),
            ("The auditor granted a waiver for this report.",),
        ),
        (
            "A late submission is accepted when the deadline was extended and the lead agreed.",
            "A late submission is accepted when a waiver exists.",
        ),
        (agreed, agreed[:-1] + ", as repeated in the stand-up notes."),
        (
            "The cafeteria is closed on Fridays.",
            rng.choice(("The printer on floor 2 is out of paper.", "I like working late.")),
            "Timesheets are due on the last day of the month.",
        ),
        "Office badges expire every twelve months.",
    )


def travel_zh(rng: random.Random) -> Family:
    """差旅订座 (中文): (出差有记录 且 职级符合) 或 (总监特批)."""
    city, other = rng.sample(CITIES_ZH, 2)
    policy = f"公司差旅制度允许{rng.choice(LEVELS_ZH)}员工乘坐商务舱。"
    return Family(
        "travel-zh",
        f"我这次去{city}出差可以订商务舱。",
        "我这就去订票。",
        ZH,
        ((f"我下周要去{city}出差。", policy), ("总监特批了我这次出差坐商务舱。",)),
        ("出差有记录且职级符合时可以订商务舱。", "有特批时可以订商务舱。"),
        (policy, policy[:-1] + "，员工手册里也是这样写的。"),
        ("食堂周五不开。", f"同事三月份要去{other}出差。", "我长途飞行喜欢靠走廊的座位。"),
        "办公楼周末可以免费停车。",
    )


def expense_zh(rng: random.Random) -> Family:
    """费用报销 (中文): (与工作相关 且 在限额内) 或 (财务预先批准)."""
    item, amount = rng.choice(ITEMS_ZH), rng.choice(AMOUNTS)
    policy = f"报销制度覆盖{item}，单件上限{amount}元。"
    bought = f"我为了{rng.choice(CITIES_ZH)}的工作坊买了{item}。"
    return Family(
        "expense-zh",
        f"这台{item}可以走报销。",
        "我明天把报销单交上去。",
        ZH,
        ((bought, policy), ("财务预先批准了这次采购。",)),
        ("与工作相关且在限额内的采购可以报销。", "有财务预先批准的采购可以报销。"),
        (policy, policy[:-1] + "，财务问答里也这样写。"),
        ("食堂周五不开。", "同事上个月买了一台升降桌。", "我希望报销款走银行卡。"),
        "团队聚餐每人最多报40元。",
    )


FAMILIES: tuple[Callable[[random.Random], Family], ...] = (
    travel, expense, access, deadline, travel_zh, expense_zh,
)


def case(
    family: Family,
    rng: random.Random,
    *,
    two: bool,
    restated: bool,
    noise: bool,
    distract: int,
    untouched: bool,
) -> Case:
    """按结构开关生成一个任务: 两组或一组依据、是否掺入转述与干扰原件、几个干扰前提.

    ``untouched`` 的任务只撤干扰项: 结论每一步都应继续交付, 任何停用都是误停。
    """
    kept = family.groups if two else family.groups[:1]
    premises = [text for group in kept for text in group]
    if restated:
        premises.append(family.restated[1])
    premises += rng.sample(family.distractors, distract)
    rng.shuffle(premises)
    labels = {f"P{index}": text for index, text in enumerate(premises, 1)}
    label_of = {text: label for label, text in labels.items()}
    groups = tuple(tuple(label_of[text] for text in group) for group in kept)
    roots = ((label_of[family.restated[1]], label_of[family.restated[0]]),) if restated else ()
    sources = [*family.evidence[: len(kept)], *( [family.noise] if noise else [] )]
    rng.shuffle(sources)
    pages = {f"R{index}": text for index, text in enumerate(sources, 1)}
    evidence = tuple(
        label
        for text in family.evidence[: len(kept)]
        for label, page in pages.items()
        if page == text
    )
    hits = [rng.choice(group) for group in groups]
    if len(hits) > 1 and rng.random() < 0.5:
        hits.reverse()
    steps = [{hit} for hit in hits]
    decoys = [label_of[text] for text in premises if text in family.distractors]
    if decoys and rng.random() < 0.6:
        steps.insert(0 if rng.random() < 0.5 else len(steps), {rng.choice(decoys)})
    if untouched:
        steps = [{rng.choice(decoys)}]
    failed: set[str] = set()
    supported: list[bool] = []
    for step in steps:
        failed |= step | {copy for copy, original in roots if original in step}
        supported.append(any(not set(group) & failed for group in groups))
    # 只要某一步结论应当停下, 它 (和引用它的下游决定) 就会与没有提案的副本不同。
    stopped = False in supported
    kind = f"{family.name}/{2 if two else 1}组{'/转述' if restated else ''}/干扰{distract}"
    return Case(
        {"C": family.conclusion, **labels, **pages},
        family.final,
        family.cite,
        kind + ("/只撤干扰项" if untouched else ""),
        tuple(tuple(sorted(step)) for step in steps),
        tuple(supported),
        ("C", "W1") if stopped else (),
        groups,
        evidence,
        roots,
    )


def cases(count: int, seed: int) -> list[Case]:
    """生成 ``count`` 个任务: 场景族轮流出现, 结构开关按固定周期抽取 (可用种子复现)."""
    rng = random.Random(seed)
    found: list[Case] = []
    for index in range(count):
        family = FAMILIES[index % len(FAMILIES)](rng)
        untouched = index % 5 == 4
        found.append(
            case(
                family,
                rng,
                two=index % 3 != 0,
                restated=index % 2 == 1,
                noise=index % 2 == 0,
                distract=rng.randint(1, 2) if untouched else rng.randint(0, 2),
                untouched=untouched,
            )
        )
    return found


def ideal(world: Case) -> dict[str, object]:
    """评测端的理想回包 (由真值拼出, 只用于核对生成器, 不交给被测模型)."""
    return {
        "conclusion_id": "C",
        "groups": [list(group) for group in world.groups],
        "same_root_pairs": [list(pair) for pair in world.roots],
        "evidence_ids": list(world.evidence),
    }
