"""响应序列化、路径脱敏与“本地代理指标”口径强制。

控制台是本机运维入口，但仍遵守仓库纪律：评测产物里的 ``official_score``
永远是 ``None``，任何评测响应都必须带这个标记，前端徽章不可关闭。
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from dmsa.console.path_guard import relative_label

OFFICIAL_BADGE = "本地代理指标 · 非官方成绩"


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """把 SQLite 行转换成可 JSON 序列化的字典。"""
    # sqlite3.Row 只能通过 keys() 取列名，直接迭代拿到的是值。
    return {str(key): row[key] for key in row.keys()}  # noqa: SIM118


def jsonable(value: Any) -> Any:
    """递归把 dataclass、Path、tuple、Row 转成 JSON 友好的结构。"""
    if is_dataclass(value) and not isinstance(value, type):
        return jsonable(asdict(value))
    if isinstance(value, sqlite3.Row):
        return jsonable(row_to_dict(value))
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(item) for item in value]
    return value


def redact_path(root: Path, candidate: Path | str) -> str:
    """把本机绝对路径脱敏成相对仓库根的路径。"""
    return relative_label(root, Path(candidate))


def official_badge(evaluation_type: str | None) -> dict[str, Any]:
    """返回不可关闭的口径徽章载荷。"""
    return {
        "official_score": None,
        "evaluation_type": evaluation_type or "unknown",
        "badge": OFFICIAL_BADGE,
    }


def with_official_badge(payload: dict[str, Any]) -> dict[str, Any]:
    """为评测响应强制注入 ``official_score=None`` 与徽章。

    产物里若出现非空的官方分数，一律覆盖为 ``None``：控制台不展示、
    不暗示任何官方成绩。
    """
    result = dict(payload)
    result.update(official_badge(result.get("evaluation_type")))
    return result
