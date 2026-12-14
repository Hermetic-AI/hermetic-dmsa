"""作用域键工具：把 ``user#repo`` 复合分区键拆回记忆层需要的两个维度。

控制台的 ``/api/facets`` 直接给出库内分区键（``scope_key(user_id, repo)``），
而记忆层与 stdio MCP 的多数接口分别接收 ``user_id`` 与 ``repo``；把复合键原样
回传会触发 ``user_id must not contain '#'``。本模块是唯一一处拆分实现，避免各
接口各写一套。
"""

from __future__ import annotations

from dmsa.errors import ConsoleError

SEPARATOR = "#"


def is_composite(key: str) -> bool:
    """判断分区键是否带仓库子域。"""
    return isinstance(key, str) and SEPARATOR in key


def split_scope_key(key: str, repo: str = "") -> tuple[str, str]:
    """把分区键拆成 ``(user_id, repo)``。

    ``repo`` 参数非空时优先使用调用方显式给出的仓库；键内没有 ``#`` 时原样返回
    ``(key, repo)``。空键、非字符串或以 ``#`` 开头的键一律抛
    :class:`~dmsa.errors.ConsoleError`。
    """
    if not isinstance(key, str) or not key.strip():
        raise ConsoleError("scope must be nonempty text")
    user_id, _, inner_repo = key.partition(SEPARATOR)
    if not user_id:
        raise ConsoleError("scope must not start with '#'")
    return user_id, repo or inner_repo
