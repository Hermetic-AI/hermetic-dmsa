"""预算消融的臂定义与语义中性的证据扰动。

为什么单独成模块：:mod:`benchmarks.coding.budget_ablation` 加上臂表与扰动函数之后超过 300 行
（AGENTS.md 硬规范），而臂表本身是纯数据 + 四个一行函数，拆出来不影响任何公共行为。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from benchmarks.coding.public_replay import BUDGET

Perturbation = Callable[[str], str]


def _identity(text: str) -> str:
    """不扰动。"""
    return text


def _strip_trailing_newlines(text: str) -> str:
    """语义中性扰动：去掉证据末尾的所有换行。"""
    return text.rstrip("\n")


def _append_newline(text: str) -> str:
    """语义中性扰动：在证据末尾多一个换行。"""
    return text + "\n"


def _prepend_newline(text: str) -> str:
    """语义中性扰动：在证据开头多一个换行。"""
    return "\n" + text


PERTURBATIONS: dict[str, Perturbation] = {
    "none": _identity,
    "strip_trailing_newlines": _strip_trailing_newlines,
    "append_newline": _append_newline,
    "prepend_newline": _prepend_newline,
}

# 臂 =（证据预算、首轮输出预算、装包模式、证据扰动）
ARMS: dict[str, tuple[int, int, str, str]] = {
    "base": (BUDGET, 256, "keep", "none"),
    "out512": (BUDGET, 512, "keep", "none"),
    "out768": (BUDGET, 768, "keep", "none"),
    # 14B 实测 768 首轮预算仍有 4/8 首轮写不完（done_reason=length，
    # 见 benchmarks/results/budget-ablation-1209-14b.json），补 1024 档。
    "out1024": (BUDGET, 1024, "keep", "none"),
    "ev512": (512, 256, "keep", "none"),
    "ev768": (768, 256, "keep", "none"),
    "ev512_out512": (512, 512, "keep", "none"),
    "ev768_out512": (768, 512, "keep", "none"),
    "ev512_out512_window": (512, 512, "augment", "none"),
    "ev512_out512_prune": (512, 512, "prune", "none"),
    # 装包对照专用：证据预算 512、首轮 256。首轮 512 在 schema 约束下会拿到残缺载荷
    # （见 benchmarks/results/ollama-schema-predict-1206.json），因此补窗与保持的配对
    # 对照固定在 256 首轮预算上做。
    "ev512_window": (512, 256, "augment", "none"),
    # 剔除对照专用：与 ev512_window 同预算，只把装包换成剔除不可执行证据，用来确认
    # 「证据变长导致 humanize 通过行丢失」是否由不可执行证据引起。
    "ev512_prune": (512, 256, "prune", "none"),
    # 原预算装包对照：证据预算保持 256，只改装包。用来确认装包改动能否在不增加预算、
    # 不丢通过的前提下提高 hunk 可执行率。
    "base_window": (BUDGET, 256, "augment", "none"),
    "base_prune": (BUDGET, 256, "prune", "none"),
    # 噪声底专用：证据预算与装包都保持默认，只对证据做语义中性的空白扰动，用来量化
    # 「提示微扰」本身能改变多少回答与通过（见 benchmarks/results/prompt-perturbation-1206.json）。
    "base_nl_strip": (BUDGET, 256, "keep", "strip_trailing_newlines"),
    "base_nl_extra": (BUDGET, 256, "keep", "append_newline"),
    "base_nl_lead": (BUDGET, 256, "keep", "prepend_newline"),
}


def unknown_arms(names: list[str]) -> list[str]:
    """返回不在臂表里的名字，供调用方报错。"""
    return [name for name in names if name not in ARMS]


def perturb(name: str, evidence: str) -> str:
    """按名字对证据做扰动；名字未知时抛 KeyError。"""
    return PERTURBATIONS[name](evidence)


def describe() -> dict[str, dict[str, Any]]:
    """臂表的可序列化描述，写进结果文件的 ``arms`` 字段。"""
    return {
        name: {
            "evidence_budget": evidence,
            "first_limit": limit,
            "evidence_mode": mode,
            "perturbation": perturbation,
        }
        for name, (evidence, limit, mode, perturbation) in ARMS.items()
    }
