"""适用范围 guard 纯集合判定的行为测试.

覆盖: 不相交 / 相等 / 包含 (含 belongs_to 声明链) / 保守 overlap /
JSON 往返与坏数据回退 / 语境匹配与 city→region 消解.
"""

from __future__ import annotations

from dmsa.memory.kernel.scope_guards import (
    REL_DISJOINT,
    REL_EQUAL,
    REL_OVERLAP,
    REL_SUBSET,
    REL_SUPERSET,
    guard_conflicts,
    guard_covers,
    guard_from_json,
    guard_matches_context,
    guard_relation,
    guard_subset,
    guard_to_json,
    normalize_guard,
)

WORKDAY = (("day_class", "workday"),)
WEEKEND = (("day_class", "weekend"),)
APRIL = (("month", "04"),)
BJ_APRIL = (("city", "北京"), ("month", "04"))
CN = (("region", "国内"),)
CONTAINS_CN = {("city", "北京"): (("region", "国内"),)}


def test_conflicting_day_class_is_disjoint() -> None:
    """正常路径: 同维度不同取值必然不相交, 这是唯一可证的相斥判定."""
    assert guard_conflicts(WORKDAY, WEEKEND)
    assert guard_relation(WORKDAY, WEEKEND, {}) == REL_DISJOINT
    assert guard_relation(APRIL, (("month", "05"),), {}) == REL_DISJOINT


def test_empty_guard_covers_everything() -> None:
    """边界条件: 空范围 (无条件) 与任何范围都相等或不 narrower."""
    assert guard_relation((), (), {}) == REL_EQUAL
    assert guard_relation(APRIL, (), {}) == REL_SUBSET
    assert guard_subset(APRIL, (), {}) is True
    # 无条件断言不可能窄于有条件断言.
    assert guard_subset((), APRIL, {}) is False


def test_city_subset_region_requires_declaration() -> None:
    """包含声明: 只有库内 belongs_to 声明才允许 city 落入 region."""
    assert guard_relation(BJ_APRIL, CN, CONTAINS_CN) == REL_SUBSET
    # 没有声明时不自动当作包含, 保守视为可能相交.
    assert guard_relation(BJ_APRIL, CN, {}) == REL_OVERLAP


def test_unknown_dimensions_stay_overlap() -> None:
    """反例: 维度不可比 (month vs region) 不当包含也不当相斥, 保守并存."""
    assert guard_relation(APRIL, CN, CONTAINS_CN) == REL_OVERLAP
    assert guard_subset(APRIL, CN, CONTAINS_CN) is None


def test_superset_and_equal_relations() -> None:
    """边界条件: 相等与真包含方向都要区分."""
    assert guard_relation(WORKDAY, WORKDAY, {}) == REL_EQUAL
    assert guard_relation(CN, BJ_APRIL, CONTAINS_CN) == REL_SUPERSET


def test_guard_covers_walks_declaration_chain() -> None:
    """正常路径: contains 链可逐级向上; 成环时不悬挂."""
    chain = {("city", "北京"): (("region", "国内"),), ("region", "国内"): (("region", "国内"),)}
    assert guard_covers("city", "北京", "region", "国内", chain)
    assert not guard_covers("city", "上海", "region", "国内", chain)


def test_json_roundtrip_and_bad_data() -> None:
    """异常路径: 坏 JSON 或非列表数据一律回退无条件, 不抛错."""
    guard = normalize_guard([("month", "04"), ("month", "04"), ("day_class", "workday")])
    assert guard == (("day_class", "workday"), ("month", "04"))
    assert guard_from_json(guard_to_json(guard)) == guard
    assert guard_from_json("") == ()
    assert guard_from_json("not-json") == ()
    assert guard_from_json('{"a": 1}') == ()
    assert guard_to_json(()) == ""


def test_context_matching_excludes_only_conflicts() -> None:
    """语境匹配: 语境未给出的维度不排除; 同维度异值排除."""
    assert guard_matches_context(WORKDAY, WORKDAY)
    assert not guard_matches_context(WEEKEND, WORKDAY)
    assert guard_matches_context(APRIL, WORKDAY)
    assert guard_matches_context((), WORKDAY)


def test_normalize_guard_rejects_malformed_pairs() -> None:
    """异常路径: 非键值对与非字符串元素被丢弃, 整体非序列时回退无条件."""
    assert normalize_guard([("month", "04"), "bad", (1, 2), ("k",), None]) == (("month", "04"),)
    assert normalize_guard("abc") == ()  # type: ignore[arg-type]
    assert normalize_guard(None) == ()  # type: ignore[arg-type]
