"""垂直评测适配层的错误类型.

统一继承 :class:`dmsa.errors.DMSAError`，避免评测脚本抛裸 ``ValueError``；
调用方可以只捕获 DMSAError 就覆盖全部评测侧失败。
"""

from __future__ import annotations

from dmsa.errors import DMSAError


class VerticalEvalError(DMSAError, ValueError):
    """垂直评测适配层错误；同时保留 ValueError 的调用方兼容性."""


class VerticalDatasetError(VerticalEvalError):
    """数据集结构不符合适配层契约（缺字段、长度不对齐、题量为空等）."""


class VerticalDependencyError(VerticalEvalError):
    """运行评测所需的第三方依赖缺失（例如读 parquet 需要的 pyarrow）."""
