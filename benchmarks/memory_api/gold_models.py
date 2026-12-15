"""标准答案的数据模型与关系类型。

把答案模型单独放一层, 是为了让「请求解析」与「答案解析」互不依赖:
题目侧 (:mod:`benchmarks.memory_api.spec`) 与答案侧
(:mod:`benchmarks.memory_api.spec_gold`) 都从这里取类型。
"""

from __future__ import annotations

from dataclasses import dataclass

# 关系类型: 每种关系决定「两侧答案应当如何不同」。
RELATION_INVARIANCE = "invariance"
RELATION_CHANGE = "change"
RELATION_HISTORY = "history"
RELATION_SUPPORT_ADDED = "support_added"
RELATION_STABLE = "stable"
RELATIONS = (
    RELATION_INVARIANCE,
    RELATION_CHANGE,
    RELATION_HISTORY,
    RELATION_SUPPORT_ADDED,
    RELATION_STABLE,
)


@dataclass(frozen=True)
class ProbeGold:
    """单个检索点的标准答案。

    Attributes:
        required: 必须出现的依据组; 每组内是同义写法, 组间是「全部要满足」。
        optional: 可选但期望完整的依据组; 缺失不算失败, 只影响完整证据组合率。
        limit_tokens: 必须原样保留的限制语（如「仅限」「不适用」）。
        forbidden_current: 不得当作现行结论交付的旧值（历史说明中的出现是允许的）。
        forbidden_scoped: 不得出现的其他作用域的值（跨作用域污染）。
        forbidden_foreign: 不得出现的其他用户/仓库的值（越权返回）。
        allow_empty: 允许返回空（证据不足时的空档）。
        history_markers: 判定「历史说明」的标记词; 缺省用模块内默认表。
        ambiguity_markers: 判定「无法判定」的标记词。
        view: 检索点视角; ``current`` 是现行视图, ``historical`` 是按已知版本回看。
    """

    required: tuple[tuple[str, ...], ...] = ()
    optional: tuple[tuple[str, ...], ...] = ()
    limit_tokens: tuple[str, ...] = ()
    forbidden_current: tuple[str, ...] = ()
    forbidden_scoped: tuple[str, ...] = ()
    forbidden_foreign: tuple[str, ...] = ()
    allow_empty: bool = False
    history_markers: tuple[str, ...] = ()
    ambiguity_markers: tuple[str, ...] = ()
    view: str = "current"


@dataclass(frozen=True)
class SideGold:
    """一侧全部检索点的标准答案, 按检索点编号索引。"""

    probes: dict[str, ProbeGold]


@dataclass(frozen=True)
class CaseGold:
    """一道题的标准答案: 两侧 + 期望关系。"""

    case_id: str
    relation: str
    left: SideGold
    right: SideGold


__all__ = [
    "RELATIONS",
    "RELATION_CHANGE",
    "RELATION_HISTORY",
    "RELATION_INVARIANCE",
    "RELATION_STABLE",
    "RELATION_SUPPORT_ADDED",
    "CaseGold",
    "ProbeGold",
    "SideGold",
]
