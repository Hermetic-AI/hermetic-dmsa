"""实验分组（arm）与可用性判定。

实验组按开发手册的五个阶段划分: 原始基线 → 核心组合（01+05）→ 逐个可选
模块 → 完整组合 → 消融。

**开关口径与产品一致**: 五个方向的分项开关落在 ``SearchPolicy`` 上
（``scope_revision`` / ``support_state`` / ``recheck`` / ``evidence_sets`` /
``source_span``, 取值 0=关闭）。评测端按实验组把这些开关置 1 后重建临时库,
因此实验组之间的唯一差异就是这组开关。

一个实验组只有在**模块确实存在**时才算可运行; 模块都在但开关没接到读取路径上时,
回放结果会与基线完全一致, 这时由 ``compare_runs`` 判定为「返回结果无变化 /
功能未触发」, **不产出收益结论**。
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Arm:
    """一个实验组。"""

    name: str
    label: str
    stage: str
    description: str
    required_modules: tuple[str, ...]
    policy_switches: tuple[str, ...]
    available: bool = False
    unavailable_reason: str = ""

    def env(self) -> dict[str, str]:
        """本实验组要设置的功能开关环境变量（产品共享工厂读这些变量）。"""
        return feature_env(self.policy_switches)

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSON 的记录。"""
        return {
            "name": self.name,
            "label": self.label,
            "stage": self.stage,
            "description": self.description,
            "required_modules": list(self.required_modules),
            "policy_switches": list(self.policy_switches),
            "feature_env": self.env(),
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
        }


CORE_MODULES = (
    "dmsa.memory.kernel.scope_revision",
    "dmsa.memory.kernel.support_state",
)
MODULE_SCOPE = "dmsa.memory.kernel.scope_revision"
MODULE_SUPPORT = "dmsa.memory.kernel.support_state"
OPTIONAL_MODULES = {
    "recheck": "dmsa.memory.kernel.recheck",
    "evidence_sets": "dmsa.memory.kernel.evidence_sets",
    "source_span": "dmsa.memory.kernel.source_span",
}
# 五个方向在 SearchPolicy 上的分项开关名（与产品一致, 取值 0=关闭）。
POLICY_SWITCHES = (
    "scope_revision",
    "support_state",
    "recheck",
    "evidence_sets",
    "source_span",
)


def feature_env(switches: tuple[str, ...], level: str = "1") -> dict[str, str]:
    """把开关名翻译成产品共享工厂认识的环境变量取值。"""
    return {
        f"DMSA_FEATURE_{name.upper()}": level if name in switches else "0"
        for name in POLICY_SWITCHES
    }


ARM_SPECS: tuple[tuple[str, str, str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "baseline",
        "同版本五开关关闭",
        "第一阶段",
        "当前工作副本的原始双接口行为, 作为一切对照的参照。",
        (),
        (),
    ),
    (
        "core_01_05",
        "核心组合 01+05",
        "第二阶段",
        "条件化局部更新 + 失效传播与历史一致性。",
        CORE_MODULES,
        ("scope_revision", "support_state"),
    ),
    (
        "core_02",
        "核心组合 + 02 库内证据复查",
        "第三阶段",
        "在核心组合上单独开启一次库内补查。",
        (*CORE_MODULES, OPTIONAL_MODULES["recheck"]),
        ("scope_revision", "support_state", "recheck"),
    ),
    (
        "core_03",
        "核心组合 + 03 完整证据组合",
        "第三阶段",
        "在核心组合上单独开启完整证据组合。",
        (*CORE_MODULES, OPTIONAL_MODULES["evidence_sets"]),
        ("scope_revision", "support_state", "evidence_sets"),
    ),
    (
        "core_04",
        "核心组合 + 04 原始证据定位",
        "第三阶段",
        "在核心组合上单独开启原文区间定位。",
        (*CORE_MODULES, OPTIONAL_MODULES["source_span"]),
        ("scope_revision", "support_state", "source_span"),
    ),
    (
        "full",
        "完整组合 01-05",
        "第四阶段",
        "五个方向全部接入后的整体表现。",
        (
            *CORE_MODULES,
            OPTIONAL_MODULES["recheck"],
            OPTIONAL_MODULES["evidence_sets"],
            OPTIONAL_MODULES["source_span"],
        ),
        ("scope_revision", "support_state", "recheck", "evidence_sets", "source_span"),
    ),
    (
        "ablation_01",
        "消融 关闭 01",
        "第五阶段",
        "完整组合去掉条件化局部更新。",
        tuple(
            module
            for module in (
                *CORE_MODULES,
                OPTIONAL_MODULES["recheck"],
                OPTIONAL_MODULES["evidence_sets"],
                OPTIONAL_MODULES["source_span"],
            )
            if module != MODULE_SCOPE
        ),
        ("support_state", "recheck", "evidence_sets", "source_span"),
    ),
    (
        "ablation_05",
        "消融 关闭 05",
        "第五阶段",
        "完整组合去掉失效传播与历史一致性。",
        tuple(
            module
            for module in (
                *CORE_MODULES,
                OPTIONAL_MODULES["recheck"],
                OPTIONAL_MODULES["evidence_sets"],
                OPTIONAL_MODULES["source_span"],
            )
            if module != MODULE_SUPPORT
        ),
        ("scope_revision", "recheck", "evidence_sets", "source_span"),
    ),
    # 单方向对照: 只打开一个方向, 用来回答「这个方向单独解决了什么问题」。
    (
        "only_01",
        "单方向 01 条件化局部更新",
        "第六阶段",
        "只打开 scope_revision, 单独看 01 的行为。",
        (MODULE_SCOPE,),
        ("scope_revision",),
    ),
    (
        "only_02",
        "单方向 02 库内证据复查",
        "第六阶段",
        "只打开 recheck, 单独看 02 的行为。",
        (OPTIONAL_MODULES["recheck"],),
        ("recheck",),
    ),
    (
        "only_03",
        "单方向 03 完整证据组合",
        "第六阶段",
        "只打开 evidence_sets, 单独看 03 的行为。",
        (OPTIONAL_MODULES["evidence_sets"],),
        ("evidence_sets",),
    ),
    (
        "only_04",
        "单方向 04 原始证据定位",
        "第六阶段",
        "只打开 source_span, 单独看 04 的行为。",
        (OPTIONAL_MODULES["source_span"],),
        ("source_span",),
    ),
    (
        "only_05",
        "单方向 05 失效传播与历史一致性",
        "第六阶段",
        "只打开 support_state, 单独看 05 的行为。",
        (MODULE_SUPPORT,),
        ("support_state",),
    ),
)


def _module_present(module: str) -> bool:
    """模块是否可以被导入。"""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def resolve_arm(name: str) -> Arm:
    """解析实验组并判定可用性。"""
    for spec in ARM_SPECS:
        if spec[0] != name:
            continue
        _, label, stage, description, modules, switches = spec
        missing = [module for module in modules if not _module_present(module)]
        if missing:
            return Arm(
                name=name,
                label=label,
                stage=stage,
                description=description,
                required_modules=modules,
                policy_switches=switches,
                available=False,
                unavailable_reason=f"模块未交付: {', '.join(missing)}",
            )
        return Arm(
            name=name,
            label=label,
            stage=stage,
            description=description,
            required_modules=modules,
            policy_switches=switches,
            available=True,
        )
    raise KeyError(name)


def all_arms() -> list[Arm]:
    """全部实验组及其可用性。"""
    return [resolve_arm(spec[0]) for spec in ARM_SPECS]


__all__ = [
    "ARM_SPECS",
    "CORE_MODULES",
    "OPTIONAL_MODULES",
    "POLICY_SWITCHES",
    "Arm",
    "all_arms",
    "resolve_arm",
]
