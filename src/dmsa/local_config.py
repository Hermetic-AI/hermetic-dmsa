"""本机记忆库、评测和 HTTP 设置。配置只提供默认值，不授予写入或模型权限。"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TypeVar

from dmsa.config import local_data
from dmsa.errors import InvalidConfigValueError


@dataclass(frozen=True)
class MemoryDefaults:
    """本机记忆库设置。"""

    database: str = "~/.dmsa/coding-memory.sqlite"
    scope: str = ""
    top_k: int = 5
    rsi: bool = True

    @property
    def path(self) -> Path:
        """本地 MCP 与只读工具共用的数据库路径。"""
        return Path(os.environ.get("DMSA_CODING_MEMORY_PATH", self.database)).expanduser()

    @property
    def feedback(self) -> bool:
        """沿用部署环境对反馈的显式选择。"""
        return os.getenv("DMSA_RSI_ENABLED", str(self.rsi)).lower() == "true"


@dataclass(frozen=True)
class EvaluationDefaults:
    """独立评测工作区，启动与同步共享同一回环端口。"""

    port: int = 8776
    workspace: str = "~/.dmsa/retrieval-console"
    concurrency: int = 1
    timeout_sec: int = 180
    ollama_port: int = 11434
    onnx_dir: str = "~/.dmsa/models/qwen3-06b"

    @property
    def url(self) -> str:
        """返回本机专用评测控制台地址。"""
        return f"http://127.0.0.1:{self.port}"

    @property
    def ollama(self) -> str:
        """本机 Ollama 接口，禁止从项目文件指定远程主机。"""
        return f"http://127.0.0.1:{self.ollama_port}"


@dataclass(frozen=True)
class HttpDefaults:
    """HTTP 的独立存储、监听端口和向量参数。"""

    port: int = 8000
    database: str = "./dmsa-coding.sqlite3"
    profile: str = "sparse-dev"
    embedding_model: str = ""
    dimension: int = 1024
    rsi_models: bool = False


T = TypeVar("T", MemoryDefaults, EvaluationDefaults, HttpDefaults)


def _section(data: dict[str, object], name: str, model: type[T]) -> T:
    """拒绝拼错的字段和隐式类型转换，报错仅显示字段名。"""
    values = data.get(name, {})
    if not isinstance(values, dict):
        raise InvalidConfigValueError(f"[{name}] 需要一组设置")
    allowed = {f.name: f.default for f in fields(model)}
    for key, value in values.items():
        if key not in allowed:
            raise InvalidConfigValueError(f"无法识别 {name}.{key}")
        expected = allowed[key]
        if type(value) is not type(expected):
            raise InvalidConfigValueError(f"{name}.{key} 需要 {type(expected).__name__} 类型")
        if isinstance(value, str) and (value != value.strip() or "\x00" in value):
            raise InvalidConfigValueError(f"{name}.{key} 不能有首尾空格或空字符")
    return model(**values)


def _range(key: str, value: int, high: int) -> None:
    if not 1 <= value <= high:
        raise InvalidConfigValueError(f"{key} 需要 1 到 {high} 的整数")


def memory_defaults(data: dict[str, object] | None = None) -> MemoryDefaults:
    """载入记忆库默认值。检索上限与 MCP 工具声明相同。"""
    result = _section(local_data() if data is None else data, "memory", MemoryDefaults)
    _range("memory.top_k", result.top_k, 20)
    if not result.database:
        raise InvalidConfigValueError("memory.database 不能为空")
    return result


def evaluation_defaults(data: dict[str, object] | None = None) -> EvaluationDefaults:
    """校验控制台、模型目录和横评执行限制。"""
    result = _section(local_data() if data is None else data, "evaluation", EvaluationDefaults)
    _range("evaluation.port", result.port, 65535)
    _range("evaluation.ollama_port", result.ollama_port, 65535)
    _range("evaluation.concurrency", result.concurrency, 32)
    _range("evaluation.timeout_sec", result.timeout_sec, 300)
    if not result.workspace or not result.onnx_dir:
        raise InvalidConfigValueError("evaluation.workspace 和 evaluation.onnx_dir 不能为空")
    if result.port == result.ollama_port:
        raise InvalidConfigValueError("evaluation.port 和 evaluation.ollama_port 需要不同的端口")
    return result


def http_defaults(data: dict[str, object] | None = None) -> HttpDefaults:
    """验证本地 HTTP 设置。外部服务地址和密钥继续使用部署环境。"""
    result = _section(local_data() if data is None else data, "http", HttpDefaults)
    _range("http.port", result.port, 65535)
    if result.profile not in ("sparse-dev", "competition"):
        raise InvalidConfigValueError("http.profile 需要 sparse-dev 或 competition")
    if result.dimension <= 0:
        raise InvalidConfigValueError("http.dimension 必须大于 0")
    return result


def project_params() -> dict[str, int]:
    """对外只提供三个数值，禁止回传本机路径和服务设置。"""
    data = local_data()
    memory = memory_defaults(data)
    evaluation = evaluation_defaults(data)
    return {
        "top_k": memory.top_k,
        "timeout_sec": evaluation.timeout_sec,
        "concurrency": evaluation.concurrency,
    }
