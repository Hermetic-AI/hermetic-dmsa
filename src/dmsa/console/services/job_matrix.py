"""参数矩阵编排：笛卡尔积展开、唯一输出名与逐组合校验。

与 :mod:`dmsa.console.services.job_store` 分开是因为两者关注点不同：这里只做纯计算，
不碰 SQLite、日志与进程状态；非法组合只进 ``rejected``，绝不抛错。
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from dmsa.console.services.job_templates import TEMPLATES
from dmsa.errors import ConsoleError

MAX_MATRIX_JOBS = 32


def bounded_max_jobs(max_jobs: Any) -> int:
    """把矩阵规模上限收敛到 1..MAX_MATRIX_JOBS。"""
    if isinstance(max_jobs, bool) or not isinstance(max_jobs, int) or max_jobs < 1:
        raise ConsoleError("max_jobs must be a positive integer")
    if max_jobs > MAX_MATRIX_JOBS:
        raise ConsoleError(f"max_jobs must not exceed {MAX_MATRIX_JOBS}")
    return max_jobs


def expand_grid(base: dict[str, Any], grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """返回 grid 覆盖 base 之后的笛卡尔积组合，键顺序与 grid 一致。"""
    if not isinstance(base, dict) or not isinstance(grid, dict):
        raise ConsoleError("base and grid must be objects")
    axes: list[list[Any]] = []
    for key, values in grid.items():
        if not isinstance(values, list) or not values:
            raise ConsoleError(f"grid['{key}'] must be a nonempty list")
        axes.append(list(values))
    keys = list(grid)
    return [{**base, **dict(zip(keys, combo, strict=True))} for combo in itertools.product(*axes)]


def unique_out_name(default: str, index: int) -> str:
    """在模板默认输出名上追加 1 起始的组合序号，保证同批任务不写同一个文件。"""
    stem = default[: -len(".json")] if default.endswith(".json") else default
    return f"{stem.strip('._-')[:48] or 'job'}-{index}.json"


def plan_matrix(
    template: str,
    base: dict[str, Any],
    grid: dict[str, list[Any]],
    max_jobs: int,
    validate: Callable[[str, dict[str, Any]], tuple[list[str], dict[str, Any]]],
) -> tuple[list[tuple[list[str], dict[str, Any]]], list[dict[str, Any]]]:
    """展开参数矩阵并逐组合校验。

    返回 ``(待入队组合, 被拒绝组合)``；被拒绝项形如
    ``{"params": {...}, "error": "..."}``，覆盖超出 ``max_jobs`` 的组合与校验失败
    的组合。``out`` 不在 grid 里时按组合序号生成唯一输出名，函数本身只在入参
    形状非法或 ``max_jobs`` 越界时抛错。
    """
    limit = bounded_max_jobs(max_jobs)
    options = TEMPLATES[template].options if template in TEMPLATES else {}
    default = str(options.get("out", {}).get("default", "job.json"))
    accepted: list[tuple[list[str], dict[str, Any]]] = []
    rejected: list[dict[str, Any]] = []
    for index, combination in enumerate(expand_grid(base, grid), start=1):
        params = dict(combination)
        if "out" not in grid:
            params["out"] = unique_out_name(default, index)
        if index > limit:
            rejected.append({"params": params, "error": f"exceeds max_jobs ({limit})"})
            continue
        try:
            argv, normalized = validate(template, params)
        except ConsoleError as exc:
            rejected.append({"params": params, "error": exc.message})
            continue
        accepted.append((argv, normalized))
    return accepted, rejected
