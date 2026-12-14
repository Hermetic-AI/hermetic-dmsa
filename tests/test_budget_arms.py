"""预算臂表与语义中性扰动的正常、异常与边界行为测试。"""

from __future__ import annotations

import json

import pytest

from benchmarks.coding import budget_arms
from benchmarks.coding.public_replay import BUDGET


def test_perturbations_are_whitespace_only() -> None:
    """正常路径：四个扰动只改空白，不改任何可见字符。"""
    text = "症状: x\n验证: PASSED\n"
    assert budget_arms.perturb("none", text) == text
    assert budget_arms.perturb("strip_trailing_newlines", text) == "症状: x\n验证: PASSED"
    assert budget_arms.perturb("append_newline", text) == text + "\n"
    assert budget_arms.perturb("prepend_newline", text) == "\n" + text
    for name in budget_arms.PERTURBATIONS:
        assert budget_arms.perturb(name, text).replace("\n", "") == text.replace("\n", "")


def test_perturbation_boundaries() -> None:
    """边界：没有末尾换行时 strip 是恒等；空串上 append / prepend 只加一个换行。"""
    assert budget_arms.perturb("strip_trailing_newlines", "abc") == "abc"
    assert budget_arms.perturb("strip_trailing_newlines", "abc\n\n\n") == "abc"
    assert budget_arms.perturb("append_newline", "") == "\n"
    assert budget_arms.perturb("prepend_newline", "") == "\n"
    assert budget_arms.perturb("none", "") == ""


def test_unknown_perturbation_and_arm_raise() -> None:
    """异常路径：未知扰动名抛 KeyError；unknown_arms 只返回不在表里的名字。"""
    with pytest.raises(KeyError):
        budget_arms.perturb("no-such-perturbation", "x")
    assert budget_arms.unknown_arms(["base", "nope", "out512", "nope2"]) == ["nope", "nope2"]
    assert budget_arms.unknown_arms([]) == []


def test_arm_table_is_well_formed_and_serializable() -> None:
    """正常路径：每个臂都是四元组，扰动名都在扰动表里，describe() 可 JSON 序列化。"""
    assert budget_arms.ARMS["base"] == (BUDGET, 256, "keep", "none")
    for name, (evidence, limit, mode, perturbation) in budget_arms.ARMS.items():
        assert evidence in (BUDGET, 512, 768), name
        assert limit in (256, 384, 512, 768, 1024), name
        assert mode in ("keep", "augment", "prune"), name
        assert perturbation in budget_arms.PERTURBATIONS, name
    described = budget_arms.describe()
    assert set(described) == set(budget_arms.ARMS)
    assert described["base_nl_strip"]["perturbation"] == "strip_trailing_newlines"
    assert described["base_nl_strip"]["evidence_mode"] == "keep"
    json.dumps(described)
