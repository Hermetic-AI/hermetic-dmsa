"""评测任务模板的参数校验。

与模板定义分开，避免模板文件超过 300 行。所有用户可控的取值都在这里被
枚举、范围与路径白名单过滤一遍，越界即拒绝。

路径边界：输入文件必须落在仓库根内；输入目录额外允许落在显式配置的
``--dataset-root`` 目录内（差旅数据集在另一个仓库里），除此之外一律拒绝。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from dmsa.console.path_guard import resolve_within
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError

_OUTPUT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")
#: 差旅数据集目录必须包含的文件名。
TRAVEL_MANIFEST_FILE = "arcs.jsonl"


def int_option(params: dict[str, Any], key: str, spec: dict[str, Any]) -> int:
    """校验整数参数。"""
    raw = params.get(key, spec["default"])
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConsoleError(f"{key} must be an integer")
    if not spec["min"] <= raw <= spec["max"]:
        raise ConsoleError(f"{key} must be between {spec['min']} and {spec['max']}")
    return raw


def enum_option(params: dict[str, Any], key: str, spec: dict[str, Any]) -> list[str]:
    """校验枚举参数；支持单值或列表。"""
    raw = params.get(key, spec["default"])
    values = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []
    if not values or any(value not in spec["choices"] for value in values):
        raise ConsoleError(f"{key} must be a subset of {spec['choices']}")
    return [str(value) for value in dict.fromkeys(values)]


def choice_option(params: dict[str, Any], key: str, spec: dict[str, Any]) -> str:
    """校验单选枚举参数，返回字符串（argv 只能放字符串）。"""
    raw = params.get(key, spec["default"])
    if not isinstance(raw, str) or raw not in spec["choices"]:
        raise ConsoleError(f"{key} must be one of {spec['choices']}")
    return raw


def int_list_option(params: dict[str, Any], key: str, spec: dict[str, Any]) -> list[int]:
    """校验整数列表参数。"""
    raw = params.get(key, spec["default"])
    values = [raw] if isinstance(raw, int) else list(raw) if isinstance(raw, list) else []
    if not values:
        raise ConsoleError(f"{key} must be a nonempty integer list")
    parsed: list[int] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConsoleError(f"{key} must be a nonempty integer list")
        if not spec["min"] <= value <= spec["max"]:
            raise ConsoleError(f"{key} values must be between {spec['min']} and {spec['max']}")
        parsed.append(value)
    return sorted(set(parsed))


def output_option(
    params: dict[str, Any], key: str, spec: dict[str, Any], settings: ConsoleSettings
) -> str:
    """校验输出文件名并返回相对仓库根的路径。"""
    name = params.get(key, spec["default"])
    if not isinstance(name, str) or not _OUTPUT_NAME.match(name):
        raise ConsoleError(f"{key} must be a simple *.json file name")
    try:
        target = resolve_within(settings.results_root, settings.results_root / name)
    except ConsoleError as exc:
        raise ConsoleError(f"{key} escapes the results directory") from exc
    return target.relative_to(settings.repo_root).as_posix()


def input_path_option(
    params: dict[str, Any], key: str, spec: dict[str, Any], settings: ConsoleSettings
) -> str:
    """校验输入文件：必须位于仓库根内且真实存在。"""
    raw = params.get(key, spec["default"])
    if not isinstance(raw, str) or not raw:
        raise ConsoleError(f"{key} is a repository-relative path")
    try:
        target = resolve_within(settings.repo_root, raw)
    except ConsoleError as exc:
        raise ConsoleError(f"{key} escapes the repository root") from exc
    if not target.is_file():
        raise ConsoleError(f"{key} does not exist: {raw}")
    return target.relative_to(settings.repo_root).as_posix()


def input_dir_option(
    params: dict[str, Any], key: str, spec: dict[str, Any], settings: ConsoleSettings
) -> str:
    """校验输入目录：必须落在允许的根目录内、真实存在且含清单文件。

    返回值在仓库根内时给相对路径，否则给绝对路径；子进程的工作目录是仓库根，
    两种形式都能被直接使用。
    """
    raw = params.get(key, spec.get("default") or "")
    if not isinstance(raw, str) or not raw.strip():
        raise ConsoleError(f"{key} is required")
    for root in settings.allowed_dataset_roots():
        try:
            target = resolve_within(root, raw)
        except ConsoleError:
            continue
        if not target.is_dir():
            continue
        if not (target / TRAVEL_MANIFEST_FILE).is_file():
            raise ConsoleError(f"{key} must contain {TRAVEL_MANIFEST_FILE}: {raw}")
        return _dataset_label(target, settings)
    raise ConsoleError(f"{key} is not inside an allowed dataset root")


def _dataset_label(target: Path, settings: ConsoleSettings) -> str:
    """把目录路径转成可直接传给子进程的字符串。"""
    try:
        return str(target.relative_to(settings.repo_root).as_posix())
    except ValueError:
        return target.as_posix()
