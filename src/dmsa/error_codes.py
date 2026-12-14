"""错误码枚举。格式 `DMSA-NNNN`，NNNN 按层 + 子类编号。

单独成模块以便 :mod:`dmsa.errors` 保持单文件不超过 300 行；
`dmsa.errors.ErrorCode` 仍然可用，公共导入路径不变。
"""

from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    """错误码枚举。格式 `DMSA-NNNN`，NNNN 按层 + 子类编号。"""

    # 基类 / 通用
    DMSA_0000 = "DMSA-0000"  # DMSAError 基类
    DMSA_0001 = "DMSA-0001"  # Configuration error
    DMSA_0002 = "DMSA-0002"  # Serialization error
    DMSA_0003 = "DMSA-0003"  # MetricValueError

    # L1 记忆层
    DMSA_1000 = "DMSA-1000"  # MemoryLayerError 基类
    DMSA_1001 = "DMSA-1001"  # MissingParentError
    DMSA_1002 = "DMSA-1002"  # LineageNotFoundError
    DMSA_1003 = "DMSA-1003"  # InvalidPromptContextError

    # L2 梯度聚合
    DMSA_2000 = "DMSA-2000"  # GradientAggregationError 基类
    DMSA_2001 = "DMSA-2001"  # EmbeddingFailedError
    DMSA_2002 = "DMSA-2002"  # ClusteringFailedError
    DMSA_2003 = "DMSA-2003"  # FusionConflictError
    DMSA_2004 = "DMSA-2004"  # InvalidSampleError

    # L3 工具反向传播
    DMSA_3000 = "DMSA-3000"  # ToolBPError 基类
    DMSA_3001 = "DMSA-3001"  # SchemaValidationError
    DMSA_3002 = "DMSA-3002"  # ProjectionRollbackError
    DMSA_3003 = "DMSA-3003"  # UnsupportedEditError
    DMSA_3004 = "DMSA-3004"  # ToolCallError

    # L4 MCP server
    DMSA_4000 = "DMSA-4000"  # MCPServerError 基类
    DMSA_4001 = "DMSA-4001"  # InvalidRequestError
    DMSA_4002 = "DMSA-4002"  # ToolNotFoundError
    DMSA_4003 = "DMSA-4003"  # TransportError

    # L5 integration
    DMSA_5000 = "DMSA-5000"  # IntegrationError 基类

    # 配置
    DMSA_6000 = "DMSA-6000"  # ConfigError
    DMSA_6001 = "DMSA-6001"  # InvalidConfigValueError

    # L4 旁路运维控制台（dmsa.console）
    DMSA_7000 = "DMSA-7000"  # ConsoleError 基类
    DMSA_7001 = "DMSA-7001"  # ConsoleForbiddenError
    DMSA_7002 = "DMSA-7002"  # ConsoleJobError
