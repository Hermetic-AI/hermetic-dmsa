"""预算契约的正常、异常与边界行为测试（方案 §2.4: 预算预检）.

覆盖: 注册臂全量通过预检、错配档位在运行前被拒、纠错余量按档位收敛、
契约描述可序列化; 并复现 out1024 事故形态验证「错配在消耗预算前暴露」.
"""

from __future__ import annotations

import json

import pytest

from benchmarks.coding.budget_arms import ARMS
from benchmarks.coding.budget_contract import (
    ALLOWED_EVIDENCE_BUDGETS,
    ALLOWED_FIRST_LIMITS,
    REPAIR_TOTAL_OUTPUT,
    BudgetContractError,
    describe_contract,
    precheck_arms,
    raise_if_invalid,
    retry_budget,
    validate_first_limit,
)


def test_registered_arms_all_pass_precheck() -> None:
    """正常路径: 臂表里的每个已注册臂都不违反契约, 预检清单为空."""
    report = precheck_arms(list(ARMS), ARMS)
    assert report == {
        "unsupported_first_limit": [],
        "unsupported_evidence_budget": [],
        "exceeds_context": [],
    }
    raise_if_invalid(report)  # 不抛


def test_registry_solver_mismatch_is_caught_before_any_run() -> None:
    """异常路径: 复现 out1024 事故形态 —— 注册档位超出契约时, 预检在运行前拒绝."""
    registry = {**ARMS, "out1280": (256, 1280, "keep", "none")}
    report = precheck_arms(["base", "out1280"], registry)
    assert report["unsupported_first_limit"] == ["out1280"]
    with pytest.raises(BudgetContractError, match="out1280"):
        raise_if_invalid(report)


def test_precheck_rejects_unknown_evidence_budget_and_context_overflow() -> None:
    """异常路径: 证据预算不在档位表、或证据+首轮超出上下文上限时分别记账."""
    registry = {
        "bad_ev": (999, 256, "keep", "none"),
        "too_big": (768, 3840, "keep", "none"),
    }
    report = precheck_arms(["bad_ev", "too_big"], registry)
    assert report["unsupported_evidence_budget"] == ["bad_ev"]
    assert report["exceeds_context"] == ["too_big"]
    with pytest.raises(BudgetContractError, match="budget contract violations"):
        raise_if_invalid(report)


def test_precheck_skips_unknown_arm_names() -> None:
    """边界条件: 名字不在臂表里交给 unknown_arms 负责, 预检不误报."""
    assert precheck_arms(["nope"], ARMS) == {
        "unsupported_first_limit": [],
        "unsupported_evidence_budget": [],
        "exceeds_context": [],
    }


@pytest.mark.parametrize("limit", ALLOWED_FIRST_LIMITS)
def test_allowed_first_limits_validate(limit: int) -> None:
    """正常路径: 契约档位表内的首轮预算全部通过."""
    validate_first_limit(limit)


@pytest.mark.parametrize("limit", [0, -256, 128, 640, 1280])
def test_unsupported_first_limits_raise(limit: int) -> None:
    """异常路径: 档位表外的首轮预算抛 BudgetContractError."""
    with pytest.raises(BudgetContractError, match="unsupported initial output allocation"):
        validate_first_limit(limit)


@pytest.mark.parametrize(
    ("first_limit", "used", "expected"),
    [
        (256, 100, 412),
        (384, 200, 312),
        (384, 500, 12),
        (512, 0, 0),
        (768, 0, 0),
        (1024, 0, 0),
        (256, REPAIR_TOTAL_OUTPUT + 1, 0),
    ],
)
def test_retry_budget_by_first_limit(first_limit: int, used: int, expected: int) -> None:
    """边界条件: 纠错余量 = 512 - 已用量, 单次生成档位(>=512)恒为 0, 不为负."""
    assert retry_budget(first_limit, used) == expected


def test_contract_description_is_serializable_and_consistent() -> None:
    """正常路径: 契约描述可 JSON 序列化且与常量一致, 供结果文件复核."""
    described = describe_contract()
    json.dumps(described)
    assert described["allowed_first_limits"] == list(ALLOWED_FIRST_LIMITS)
    assert described["allowed_evidence_budgets"] == list(ALLOWED_EVIDENCE_BUDGETS)
    assert described["repair_total_output"] == REPAIR_TOTAL_OUTPUT
