"""逐任务行的遍历、筛选与分页收集。

行来源优先级与 :func:`dmsa.console.services.eval_summary.summarize` 的行数
口径一致：``rows`` → ``noise_levels`` → ``runs``。内存产物与 sidecar 索引共用
同一套筛选谓词，因此两条路径的分页结果必须完全一致。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

_LEVEL_FIELDS = ("noise", "level")


def iter_rows(payload: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """遍历逐任务行，产出 ``(噪声档, 行)``。"""
    rows = payload.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                yield "", row
        return
    levels = payload.get("noise_levels")
    if isinstance(levels, dict):
        for level, level_rows in levels.items():
            if isinstance(level_rows, list):
                for row in level_rows:
                    if isinstance(row, dict):
                        yield str(level), row
        return
    runs = payload.get("runs")
    if isinstance(runs, list):
        for row in runs:
            if isinstance(row, dict):
                yield "", row


def matches(
    level: str,
    row: dict[str, Any],
    arm: str,
    kind: str,
    noise: str,
    question_type: str,
) -> bool:
    """判断单行是否满足全部筛选条件；空条件表示不过滤。"""
    if noise and row_level(level, row) != noise:
        return False
    if arm and arm not in row_arms(row):
        return False
    if kind and str(row.get("kind", "")) != kind:
        return False
    return not question_type or str(row.get("question_type", "")) == question_type


def page_rows(
    source: Iterable[tuple[str, dict[str, Any]]],
    arm: str,
    kind: str,
    noise: str,
    question_type: str,
    offset: int,
    limit: int,
) -> tuple[list[dict[str, Any]], int]:
    """单遍扫描数据源：只收集当前页，同时完成总数统计。

    整份行数组不会被复制进内存或响应；超出末页时 ``items`` 为空但 ``total``
    仍然是完整匹配数。收集到的每一行都会补上 ``row_index``：它在**未筛选**的
    行序列里的位置，调用方（例如评测→标注桥接）据此按行号定位原始行，因此即使
    带了筛选条件也不会导错行。行本身的其他字段逐字不变。
    """
    items: list[dict[str, Any]] = []
    total = 0
    for index, (level, row) in enumerate(source):
        if not matches(level, row, arm, kind, noise, question_type):
            continue
        if offset <= total < offset + limit:
            items.append({**row, "row_index": index})
        total += 1
    return items, total


def row_level(level: str, row: dict[str, Any]) -> str:
    """返回行所属噪声档：优先用 ``noise_levels`` 的键，其次看行内字段。"""
    if level:
        return level
    for field in _LEVEL_FIELDS:
        value = row.get(field)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return ""


def row_arms(row: dict[str, Any]) -> set[str]:
    """返回行归属的 arm 集合：单值 ``arm`` 或 ``arms`` 字典的键。"""
    value = row.get("arm")
    if isinstance(value, str) and value:
        return {value}
    arms = row.get("arms")
    if isinstance(arms, dict):
        return {str(key) for key in arms}
    return set()
