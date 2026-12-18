"""适用范围 guard 的纯集合判定: 不相交 / 包含 / 保守并存.

guard 表示为排序去重的 ``(维度, 取值)`` 键值对元组, 空元组表示无条件断言
(适用于一切语境). 本模块是纯函数: 不读库、不依赖项目其他内部模块, 供写入
侧 (:mod:`dmsa.memory.adapters.claim_scope` 与 :mod:`dmsa.memory.coding.scope_store`)
和读取侧 (:mod:`dmsa.memory.kernel.scope_revision`) 共用.

维度层级 ``KEY_PARENTS`` 只声明语法维度之间的从属结构 (city 从属于 region),
不包含任何具体地名; 具体包含关系 (例如「北京属于国内」) 必须由库内
belongs_to 断言显式声明, 由调用方整理成 ``contains`` 映射后传入.
没有声明时集合关系一律从保守方向解释: 只有证明同维度异值才判不相交;
证明不了包含关系就并存保留证据, 不自动当作包含 (开发手册 01 节第 3 条).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

# guard 的规范类型: 排序去重的 (维度, 取值) 元组.
Guard = tuple[tuple[str, str], ...]

# 语法维度从属: city 级范围可以落进 region 级范围; 只描述维度结构, 与地名无关.
KEY_PARENTS: dict[str, str] = {"city": "region"}

# 集合关系档位: 供写入侧的覆盖决策与读取侧的语境匹配共用.
REL_DISJOINT = "disjoint"
REL_EQUAL = "equal"
REL_SUBSET = "subset"
REL_SUPERSET = "superset"
REL_OVERLAP = "overlap"


def normalize_guard(pairs: object) -> Guard:
    """把任意键值对序列规范化为排序去重的 guard 元组."""
    if not isinstance(pairs, (tuple, list)):
        return ()
    result: set[tuple[str, str]] = set()
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            continue
        key, value = pair[0], pair[1]
        if isinstance(key, str) and isinstance(value, str) and key and value:
            result.add((key, value))
    return tuple(sorted(result))


def guard_from_json(text: str) -> Guard:
    """从 JSON 文本还原 guard; 旧库缺列或坏数据一律回退无条件."""
    if not text:
        return ()
    try:
        import json

        loaded = json.loads(text)
    except ValueError:
        return ()
    return normalize_guard(loaded) if isinstance(loaded, list) else ()


def guard_to_json(guard: Guard) -> str:
    """把 guard 序列化为稳定 JSON 文本, 空元组存空串表示无条件."""
    if not guard:
        return ""
    import json

    return json.dumps([list(pair) for pair in guard], ensure_ascii=False)


def guard_conflicts(a: Guard, b: Guard) -> bool:
    """同一维度出现不同取值: 范围必然不相交, 这是唯一可证的相斥判定."""
    right = dict(b)
    return any(key in right and value != right[key] for key, value in a)


def guard_covers(
    key: str,
    value: str,
    parent_key: str,
    parent_value: str,
    contains: dict[tuple[str, str], tuple[tuple[str, str], ...]],
) -> bool:
    """判断 (key, value) 是否 (直接或沿声明链) 落入 (parent_key, parent_value).

    ``contains`` 把一个 (维度, 取值) 映射到它直接所属的键值对列表, 来自库内
    显式 belongs_to 断言; 沿链向上查找, 成环时靠 visited 收敛.
    """
    current: tuple[str, str] | None = (key, value)
    visited: set[tuple[str, str]] = set()
    while current is not None and current not in visited:
        visited.add(current)
        if current == (parent_key, parent_value):
            return True
        key_now, _ = current
        parents = contains.get(current, ())
        if KEY_PARENTS.get(key_now) == parent_key and (parent_key, parent_value) in parents:
            return True
        current = parents[0] if parents else None
    return False


def guard_subset(
    a: Guard,
    b: Guard,
    contains: dict[tuple[str, str], tuple[tuple[str, str], ...]],
) -> bool | None:
    """判断 a 是否 ⊆ b; 无法证明时返回 None (不自动当作包含).

    b 为空表示无条件, 任何 a 都落入其中; a 为空而 b 非空时, 无条件断言
    不可能窄于一个有条件断言, 直接返回 False.
    """
    if not b:
        return True
    if not a:
        return False
    matched = 0
    for parent_key, parent_value in b:
        if not any(
            guard_covers(key, value, parent_key, parent_value, contains) for key, value in a
        ):
            return None
        matched += 1
    return matched > 0


def guard_relation(
    a: Guard,
    b: Guard,
    contains: dict[tuple[str, str], tuple[tuple[str, str], ...]],
) -> str:
    """返回 a 相对 b 的保守集合关系档位.

    只有同维度异值才判不相交; 包含关系需要显式声明; 维度不可比或互不
    包含都归入 overlap (可能相交, 不自动覆盖), 满足「未知集合关系不当成
    包含」的保守约定.
    """
    if a == b:
        return REL_EQUAL
    if guard_conflicts(a, b):
        return REL_DISJOINT
    a_in_b = guard_subset(a, b, contains)
    b_in_a = guard_subset(b, a, contains)
    if a_in_b is True:
        return REL_SUBSET
    if b_in_a is True:
        return REL_SUPERSET
    return REL_OVERLAP


def guard_matches_context(guard: Guard, context: Guard) -> bool:
    """判断断言是否可能适用于查询语境: 语境未给出的维度不参与排除.

    语境与断言在同一维度上给出不同取值时必然不适用; 语境给出更细维度
    (city) 而断言是更粗维度 (region) 时, 由调用方先用 ``contains`` 消解,
    本函数只做可直接比较的保守判断.
    """
    right = dict(context)
    return not any(key in right and value != right[key] for key, value in guard)


_MONTHS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二"]
_MONTH = r"(?:1[012]|0?[1-9]|十一|十二|[一二三四五六七八九十])月"


def _next_month(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def calendar_window(body: str, anchor: date) -> tuple[str, str, str]:
    """从消息日期解析相对月份，去掉得知时间，返回待解析正文和有效期。"""
    text = re.sub(rf"^(?:\d{{4}}年)?{_MONTH}(?:才)?(?:得知|获悉|发现)[，,:： ]*", "", body)
    future = re.search(r"(?:从)?下个?月(?:开始|起)", text)
    if future:
        return text[: future.start()] + text[future.end() :], _next_month(anchor).isoformat(), ""
    match = re.search(rf"(只在|仅在)?(?:(\d{{4}})年)?({_MONTH})", text)
    if not match or not (match[1] or text != body or "更正" in text):
        return body, "", ""
    token = match[3][:-1]
    month = int(token) if token.isdigit() else _MONTHS.index(token) + 1
    year = int(match[2] or anchor.year)
    if not 1 <= year < 9999:
        return body, "", ""
    start = date(year, month, 1)
    return (
        text[: match.start()] + text[match.end() :],
        start.isoformat(),
        _next_month(start).isoformat(),
    )


def renamed_subjects(rows: list[sqlite3.Row]) -> dict[str, str]:
    """按来源顺序应用明确更名。旧名和新名均保留对当前规范名的映射。"""
    names: dict[str, str] = {}
    for row in rows:
        if row["relation"] == "rename" and row["modality"] == "assert" and row["role"] == "user":
            old, new = row["subject"], row["value"]
            names = {key: new if name == old else name for key, name in names.items()}
            names[old] = new
    return names
