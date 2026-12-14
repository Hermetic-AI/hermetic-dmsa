"""评测任务模板：参数白名单校验与 argv 构造。

安全边界（不可放宽）：
- 只有三个固定模板，参数全部经过枚举、范围与路径白名单校验；
- 绝不暴露 ``--agent-argv`` / ``--model`` / ``--api-key-env`` 等可以执行任意
  命令或产生付费调用的参数；需要 embedding 的 arm 一律拒绝；
- 子进程固定为 ``sys.executable -m <module>``，``shell=False``，``cwd=repo_root``；
- 输出文件必须落在 ``benchmarks/results`` 之内。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.console.path_guard import resolve_within
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError, ConsoleJobError

_OUTPUT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")
_KIND_ORDER = {"enum": 0, "choice": 1, "int": 2, "int_list": 3, "name": 4, "path": 5}
_CODING_ARMS = ("no_memory", "sparse")
_VERTICAL_ARMS = ("sparse", "sparse_as_of", "recency")
_SELFTEST_ARMS = ("baseline", "tuned")
_SELFTEST_HISTORY = ("case", "analogy", "none")
_DEFAULT_MANIFEST = "benchmarks/coding/fixtures/mini.json"
_DEFAULT_DATASET = (
    "data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json"
)


@dataclass(frozen=True)
class JobTemplate:
    """一个可启动的评测模板。"""

    key: str
    title: str
    description: str
    module: str
    options: dict[str, Any]


TEMPLATES: dict[str, JobTemplate] = {
    "coding-proxy": JobTemplate(
        key="coding-proxy",
        title="Coding 记忆代理评测",
        description="合成清单上的检索层配对评测（no_memory / sparse），不调用任何模型。",
        module="benchmarks.coding",
        options={
            "manifest": {"type": "path", "default": _DEFAULT_MANIFEST},
            "out": {"type": "name", "default": "console-coding-proxy.json"},
            "arms": {"type": "enum", "choices": list(_CODING_ARMS), "default": ["no_memory"]},
            "seed": {"type": "int", "default": 17, "min": 0, "max": 1_000_000},
        },
    ),
    "vertical-longmemeval": JobTemplate(
        key="vertical-longmemeval",
        title="LongMemEval 检索层评测",
        description="把 haystack 会话写入记忆后检查证据会话是否进入 top-k，不生成回答。",
        module="benchmarks.vertical.cli",
        options={
            "dataset": {"type": "path", "default": _DEFAULT_DATASET},
            "out": {"type": "name", "default": "console-vertical-longmemeval.json"},
            "arms": {"type": "enum", "choices": list(_VERTICAL_ARMS), "default": ["sparse"]},
            "limit": {"type": "int", "default": 20, "min": 0, "max": 5000},
            "offset": {"type": "int", "default": 0, "min": 0, "max": 100_000},
            "top_ks": {"type": "int_list", "default": [1, 5, 10, 20], "min": 1, "max": 100},
        },
    ),
    "coding-selftest": JobTemplate(
        key="coding-selftest",
        title="本地自出题闭环",
        description="建仓 → Add → Search → 打补丁 → pytest 判定，全程离线。",
        module="benchmarks.coding.selftest",
        options={
            "out": {"type": "name", "default": "console-coding-selftest.json"},
            "arms": {"type": "enum", "choices": list(_SELFTEST_ARMS), "default": ["baseline"]},
            "history": {"type": "choice", "choices": list(_SELFTEST_HISTORY), "default": "case"},
            "seed": {"type": "int", "default": 17, "min": 0, "max": 1_000_000},
            "attempts": {"type": "int", "default": 10, "min": 1, "max": 50},
        },
    ),
}


def _int(params: dict[str, Any], key: str, spec: dict[str, Any]) -> int:
    """校验整数参数。"""
    raw = params.get(key, spec["default"])
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConsoleError(f"{key} must be an integer")
    if not spec["min"] <= raw <= spec["max"]:
        raise ConsoleError(f"{key} must be between {spec['min']} and {spec['max']}")
    return raw


def _enum(params: dict[str, Any], key: str, spec: dict[str, Any]) -> list[str]:
    """校验枚举参数；支持单值或列表。"""
    raw = params.get(key, spec["default"])
    values = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, list) else []
    if not values or any(value not in spec["choices"] for value in values):
        raise ConsoleError(f"{key} must be a subset of {spec['choices']}")
    return [str(value) for value in dict.fromkeys(values)]


def _choice(params: dict[str, Any], key: str, spec: dict[str, Any]) -> str:
    """校验单选枚举参数，返回字符串（argv 只能放字符串）。"""
    raw = params.get(key, spec["default"])
    if not isinstance(raw, str) or raw not in spec["choices"]:
        raise ConsoleError(f"{key} must be one of {spec['choices']}")
    return raw


def _int_list(params: dict[str, Any], key: str, spec: dict[str, Any]) -> list[int]:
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


def _output(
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


def _input_path(
    params: dict[str, Any], key: str, spec: dict[str, Any], settings: ConsoleSettings
) -> str:
    """校验输入文件：必须位于仓库根内且真实存在。"""
    raw = params.get(key, spec["default"])
    if not isinstance(raw, str) or not raw:
        raise ConsoleError(f"{key} must be a repository-relative path")
    try:
        target = resolve_within(settings.repo_root, raw)
    except ConsoleError as exc:
        raise ConsoleError(f"{key} escapes the repository root") from exc
    if not target.is_file():
        raise ConsoleError(f"{key} does not exist: {raw}")
    return target.relative_to(settings.repo_root).as_posix()


def build_argv(
    template_key: str, params: dict[str, Any], settings: ConsoleSettings
) -> tuple[list[str], dict[str, Any]]:
    """返回 ``(argv, 规范化参数)``；模板未知或参数越界时报错。"""
    template = TEMPLATES.get(template_key)
    if template is None:
        raise ConsoleError(f"unknown job template: {template_key}")
    if not isinstance(params, dict):
        raise ConsoleError("params must be an object")
    normalized: dict[str, Any] = {}
    # 先校验不依赖文件系统的参数，避免“数据集不存在”掩盖“arm 非法”这类真实错误。
    ordered = sorted(template.options.items(), key=lambda item: _KIND_ORDER[item[1]["type"]])
    for key, spec in ordered:
        kind = spec["type"]
        if kind == "int":
            normalized[key] = _int(params, key, spec)
        elif kind == "enum":
            normalized[key] = _enum(params, key, spec)
        elif kind == "choice":
            normalized[key] = _choice(params, key, spec)
        elif kind == "int_list":
            normalized[key] = _int_list(params, key, spec)
        elif kind == "name":
            normalized[key] = _output(params, key, spec, settings)
        elif kind == "path":
            normalized[key] = _input_path(params, key, spec, settings)
        else:  # pragma: no cover - 模板定义错误
            raise ConsoleJobError(f"unsupported option type: {kind}")
    argv = ["-m", template.module]
    if template_key == "coding-proxy":
        argv += [
            "--manifest",
            normalized["manifest"],
            "--output",
            normalized["out"],
            "--arms",
            *normalized["arms"],
            "--seed",
            str(normalized["seed"]),
        ]
    elif template_key == "vertical-longmemeval":
        argv += [
            "--dataset",
            normalized["dataset"],
            "--output",
            normalized["out"],
            "--arms",
            *normalized["arms"],
            "--limit",
            str(normalized["limit"]),
            "--offset",
            str(normalized["offset"]),
            "--top-ks",
            ",".join(str(value) for value in normalized["top_ks"]),
        ]
    else:
        argv += [
            "--out",
            normalized["out"],
            "--arms",
            *normalized["arms"],
            "--history",
            normalized["history"],
            "--seed",
            str(normalized["seed"]),
            "--attempts",
            str(normalized["attempts"]),
        ]
    return argv, normalized


def describe_templates() -> list[dict[str, Any]]:
    """返回模板清单与参数说明，供前端渲染启动表单。"""
    return [
        {
            "key": template.key,
            "title": template.title,
            "description": template.description,
            "module": template.module,
            "options": template.options,
        }
        for template in TEMPLATES.values()
    ]


def benchmarks_available(settings: ConsoleSettings) -> bool:
    """判断仓库根下是否存在可运行的 benchmarks 包。"""
    return (settings.repo_root / "benchmarks" / "__init__.py").is_file()


def results_root_exists(settings: ConsoleSettings) -> bool:
    """判断结果目录是否存在。"""
    return Path(settings.results_root).is_dir()
