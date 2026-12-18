"""外部记忆后端（mem0 / memobase）作为评测臂的统一接口。

评测中枢只关心三件事：把会话写进去、按问题取回证据、证据长什么样。因此外部
后端统一实现 :class:`ExternalBackend`，由 :mod:`benchmarks.vertical.external_run`
在同一条评测管线里驱动——reader、判分与差旅槽位指标与 DMSA 自研臂完全相同，
唯一变量是"证据来自哪个记忆系统"。

边界声明：
- 外部后端不返回会话级映射，``evidence_recall`` 恒为 ``None``，不伪造；
- 后端不可用（凭据缺失、网络不通、协议不符）时该臂记 ``skipped``，不写 0；
- 本模块只做协议适配，不替后端做任何"补记忆""改写内容"的聪明事。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from benchmarks.vertical.errors import VerticalEvalError

#: 可以作为评测臂的外部记忆后端；臂名即后端名。
EXTERNAL_ARMS = ("mem0", "memobase")
#: 外部后端默认超时（秒）。Memobase 单次写入可达数百秒，默认值取大。
DEFAULT_TIMEOUT = 900.0
#: 各后端默认地址（本机容器）。
DEFAULT_URLS = {
    "mem0": "http://127.0.0.1:18888",
    "memobase": "http://127.0.0.1:8019",
}


class ExternalBackendError(VerticalEvalError):
    """外部记忆后端不可用或调用失败（网络、协议、凭据）。"""


@dataclass(frozen=True)
class ExternalHit:
    """外部后端返回的一条证据；字段与 DMSA 命中对象对齐（``content``）。"""

    id: str
    content: str
    score: float | None = None


@runtime_checkable
class ExternalBackend(Protocol):
    """外部记忆后端的最小契约。"""

    name: str

    def health(self) -> None:
        """探活；不可用时抛 :class:`ExternalBackendError`。"""

    def reset(self, scope: str) -> None:
        """清空某个 scope（对应一次评测对象）的全部记忆。"""

    def add_session(
        self,
        scope: str,
        messages: list[dict[str, str]],
        *,
        session_id: str = "",
        date: str = "",
    ) -> None:
        """把一段会话按原始顺序写入后端。"""

    def search(self, scope: str, query: str, top_k: int) -> list[ExternalHit]:
        """按问题取回证据；``top_k<=0`` 返回空列表。"""

    def close(self) -> None:
        """释放连接。"""


def build_backend(
    name: str,
    *,
    base_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    session: Any = None,
) -> ExternalBackend:
    """按名字构造外部后端；未知名字抛 :class:`ExternalBackendError`。"""
    url = base_url or DEFAULT_URLS.get(name, "")
    if name == "mem0":
        from benchmarks.vertical.backend_mem0 import Mem0Backend

        return Mem0Backend(url, timeout=timeout, session=session)
    if name == "memobase":
        from benchmarks.vertical.backend_memobase import MemobaseBackend

        return MemobaseBackend(url, timeout=timeout, session=session)
    raise ExternalBackendError(f"未知的外部记忆后端：{name}")
