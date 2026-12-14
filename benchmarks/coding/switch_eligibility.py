"""七个开关的可触发先验（方案 §2.2: 对照预检的「可触发数」）.

对照有效性预检的 ``eligible`` 谓词此前缺省视为全部可触发（如实标注
unknown）。本模块给每个开关一个确定性的逐案谓词: 按该案的语料**能力**
判定开关是否可能被触发 —— 例如语料里没有验证字段证据, ``verification_weight``
无论开到多大都不可能改变检索。这样预检报告的 ``n_eligible`` 是真实可触发数,
``n_triggered / n_eligible`` 才是触发率。

谓词只读 store, 不改任何状态; 判定口径与各开关的检索实现一一对应:

- ``relation_window``: scope 内存在工程关系边（``code_relations``）;
- ``verification_weight``: scope 内存在验证字段证据（``evidence_fields.validation``）;
- ``observation_weight``: scope 内存在观测状态行（``observation_status``）;
- ``slot_packing``: 查询是症状型且 scope 内存在经验卡;
- ``history_chain``: scope 内不止一个写入请求（多轮历史才有链可扩展）;
- ``applicability``: scope 内存在代码锚点（``code_anchors``）;
- ``lineage_window``: scope 内存在 SUPERSEDED_BY 取代边。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

from benchmarks.coding.switch_replay import VALUES
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.kernel.selector import BUG

SwitchPredicate = Callable[[Any, SearchHit], bool]


def _scope(case: Any) -> str:
    """把案例的 user_id（可含 #repo）折算成存储 scope."""
    user, _, repo = str(case.user_id).partition("#")
    return scope_key(user, repo)


def _exists(db: sqlite3.Connection, sql: str, scope: str) -> bool:
    return db.execute(sql, (scope,)).fetchone() is not None


def relation_window_eligible(memory: Any, case: Any) -> bool:
    """语料里存在工程关系边时, 关系扩展才可能被触发."""
    return _exists(
        memory.store.db,
        "SELECT 1 FROM code_relations WHERE user_id=? LIMIT 1",
        _scope(case),
    )


def verification_weight_eligible(memory: Any, case: Any) -> bool:
    """语料里存在验证字段证据时, 验证加权才可能被触发."""
    return _exists(
        memory.store.db,
        "SELECT 1 FROM evidence_fields WHERE user_id=? AND field='validation' LIMIT 1",
        _scope(case),
    )


def observation_weight_eligible(memory: Any, case: Any) -> bool:
    """语料里存在观测状态行时, 观测加权才可能被触发."""
    return _exists(
        memory.store.db,
        "SELECT 1 FROM observation_status WHERE user_id=? LIMIT 1",
        _scope(case),
    )


def slot_packing_eligible(memory: Any, case: Any) -> bool:
    """症状型查询且语料里存在经验卡时, 槽位装包才可能被触发."""
    if not BUG.search(str(case.query)):
        return False
    return _exists(
        memory.store.db,
        "SELECT 1 FROM chunks WHERE user_id=? AND role='episode' LIMIT 1",
        _scope(case),
    )


def history_chain_eligible(memory: Any, case: Any) -> bool:
    """Scope 内不止一个写入请求时, 历史链才有扩展余地."""
    row = memory.store.db.execute(
        "SELECT COUNT(DISTINCT request_id) FROM chunks WHERE user_id=?",
        (_scope(case),),
    ).fetchone()
    return int(row[0]) >= 2


def applicability_eligible(memory: Any, case: Any) -> bool:
    """语料里存在代码锚点时, 适用性检查才可能改变排序."""
    return _exists(
        memory.store.db,
        "SELECT 1 FROM code_anchors WHERE user_id=? LIMIT 1",
        _scope(case),
    )


def lineage_window_eligible(memory: Any, case: Any) -> bool:
    """Scope 内存在 SUPERSEDED_BY 取代边时, 谱系窗口才可能被触发."""
    return _exists(
        memory.store.db,
        "SELECT 1 FROM memory_lineage WHERE user_id=? AND relation='SUPERSEDED_BY' LIMIT 1",
        _scope(case),
    )


ELIGIBILITY: dict[str, SwitchPredicate] = {
    "relation_window": relation_window_eligible,
    "verification_weight": verification_weight_eligible,
    "observation_weight": observation_weight_eligible,
    "slot_packing": slot_packing_eligible,
    "history_chain": history_chain_eligible,
    "applicability": applicability_eligible,
    "lineage_window": lineage_window_eligible,
}


def eligibility_for(name: str) -> SwitchPredicate:
    """按开关名取可触发谓词; 名字必须在 VALUES 臂表里."""
    if name not in VALUES:
        raise ValueError(f"unknown switch: {name}")
    return ELIGIBILITY[name]
