"""评测任务模板：参数白名单校验与 argv 构造。

安全边界（不可放宽）：
- 只有固定模板，参数全部经过枚举、范围与路径白名单校验；
- 绝不暴露 ``--agent-argv`` / ``--model`` / ``--api-key-env`` 等可以执行任意
  命令或产生付费调用的参数；需要 embedding 的 arm 一律拒绝；
- 子进程固定为 ``sys.executable -m <module>``，``shell=False``，``cwd=repo_root``；
- 输出文件必须落在 ``benchmarks/results`` 之内。

参数校验的实现放在 :mod:`dmsa.console.services.job_template_params`。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.console.services.job_template_params import (
    choice_option,
    enum_option,
    input_dir_option,
    input_path_option,
    int_list_option,
    int_option,
    output_option,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError, ConsoleJobError

_KIND_ORDER = {"enum": 0, "choice": 1, "int": 2, "int_list": 3, "name": 4, "path": 5, "dir": 6}
_CODING_ARMS = ("no_memory", "sparse")
_VERTICAL_ARMS = ("sparse", "sparse_as_of", "recency")
_SELFTEST_ARMS = ("baseline", "tuned")
_SELFTEST_HISTORY = ("case", "analogy", "none")
#: 差旅模板可选臂：DMSA 自研臂 + 外部记忆后端臂；外部臂走后端本地接口。
_TRAVEL_ARMS = (
    "no_memory",
    "sparse_evidence",
    "sparse_evidence_dated",
    "recency_evidence",
    "mem0",
    "memobase",
)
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
    "vertical-travel": JobTemplate(
        key="vertical-travel",
        title="差旅记忆评测（可对比 mem0 / memobase）",
        description=(
            "在差旅数据集上跑端到端问答：可选 DMSA 自研臂与 mem0 / memobase 臂，"
            "结果落在同一张表里对比。数据集目录需含 arcs.jsonl。"
        ),
        module="benchmarks.vertical.multi_cli",
        options={
            "dataset": {
                "type": "dir",
                "default": "",
                "hint": "差旅数据集目录（必须包含 arcs.jsonl）",
            },
            "out": {"type": "name", "default": "console-vertical-travel.json"},
            "arms": {
                "type": "enum",
                "choices": list(_TRAVEL_ARMS),
                "default": ["no_memory", "sparse_evidence"],
            },
            "top_k": {"type": "int", "default": 5, "min": 1, "max": 50},
            "limit": {"type": "int", "default": 0, "min": 0, "max": 5000},
        },
    ),
}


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
            normalized[key] = int_option(params, key, spec)
        elif kind == "enum":
            normalized[key] = enum_option(params, key, spec)
        elif kind == "choice":
            normalized[key] = choice_option(params, key, spec)
        elif kind == "int_list":
            normalized[key] = int_list_option(params, key, spec)
        elif kind == "name":
            normalized[key] = output_option(params, key, spec, settings)
        elif kind == "path":
            normalized[key] = input_path_option(params, key, spec, settings)
        elif kind == "dir":
            normalized[key] = input_dir_option(params, key, spec, settings)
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
    elif template_key == "vertical-travel":
        argv += [
            "--kind",
            "travel",
            "--dataset",
            normalized["dataset"],
            "--output",
            normalized["out"],
            "--arms",
            *normalized["arms"],
            "--top-k",
            str(normalized["top_k"]),
            "--limit",
            str(normalized["limit"]),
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
