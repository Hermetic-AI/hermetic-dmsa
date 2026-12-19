"""1214 五个方向的共享加载工厂: dmsa.toml 文件和环境变量共用入口，库默认关闭。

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

from dmsa.config import local_data, switch_tables
from dmsa.errors import InvalidConfigValueError
from dmsa.memory.coding.models import CodingMemoryValidationError, SearchPolicy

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


def _settings(environ: Mapping[str, str] | None) -> tuple[FeatureFlags, bool | None, object]:
    source = os.environ if environ is None else environ
    data = local_data(source)
    raw, _ = switch_tables(data)
    if set(raw) - {*FEATURES, "cjk_bigrams"}:
        raise InvalidConfigValueError("unknown key in [features]")
    levels = {}
    for name, variable in FEATURE_ENV.items():
        value = raw.get(name, 0)
        if type(value) is not int or not 0 <= value <= MAX_LEVEL:
            raise InvalidConfigValueError(f"features.{name} requires 0, 1 or 2")
        levels[name] = _level(name, source[variable]) if variable in source else value
    pairs = raw.get("cjk_bigrams")
    if pairs is not None and type(pairs) is not bool:
        raise InvalidConfigValueError("features.cjk_bigrams requires true or false")
    return FeatureFlags(**levels), pairs, data.get("search", {})


def load_features(environ: Mapping[str, str] | None = None) -> FeatureFlags:
    """读取文件里的五个档位，允许逐项用 DMSA_FEATURE_* 覆盖。"""
    return _settings(environ)[0]


def apply_features(policy: SearchPolicy, flags: FeatureFlags) -> SearchPolicy:
    """把档位写进一份策略的副本; 其余检索参数原样保留."""
    return replace(
        policy,
        scope_revision=flags.scope_revision,
        support_state=flags.support_state,
        recheck=flags.recheck,
        evidence_sets=flags.evidence_sets,
        source_span=flags.source_span,
    )


def load_policy(
    base: SearchPolicy | None = None, environ: Mapping[str, str] | None = None
) -> SearchPolicy:
    """构建默认检索策略。先读文件，再应用环境变量。"""
    flags, pairs, search = _settings(environ)
    if base is not None:
        return apply_features(base, flags)
    allowed = {f.name for f in fields(SearchPolicy)} - {*FEATURES, "cjk_bigrams", "dense_only"}
    if not isinstance(search, dict) or set(search) - allowed:
        raise InvalidConfigValueError("[search] 包含未知参数，功能开关请放在 [features]")
    try:
        for key, value in search.items():
            if type(value) not in (int, float):
                raise InvalidConfigValueError(f"search.{key} 需要数字")
        policy = SearchPolicy(**search, cjk_bigrams=pairs or False)
    except (CodingMemoryValidationError, OverflowError) as exc:
        raise InvalidConfigValueError(f"[search] 检索参数无效，{exc}") from exc
    return apply_features(policy, flags)


def feature_levels(policy: SearchPolicy) -> dict[str, int]:
    """读出一份策略里五个方向的档位."""
    return {name: int(getattr(policy, name)) for name in FEATURES}


def with_features(policy: SearchPolicy, source: SearchPolicy) -> SearchPolicy:
    """让 ``policy`` 沿用 ``source`` 的分项开关 (入口自己构造策略时保持开关一致)."""
    flags = FeatureFlags(**feature_levels(source))
    return replace(apply_features(policy, flags), cjk_bigrams=source.cjk_bigrams)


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
