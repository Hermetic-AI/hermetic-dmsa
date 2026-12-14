"""机制预试验的臂表（goal 提示词 P1-A）: 四组供给方式, 外加主动核验的五种检查策略.

每题四组: 无记忆 / 简单原文检索 / 条件交付规则版 / 主动核验版; 主动核验版要与
随机查、最便宜查、每次都查、从不查对照, 所以核验组展开成五个臂。全部臂用同一
预算档位（证据 256 / 首轮 256, 与 ``base`` 相同）—— 档位走 ``budget_contract``
的同一份契约, 不因换实验而豁免校验。

臂元组与 :data:`benchmarks.coding.budget_arms.ARMS` 同构:（证据预算、首轮输出
预算、装包模式、证据扰动）。
"""

from __future__ import annotations

from benchmarks.coding.public_replay import BUDGET
from dmsa.errors import DMSAError


class PilotError(DMSAError):
    """机制预试验的输入或配置违反约束; 必须在消耗模型预算前修复."""


NOMEM, RAW, RULES = "nomem", "raw", "rules"
CHECK_POLICIES = ("active", "random", "cheapest", "always", "never")
VERIFY_ARMS = tuple(f"verify_{policy}" for policy in CHECK_POLICIES)
GROUPS = (NOMEM, RAW, RULES, "verify")
# 四组各取一个代表臂: 12 题 × 4 组 = 48 次首轮求解; 核验策略对照另计。
MAIN_ARMS = (NOMEM, RAW, RULES, "verify_active")

PILOT_ARMS: dict[str, tuple[int, int, str, str]] = dict.fromkeys(
    (NOMEM, RAW, RULES, *VERIFY_ARMS), (BUDGET, 256, "keep", "none")
)


def arm_group(arm: str) -> str:
    """臂所属的组; 未知臂抛 PilotError（臂表是唯一权威）。"""
    if arm not in PILOT_ARMS:
        raise PilotError(f"unknown pilot arm: {arm}")
    return "verify" if arm.startswith("verify_") else arm


def check_policy(arm: str) -> str | None:
    """核验臂的检查策略名; 非核验臂返回 None。"""
    return arm.removeprefix("verify_") if arm_group(arm) == "verify" else None
