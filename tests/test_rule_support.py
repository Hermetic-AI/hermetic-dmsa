"""规则支持记账与目标仓验证状态的测试（方案 §4.1 泛化/迁移验收）.

验收口径: 用同源重复、独立成功、碰巧成功、目标仓条件相反四类样本,
验证不会把重复转载当成多次独立支持, 反例阻断晋升, 双独立支持加目标仓
验证才允许提炼为通用规则。
"""

from __future__ import annotations

import sqlite3

import pytest

from dmsa.memory.coding.generalize import SourceSlice
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.rule_support import (
    MIN_INDEPENDENT_SUPPORTS,
    STATUS_CONTRADICTED,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    classify_support,
    promotion_status,
    record_counterexample,
    record_rule_support,
    verification_of,
    verify_rule,
)

RULE = "rule-abc"


def make_db() -> sqlite3.Connection:
    """建一个带全量 schema 与规则验证表的内存库."""
    from dmsa.memory.coding.schema import SCHEMA

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def slice_of(
    text: str, outcome: str = "reported_success", revision: int | None = None
) -> SourceSlice:
    """构造一条来源切片."""
    return SourceSlice(
        id=f"s-{abs(hash(text)) % 10000}", text=text, outcome=outcome, revision=revision
    )


def test_same_source_duplicates_collapse_to_one_support() -> None:
    """同源重复: 同一条成功经验被转载四次, 独立支持仍是 1, 晋升被拒."""
    text = "缓存读取要带租户键，否则会串数据。"
    ledger = classify_support(
        [slice_of(text), slice_of(text), slice_of(text), slice_of(text)], rule_key=RULE
    )
    assert ledger.independent_successes == 1
    assert ledger.duplicate_repeats == 3
    assert ledger.classification == "single_source"
    assert promotion_status(ledger, STATUS_VERIFIED) == "insufficient_independent_support"


def test_independent_successes_accumulate() -> None:
    """独立成功: 两条内容不同的成功经验算两个独立支持, 达到晋升门槛."""
    ledger = classify_support(
        [
            slice_of("缓存读取要带租户键，否则会串数据。"),
            slice_of("会话缓存必须按 user 分片，避免跨账号读到旧值。"),
        ],
        rule_key=RULE,
    )
    assert ledger.independent_successes == 2
    assert ledger.duplicate_repeats == 0
    assert ledger.classification == "multi_independent"


def test_coincidental_success_via_verbatim_retransfers_does_not_promote() -> None:
    """碰巧成功: 一次真实成功加上后续多次原样转载, 永远到不了双独立支持."""
    real = "返回前要校验过期边界，否则旧价格会被继续使用。"
    ledger = classify_support(
        [slice_of(real, revision=3), slice_of(real, revision=5), slice_of(real, revision=7)],
        rule_key=RULE,
    )
    db = make_db()
    record_rule_support(db, "u", ledger, revision=7, updated_by="agent")
    record_rule_support(db, "u", ledger, revision=9, updated_by="agent")
    state = verification_of(db, "u", RULE)
    assert state is not None
    assert state["independent_supports"] == 1
    assert state["duplicate_repeats"] == 2
    assert promotion_status(ledger, state["status"]) == "insufficient_independent_support"


def test_target_contradiction_blocks_promotion_even_with_support() -> None:
    """目标仓条件相反: 反例登记后规则转 contradicted, 双独立支持也阻断晋升."""
    ledger = classify_support(
        [slice_of("做法 A"), slice_of("做法 B（不同表述）")], rule_key=RULE
    )
    assert ledger.classification == "multi_independent"
    db = make_db()
    record_rule_support(db, "u", ledger, revision=3, updated_by="agent")
    verify_rule(db, "u", RULE, revision=4, updated_by="human")
    assert verification_of(db, "u", RULE)["status"] == STATUS_VERIFIED
    record_counterexample(db, "u", RULE, "ev-target-1", revision=5, updated_by="human")
    state = verification_of(db, "u", RULE)
    assert state["status"] == STATUS_CONTRADICTED
    assert state["counterexamples"] == ["ev-target-1"]
    assert promotion_status(ledger, state["status"]) == "blocked_contradicted"
    # 反例在案时支持记账不覆盖状态, 也不允许静默翻案
    record_rule_support(db, "u", ledger, revision=6, updated_by="agent")
    assert verification_of(db, "u", RULE)["status"] == STATUS_CONTRADICTED
    with pytest.raises(CodingMemoryValidationError, match="counterexample"):
        verify_rule(db, "u", RULE, revision=7, updated_by="human")


def test_promotion_requires_target_verification() -> None:
    """边界条件: 双独立支持但目标仓未验证时处于等待验证态."""
    ledger = classify_support([slice_of("x 做 a"), slice_of("y 用 b 达成")], rule_key=RULE)
    db = make_db()
    record_rule_support(db, "u", ledger, revision=2, updated_by="agent")
    state = verification_of(db, "u", RULE)
    assert state["status"] == STATUS_UNVERIFIED
    assert promotion_status(ledger, state["status"]) == "awaiting_target_verification"
    verify_rule(db, "u", RULE, revision=3, updated_by="human")
    assert promotion_status(ledger, STATUS_VERIFIED) == "ready"


def test_non_success_sources_do_not_count_as_support() -> None:
    """边界条件: 失败与未知结局的来源只计数, 不参与支持."""
    ledger = classify_support(
        [
            slice_of("成功做法"),
            slice_of("失败尝试", outcome="reported_failure"),
            slice_of("未知结局", outcome="unknown"),
        ],
        rule_key=RULE,
    )
    assert ledger.independent_successes == 1
    assert ledger.non_success_sources == 2
    assert ledger.classification == "single_source"


def test_support_accounting_requires_rule_key_and_known_record() -> None:
    """异常路径: 空规则键拒绝; 验证/反例未登记的规则拒绝操作."""
    db = make_db()
    with pytest.raises(CodingMemoryValidationError, match="rule key"):
        record_rule_support(db, "u", classify_support([], rule_key=""), revision=1, updated_by="x")
    with pytest.raises(CodingMemoryValidationError, match="not found"):
        verify_rule(db, "u", "ghost", revision=1, updated_by="x")


def test_min_independent_supports_is_two() -> None:
    """边界条件: 晋升门槛固定为 2, 与方案验收口径一致."""
    assert MIN_INDEPENDENT_SUPPORTS == 2
