"""大产物的 sqlite sidecar 索引：把摘要与逐任务行落盘，避免重复解析多 MB JSON。

体积达到 :data:`SIZE_THRESHOLD` 的产物在首次读取行或摘要时惰性建立
``<artifact>.console-index.sqlite``，包含三张表：

- ``meta(key, value)``：源文件体积、``mtime_ns``、schema 版本与产物声明的评测类型；
- ``rows(idx, payload)``：按行序存储的 ``{"level": 噪声档, "row": 行}`` JSON；
- ``summary(payload)``：索引摘要 JSON。

写入先落到同目录临时文件再 ``os.replace``，因此读者永远看不到半成品；源文件
变化（体积或 mtime_ns 不一致）或 schema 版本升级都会触发重建。目录只读、权限
不足或 sqlite 故障时返回 ``None``，调用方回落到既有的内存解析路径。
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.services.eval_types import UNKNOWN_TYPE
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.eval_sidecar")

SIDECAR_SUFFIX = ".console-index.sqlite"
SCHEMA_VERSION = "1"
SIZE_THRESHOLD = 256 * 1024

_KEY_SIZE = "source_size"
_KEY_MTIME = "source_mtime_ns"
_KEY_VERSION = "schema_version"
_KEY_EVALUATION_TYPE = "evaluation_type"

_SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE rows (idx INTEGER PRIMARY KEY, payload TEXT NOT NULL)",
    "CREATE TABLE summary (payload TEXT NOT NULL)",
)


def sidecar_path(artifact: Path) -> Path:
    """返回某个产物对应的 sidecar 路径。"""
    return artifact.with_name(artifact.name + SIDECAR_SUFFIX)


def is_eligible(size: int) -> bool:
    """体积达到阈值的产物才建 sidecar；小产物直接走内存路径。"""
    return size >= SIZE_THRESHOLD


def is_fresh(path: Path, source: Path) -> bool:
    """判断 sidecar 是否存在且 meta 与源文件（体积 / mtime_ns / schema 版本）一致。"""
    if not path.is_file():
        return False
    try:
        stat = source.stat()
        with closing(sqlite3.connect(str(path))) as conn:
            cursor = conn.execute("SELECT key, value FROM meta")
            meta = {str(key): str(value) for key, value in cursor}
    except (OSError, sqlite3.Error) as exc:
        _logger.warning("sidecar unreadable", file=path.name, error=str(exc))
        return False
    return (
        meta.get(_KEY_VERSION) == SCHEMA_VERSION
        and meta.get(_KEY_SIZE) == str(stat.st_size)
        and meta.get(_KEY_MTIME) == str(stat.st_mtime_ns)
    )


def _encode_rows(rows: Iterable[tuple[str, dict[str, Any]]]) -> Iterator[tuple[int, str]]:
    """把 ``(噪声档, 行)`` 编码成 ``(idx, payload)``。"""
    for index, (level, row) in enumerate(rows):
        entry = {"level": level, "row": row}
        yield index, json.dumps(entry, ensure_ascii=False, default=str)


def build(
    source: Path,
    summary: dict[str, Any],
    rows: Iterable[tuple[str, dict[str, Any]]],
    evaluation_type: str,
) -> Path | None:
    """原子写入 sidecar；无法写入时返回 ``None``，由调用方回落到内存路径。"""
    target = sidecar_path(source)
    temp: Path | None = None
    try:
        stat = source.stat()
        handle, temp_name = tempfile.mkstemp(
            dir=str(source.parent), prefix=f"{target.name}.", suffix=".tmp"
        )
        os.close(handle)
        temp = Path(temp_name)
        meta = (
            (_KEY_SIZE, str(stat.st_size)),
            (_KEY_MTIME, str(stat.st_mtime_ns)),
            (_KEY_VERSION, SCHEMA_VERSION),
            (_KEY_EVALUATION_TYPE, evaluation_type),
        )
        with closing(sqlite3.connect(str(temp))) as conn:
            for statement in _SCHEMA:
                conn.execute(statement)
            conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", meta)
            conn.executemany("INSERT INTO rows (idx, payload) VALUES (?, ?)", _encode_rows(rows))
            conn.execute(
                "INSERT INTO summary (payload) VALUES (?)",
                (json.dumps(summary, ensure_ascii=False, default=str),),
            )
            conn.commit()
        os.replace(temp, target)
    except (OSError, sqlite3.Error) as exc:
        _logger.warning("sidecar build failed", file=source.name, error=str(exc))
        if temp is not None:
            temp.unlink(missing_ok=True)
        return None
    return target


def read_summary(path: Path) -> dict[str, Any] | None:
    """返回 sidecar 缓存的摘要；缺失、损坏或非对象时返回 ``None``。"""
    try:
        with closing(sqlite3.connect(str(path))) as conn:
            row = conn.execute("SELECT payload FROM summary LIMIT 1").fetchone()
    except (OSError, sqlite3.Error) as exc:
        _logger.warning("sidecar summary unreadable", file=path.name, error=str(exc))
        return None
    if row is None:
        return None
    try:
        value = json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def read_evaluation_type(path: Path) -> str:
    """返回 sidecar 记录的产物声明评测类型；缺失或损坏时返回 ``unknown``。"""
    try:
        with closing(sqlite3.connect(str(path))) as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (_KEY_EVALUATION_TYPE,)
            ).fetchone()
    except (OSError, sqlite3.Error) as exc:
        _logger.warning("sidecar meta unreadable", file=path.name, error=str(exc))
        return UNKNOWN_TYPE
    if row is None or not isinstance(row[0], str) or not row[0]:
        return UNKNOWN_TYPE
    return str(row[0])


def iter_rows(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """按 ``idx`` 顺序产出 sidecar 里的 ``(噪声档, 行)``。"""
    with closing(sqlite3.connect(str(path))) as conn:
        for (text,) in conn.execute("SELECT payload FROM rows ORDER BY idx"):
            entry = json.loads(text)
            row = entry.get("row") if isinstance(entry, dict) else None
            if isinstance(row, dict):
                yield str(entry.get("level", "")), row
