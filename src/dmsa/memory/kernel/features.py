"""1214 五个方向的共享加载工厂: 分项开关只有一个读入口, 默认全部关闭.

契约 (与 ``benchmarks/memory_api/arms.py`` 声明的一致): 每个方向一个模块、一个环境
变量 ``DMSA_FEATURE_<NAME>``, 取值 ``1`` / ``true`` / ``yes`` / ``on`` 表示开启, 也可以
直接给档位整数。各方向的档位含义见 ``docs/algorithms/1214-*.md``。

显式传入的 :class:`SearchPolicy` 不受环境变量影响 —— 调用方给了完整配置就按它执行;
:class:`CodingMemory` 没有收到策略时才经本工厂取默认策略。所以同一进程里的 HTTP、
stdio MCP 与控制台入口看到的开关一致, 而测试和基准里显式构造的策略可以逐项做对照。

第一阶段只有规则版, 不存在模型客户端、影子任务或模型派生投影, 因此这里也没有
任何模型开关可开。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace

from dmsa.errors import InvalidConfigValueError
from dmsa.memory.coding.models import SearchPolicy

FEATURES = ("scope_revision", "support_state", "recheck", "evidence_sets", "source_span")
FEATURE_ENV = {name: f"DMSA_FEATURE_{name.upper()}" for name in FEATURES}
FEATURE_MODULES = {
    "scope_revision": "dmsa.memory.kernel.scope_revision",
    "support_state": "dmsa.memory.kernel.support_state",
    "recheck": "dmsa.memory.kernel.recheck",
    "evidence_sets": "dmsa.memory.kernel.evidence_sets",
    "source_span": "dmsa.memory.kernel.source_span",
}
TRUTHY = ("1", "true", "yes", "on")
FALSY = ("", "0", "false", "no", "off")
MAX_LEVEL = 2


@dataclass(frozen=True)
class FeatureFlags:
    """五个方向各自的档位; 0 表示沿用原路径."""

    scope_revision: int = 0
    support_state: int = 0
    recheck: int = 0
    evidence_sets: int = 0
    source_span: int = 0

    def to_dict(self) -> dict[str, int]:
        """返回方向名 → 档位的映射 (供 ``/status`` 与回放报告使用)."""
        return {item.name: int(getattr(self, item.name)) for item in fields(self)}

    def active(self) -> tuple[str, ...]:
        """返回已开启 (档位大于 0) 的方向名, 按固定顺序."""
        return tuple(name for name, level in self.to_dict().items() if level)


def _level(name: str, raw: str) -> int:
    """把环境变量的取值解释成档位; 不认识的取值直接报配置错误, 不猜."""
    value = raw.strip().lower()
    if value in FALSY:
        return 0
    if value in TRUTHY:
        return 1
    if value.isdigit() and int(value) <= MAX_LEVEL:
        return int(value)
    raise InvalidConfigValueError(
        f"{FEATURE_ENV[name]} must be one of {', '.join((*TRUTHY, *FALSY))} or an integer "
        f"up to {MAX_LEVEL}"
    )


def load_features(environ: Mapping[str, str] | None = None) -> FeatureFlags:
    """从环境变量读出各方向的档位; ``environ`` 为空时读进程环境."""
    source: Mapping[str, str] = os.environ if environ is None else environ
    return FeatureFlags(
        **{
            name: _level(name, str(source.get(variable, "")))
            for name, variable in FEATURE_ENV.items()
        }
    )


def apply_features(policy: SearchPolicy, flags: FeatureFlags) -> SearchPolicy:
    """把档位写进一份策略的副本; 其余检索参数原样保留."""
    return replace(policy, **flags.to_dict())


def load_policy(
    base: SearchPolicy | None = None, environ: Mapping[str, str] | None = None
) -> SearchPolicy:
    """共享加载工厂: 给定策略 (缺省为默认策略) 叠加环境变量里的分项开关."""
    return apply_features(base if base is not None else SearchPolicy(), load_features(environ))


def feature_levels(policy: SearchPolicy) -> dict[str, int]:
    """读出一份策略里五个方向的档位."""
    return {name: int(getattr(policy, name)) for name in FEATURES}


def with_features(policy: SearchPolicy, source: SearchPolicy) -> SearchPolicy:
    """让 ``policy`` 沿用 ``source`` 的分项开关 (入口自己构造策略时保持开关一致)."""
    return replace(policy, **feature_levels(source))


__all__ = [
    "FEATURES",
    "FEATURE_ENV",
    "FEATURE_MODULES",
    "FeatureFlags",
    "apply_features",
    "feature_levels",
    "load_features",
    "load_policy",
    "with_features",
]
