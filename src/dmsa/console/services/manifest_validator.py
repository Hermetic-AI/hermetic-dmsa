"""Coding 合成任务清单 v1 校验。

规则与 ``benchmarks.coding.dataset.load_manifest`` 一致，但只依赖标准库，因此
控制台可以在没有 ``benchmarks`` 包的安装环境里校验清单。所有违规都抛出带定位
信息的 :class:`dmsa.errors.ConsoleError`（映射成 400），而不是裸 ``ValueError``。

为了与基准实现保持同样的接受域，``dataset`` 与 ``license`` 只在出现时校验类型，
不额外强制存在；其余字段（``schema_version`` / ``noise_counts`` / ``tasks``）与
基准实现逐条对齐。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from dmsa.errors import ConsoleError

LEVELS = ("low", "medium_low", "medium_high", "high")
DEFAULT_NOISE_COUNTS = {"low": 1, "medium_low": 3, "medium_high": 6, "high": 10}
TASK_KINDS = ("bug", "feature")
STRING_FIELDS = ("id", "kind", "query", "target_path", "evidence")
OPTIONAL_TEXT_FIELDS = ("dataset", "license")
MANIFEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def manifest_slug(value: Any) -> str:
    """校验清单 ID：只允许简单 slug，不允许分隔符与 ``..``。"""
    if not isinstance(value, str) or not MANIFEST_ID.match(value) or ".." in value:
        raise ConsoleError("manifest_id must be a simple slug without separators or '..'")
    return value


def _noise_counts(raw: dict[str, Any]) -> dict[str, int]:
    """校验四个噪声档位及其非负整数计数。"""
    counts = raw.get("noise_counts", DEFAULT_NOISE_COUNTS)
    if not isinstance(counts, dict) or set(counts) != set(LEVELS):
        raise ConsoleError(f"noise_counts must define exactly {list(LEVELS)}")
    for level, value in counts.items():
        if type(value) is not int or value < 0:
            raise ConsoleError(f"noise_counts[{level}] must be a nonnegative integer")
    return {str(level): int(value) for level, value in counts.items()}


def _task(index: int, item: Any, highest: int, ids: set[str]) -> None:
    """校验单个任务条目。"""
    where = f"tasks[{index}]"
    if not isinstance(item, dict):
        raise ConsoleError(f"{where} must be an object")
    for field in STRING_FIELDS:
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ConsoleError(f"{where}.{field} must be a nonempty string")
    if item["kind"] not in TASK_KINDS:
        raise ConsoleError(f"{where}.kind must be bug or feature")
    if item["id"] in ids:
        raise ConsoleError(f"{where}.id must be unique: {item['id']}")
    ids.add(str(item["id"]))
    distractors = item.get("distractors")
    if not isinstance(distractors, list):
        raise ConsoleError(f"{where}.distractors must be a list")
    for offset, row in enumerate(distractors):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("text"), str)
            or not isinstance(row.get("kind"), str)
        ):
            raise ConsoleError(f"{where}.distractors[{offset}] must contain kind/text strings")
    if highest > len(distractors):
        raise ConsoleError(
            f"{where}.distractors must provide at least {highest} rows for the highest noise level"
        )


def validate_manifest(raw: Any) -> dict[str, Any]:
    """校验清单并返回原始字典；任何违规都抛出可读的 :class:`ConsoleError`。"""
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ConsoleError("unsupported manifest schema: schema_version must be 1")
    for field in OPTIONAL_TEXT_FIELDS:
        value = raw.get(field)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ConsoleError(f"{field} must be a nonempty string when present")
    tasks = raw.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise ConsoleError("manifest tasks must be a nonempty list")
    counts = _noise_counts(raw)
    highest = max(counts.values())
    ids: set[str] = set()
    for index, item in enumerate(tasks):
        _task(index, item, highest, ids)
    return raw


def load_manifest(path: Path) -> dict[str, Any]:
    """读取并校验磁盘上的清单文件。"""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConsoleError(f"cannot parse manifest: {Path(path).name}") from exc
    return validate_manifest(raw)


def summarize(manifest: dict[str, Any]) -> dict[str, Any]:
    """返回清单摘要：数据集、许可证、任务数与干扰项总量。"""
    raw_tasks = manifest.get("tasks")
    tasks: list[Any] = raw_tasks if isinstance(raw_tasks, list) else []
    distractors = 0
    for item in tasks:
        rows = item.get("distractors") if isinstance(item, dict) else None
        distractors += len(rows) if isinstance(rows, list) else 0
    return {
        "schema_version": manifest.get("schema_version"),
        "dataset": str(manifest.get("dataset") or ""),
        "license": str(manifest.get("license") or ""),
        "tasks": len(tasks),
        "distractors": distractors,
        "noise_counts": manifest.get("noise_counts", DEFAULT_NOISE_COUNTS),
    }
