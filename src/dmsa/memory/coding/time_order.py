"""时间排序实验只重排已授权的同属性证据，不放宽已有可见性。"""

from __future__ import annotations

import re
from collections import defaultdict
from contextvars import ContextVar
from typing import TYPE_CHECKING, NamedTuple

from dmsa.memory.coding.trials import active_trial
from dmsa.memory.kernel.search_trace import mark

if TYPE_CHECKING:
    from dmsa.memory.coding.storage import CodingStore
    from dmsa.memory.coding.temporal import AsOf

_PRESENT = re.compile(r"现在|目前|当前|如今|最近|平时|一般|通常|日常|下次|长期|以后")
_PAST = re.compile(r"过去|以前|曾经|之前|当初|最初|原来|此前|当时")
_CHANGE = re.compile(r"改成|改为|改喝|换成|换为|从今|从现|不再|开始不|改选|以后只")
_ONCE = re.compile(r"本次|这次|这趟|临时|仅限今天|今天例外")
_BOTH = re.compile(r"变化|变迁|变更过程|先后|分别|前后|怎么改")
_DATE = re.compile(r"\d{4}[年./-]|\d{1,2}月\d{1,2}日")
_OTHER = re.compile(
    r"他|她|同事|朋友|家人|姐姐|哥哥|弟弟|妹妹|客户|同学|老板|父亲|母亲|爸爸|妈妈|小[\u4e00-\u9fff]说"
)
_CONDITION = re.compile(r"如果|除非|只要|仅当|才会|的时候|情况下|假如|假设|可能|打算|比如")
_FIELDS = {
    "drink": re.compile(r"喝|饮品|咖啡|茶饮|拿铁|美式|豆浆"),
    "seat": re.compile(r"座位|选座|靠窗|过道|走道|坐哪"),
    "lodging": re.compile(r"住宿|房型|酒店|客房"),
    "commute": re.compile(r"通勤|上下班|代步"),
    "address": re.compile(r"住址|住在|居住|搬到|搬家|住哪"),
}
_SCENES = {
    "flight": re.compile(r"飞机|坐飞机|航班|飞行|机票"),
    "train": re.compile(r"高铁|火车|动车"),
    "movie": re.compile(r"影院|电影"),
    "morning": re.compile(r"早餐|早饭|早上"),
    "evening": re.compile(r"晚饭|晚餐|晚上"),
}


class Condition(NamedTuple):
    """开发对照的主体、属性、场景及时间。没有核准的条件不得用于人工组。"""

    owner: bool
    fields: tuple[str, ...]
    scene: tuple[str, ...]
    period: str


manual_conditions: ContextVar[dict[tuple[str, str], Condition] | None] = ContextVar(
    "trial_manual_conditions", default=None
)


def condition(text: str) -> Condition:
    """提取可用于比较的显式条件，疑问、假设和具体日期保守跳过。"""
    owner = not (
        _OTHER.search(text)
        or _CONDITION.search(text)
        or _DATE.search(text)
        or re.search("[？?]", text)
    )
    period = (
        "once"
        if _ONCE.search(text)
        else "current"
        if _CHANGE.search(text)
        else "past"
        if _PAST.search(text)
        else "unknown"
    )
    return Condition(owner, _matches(text, _FIELDS), _matches(text, _SCENES), period)


def intent(query: str) -> str:
    """不从写入次序推断日历时间，具体日期由已有时序模块判定。"""
    if _DATE.search(query):
        return "dated"
    if _BOTH.search(query) or (_PAST.search(query) and _PRESENT.search(query)):
        return "change"
    if _ONCE.search(query):
        return "once"
    if _PAST.search(query):
        return "past"
    return "current" if _PRESENT.search(query) else "unknown"


def _matches(text: str, groups: dict[str, re.Pattern[str]]) -> tuple[str, ...]:
    return tuple(key for key, pattern in groups.items() if pattern.search(text))


def sort_expanded(expanded: list[str], ranks: dict[str, float], seeds: list[str]) -> None:
    """扩展邻居之后，同分原件保留时态判断的次序。"""
    if not active_trial.get().temporal:
        expanded.sort(key=lambda cid: (-ranks[cid], cid))
        return
    positions = {cid: i for i, cid in enumerate(seeds)}
    expanded.sort(key=lambda cid: (-ranks[cid], positions.get(cid, len(seeds)), cid))


def order(
    store: CodingStore,
    scope: str,
    query: str,
    ranks: dict[str, float],
    as_of: AsOf | None,
    valid_at: str | None,
) -> list[str]:
    """按同一场景内的显式时间线索调整顺序，缺少条件时保留原排序。"""
    ids = sorted(ranks, key=lambda key: (-ranks[key], key))
    if not active_trial.get().temporal:
        return ids
    mode = "dated" if valid_at else intent(query)
    mark("rank.before_time", ids)
    fields = _matches(query, _FIELDS)
    scene = _matches(query, _SCENES)
    if (
        mode in ("current", "past", "once", "change")
        and len(fields) == 1
        and not _OTHER.search(query)
    ):
        groups: dict[tuple[str, ...], list[tuple[int, str]]] = defaultdict(list)
        for row in store.rows_by_ids(scope, tuple(ids), as_of):
            text = str(row["text"])
            manual = manual_conditions.get()
            info = condition(text) if manual is None else manual.get((scope, str(row["id"])))
            if row["role"] != "user" or info is None or info.fields != fields:
                continue
            context = info.scene
            if scene and scene != context:
                continue
            if not info.owner:
                if "我" in query and (manual is not None or _OTHER.search(text)):
                    groups[context].append((-1, str(row["id"])))
                continue
            once = info.period == "once"
            old = info.period == "past"
            correction = info.period == "current"
            priority = 0
            if mode == "change":
                priority = 2 if old else int(correction)
            elif mode == "once":
                priority = int(once)
            elif not once:
                priority = 1 + int((old and not correction) if mode == "past" else correction)
            groups[context].append((priority, str(row["id"])))
        positions = {key: n for n, key in enumerate(ids)}
        for group in groups.values():
            if mode == "change" and sorted(p for p, _ in group if p > 0) != [1, 2]:
                continue
            if len({priority for priority, _ in group}) < 2:
                continue
            slots = sorted(positions[key] for _, key in group)
            scores = [ranks[ids[n]] for n in slots]
            ordered = sorted(group, key=lambda pair: (-pair[0], positions[pair[1]]))
            for n, score, (_, key) in zip(slots, scores, ordered, strict=True):
                ids[n] = key
                ranks[key] = score
            mark("time_priority", [ids[slots[0]]], mode)
    mark("rank.time." + mode, ids)
    return ids
