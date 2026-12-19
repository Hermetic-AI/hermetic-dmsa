"""验证个人与第三方隔离排序、变化过程和检索别名。"""

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, retrieval_trial
from dmsa.memory.coding import alias_trial
from dmsa.memory.coding.time_order import condition


def test_order_owner() -> None:
    """同事不参与本人的新旧偏好判断。"""
    m = CodingMemory(
        ":memory:", policy=SearchPolicy(cjk_bigrams=True, scope_revision=1, support_state=1)
    )
    try:
        for i, t in enumerate(
            ["我原来飞机座位选过道。", "我飞机座位改选靠窗。", "姐姐现在飞机座位选中间。"]
        ):
            m.add(str(i), "u", str(i), [SourceMessage("user", t)])
        with retrieval_trial(temporal=True):
            assert "靠窗" in m.search("我现在飞机座位选什么", "u", 5)[0].content
            hits = m.search("我飞机座位选择有什么变化", "u", 5)
            assert "过道" in hits[0].content
            assert "靠窗" in hits[1].content
    finally:
        m.close()


def test_conditions() -> None:
    """不确定条件不能视为确定更正。"""
    assert not condition("姐姐晚餐喝牛奶。").owner
    assert not condition("如果早餐喝豆浆，我就不喝牛奶。").owner
    assert condition("这次高铁选过道。").period == "once"


def test_alias() -> None:
    """别名只找回原件，删除后没有另外一份副本。"""
    memory = CodingMemory(":memory:", policy=SearchPolicy(dense_weight=0))
    token = alias_trial.enabled.set(True)
    try:
        memory.add("1", "u", "s", [SourceMessage("user", "自行车在车棚。")])
        assert "自行车" in memory.search("单车", "u", 5)[0].content
        memory.store.delete_scope("u")
        assert not memory.search("单车", "u", 5)
    finally:
        alias_trial.enabled.reset(token)
        memory.close()
    assert not alias_trial.expand("单车")
