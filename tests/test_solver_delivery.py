"""§4.2 解题器接线适配器的测试: 默认关闭逐字一致, 启用后走条件化交付.

覆盖: 默认路径与朴素拼接逐字一致且只记 retrieved/delivered 两阶段、
启用后被否定证据不再进入文本、条件未知条目显式标注、补读建议以
[recheck] 行附在文末、台账的 delivered 与最终文本一致。
"""

from __future__ import annotations

from benchmarks.coding.solver_delivery import delivery_text


class Hit:
    """检索命中桩."""

    def __init__(self, cid: str, content: str) -> None:
        self.id = cid
        self.content = content


def hits() -> list[Hit]:
    """构造三条命中: 一条有效结论 + 一条被否定 + 一条带条件未知."""
    return [
        Hit("h1", "修复说明: 缓存要带租户键，否则会串数据。"),
        Hit("h2", "旧的错误结论: 缓存不需要租户键。"),
        Hit("h3", "读旧价格是过期太慢（当时 cache_key=tenant）。"),
    ]


def test_disabled_matches_plain_concatenation_exactly() -> None:
    """默认关闭: 与朴素拼接逐字一致, 台账只到 delivered 阶段."""
    text, ledger = delivery_text(hits(), enabled=False, budget_chars=10000)
    assert text == "\n".join(hit.content for hit in hits())
    snapshot = ledger.snapshot()
    assert set(snapshot["stages"]) == {"h1", "h2", "h3"}
    assert all(stage == "delivered" for stage in snapshot["stages"].values())


def test_enabled_adapter_passes_refuted_and_conditions() -> None:
    """适配器: refuted_ids 与 conditions_by_id 的传递生效, 抑制与标注同时成立."""
    text, _ledger = delivery_text(
        hits(),
        enabled=True,
        refuted_ids={"h2"},
        conditions_by_id={"h3": (("cache_key", "tenant"),)},
        budget_chars=10000,
    )
    assert "旧的错误结论" not in text  # h2 被抑制
    assert "[条件未知，暂缓推荐] 读旧价格" in text  # h3 条件未知标注
    assert "[suppressed] 1 条已否定证据不再投喂" in text


def test_enabled_text_carries_recheck_and_condition_markers() -> None:
    """启用规则版: 条件未知标注与 [recheck] 建议都进入文本."""
    text, _ledger = delivery_text(
        hits(),
        enabled=True,
        task_conditions=(("cache_key", "user"),),
        repeat_failures=2,
        conditions_by_id={"h3": (("cache_key", "tenant"),)},
        budget_chars=10000,
    )
    assert "[条件未知，暂缓推荐]" in text
    assert "[recheck repeat_failure]" in text
    assert "[recheck missing_precondition]" in text
    assert "旧的错误结论" in text  # 未标记 refuted 的候选仍正常进入文本


def test_enabled_suppression_requires_refuted_flag() -> None:
    """核心规则: 只有调用方标记 refuted 的证据被抑制, 其余照常进入文本."""
    text, _ledger = delivery_text(
        [Hit("h1", "有效结论"), Hit("h2", "普通背景")],
        enabled=True,
        budget_chars=10000,
    )
    assert "有效结论" in text
    assert "普通背景" in text
    suppressed_text, ledger = delivery_text(
        [Hit("h1", "有效结论"), Hit("h2", "已被否定的结论")],
        enabled=True,
        refuted_ids={"h2"},
        budget_chars=10000,
    )
    assert "已被否定的结论" not in suppressed_text
    assert "[suppressed] 1 条已否定证据不再投喂" in suppressed_text
    # 被抑制的证据停留在 retrieved 阶段, 未进入提示
    assert ledger.snapshot()["stages"]["h2"] == "retrieved"


def test_truncated_away_unit_stays_retrieved() -> None:
    """台账按渲染区间记账: 部分进入提示的算送达, 完全被截掉的不算."""
    text, ledger = delivery_text(
        [Hit("h1", "A" * 80), Hit("h2", "B" * 80), Hit("h3", "C" * 80)],
        enabled=False,
        budget_chars=100,
    )
    assert len(text) == 100
    assert text.endswith("B" * 19)  # h2 有 19 个字符真的进入了提示
    stages = ledger.snapshot()["stages"]
    assert stages["h1"] == "delivered"
    assert stages["h2"] == "delivered"
    assert stages["h3"] == "retrieved"  # 起点 162 ≥ 100, 完全在截断文本之外


def test_shared_prefix_suppressed_unit_not_marked_delivered() -> None:
    """反例（2026-12-13 复现）: 共用 64+ 字符前缀的两条证据, 被抑制的那条不得借前缀错记成已送达."""
    shared = "shared prefix " * 6  # 84 字符, 足够覆盖旧实现的前 64 字符探针
    first = shared + "tail one"
    second = shared + "tail two"
    _text, ledger = delivery_text(
        [Hit("h1", first), Hit("h2", second)],
        enabled=True,
        refuted_ids={"h2"},
        budget_chars=10000,
    )
    stages = ledger.snapshot()["stages"]
    assert stages["h1"] == "delivered"
    assert stages["h2"] == "retrieved"
