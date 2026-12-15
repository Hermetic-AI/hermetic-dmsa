"""反事实评测的错误类型。

评测端与被测业务系统之间的所有结构问题都用本模块的异常表达, 便于在报告里
区分「题目写错」与「被测系统答错」。
"""

from __future__ import annotations

from dmsa.errors import DMSAError


class MemoryApiEvalError(DMSAError):
    """反事实评测的输入、答案或运行口径不合法."""


class MemoryApiCaseError(MemoryApiEvalError):
    """题目输入不满足结构约束（缺字段、越界键、重复编号等）."""


class MemoryApiGoldError(MemoryApiEvalError):
    """标准答案缺失、与题目不匹配或含不允许的字段."""


class MemoryApiReplayError(MemoryApiEvalError):
    """回放过程无法继续（接口不可用、记录不完整等）."""


__all__ = [
    "MemoryApiCaseError",
    "MemoryApiEvalError",
    "MemoryApiGoldError",
    "MemoryApiReplayError",
]
