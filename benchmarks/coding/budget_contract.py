"""预算契约: 实验臂注册与解题器共用的唯一预算校验源.

对应 ``AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md`` §2.4:「超出支持范围的配置被归入
生成失败」. 事故根因是臂表注册了 ``out1024`` 而解题器白名单只到 768, 8 条回执全部
变成 ``unsupported initial output allocation``, 有效模型试验为 0. 本模块把允许的
首轮输出档位、纠错总预算与余量规则、上下文上限收拢为一份契约:

- 注册臂（:mod:`benchmarks.coding.budget_arms`）与解题器
  （:mod:`benchmarks.coding.public_solver`）都引用这里, 配置错配在运行前暴露,
  不再消耗生成预算后才报错;
- ``>=512`` 档位是「单次生成全额给首轮」: 纠错余量为 0, 首轮必须写完;
  ``<512`` 档位保留 ``512 - 已用量`` 的纠错余量;
- 新增档位必须同时复核纠错余量与上下文上限, 并为新协议新建回执.

dmsa 运行时（``src/dmsa``）不得 import 本模块（分层规范）; 它只服务 benchmarks 侧.
"""

from __future__ import annotations

from typing import Any

from dmsa.errors import DMSAError

# 模型上下文窗口上限: 证据正文 + 源码 + 首轮输出必须装得下.
# 本模块是 benchmarks 侧预算常量的唯一定义点; generation_cache /
# generation_determinism / public_replay 从这里引用, 避免 4096 / 256 在
# 多处各写一份后漂移.
NUM_CTX = 4096

# 默认证据预算档位（public_replay.BUDGET 引用此处）.
DEFAULT_EVIDENCE_BUDGET = 256

# 纠错路径的总输出预算: 首轮 + 纠错重试合计不超过它.
REPAIR_TOTAL_OUTPUT = 512

# 非纠错路径（一次性装包协议）的固定首轮预算.
SINGLE_SHOT_FIRST_LIMIT = 512

# 允许的首轮输出档位. >=512 档纠错余量为 0（单次生成全额给首轮）,
# <512 档保留 REPAIR_TOTAL_OUTPUT - first_limit 的纠错余量.
ALLOWED_FIRST_LIMITS = (256, 384, 512, 768, 1024)

# 允许的证据预算档位（含默认档位）.
ALLOWED_EVIDENCE_BUDGETS = (DEFAULT_EVIDENCE_BUDGET, 512, 768)


class BudgetContractError(DMSAError):
    """臂配置或生成请求违反预算契约; 必须在消耗模型预算前修复."""


def retry_budget(first_limit: int, used_output: int) -> int:
    """返回给定首轮档位下剩余的纠错输出余量; 单次生成档位余量为 0."""
    if first_limit >= REPAIR_TOTAL_OUTPUT:
        return 0
    return max(0, REPAIR_TOTAL_OUTPUT - used_output)


def validate_first_limit(first_limit: int) -> None:
    """校验首轮输出预算在契约档位内; 违反时抛 :class:`BudgetContractError`."""
    if first_limit not in ALLOWED_FIRST_LIMITS:
        raise BudgetContractError(
            f"unsupported initial output allocation {first_limit}; "
            f"allowed first limits: {ALLOWED_FIRST_LIMITS}"
        )


def precheck_arms(
    names: list[str], arms: dict[str, tuple[int, int, str, str]]
) -> dict[str, list[str]]:
    """在消耗任何模型预算前遍历臂配置, 返回按违反类型分组的清单.

    清单非空时调用方应直接拒绝本轮运行（阻断发布判断）, 并保留失败清单供审计.
    """
    invalid_limit: list[str] = []
    invalid_budget: list[str] = []
    invalid_context: list[str] = []
    for name in names:
        arm = arms.get(name)
        if arm is None:
            continue
        evidence_budget, first_limit, _mode, _perturbation = arm
        if first_limit not in ALLOWED_FIRST_LIMITS:
            invalid_limit.append(name)
        if evidence_budget not in ALLOWED_EVIDENCE_BUDGETS:
            invalid_budget.append(name)
        if evidence_budget + first_limit >= NUM_CTX:
            invalid_context.append(name)
    return {
        "unsupported_first_limit": invalid_limit,
        "unsupported_evidence_budget": invalid_budget,
        "exceeds_context": invalid_context,
    }


def raise_if_invalid(report: dict[str, list[str]]) -> None:
    """预检清单里有任何违反时抛出带明细的 :class:`BudgetContractError`."""
    problems = {kind: arms for kind, arms in report.items() if arms}
    if problems:
        raise BudgetContractError(f"budget contract violations: {problems}")


def describe_contract() -> dict[str, Any]:
    """契约的可序列化描述, 写进结果文件供复核档位语义."""
    return {
        "repair_total_output": REPAIR_TOTAL_OUTPUT,
        "single_shot_first_limit": SINGLE_SHOT_FIRST_LIMIT,
        "allowed_first_limits": list(ALLOWED_FIRST_LIMITS),
        "allowed_evidence_budgets": list(ALLOWED_EVIDENCE_BUDGETS),
        "num_ctx": NUM_CTX,
    }
