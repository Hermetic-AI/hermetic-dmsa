"""scope_revision 只读接口的行为测试: 可见断言、历史回看与变更记录.

覆盖: 主语/关系/有效日/已知版本筛选、时间区间左闭右开、语境匹配与
包含消解、例外残余标注、按版本区间的变更只读方法与序列化视图.
"""

from __future__ import annotations

from dmsa.memory.coding import CodingMemory, SourceMessage
from dmsa.memory.kernel.scope_revision import ClaimView, revision_changes, visible_claims

CTX_WORK = (("day_class", "workday"),)


def user(text: str, ts: int = 1_700_000_000) -> SourceMessage:
    """构造带时间戳的用户消息."""
    return SourceMessage("user", text, ts)


def build_scenario() -> CodingMemory:
    """两条偏好 + 一次工作日替换, 供历史回看与变更断言."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("我喜欢在工作日喝咖啡。")])
    mem.add("1", "test", "s", [user("我喜欢在周末喝茶。")])
    mem.add("2", "test", "s", [user("工作日改喝牛奶，不再喝咖啡，周末不变。")])
    return mem


def test_visible_claims_entity_filters() -> None:
    """正常路径: 主语与关系筛选各自生效, 空筛选返回全部."""
    db = build_scenario().store.db
    assert sorted(
        c.value for c in visible_claims(db, "test", subject="我", relation="preference")
    ) == ["牛奶", "茶"]
    assert sorted(c.value for c in visible_claims(db, "test", subject="我")) == ["牛奶", "茶"]
    assert visible_claims(db, "test", subject="别人") == []


def test_valid_at_window_is_left_closed_right_open() -> None:
    """边界条件: 有效日区间左闭右开, 边界当天归属左端."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add("1", "test", "s", [user("从2025-03-01到2025-04-30住宿上限为650元。")])
    db = mem.store.db
    claims = {c.value: c for c in visible_claims(db, "test", relation="limit")}
    exception = next(c for c in claims.values() if c.value == "650元")
    assert exception.valid_from == "2025-03-01"
    assert exception.valid_to == "2025-05-01"
    def window(day: str) -> set[str]:
        """读取指定有效日下的可见值集合."""
        return {c.value for c in visible_claims(db, "test", relation="limit", valid_at=day)}

    assert window("2025-02-28") == {"500元"}
    # 窗口期内例外生效, 旧断言在该坐标下不是现行结论.
    assert window("2025-03-01") == {"650元"}
    assert window("2025-04-30") == {"650元"}
    # 期满自动回落到一般规则.
    assert window("2025-05-01") == {"500元"}


def test_known_rev_historical_view_not_polluted() -> None:
    """历史回看: 已知版本停在替换之前时, 旧结论仍然完整可见."""
    db = build_scenario().store.db
    at_first = visible_claims(db, "test", known_rev=1, context=CTX_WORK)
    assert [c.value for c in at_first] == ["咖啡"]
    at_second = visible_claims(db, "test", known_rev=2, context=CTX_WORK)
    assert [c.value for c in at_second] == ["咖啡"]
    after = visible_claims(db, "test", known_rev=3, context=CTX_WORK)
    assert [c.value for c in after] == ["牛奶"]
    # 当前视角下旧咖啡不可见.
    assert [c.value for c in visible_claims(db, "test", context=CTX_WORK)] == ["牛奶"]


def test_context_matching_with_containment() -> None:
    """语境匹配: 同维度异值排除; 未证实包含关系的 city 语境保守保留并带条件."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内出差，住宿上限为500元。")])
    mem.add("1", "test", "s", [user("北京属于国内。")])
    db = mem.store.db
    beijing = visible_claims(db, "test", relation="limit", context=(("city", "北京"),))
    assert [c.value for c in beijing] == ["500元"]
    # 未声明包含的未知城市不排除候选, 保留断言并保留其范围条件标注.
    unknown = visible_claims(db, "test", relation="limit", context=(("city", "里斯本"),))
    assert [c.value for c in unknown] == ["500元"]
    assert unknown[0].guard == (("region", "国内"),)
    # 同维度异值直接排除.
    assert visible_claims(db, "test", relation="limit", context=(("region", "海外"),)) == []


def test_exception_restriction_annotated_without_context() -> None:
    """例外残余: 不带语境时旧断言可见但带 except_by 标注; 带语境则隐藏."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("国内标准500元。")])
    mem.add("1", "test", "s", [user("北京属于国内。")])
    mem.add("2", "test", "s", [user("国内标准500元，仅北京4月为650元。")])
    db = mem.store.db
    plain = {c.value: c for c in visible_claims(db, "test", relation="limit")}
    assert plain["500元"].restricted_by
    april_bj = (("city", "北京"), ("month", "04"))
    april = visible_claims(db, "test", relation="limit", context=april_bj)
    assert [c.value for c in april] == ["650元"]
    may_bj = (("city", "北京"), ("month", "05"))
    may = visible_claims(db, "test", relation="limit", context=may_bj)
    assert [c.value for c in may] == ["500元"]


def test_revision_changes_window_and_summaries() -> None:
    """变更记录: (since, until] 区间过滤, 双方断言摘要可追溯来源."""
    db = build_scenario().store.db
    assert revision_changes(db, "test", since_revision=3) == []
    events = revision_changes(db, "test")
    assert len(events) == 1
    event = events[0]
    assert event["op"] == "REPLACE"
    assert event["revision"] == 3
    assert event["old"]["value"] == "咖啡"
    assert event["old"]["mid"]
    assert event["new"]["value"] == "牛奶"
    assert event["reason"] == "explicit_replace"
    assert revision_changes(db, "test", until_revision=2) == []


def test_claim_view_to_dict_roundtrip() -> None:
    """序列化: to_dict 输出键值对形式的 guard, 字段可追溯."""
    db = build_scenario().store.db
    claim = visible_claims(db, "test", context=CTX_WORK)[0]
    assert isinstance(claim, ClaimView)
    payload = claim.to_dict()
    assert payload["value"] == "牛奶"
    assert payload["guard"] == [["day_class", "workday"]]
    assert payload["mid"]
    assert payload["revision"] == 3
    assert payload["span_end"] > payload["span_start"]


def test_belongs_to_hidden_by_default_but_filterable() -> None:
    """边界条件: 包含声明默认不混入可见断言, 显式筛选时可见."""
    mem = CodingMemory(":memory:")
    mem.add("0", "test", "s", [user("北京属于国内。")])
    db = mem.store.db
    assert visible_claims(db, "test") == []
    claims = visible_claims(db, "test", relation="belongs_to")
    assert [c.value for c in claims] == ["国内"]


def test_unknown_scope_returns_empty() -> None:
    """异常路径: 不存在的 scope 返回空列表而不是报错."""
    db = build_scenario().store.db
    assert visible_claims(db, "nobody") == []
    assert revision_changes(db, "nobody") == []
