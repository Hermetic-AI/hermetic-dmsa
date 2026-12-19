"""开发题、判定规则和统计分母的离线契约。"""

from collections import Counter

import pytest

from benchmarks.comparison.dev_cases import corpus
from benchmarks.comparison.dev_replay import summarize
from benchmarks.comparison.evidence_trial import decide
from benchmarks.comparison.paired_dev import paired
from dmsa.errors import ConfigError


def test_labels() -> None:
    """每组数量和修订可见性固定。"""
    counts: Counter[str] = Counter()
    for user in range(10):
        docs, cases = corpus(user)
        assert len(set(docs)) == len(docs)
        for case in cases:
            counts[case.group] += 1
            assert all(1 <= i <= case.revision <= len(docs) for i in case.targets)
            assert not set(case.targets).intersection(case.invalid)
            assert bool(case.targets) == (case.group != "absent")
    assert len(counts) == 6
    assert set(counts.values()) == {20}


@pytest.mark.parametrize(
    ("query", "doc", "state"),
    [
        ("我的护照号是多少？", "同事的护照号是 XY-234。", "unknown"),
        ("我的护照号是多少？", "我的订单号是 XY-234。", "unknown"),
        ("我的护照号是多少？", "我的护照号是 AB234。", "supported"),
        ("订单 ＡＢ－１２ 的状态？", "我的订单编号 AB-123，状态已寄出。", "unknown"),
        ("订单 ＡＢ－１２ 的状态？", "我的订单编号 AB-12，状态已寄出。", "supported"),
        ("我现在早餐喝什么？", "我以前早餐喝牛奶。", "unknown"),
        ("我现在早餐喝什么？", "我晚餐喝牛奶。", "unknown"),
        ("我现在早餐喝什么？", "我早餐喝牛奶。", "supported"),
        ("我现在早餐喝什么？", "我早餐喝不含糖的牛奶。", "unknown"),
        ("过道", "我坐过道。", "unassessed"),
    ],
)
def test_fields(query: str, doc: str, state: str) -> None:
    """同一字段还要检查主体、场景、时间及完整编号。"""
    assert decide(query, [(1, doc)]).state == state


def test_conflict() -> None:
    """补查不循环，也不允许新排名覆盖仍有效的矛盾记录。"""
    seen = []

    def supplement(query: str) -> list[tuple[int, str]]:
        seen.append(query)
        return [(2, "我早餐喝茶。")]

    result = decide("我现在早餐喝什么？", [(1, "我早餐喝水。"), (2, "我早餐喝茶。")], supplement)
    assert result.state == "conflict"
    assert result.retries == len(seen) == 1
    assert decide("我的护照号是多少？", [], failed=True).state == "unavailable"


def test_resolve_explicit_conflict() -> None:
    """明确的全量撤销才允许用补查证据替换两种旧值。"""
    result = decide(
        "我现在早餐喝什么？",
        [(1, "我早餐喝水。"), (2, "我早餐喝茶。")],
        lambda _: [(3, "我早餐喝更正为豆浆，原记录全部作废。")],
    )
    assert result.state == "supported"
    assert result.evidence == (3,)
    assert result.retries == 1


def test_denominators() -> None:
    """服务失败不计正确拒答，多证据不能只取一条。"""
    rows = [
        {
            "delivery": [1],
            "targets": targets,
            "evidence": [],
            "invalid": [],
            "future": 0,
            "state": state,
        }
        for state, targets in [
            ("unavailable", ()),
            ("unknown", ()),
            ("unassessed", (1, 2)),
            ("unknown", (1,)),
        ]
    ]
    result = summarize(rows)
    assert result["absent"] == result["assessable"] == result["rejected"] == 1
    assert result["first"] == 2
    assert result["complete"] == 1


def test_paired() -> None:
    """缺少对照、重复样本均应阻断比较。"""
    rows = [
        {"arm": arm, "targets": [1], "delivery": [i], "user": 1, "case": 1}
        for arm, i in [("control", 2), ("joint", 1)]
    ]
    assert paired(rows, "joint")["interval95"] == [1, 1]
    for invalid in (rows[:1], rows * 2, []):
        with pytest.raises(ConfigError):
            paired(invalid, "joint")
