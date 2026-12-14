"""旧测试保护状态（方案 §2.6）: ``old_exit`` 为空不再是一个含义.

试验回执里 ``old_exit=None`` 混着几种互斥的来历, 读结果时无法区分这道题是
「确实没有旧测试可保护」「旧测试根本没跑」还是「跑了但环境炸了」。本模块把
它们拆成显式状态, 供回执落盘、运行清单汇总与读历史回执时分别展示:

- ``not_run``: 补丁未应用或目标测试未过, 旧测试没有运行的必要, 未运行;
- ``no_protection_tests``: 目标通过, 但该题在父版本里没有可作为保护的旧测试
  （不存在, 或预先就红而被排除）;
- ``environment_error``: 旧测试预检或运行的环境异常（收集失败、全部跳过、超时等）;
- ``protected`` / ``regressed``: 旧测试跑完, 全部通过 / 出现失败;
- ``not_applicable``: 该实验没有旧测试保护环节.

判定口径: 回执自带 ``guard_status`` 时以落盘值为准（执行器在知情点记录）;
历史回执没有该字段时按 ``judged`` / ``test_exit`` / ``old_exit`` 推导 —— 推导
只能分开「未运行」与「目标通过后旧测试为空」两种空值, 后者里是否藏着环境
异常无从得知, 读历史回执时要记得这一层。``pass`` 的口径不在这里改动。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from dmsa.errors import DMSAError

PROTECTED = "protected"
REGRESSED = "regressed"
ENVIRONMENT_ERROR = "environment_error"
NO_PROTECTION_TESTS = "no_protection_tests"
NOT_RUN = "not_run"
NOT_APPLICABLE = "not_applicable"

# 约定取值, 顺序即展示顺序; 运行清单的 guard_status 字段只接受这些值或 None（未测）.
GUARD_STATUSES: tuple[str, ...] = (
    PROTECTED,
    REGRESSED,
    ENVIRONMENT_ERROR,
    NO_PROTECTION_TESTS,
    NOT_RUN,
    NOT_APPLICABLE,
)

GUARD_LABELS: dict[str, str] = {
    PROTECTED: "旧测试全过",
    REGRESSED: "旧测试回归",
    ENVIRONMENT_ERROR: "环境异常",
    NO_PROTECTION_TESTS: "确无保护测试",
    NOT_RUN: "未运行",
    NOT_APPLICABLE: "不适用",
}


class GuardStatusError(DMSAError):
    """回执里的旧测试保护状态不在约定取值内."""


def _from_exit(old_exit: Any) -> str:
    """旧测试进程的退出码转状态; 0/1 之外的退出码都按环境异常处理."""
    if type(old_exit) is int:
        if old_exit == 0:
            return PROTECTED
        if old_exit == 1:
            return REGRESSED
    return ENVIRONMENT_ERROR


def validate(status: str) -> str:
    """校验状态取值合法后原样返回."""
    if status not in GUARD_STATUSES:
        raise GuardStatusError(f"unknown old-test guard status: {status!r}")
    return status


def guard_status(row: Mapping[str, Any]) -> str:
    """判定一条回执的旧测试保护状态.

    回执自带 ``guard_status`` 时校验后原样返回; 否则按落盘字段推导。
    """
    stamped = row.get("guard_status")
    if stamped is not None:
        return validate(str(stamped))
    old_exit = row.get("old_exit")
    if old_exit is not None:
        return _from_exit(old_exit)
    if not row.get("judged") or row.get("test_exit") != 0:
        return NOT_RUN
    return NO_PROTECTION_TESTS


def guard_after_target_pass(audit: Mapping[str, int] | None, old_exit: int | None) -> str:
    """目标测试通过后的保护状态: 依据旧测试预检明细与旧测试退出码.

    ``audit`` 是预检给出的 ``candidates``（父版本里的候选旧测试数）与
    ``precheck_exit``（预检退出码）。没有选出可用的旧测试时, 预检退出码不在
    0/1 说明环境异常, 不能报成「确无保护测试」。
    """
    if old_exit is not None:
        return _from_exit(old_exit)
    if (audit or {}).get("precheck_exit") not in (None, 0, 1):
        return ENVIRONMENT_ERROR
    return NO_PROTECTION_TESTS


def guard_distribution(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """按臂给出旧测试保护状态分布; 每种状态都落键（没有也为 0）, 占比分母是该臂行数."""
    by_arm: dict[str, dict[str, Any]] = {}
    for row in rows:
        arm = str(row.get("arm"))
        bucket = by_arm.setdefault(
            arm, {"rows": 0, "guard": dict.fromkeys(GUARD_STATUSES, 0)}
        )
        bucket["rows"] += 1
        bucket["guard"][guard_status(row)] += 1
    for bucket in by_arm.values():
        total = bucket["rows"] or 1
        bucket["guard_rate"] = {
            name: round(count / total, 4) for name, count in bucket["guard"].items()
        }
    return by_arm
